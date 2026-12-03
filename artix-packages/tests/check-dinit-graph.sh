#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
recipes=$PWD
cache=${1:?usage: check-dinit-graph.sh /absolute/archive-cache}
[[ $cache == /* && $# == 1 && $EUID != 0 ]] || { echo 'Use an absolute cache path and run as a regular user.' >&2; exit 2; }
work=$(mktemp -d "${TMPDIR:-/tmp}/sglogin-dinit-graph.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
source tests/stage-dinit-cohort.sh
stage=$work/stage
stage_dinit_cohort "$recipes" "$cache" "$stage"

src=$work/recipes
build=$src/dinit/system-services
marker=s6/system-services/logind-compat/logind-seat-marker
mkdir -p "$build" "$src/$marker"
cp LICENSE "$src/"
cp -a "$marker/prepare" "$src/$marker/"
cp -a dinit/system-services/{PKGBUILD,sessiond,seat-contextd,seat-deviced,seat-powerd,logind-compat,greetd} "$build/"
(cd "$build" && PKGDEST="$build" makepkg --cleanbuild --nodeps --noconfirm)
check() {
    "$stage/usr/bin/dinit-check" --system -d "$stage/etc/dinit.d" -d "$stage/usr/lib/dinit.d" "$@"
}
# The native session service may be installed and started without any login1 package.
bsdtar -xf "$build/"sessiond-dinit-*.pkg.tar.zst -C "$stage"
check sessiond
for archive in "$build/"*.pkg.tar.zst; do
    bsdtar -xf "$archive" -C "$stage"
done

sv=$stage/etc/dinit.d
stock=$sv/NetworkManager
# The only site adjustment. Leave the original NetworkManager package untouched.
! grep -Eq '^depends-on[[:space:]]*=[[:space:]]*logind$' "$stock"
printf '\ndepends-on = logind\n' >> "$stock"
check NetworkManager greetd-seat0 greetd-seat1
for service in sessiond seat-contextd seat-powerd logind-compat; do
    grep -q -- '--ready-fd 3$' "$sv/$service"
    grep -qx 'ready-notification = pipefd:3' "$sv/$service"
done
[[ $(readlink "$sv/sessiond.d/logind-seat-marker") == ../logind-seat-marker ]]
grep -qx 'depends-on.d = ./sessiond.d' "$sv/sessiond"
grep -qx 'depends-on = logind-compat' "$sv/logind"
for provider in sessiond seat-contextd seat-powerd; do
    grep -qx "depends-on = $provider" "$sv/logind-compat"
done
for provider in seat-deviced seat-powerd; do
    ! grep -Eq '^depends-on.*seat-contextd' "$sv/$provider" || exit 1
done
[[ ! -e $stage/usr/lib/udev/rules.d/74-multiseatd-vts.rules ]]
echo 'Artix dinit graph checked (no services started)'
