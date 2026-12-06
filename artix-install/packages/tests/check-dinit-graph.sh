#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
recipes=$PWD
cache=${1:?usage: check-dinit-graph.sh /absolute/archive-cache}
[[ $cache == /* && $# == 1 && $EUID != 0 ]] || { echo 'Use an absolute cache path and run as a regular user.' >&2; exit 2; }
[[ ${SGLOGIN_ROOT_RUNNER-} == sudo ]] && command -v bwrap >/dev/null || {
    echo 'SKIP: bubblewrap and SGLOGIN_ROOT_RUNNER=sudo are required' >&2; exit 77;
}
sandbox=(sudo -n bwrap --unshare-pid --unshare-net --unshare-ipc --die-with-parent --new-session)
if ! "${sandbox[@]}" --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib /lib64 /usr/bin/true; then
    echo 'SKIP: disposable root namespaces unavailable' >&2
    exit 77
fi
work=$(mktemp -d "${TMPDIR:-/tmp}/sglogin-dinit-graph.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
source tests/stage-dinit-cohort.sh
stage=$work/stage
stage_dinit_cohort "$recipes" "$cache" "$stage"

src=$work/recipes
build=$src/dinit/system-services
mkdir -p "$build"
cp LICENSE "$src/"
cp -a dinit/system-services/{PKGBUILD,sessiond,seat-contextd,seat-deviced,seat-powerd,seat-service-providers,logind-compat,greetd} "$build/"
(cd "$build" && PKGDEST="$build" makepkg --cleanbuild --nodeps --noconfirm)
# The checker stats command and log paths. Stand in for uninstalled SGLogin
# payloads; no command from a service definition is executed here.
for program in sessiond seat-contextd seat-deviced seat-powerd logind-compatd greetd NetworkManager esysusers udevd; do
    ln -s /usr/bin/true "$stage/usr/bin/$program"
done
mkdir -p "$stage/usr/lib/artix"
ln -s /usr/bin/true "$stage/usr/lib/artix/binfmt.sh"
check() {
    "${sandbox[@]}" --overlay-src /usr --overlay-src "$stage/usr" --ro-overlay /usr \
        --symlink usr/bin /bin --symlink usr/bin /sbin --symlink usr/lib /lib --symlink usr/lib /lib64 \
        --dir /etc --ro-bind "$stage/etc/dinit.d" /etc/dinit.d \
        --dir /run --dir /var/log/dinit --dev /dev --proc /proc \
        --clearenv --setenv PATH /usr/bin --chdir / \
        /usr/bin/dinit-check --system -d /etc/dinit.d -d /usr/lib/dinit.d "$@"
}
unpack() { bsdtar -xf "$build/$1-"*.pkg.tar.zst -C "$stage"; }
check_dep() { bsdtar -xOf "$build/$1-"*.pkg.tar.zst .PKGINFO | grep -Fx "depend = $2"; }
# The native session service works without any login1 or seat package.
unpack sessiond-dinit
check sessiond
for service in sglogin-seat-group seat-contextd greetd-seat0 greetd-seat1; do
    unpack "$service-dinit"
done

sv=$stage/etc/dinit.d
group=seat-service-providers
grep -qx "depends-on = $group.target" "$sv/seat-contextd"
grep -qx 'depends-on.d = ./seat-service-providers.d' "$sv/$group.target"
for members in none seat-deviced seat-powerd both; do
    for provider in seat-deviced seat-powerd; do
        rm -f -- "$sv/$provider" "$sv/$group.d/$provider"
        if [[ $members == "$provider" || $members == both ]]; then
            unpack "$provider-dinit"
            [[ $(readlink "$sv/$group.d/$provider") == "../$provider" ]]
        fi
    done
    check greetd-seat0 greetd-seat1
done
unpack logind-compat-dinit
# Test the stock NetworkManager graph without adding a site dependency.
check NetworkManager logind greetd-seat0 greetd-seat1
for service in sessiond seat-contextd seat-powerd logind-compat; do
    grep -q -- '--ready-fd 3$' "$sv/$service"
    grep -qx 'ready-notification = pipefd:3' "$sv/$service"
done
[[ ! -e $sv/logind-seat-marker && ! -e $sv/sessiond.d/logind-seat-marker ]]
grep -qx 'depends-on = logind-compat' "$sv/logind"
for dependency in sessiond seat-contextd seat-powerd; do
    grep -qx "depends-on = $dependency" "$sv/logind-compat"
    check_dep logind-compat-dinit "$dependency-dinit"
done
for greeter in greetd-seat{0,1}; do
    [[ $(grep -E '^(depends-on|waits-for|depends-ms)' "$sv/$greeter") == 'depends-on = seat-contextd' ]]
done
for provider in seat-deviced seat-powerd; do
    ! grep -Eq '^depends-on.*seat-contextd' "$sv/$provider" || exit 1
done
[[ ! -e $stage/usr/lib/udev/rules.d/74-multiseatd-vts.rules ]]
echo 'Artix dinit graph checked (no stock service executed)'
PATH="$stage/usr/bin:$PATH" python3 tests/check-provider-startup.py dinit "$sv"
