#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Exercise menus and package tracking; never run real pacman or alter host PAM.
set -euo pipefail
install_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
(( EUID != 0 )) || { echo 'Run as a regular user.' >&2; exit 2; }
for tool in bwrap script; do
    command -v "$tool" >/dev/null || { echo "SKIP: missing $tool" >&2; exit 77; }
done
if ! bwrap --unshare-net --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib /lib64 /usr/bin/true; then
    echo 'SKIP: unprivileged mount and network namespaces unavailable' >&2
    exit 77
fi
fixture=$(mktemp -d)
trap 'rm -rf -- "$fixture"' EXIT
mkdir -p "$fixture/bin" "$fixture/home" "$fixture/pam.d"
export FIXTURE=$fixture HOME=$fixture/home TMPDIR=$fixture
printf 'session required pam_env.so\n' > "$fixture/pam.d/system-login"

cat > "$fixture/bin/pacman" <<'MOCK'
#!/bin/bash
set -eu
db=$FIXTURE/db
case $1 in
    -Qq)
        if [[ $# == 1 ]]; then awk '1' "$db"; else grep -Fxq -- "${@: -1}" "$db"; fi ;;
    -T) ;;
    -Spdd) printf 'https://fixture.invalid/%s-1-1-any.pkg.tar.zst\n' "${@: -1}" ;;
    -U)
        printf '%s\n' "$*" >> "$FIXTURE/log"
        awk '!/^(s6-frontend|elogind|elogind-s6|elogind-dinit|libelogind)$/' "$db" > "$db.next"
        for f; do
            if [[ $f == *.pkg.tar.zst ]]; then
                name=${f##*/}
                printf '%s\n' "${name%-1-1-any.pkg.tar.zst}" >> "$db.next"
            fi
        done
        printf 'greetd-regreet\n' >> "$db.next"
        mv "$db.next" "$db"
        ;;
    -S|-R)
        printf '%s\n' "$*" >> "$FIXTURE/log"
        action=$1
        shift
        while [[ $1 != -- ]]; do shift; done
        shift
        if [[ $action == -S ]]; then
            awk '!/^(sglogin-s6-frontend|logind-compat|logind-compat-s6|logind-compat-dinit)$/' "$db" > "$db.next"
            printf '%s\n' "$@" >> "$db.next"
        else
            grep -Fxv -f <(printf '%s\n' "$@") "$db" > "$db.next"
        fi
        mv "$db.next" "$db"
        ;;
    *) exit 99 ;;
esac
MOCK
cat > "$fixture/bin/makepkg" <<'MOCK'
#!/bin/bash
set -eu
case $PWD in
    */multiseatd) set -- seat-contextd seat-powerd seat-deviced ;;
    */system-services)
        init=${PWD%/*}; init=${init##*/}
        set -- "sessiond-$init" "seat-contextd-$init" "seat-powerd-$init" "seat-deviced-$init" \
            "logind-compat-$init" "greetd-seat0-$init" "greetd-seat1-$init" ;;
    */s6/user/service-manager) set -- s6-user-service-manager ;;
    */dinit/user/service-manager) set -- dinit-user-service-manager ;;
    */frontend) set -- sglogin-s6-frontend ;;
    */services/dbus) set -- dbus-s6-user ;;
    */services/pipewire) set -- pipewire-s6-user ;;
    */greetd) set -- greetd-multiseatd ;;
    *) set -- "${PWD##*/}" ;;
esac
for name; do touch "$PKGDEST/$name-1-1-any.pkg.tar.zst"; done
MOCK
cat > "$fixture/bin/sudo" <<'MOCK'
#!/bin/bash
[[ $1 == pacman ]] || exit 99
exec "$FIXTURE/bin/pacman" "${@:2}"
MOCK
cat > "$fixture/bin/bsdtar" <<'MOCK'
#!/bin/bash
set -eu
mkdir -p "$4/usr/lib/pkgconfig"
printf 'libdir=/usr/lib\nincludedir=/usr/include\n' > "$4/usr/lib/pkgconfig/lib-seat-context.pc"
MOCK
chmod +x "$fixture/bin/"*

run() {
    local cmd
    printf -v cmd '%q ' bwrap --unshare-net --ro-bind / / --dev /dev \
        --bind "$fixture" "$fixture" --ro-bind "$fixture/comm" /proc/1/comm \
        --ro-bind "$fixture/pam.d" /etc/pam.d --setenv PATH "$fixture/bin:/usr/bin" -- "$@"
    script -qec "$cmd" /dev/null
}

printf 's6-svscan\n' > "$fixture/comm"
printf '%s\n' base cage s6-frontend elogind elogind-s6 libelogind > "$fixture/db"
printf 'y\n1\n2\n' | run "$install_dir/install.sh"
manifest=("$HOME"/sglogin-packages.*)
[[ ${#manifest[@]} == 1 && -s ${manifest[0]} ]]
for name in dbus-s6-user sglogin-s6-frontend pipewire-s6-user greetd-regreet; do
    grep -Fxq "$name" < <(tr ' ' '\n' < "${manifest[0]}")
done
if grep -Exq 'base|cage|niri|greetd-seat1-s6' < <(tr ' ' '\n' < "${manifest[0]}"); then exit 1; fi
cp "${manifest[0]}" "$fixture/expected"
run "$install_dir/uninstall.sh" "${manifest[0]}" < /dev/null
cmp "$fixture/expected" "${manifest[0]}"
[[ $(wc -l < "$fixture/log") == 3 ]]
grep -Fxq cage "$fixture/db"
grep -Fxq s6-frontend "$fixture/db"
if grep -Exq 'greetd-regreet|sglogin-s6-frontend' "$fixture/db"; then exit 1; fi

printf 'dinit\n' > "$fixture/comm"
printf '%s\n' base cage elogind elogind-dinit libelogind > "$fixture/db"
printf 'y\n2\n2\n' | run "$install_dir/install.sh"
grep -Eq '^-U .*fixture.invalid/dbus-dinit-user.*fixture.invalid/pipewire-pulse-dinit.*fixture.invalid/wireplumber-dinit' "$fixture/log"
printf 'Mocked s6 install and rollback, and dinit package selection passed.\n'
