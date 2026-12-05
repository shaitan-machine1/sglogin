#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Sourced by the dinit tests. No installation or host service operations.
stage_dinit_cohort() {
    local recipes=$1 cache=$2 dest=$3 mirror=${SGLOGIN_ARTIX_MIRROR-https://mirror2.artixlinux.org}
    local repo archive digest path dl name
    mkdir -p "$cache" "$dest"
    while read -r repo archive digest; do
        [[ -n $repo && $repo != '#'* ]] || continue
        path="$cache/$archive"
        if [[ ! -f $path ]]; then
            [[ -n $mirror ]] || { echo "Offline cache is missing $path" >&2; return 1; }
            name=${archive%-*-*-*}
            dl="$dest/$archive.download"
            if ! curl -fLSs --max-time 30 "${mirror%/}/$repo/os/x86_64/$archive" -o "$dl" &&
               ! curl -fLSs --max-time 30 "https://archive.artixlinux.org/packages/${name:0:1}/$name/$archive" -o "$dl"; then
                return 1
            fi
            printf '%s  %s\n' "$digest" "$dl" | sha256sum --check --status
            mv -- "$dl" "$path"
        fi
        printf '%s  %s\n' "$digest" "$path" | sha256sum --check
        bsdtar -xf "$path" -C "$dest"
    done < "$recipes/tests/dinit-cohort.lock"
}
