#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
export LC_ALL=C

fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ $# == 1 ]] || fail "Usage: $0 {status|enable|disable}"
action=$1
case $action in status|enable|disable) ;; *) fail "Unknown PAM action: $action" ;; esac

pam_file=/etc/pam.d/system-login
pam_dir=${pam_file%/*}
begin='# BEGIN sglogin'
include='session include sessiond-session'
end='# END sglogin'

if [[ $action != status ]]; then
    (( EUID == 0 )) || fail "Run $action through sudo."
    [[ -d $pam_dir && ! -L $pam_dir ]] || fail "Not a real PAM directory: $pam_dir"
    read -r owner mode < <(stat -c '%u %a' -- "$pam_dir")
    (( owner == 0 && (8#$mode & 8#022) == 0 )) || fail "Refusing to edit PAM in an unsafe directory: $pam_dir"
    # Serialize changes without creating a lock file in a writable directory.
    exec {lock}< "$pam_dir"
    flock -x "$lock"
fi

[[ -f $pam_file && ! -L $pam_file && -r $pam_file ]] || fail "Not a readable regular PAM file: $pam_file"
if [[ $action != status ]]; then
    read -r owner mode links < <(stat -c '%u %a %h' -- "$pam_file")
    (( owner == 0 && links == 1 && (8#$mode & 8#022) == 0 )) || fail "Refusing to edit an unsafe PAM file: $pam_file"
fi
identity=$(stat -c '%d:%i:%s:%y:%z' -- "$pam_file")

# Inspect all session lines in the central file. Only the exact managed block
# is ours to change; do not adopt or erase a hand-edited stanza.
analysis=$(awk -v begin="$begin" -v include_line="$include" -v end="$end" '
    $0 == begin { ++begins; first=NR; next }
    $0 == end   { ++ends; last=NR; next }
    /^[[:space:]]*#[[:space:]]*(BEGIN|END)[[:space:]]+(sglogin|decoupling-loginctl)([[:space:]]|$)/ {
        malformed=1
    }
    /^[[:space:]]*-?session[[:space:]]+(include|substack)[[:space:]]+([^[:space:]#]+\/)?sessiond-session([[:space:]#]|$)/ ||
    /^[[:space:]]*-?session[[:space:]]+(\[[^]]+\]|[^[:space:]]+)[[:space:]]+([^[:space:]#]+\/)?pam_sessiond(_core|_ready)?[.]so([[:space:]#]|$)/ {
        if (NR == first+1 && begins == 1 && $0 == include_line) managed=1
        else unmanaged=1
    }
    /^[[:space:]]*-?session[[:space:]]+(\[[^]]+\]|[^[:space:]]+)[[:space:]]+([^[:space:]#]+\/)?pam_env[.]so([[:space:]#]|$)/ {
        ++anchors; anchor=NR
    }
    END {
        if (malformed || begins != ends || begins > 1 || (begins && (!managed || last != first+2)))
            print "malformed"
        else if (unmanaged) print "unmanaged"
        else if (!begins) printf "disabled 0 0 %d\n", anchors == 1 ? anchor : 0
        else if (anchors != 1 || last >= anchor) printf "misplaced %d %d 0\n", first, last
        else printf "enabled %d %d %d\n", first, last, anchor
    }
' "$pam_file")
read -r state first last anchor <<< "$analysis"
case $state in
    malformed) fail "Malformed or legacy SGLogin block in $pam_file; review it manually." ;;
    unmanaged) fail "Unmanaged sessiond PAM entry in $pam_file; review it manually." ;;
esac

case $action:$state in
    status:*) printf '%s\n' "$state"; exit 0 ;;
    enable:enabled|disable:disabled) printf '%s is already %s.\n' "$pam_file" "$state"; exit 0 ;;
    enable:misplaced) fail 'The managed block is not before a unique session pam_env entry. Disable it and review the file before enabling.' ;;
    enable:disabled)
        (( anchor > 0 )) || fail "Expected exactly one session pam_env entry in $pam_file."
        [[ -r $pam_dir/sessiond-session ]] || fail 'Install the sessiond PAM include before enabling it.' ;;
esac

# Preserve all other PAM lines and metadata. Refuse a file without a final LF
# rather than silently rewriting its format when rendering the managed block.
[[ $(tail -c 1 -- "$pam_file" | od -An -tu1) =~ ^[[:space:]]*10$ ]] || fail "$pam_file must end with a newline."
stage=$(mktemp -d "$pam_dir/.sglogin-pam.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
cp --preserve=all -- "$pam_file" "$stage/system-login"
awk -v action="$action" -v first="$first" -v last="$last" -v anchor="$anchor" \
    -v begin="$begin" -v include_line="$include" -v end="$end" '
    action == "enable" && NR == anchor { print begin; print include_line; print end }
    action == "disable" && NR >= first && NR <= last { next }
    { print }
' "$pam_file" > "$stage/system-login"
[[ $(stat -c '%d:%i:%s:%y:%z' -- "$pam_file") == "$identity" ]] || fail "$pam_file changed during the edit; retry."
mv -fT -- "$stage/system-login" "$pam_file"
printf 'Updated %s (%s).\n' "$pam_file" "$action"
