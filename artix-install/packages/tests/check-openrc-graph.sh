#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
cache=${1:?usage: check-openrc-graph.sh /absolute/archive-cache}
[[ $cache == /* && $# == 1 && $EUID != 0 ]] || { echo 'Use an absolute cache path and run as a regular user.' >&2; exit 2; }
skip() { echo "SKIP: $*" >&2; exit 77; }
[[ ${SGLOGIN_ROOT_RUNNER-} == sudo ]] || skip 'SGLOGIN_ROOT_RUNNER=sudo required'
for tool in bwrap cc pkg-config dbus-daemon dbus-send bsdtar makepkg; do
    command -v "$tool" >/dev/null || skip "missing $tool"
done
pkg-config --exists dbus-1 || skip 'libdbus development files required'
sandbox=(sudo -n bwrap --unshare-pid --unshare-net --unshare-ipc --die-with-parent --new-session)
"${sandbox[@]}" --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib /lib64 \
    --dev /dev --proc /proc /usr/bin/true || skip 'disposable root namespaces unavailable'
work=$(mktemp -d /tmp/sglogin-openrc-graph.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
build=$work/recipes/openrc/system-services
stage=$work/stage
mkdir -p "$cache" "$stage" "$build" "$work/stubs/bin"
mirror=${SGLOGIN_ARTIX_MIRROR-https://mirror1.artixlinux.org/repos}
while read -r repo archive digest; do
    [[ -n $repo && $repo != '#'* ]] || continue
    if [[ ! -f $cache/$archive ]]; then
        [[ -n $mirror ]] || { echo "Offline cache is missing $cache/$archive" >&2; exit 1; }
        name=${archive%-*-*-*}
        curl -fLSs --max-time 30 "${mirror%/}/$repo/os/x86_64/$archive" -o "$work/download" ||
            curl -fLSs --max-time 30 "https://archive.artixlinux.org/packages/${name:0:1}/$name/$archive" -o "$work/download"
        printf '%s  %s\n' "$digest" "$work/download" | sha256sum --check --status
        mv -- "$work/download" "$cache/$archive"
    fi
    printf '%s  %s\n' "$digest" "$cache/$archive" | sha256sum --check
    bsdtar -xf "$cache/$archive" -C "$stage"
done < tests/openrc-cohort.lock
cp LICENSE "$work/recipes/"
cp -a openrc/system-services/. "$build/"
(cd "$build" && diff -u .SRCINFO <(makepkg --printsrcinfo) && PKGDEST="$build" makepkg --cleanbuild --nodeps --noconfirm)
for archive in "$build"/*.pkg.tar.zst; do
    entries=$(bsdtar -tf "$archive")
    if grep -q '^etc/runlevels/' <<< "$entries"; then
        echo "Unexpected package-owned runlevel link: $archive" >&2; exit 1
    fi
    bsdtar -xf "$archive" -C "$stage"
done
meta=$(bsdtar -xOf "$build"/logind-compat-openrc-*.pkg.tar.zst .PKGINFO)
grep -Fxq 'provides = init-logind' <<< "$meta"
grep -Fxq 'conflict = init-logind' <<< "$meta"
cc -std=c11 -Wall -Wextra -Werror tests/openrc-graph-daemon.c $(pkg-config --cflags --libs dbus-1) -o "$work/stubs/bin/sessiond"
for daemon in seat-deviced seat-powerd seat-contextd logind-compatd greetd; do
    ln "$work/stubs/bin/sessiond" "$work/stubs/bin/$daemon"
done
# Mock only the filesystem type check; never mount a production cgroup tree.
cat > "$work/stubs/bin/stat" <<'EOF'
#!/bin/sh
if [ "$*" = '-f -c %T /sys/fs/cgroup' ]; then
    if [ -e /run/unified ]; then echo cgroup2fs; else echo tmpfs; fi
else
    exec /fixture/stat.real "$@"
fi
EOF
chmod +x "$work/stubs/bin/stat"
# Execute only the packaged SGLogin service definitions, against stub daemons.
# The stock NetworkManager definition is read but never executed.
for scenario in none device power both; do
    "${sandbox[@]}" --overlay-src /usr --overlay-src "$stage/usr" --overlay-src "$work/stubs" --ro-overlay /usr \
        --symlink usr/bin /bin --symlink usr/bin /sbin --symlink usr/lib /lib --symlink usr/lib /lib64 \
        --overlay-src "$stage/etc" --tmp-overlay /etc --dir /run --symlink /run /var/run --dir /tmp \
        --dev /dev --proc /proc --clearenv --setenv PATH /usr/bin --chdir / \
        --ro-bind /usr/bin/stat /fixture/stat.real --ro-bind "$PWD/tests/openrc-graph-fixture.sh" /fixture/run \
        /usr/bin/timeout -k 2 60 /usr/bin/bash /fixture/run "$scenario"
done
printf 'Artix OpenRC package layout, readiness, restart and dependency graph passed.\n'
