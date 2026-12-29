#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Exercise installer confirmation and package tracking; never run real pacman or alter host PAM.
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
mkdir -p "$fixture"/{bin,home,pam.d,install,usr/bin,proc1,openrc/started,runlevels/default}
# Give the mock installer a writable checkout without copying build artifacts.
(
    cd "$install_dir"
    cp install.sh uninstall.sh pam.sh system-init.sh "$fixture/install/"
    find packages -name .SRCINFO -exec cp --parents -- {} "$fixture/install/" \;
)
install_dir=$fixture/install
manifest=$install_dir/sglogin-packages-list
export FIXTURE=$fixture HOME=$fixture/home TMPDIR=$fixture
: > "$fixture/missing-build-deps"
printf 'session required pam_env.so\n' > "$fixture/pam.d/system-login"

cat > "$fixture/bin/pacman" <<'MOCK'
#!/bin/bash
set -eu
db=$FIXTURE/db
case $1 in
    -Qq)
        if [[ $# == 1 ]]; then awk '1' "$db"; else grep -Fxq -- "${@: -1}" "$db"; fi ;;
    -T)
        shift 2
        printf '%s\n' "$*" >> "$FIXTURE/deptest"
        status=0
        for dep; do
            if grep -Fxq -- "$dep" "$FIXTURE/missing-build-deps" && ! grep -Fxq -- "$dep" "$db"; then
                printf '%s\n' "$dep"
                status=127
            fi
        done
        exit "$status"
        ;;
    -U)
        printf '%s\n' "$*" >> "$FIXTURE/log"
        awk '!/^(elogind|elogind-s6|elogind-dinit|elogind-openrc|libelogind)$/' "$db" > "$db.next"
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
        build_deps=0
        shift
        while [[ $1 != -- ]]; do
            if [[ $1 == --asdeps ]]; then build_deps=1; fi
            shift
        done
        shift
        if (( build_deps )); then
            # Pacman may return success when the user declines its proposal.
            [[ ! -e $FIXTURE/decline-build-deps ]] || exit 0
            printf '%s\n' "$@" transitive-build-dependency >> "$db"
            exit 0
        elif [[ $action == -S ]]; then
            if grep -Fxq elogind < <(printf '%s\n' "$@") && grep -Fxq seat-deviced "$db"; then
                echo 'Mock file conflict: seat-deviced owns elogind udev rules.' >&2
                exit 1
            fi
            awk '!/^(logind-compat|logind-compat-s6|logind-compat-dinit|logind-compat-openrc)$/' "$db" > "$db.next"
            printf '%s\n' "$@" >> "$db.next"
        else
            if grep -Fxq seat-deviced < <(printf '%s\n' "$@"); then
                for name in seat-deviced-dinit seat-deviced-s6 seat-deviced-openrc; do
                    if grep -Fxq "$name" "$db" && ! grep -Fxq "$name" < <(printf '%s\n' "$@"); then
                        echo "Mock dependency conflict: $name depends on seat-deviced." >&2
                        exit 1
                    fi
                done
                [[ ! -e $FIXTURE/block-rule-removal ]] || exit 1
                [[ ! -e $FIXTURE/decline-rule-removal ]] || exit 0
            fi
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
if [[ $1 == --printsrcinfo ]]; then exec awk '1' .SRCINFO; fi
printf '%s\n' "$PWD" >> "$FIXTURE/builds"
case $PWD in
    */multiseatd) set -- seat-contextd seat-powerd seat-deviced ;;
    */system-services)
        init=${PWD%/*}; init=${init##*/}
        set -- "sglogin-seat-group-$init" "sessiond-$init" "seat-contextd-$init" "seat-powerd-$init" "seat-deviced-$init" \
            "logind-compat-$init" "greetd-seat0-$init" "greetd-seat1-$init"
        [[ $init != openrc ]] || set -- "$@" sglogin-openrc-common ;;
    */dinit/user/service-manager) set -- dinit-user-service-manager ;;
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
        --overlay-src /usr --overlay-src "$fixture/usr" --ro-overlay /usr \
        --bind "$fixture" "$fixture" --ro-bind "$fixture/proc1" /proc/1 \
        --tmpfs /etc --ro-bind "$fixture/pam.d" /etc/pam.d --ro-bind "$fixture/runlevels" /etc/runlevels \
        --tmpfs /run --ro-bind "$fixture/openrc" /run/openrc \
        --setenv PATH "$fixture/bin:/usr/bin" -- "$@"
    script -qec "$cmd" /dev/null
}

check_confirmation() {
    grep -Fq "Detected system init: $1 " "$fixture/confirmation"
    grep -Fq 'User service manager: Dinit' "$fixture/confirmation"
    grep -Fq 'can differ from the system init' "$fixture/confirmation"
    grep -Fq 'dinitctl --user' "$fixture/confirmation"
}

check_core_manifest() {
    local init=$1
    local -a expected=(seat-contextd seat-deviced seat-powerd sessiond greetd-multiseatd logind-compat libseat
        "sglogin-seat-group-$init" "sessiond-$init" "seat-contextd-$init" "seat-deviced-$init" "seat-powerd-$init"
        "logind-compat-$init" "greetd-seat0-$init" dinit-user-service-manager greetd-regreet)
    [[ $init != openrc ]] || expected+=(sglogin-openrc-common)
    diff -u <(printf '%s\n' "${expected[@]}" | sort) <(tr ' ' '\n' < "$manifest" | sort)
}

mock_init() {
    local init=$1 pid1=$2
    printf '%s\n' "$pid1" > "$fixture/proc1/comm"
    install -m755 /dev/null "$fixture/usr/bin/$init-init"
    ln -sfn "$init-init" "$fixture/usr/bin/init"
    ln -sfn "/usr/bin/$init-init" "$fixture/proc1/exe"
}

mock_init s6 s6-svscan
printf '%s\n' base cage s6-frontend s6-rc elogind elogind-s6 libelogind > "$fixture/db"
printf '%s\n' ninja > "$fixture/missing-build-deps"
printf '\n' | run "$install_dir/install.sh" | tee "$fixture/confirmation"
check_confirmation s6
[[ ! -e $fixture/log && ! -e $fixture/deptest && ! -e $fixture/builds && ! -e $manifest ]]
touch "$fixture/decline-build-deps"
if printf 'y\n' | run "$install_dir/install.sh"; then
    echo 'Installer continued without missing build dependencies.' >&2
    exit 1
fi
[[ ! -e $fixture/builds && ! -e $manifest ]]
rm "$fixture/decline-build-deps" "$fixture/log" "$fixture/deptest"
printf 'y\n' | run "$install_dir/install.sh"
grep -Fxq -- '-S --needed --asdeps --confirm -- ninja' "$fixture/log"
[[ $(grep -c '^-U ' "$fixture/log") == 1 ]]
if grep -Eq '\b(cage|greetd-regreet|seat-contextd|user-service-manager|s6-rc|s6-linux-init)\b' "$fixture/deptest"; then exit 1; fi
check_core_manifest s6
grep -Fxq s6-frontend "$fixture/db"
cp "$manifest" "$fixture/expected"
[[ $(run "$install_dir/pam.sh" status | tr -d '\r') == disabled ]]
printf '# BEGIN sglogin\nsession include sessiond-session\n# END sglogin\nsession required pam_env.so\n' > "$fixture/pam.d/system-login"
[[ $(run "$install_dir/pam.sh" status | tr -d '\r') == enabled ]]
if run "$install_dir/uninstall.sh" "$manifest" < /dev/null; then
    echo 'Uninstaller continued with the PAM hook enabled.' >&2
    exit 1
fi
[[ $(wc -l < "$fixture/log") == 2 ]]
printf 'session required pam_env.so\n' > "$fixture/pam.d/system-login"
run "$install_dir/uninstall.sh" "$manifest" < /dev/null
cmp "$fixture/expected" "$manifest"
[[ $(wc -l < "$fixture/log") == 5 ]]
mapfile -t operations < "$fixture/log"
[[ ${operations[2]} == '-R --confirm -- seat-deviced-s6 seat-deviced' ]]
[[ ${operations[3]} == '-S --needed --confirm -- elogind elogind-s6' ]]
[[ ${operations[4]} == '-R --confirm -- '* ]]
for name in cage ninja s6-rc transitive-build-dependency; do grep -Fxq "$name" "$fixture/db"; done
grep -Fxq s6-frontend "$fixture/db"
if grep -Exq 'greetd-regreet|dinit-user-service-manager|sglogin-seat-group-s6' "$fixture/db"; then exit 1; fi

mock_init dinit dinit
printf '%s\n' base cage elogind elogind-dinit libelogind ninja dbus-dinit-user pipewire-pulse-dinit wireplumber-dinit > "$fixture/db"
: > "$fixture/log"
: > "$fixture/deptest"
if printf 'y\n' | run "$install_dir/install.sh"; then
    echo 'Installer continued despite the retained package list.' >&2
    exit 1
fi
cmp "$fixture/expected" "$manifest"
[[ ! -s $fixture/log ]]
mv "$manifest" "$fixture/s6-packages-list"
printf 'y\n' | run "$install_dir/install.sh" | tee "$fixture/confirmation"
check_confirmation dinit
[[ $(wc -l < "$fixture/log") == 1 ]]
check_core_manifest dinit
if grep -Eq 'dbus-dinit-user|pipewire-pulse-dinit|wireplumber-dinit' "$fixture/log"; then exit 1; fi
grep -Eq '\bninja\b' "$fixture/deptest"
if grep -Eq '\b(s6-rc|s6-linux-init)\b' "$fixture/deptest"; then exit 1; fi
cp "$manifest" "$fixture/expected"
cp "$fixture/db" "$fixture/before-rollback"
: > "$fixture/log"
for unlisted in seat-deviced seat-deviced-dinit; do
    tr ' ' '\n' < "$manifest" | grep -Fxv "$unlisted" > "$fixture/partial-list"
    if run "$install_dir/uninstall.sh" "$fixture/partial-list" < /dev/null; then
        echo "Uninstaller did not refuse to remove unlisted $unlisted." >&2
        exit 1
    fi
    [[ ! -s $fixture/log ]]
    cmp "$fixture/db" "$fixture/before-rollback"
    cmp "$manifest" "$fixture/expected"
    cmp "$fixture/partial-list" <(tr ' ' '\n' < "$manifest" | grep -Fxv "$unlisted")
done
for guard in block-rule-removal decline-rule-removal; do
    touch "$fixture/$guard"
    if run "$install_dir/uninstall.sh" "$manifest" < /dev/null; then
        echo 'Uninstaller continued despite unsuccessful rule-owner removal.' >&2
        exit 1
    fi
    [[ $(< "$fixture/log") == '-R --confirm -- seat-deviced-dinit seat-deviced' ]]
    cmp "$fixture/db" "$fixture/before-rollback"
    cmp "$manifest" "$fixture/expected"
    rm "$fixture/$guard"
    : > "$fixture/log"
done
run "$install_dir/uninstall.sh" "$manifest" < /dev/null
cmp "$manifest" "$fixture/expected"
mapfile -t operations < "$fixture/log"
[[ ${#operations[@]} == 3 ]]
[[ ${operations[0]} == '-R --confirm -- seat-deviced-dinit seat-deviced' ]]
[[ ${operations[1]} == '-S --needed --confirm -- elogind elogind-dinit' ]]
[[ ${operations[2]} == '-R --confirm -- '* ]]
for name in base cage elogind elogind-dinit ninja dbus-dinit-user pipewire-pulse-dinit wireplumber-dinit; do
    grep -Fxq "$name" "$fixture/db"
done
if grep -Exq 'seat-deviced(-dinit)?|logind-compat(-dinit)?|greetd-regreet' "$fixture/db"; then exit 1; fi
mv "$manifest" "$fixture/dinit-packages-list"
mock_init openrc init
printf '%s\n' base openrc elogind elogind-openrc libelogind > "$fixture/db"
: > "$fixture/log"
if printf 'y\n' | run "$install_dir/install.sh"; then
    echo 'Installer did not require a live OpenRC runlevel.' >&2
    exit 1
fi
printf 'default\n' > "$fixture/openrc/softlevel"
ln -sfn dinit-init "$fixture/usr/bin/init"
if printf 'y\n' | run "$install_dir/install.sh"; then
    echo 'Installer accepted a mismatched init wrapper.' >&2
    exit 1
fi
[[ ! -s $fixture/log && ! -e $manifest ]]
mock_init openrc init
if run "$install_dir/uninstall.sh" "$fixture/dinit-packages-list" < /dev/null; then
    echo 'Uninstaller accepted the wrong init profile.' >&2
    exit 1
fi
printf 'y\n' | run "$install_dir/install.sh" | tee "$fixture/confirmation"
check_confirmation openrc
check_core_manifest openrc
: > "$fixture/log"
ln -s /etc/init.d/logind-compat "$fixture/runlevels/default/logind-compat"
if run "$install_dir/uninstall.sh" "$manifest" < /dev/null; then
    echo 'Uninstaller accepted an enabled OpenRC service.' >&2
    exit 1
fi
rm "$fixture/runlevels/default/logind-compat"
touch "$fixture/openrc/started/seat-contextd"
if run "$install_dir/uninstall.sh" "$manifest" < /dev/null; then
    echo 'Uninstaller accepted a started OpenRC service.' >&2
    exit 1
fi
rm "$fixture/openrc/started/seat-contextd"
[[ ! -s $fixture/log ]]
run "$install_dir/uninstall.sh" "$manifest" < /dev/null
mapfile -t operations < "$fixture/log"
[[ ${#operations[@]} == 3 ]]
[[ ${operations[0]} == '-R --confirm -- seat-deviced-openrc seat-deviced' ]]
[[ ${operations[1]} == '-S --needed --confirm -- elogind elogind-openrc' ]]
[[ ${operations[2]} == '-R --confirm -- '* ]]
for name in base openrc elogind elogind-openrc; do grep -Fxq "$name" "$fixture/db"; done
if grep -Exq 'sglogin-openrc-common|sglogin-seat-group-openrc|logind-compat-openrc' "$fixture/db"; then exit 1; fi
printf 'Mocked build dependency selection and s6, Dinit, and OpenRC install and rollback passed.\n'
