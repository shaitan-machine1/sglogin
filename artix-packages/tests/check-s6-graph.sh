#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
recipes=$PWD
cache=${1:?usage: check-s6-graph.sh /absolute/archive-cache}
[[ $cache == /* && $# == 1 && $EUID != 0 ]] || { echo 'Use an absolute cache path and run as a regular user.' >&2; exit 2; }
mkdir -p "$cache"
mirror=${SGLOGIN_ARTIX_MIRROR-https://mirror.clarkson.edu/artix-linux/repos}
work=$(mktemp -d "${TMPDIR:-/tmp}/sglogin-s6-graph.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
stage="$work/stage"
mkdir -p "$stage" "$work/recipes/s6"
while read -r channel archive digest; do
    [[ -n $channel && $channel != '#'* ]] || continue
    path="$cache/$archive"
    if [[ ! -f $path ]]; then
        [[ -n $mirror ]] || { echo "Offline cache is missing $path" >&2; exit 1; }
        dl="$work/$archive"
        curl -fLSs --retry 2 --max-time 90 "${mirror%/}/$channel/os/x86_64/$archive" -o "$dl"
        printf '%s  %s\n' "$digest" "$dl" | sha256sum --check
        mv -- "$dl" "$path"
    fi
    printf '%s  %s\n' "$digest" "$path" | sha256sum --check
    bsdtar -xf "$path" -C "$stage"
done < tests/s6-cohort.lock
cp "$recipes/LICENSE" "$work/recipes/"
build="$work/recipes/s6/system-services"
mkdir "$build"
cp -a s6/system-services/{PKGBUILD,sessiond,seat-contextd,seat-deviced,seat-powerd,logind-compat,logind-seat-marker,greetd-seat0,greetd-seat1} "$build/"
(cd "$build" && PKGDEST="$build" makepkg --cleanbuild --nodeps --noconfirm)
for archive in "$build"/*.pkg.tar.zst; do
    bsdtar -xf "$archive" -C "$stage"
done
[[ ! -e $stage/usr/lib/udev/rules.d/74-multiseatd-vts.rules ]]
sv="$stage/etc/s6/sv"
# These represent site-owned infrastructure in the stock graph. Never run them.
for dep in mount-filesystems rc-local; do
    mkdir "$sv/$dep"
    printf '%s\n' oneshot > "$sv/$dep/type"
    printf '%s\n' /usr/bin/true > "$sv/$dep/up"
done
export LD_LIBRARY_PATH="$stage/usr/lib"
export PATH="$stage/usr/bin:$PATH"
s6-rc-compile "$work/compiled" "$sv"
printf '\nChecking package-generated dependencies, readiness and topology\n'
for srv in logind-compat seat-contextd seat-powerd sessiond; do
    grep -qx 3 "$sv/$srv/notification-fd"
    grep -q -- '--ready-fd 3' "$sv/$srv/run"
done
s6-rc-db -c "$work/compiled" list all > "$work/services"
for srv in logind-seat-marker logind-compat seat-contextd seat-deviced seat-powerd sessiond greetd-seat{0,1} NetworkManager-srv; do
    grep -Fxq -- "$srv" "$work/services"
done
for obsolete in elogind-srv multiseatd-seat{0,1}-srv {logind-compat,seat-contextd,seat-deviced,seat-powerd,sessiond,greetd-seat0,greetd-seat1}-{log,srv}; do
    if grep -Fxq -- "$obsolete" "$work/services"; then exit 1; fi
done
[[ -e $sv/logind/contents.d/logind-compat ]]
[[ -e $sv/NetworkManager-srv/dependencies.d/logind ]]
for dependency in dbus-srv mount-tmpfs sessiond seat-contextd seat-powerd; do
    [[ -f $sv/logind-compat/dependencies.d/$dependency ]]
done
s6-rc-db -c "$work/compiled" all-dependencies NetworkManager-srv > "$work/nm-dependencies"
grep -Fxq seat-powerd "$work/nm-dependencies"
grep -qx oneshot "$sv/logind-seat-marker/type"
[[ -f $sv/sessiond/dependencies.d/logind-seat-marker ]]
[[ -f $sv/logind-seat-marker/dependencies.d/dbus-srv && -f $sv/logind-seat-marker/dependencies.d/mount-tmpfs ]]
grep -Fq /run/systemd/seats "$sv/logind-seat-marker/prepare"
for greetd in greetd-seat{0,1}; do
    [[ -e $sv/$greetd/dependencies.d/seat-contextd ]]
    ! grep -q -- 'loginctl' "$sv/$greetd/run" || exit 1
    [[ ! -e $sv/$greetd/dependencies.d/logind-compat ]]
done
for provider in seat-deviced seat-powerd; do
    [[ ! -e $sv/$provider/dependencies.d/seat-contextd ]]
done
echo 'Artix s6 graph compiled and checked (no services started)'
