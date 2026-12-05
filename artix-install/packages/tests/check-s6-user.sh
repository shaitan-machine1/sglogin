#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
cache=${1:?usage: check-s6-user.sh /absolute/archive-cache}
[[ $cache == /* && $# == 1 && $EUID != 0 ]] || { echo 'Use an absolute cache path and run as a regular user.' >&2; exit 2; }
for tool in bwrap bsdtar dbus-daemon dbus-send setpriv; do
    command -v "$tool" >/dev/null || { echo "SKIP: missing $tool" >&2; exit 77; }
done
[[ ${SGLOGIN_ROOT_RUNNER-} == sudo ]] || { echo 'SKIP: set SGLOGIN_ROOT_RUNNER=sudo' >&2; exit 77; }
sandbox=(sudo -n bwrap --unshare-pid --unshare-net --unshare-ipc --die-with-parent --new-session)
if ! "${sandbox[@]}" --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib /lib64 /usr/bin/true; then
    echo 'SKIP: disposable root namespaces unavailable' >&2
    exit 77
fi

work=$(mktemp -d "${TMPDIR:-/tmp}/sglogin-s6-user.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
stage=$work/stage
mkdir -p "$stage/usr"
# Use the toolchain from check-s6-graph.sh's verified archive cache.
while read -r channel archive digest; do
    case $archive in
        execline-[0-9]*|s6-[0-9]*|s6-rc-[0-9]*|skalibs-[0-9]*) ;;
        *) continue ;;
    esac
    printf '%s  %s\n' "$digest" "$cache/$archive" | sha256sum --check
    bsdtar -xf "$cache/$archive" -C "$stage"
done < tests/s6-cohort.lock

"${sandbox[@]}" --overlay-src /usr --overlay-src "$stage/usr" --ro-overlay /usr \
    --symlink usr/lib /lib --symlink usr/lib /lib64 --symlink usr/bin /bin \
    --ro-bind "$PWD/s6/user/service-manager/user-service-manager" /manager \
    --ro-bind "$PWD/s6/user/services/dbus/source/dbus" /bus-source \
    --tmpfs /home --tmpfs /run --tmpfs /etc --dev /dev --proc /proc \
    --clearenv --setenv PATH /usr/bin --chdir / /usr/bin/bash -euc '
    printf "root:x:0:0:root:/root:/bin/sh\ntester:x:1000:1000:tester:/home/test:/bin/sh\n" > /etc/passwd
    printf "root:x:0:\ntester:x:1000:\n" > /etc/group
    install -d -m 0755 /etc/s6/user/sv/dbus
    cp -a --no-preserve=ownership /bus-source/. /etc/s6/user/sv/dbus/
    install -d -m 0700 -o 1000 -g 1000 /home/test /run/user/1000
    export HOME=/home/test XDG_RUNTIME_DIR=/run/user/1000
    exec setpriv --reuid=1000 --regid=1000 --clear-groups --no-new-privs /usr/bin/bash -s
' <<'USER'
set -euo pipefail
manager_pid=
cleanup() {
    status=$?
    if [[ -n $manager_pid ]]; then kill -TERM "$manager_pid" 2>/dev/null || :; wait "$manager_pid" || :; fi
    if (( status != 0 )); then cat "$HOME/manager.log" >&2; fi
}
trap cleanup EXIT
start_manager() {
    rm -f "$HOME/ready"
    mkfifo "$HOME/ready"
    exec 4<>"$HOME/ready"
    /manager --ready-fd 3 3>"$HOME/ready" >"$HOME/manager.log" 2>&1 &
    manager_pid=$!
    IFS= read -r -t 10 ready <&4
    exec 4>&-
    [[ -z $ready ]]
}
stop_manager() {
    kill -TERM "$manager_pid"
    wait "$manager_pid"
    manager_pid=
    [[ ! -e $XDG_RUNTIME_DIR/bus ]]
}
check_bus() {
    dbus-send --bus="unix:path=$XDG_RUNTIME_DIR/bus" --print-reply \
        --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.ListNames
}

start_manager
live=$XDG_RUNTIME_DIR/s6/live
[[ ! -e $XDG_RUNTIME_DIR/bus ]]
s6-rc -l "$live" -u change dbus
check_bus
stop_manager

state=$HOME/.local/share/s6
repo=$state/repository
s6-rc-set-change -r "$repo" current enabled dbus
s6-rc-set-commit -r "$repo" -D default current
s6-rc-set-install -r "$repo" -c "$state/compiled/current" -l "$live" --no-update --no-snapshot current
start_manager
check_bus
stop_manager
echo 's6 user manager: explicit user bus startup and persistent enablement passed'
USER
