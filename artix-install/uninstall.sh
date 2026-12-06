#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
export LC_ALL=C

fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ $# == 1 ]] || fail "Usage: $0 PACKAGE_LIST"
[[ -f $1 && -r $1 ]] || fail "Cannot read package list: $1"
(( EUID != 0 )) || fail 'Run this script as a regular user, not through sudo.'
[[ -t 0 ]] || fail 'Run this script from an interactive terminal.'
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
pacman -Qq base >/dev/null || fail 'This uninstaller requires an installed Artix base system.'

IFS= read -r pid1 < /proc/1/comm || fail 'Could not read the running init from /proc/1/comm.'
case $pid1 in
    s6-svscan) init=s6 ;;
    dinit) init=dinit ;;
    *) fail "Unsupported PID 1: $pid1. Run this on the booted Artix s6 or dinit target." ;;
esac
other_init=s6
[[ $init != s6 ]] || other_init=dinit

# Treat the list as data, never shell input. Do not process option-like names
# or let a hand-edited list explicitly remove base or the stock replacements.
declare -A listed=()
names=()
while IFS= read -r line || [[ -n $line ]]; do
    read -r -a fields <<< "$line"
    for name in "${fields[@]}"; do
        [[ $name =~ ^[[:alnum:]_@+][[:alnum:]_@.+-]*$ ]] || fail "Invalid package name: $name"
        case $name in
            base|elogind|libelogind|elogind-s6|elogind-dinit|s6-frontend)
                fail "Refusing to remove protected package $name." ;;
            "logind-compat-$other_init")
                fail "This package list is for $other_init, but the running init is $init." ;;
        esac
        [[ ! ${listed[$name]+present} ]] || continue
        listed[$name]=1
        names+=("$name")
    done
done < "$1"
((${#names[@]})) || fail 'The package list is empty.'

installed() { pacman -Qq -- "$1" >/dev/null 2>&1; }
if [[ ${listed[sessiond]+present} ]] && installed sessiond; then
    state=$("$script_dir/pam.sh" status) || fail 'Cannot verify that the system-login PAM hook is disabled.'
    [[ $state == disabled ]] || fail "Disable the system-login PAM hook with sudo '$script_dir/pam.sh' disable before uninstalling sessiond."
fi

restore=()
remove_before_restore=()
if { [[ ${listed[logind-compat]+present} ]] && installed logind-compat; } ||
   { [[ ${listed[logind-compat-$init]+present} ]] && installed "logind-compat-$init"; }; then
    if [[ $init == dinit && ( -e /etc/dinit.d/boot.d/logind || -L /etc/dinit.d/boot.d/logind ) ]] &&
       installed logind-compat-dinit; then
        fail 'Disable the SGLogin logind target before uninstalling; stock elogind-dinit owns its own boot link.'
    fi
    restore+=(elogind "elogind-$init")
    # Stock elogind owns the same udev rules as seat-deviced. Remove the
    # rule owner and its init package together, but only if on the list.
    if installed seat-deviced; then
        for name in "seat-deviced-$init" seat-deviced; do
            if installed "$name"; then
                [[ ${listed[$name]+present} ]] || fail "Cannot restore stock elogind while $name is installed but not in the package list."
                remove_before_restore+=("$name")
            fi
        done
    fi
fi
if [[ $init == s6 && ${listed[sglogin-s6-frontend]+present} ]] && installed sglogin-s6-frontend; then
    restore+=(s6-frontend)
fi

if ((${#remove_before_restore[@]})); then
    printf 'Remove the owner of the overlapping udev rules before restoring stock elogind: %s\n' "${remove_before_restore[*]}"
    sudo pacman -R --confirm -- "${remove_before_restore[@]}" || fail 'Could not remove the overlapping packages; stock replacements were not installed.'
    for name in "${remove_before_restore[@]}"; do
        if installed "$name"; then
            fail "Removal did not complete: $name is still installed. Stock replacements were not installed."
        fi
    done
fi

if ((${#restore[@]})); then
    printf 'Reinstall the stock Artix replacements: %s\n' "${restore[*]}"
    sudo pacman -S --needed --confirm -- "${restore[@]}"
    for name in "${restore[@]}"; do
        installed "$name" || fail "Stock replacement $name is not installed; not removing the remaining packages."
    done
fi

remove=()
for name in "${names[@]}"; do
    if installed "$name"; then remove+=("$name"); fi
done
if ((${#remove[@]})); then
    if ! sudo pacman -R --confirm -- "${remove[@]}"; then
        fail 'Removal did not complete. If an existing package still needs a listed package, resolve that dependency and retry; do not force removal.'
    fi
    for name in "${remove[@]}"; do
        if installed "$name"; then fail "Removal did not complete: $name is still installed."; fi
    done
else
    printf 'None of the listed packages remain installed.\n'
fi
printf 'Kept the package list at %s. See %s/README.md to finish the rollback.\n' "$1" "$script_dir"
