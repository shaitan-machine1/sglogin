#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
export LC_ALL=C

fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ $# == 0 ]] || fail "Usage: $0"
(( EUID != 0 )) || fail 'Run this script as a regular user, not through sudo.'
[[ -t 0 ]] || fail 'Run this script from an interactive terminal.'
pacman -Qq base >/dev/null || fail 'This installer requires an installed Artix base system.'

IFS= read -r pid1 < /proc/1/comm || fail 'Could not read the running init from /proc/1/comm.'
case $pid1 in
    s6-svscan) init=s6 ;;
    dinit) init=dinit ;;
    *) fail "Unsupported PID 1: $pid1. Run this on the booted Artix s6 or dinit target." ;;
esac
printf 'Detected system init: %s (PID 1: %s)\nUser service manager: Dinit\n\n' "$init" "$pid1"
printf '%s\n' 'The user service manager can differ from the system init. This installer will not change your system init.' \
    'Manage per-user services with dinitctl --user. No optional user service packages will be installed.'
read -r -p 'Continue? [y/N] ' answer || exit 1
[[ $answer == [yY] || $answer == [yY][eE][sS] ]] || exit 0

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
[[ -d $script_dir/packages ]] || fail 'Run this script from a complete SGLogin checkout.'
manifest=$script_dir/sglogin-packages-list
[[ ! -e $manifest && ! -L $manifest ]] || fail "Package list already exists: $manifest. Move it aside before a fresh install."
[[ -w $script_dir ]] || fail "Installer directory must be writable to save the package list: $script_dir"
pacman -T -- base-devel >/dev/null ||
    fail "Install base-devel as described in $script_dir/README.md, then run this script again."

recipes=(multiseatd sessiond greetd logind-compat "$init/system-services" dinit/user/service-manager)
names=(seat-contextd seat-deviced seat-powerd sessiond greetd-multiseatd logind-compat libseat
       "sglogin-seat-group-$init" "sessiond-$init" "seat-contextd-$init" "seat-deviced-$init" "seat-powerd-$init"
       "logind-compat-$init" "greetd-seat0-$init" dinit-user-service-manager)

for name in "${names[@]}"; do
    if pacman -Qq -- "$name" >/dev/null 2>&1; then
        fail "$name is already installed. Use this installer for a fresh SGLogin profile, not to upgrade or adopt existing packages."
    fi
done

work=$(mktemp -d "${TMPDIR:-/tmp}/sglogin-build.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
export PKGDEST="$work/packages"
mkdir -p -- "$PKGDEST" "$work/sdk/pc"
cp -a -- "$script_dir/packages" "$work/recipes"
shopt -s nullglob

# Read only build and test dependencies from the writable build stage.
# Leave runtime dependencies for -U; libseat uses a locally staged SDK.
recipe_metadata() {
    local recipe
    for recipe in "${recipes[@]}" libseat; do
        (cd -- "$work/recipes/$recipe" && makepkg --printsrcinfo) || return 1
    done
}
build_deps=$(recipe_metadata | awk -v arch="$(uname -m)" '
    $2 == "=" && ($1 == "makedepends" || $1 == "checkdepends" ||
                  $1 == "makedepends_" arch || $1 == "checkdepends_" arch) { print $3 }
' | sort -u) || fail 'Cannot read build dependencies from the selected recipes.'
if [[ -n $build_deps ]]; then
    mapfile -t requirements <<< "$build_deps"
    result=0
    missing=$(pacman -T -- "${requirements[@]}") || result=$?
    if (( result != 0 )); then
        [[ $result == 127 && -n $missing ]] || fail 'Cannot check build dependencies with pacman.'
        mapfile -t targets <<< "$missing"
        printf '\nReview the missing build dependencies below. Uninstalling SGLogin will not remove them.\n'
        sudo pacman -S --needed --asdeps --confirm -- "${targets[@]}" || fail 'Build dependency installation failed.'
        pacman -T -- "${requirements[@]}" || fail 'Some build dependencies are still missing. No SGLogin packages were built.'
    fi
fi

build() { (cd -- "$work/recipes/$1" && makepkg --cleanbuild --nodeps); }
archive_for() {
    local packages=("$PKGDEST/$1"-[0-9]*.pkg.tar*) package found=
    for package in "${packages[@]}"; do
        [[ $package != *.sig ]] || continue
        [[ -z $found ]] || fail "More than one archive built for $1."
        found=$package
    done
    [[ -n $found ]] || fail "No archive built for $1."
    printf '%s\n' "$found"
}

for recipe in "${recipes[@]}"; do
    build "$recipe"
done
sdk="$work/sdk"
context_archive=$(archive_for seat-contextd)
bsdtar -xf "$context_archive" -C "$sdk"
awk -v dir="$sdk/usr" '
    /^libdir=/     { $0 = "libdir=" dir "/lib" }
    /^includedir=/ { $0 = "includedir=" dir "/include" }
    { print }
' "$sdk/usr/lib/pkgconfig/lib-seat-context.pc" > "$sdk/pc/lib-seat-context.pc"
PKG_CONFIG_PATH="$sdk/pc${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}" \
    LD_LIBRARY_PATH="$sdk/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" build libseat

archives=()
for name in "${names[@]}"; do
    archive=$(archive_for "$name")
    archives+=("$archive")
done

printf '\nReview the package transaction. Do not remove Artix base or the running init.\n'
# Reserve a writable list before starting the transaction. Compare the complete
# inventory so newly pulled runtime dependencies are included, not just targets.
pacman -Qq | sort -u > "$work/before"
(umask 077; set -o noclobber; : > "$manifest") || fail "Cannot create package list without overwriting: $manifest"
result=0
sudo pacman -U --confirm -- "${archives[@]}" || result=$?
if ! pacman -Qq | sort -u > "$work/after"; then
    fail "Cannot read the installed package inventory after pacman; package list not saved at $manifest."
fi
comm -13 "$work/before" "$work/after" | paste -sd ' ' - > "$manifest"
if grep -q '[^[:space:]]' "$manifest"; then
    printf '\nSaved installed package names to %s.\n' "$manifest"
    printf 'To uninstall, run: %q %q\n' "$script_dir/uninstall.sh" "$manifest"
    printf 'Or remove the packages manually using the space-separated names in that file. See %s/README.md for rollback steps.\n' "$script_dir"
else
    rm -f -- "$manifest"
    printf 'No newly installed packages to record.\n'
fi
(( result == 0 )) || fail 'Pacman did not report success. Review its output before starting any services.'
for name in "${names[@]}"; do
    pacman -Qq -- "$name" >/dev/null 2>&1 || fail "The full package set was not installed ($name is missing). Do not start its services."
done
printf 'Next: follow %s/README.md to configure PAM and start the services.\n' "$script_dir"
