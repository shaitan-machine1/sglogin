#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Exercise the real script as mapped root, with only a disposable /etc/pam.d.
set -euo pipefail
here=$(dirname -- "$(realpath -- "$0")")
fixture=$(mktemp -d)
trap 'rm -rf -- "$fixture"' EXIT
chmod 0700 "$fixture"
mkdir "$fixture/pam.d"
chmod 0755 "$fixture/pam.d"
printf '%s\n' 'session required pam_sessiond.so' > "$fixture/pam.d/sessiond-session"
current=$fixture/pam.d/system-login
run() {
    bwrap --unshare-user --uid 0 --gid 0 --unshare-pid --unshare-net --die-with-parent \
        --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib /lib64 \
        --proc /proc --dev /dev --tmpfs /etc --bind "$fixture/pam.d" /etc/pam.d \
        --ro-bind "$here/../../pam.sh" /pam.sh /usr/bin/bash /pam.sh "$@"
}
fail() { printf '%s\n' "$*" >&2; exit 1; }
printf '%s\n' '# local line' 'session required pam_env.so' '# preserve trailing line' > "$current"
cp "$current" "$fixture/original"
if run update </dev/null; then fail 'update accepted an absent block'; fi
if run enable neosession; then fail 'enable accepted a profile'; fi
run enable
[[ $(run status) == enabled ]]
cp "$current" "$fixture/expected"
run update </dev/null
cmp "$current" "$fixture/expected"
awk '{ if ($0 == "session include sessiond-session") sub(/sessiond-session/, "neosession-session"); print }' \
    "$fixture/expected" > "$current"
cp "$current" "$fixture/old"
if run enable; then fail 'enable replaced an old managed entry'; fi
printf 'no\n' | run update > "$fixture/preview"
grep -Fx 'Current:  session include neosession-session' "$fixture/preview"
grep -Fx 'Proposed: session include sessiond-session' "$fixture/preview"
cmp "$current" "$fixture/old"
run update </dev/null
cmp "$current" "$fixture/old"
printf 'yes\n' | run update
cmp "$current" "$fixture/expected"
for line in 'session required pam_sessiond_core.so' '# BEGIN sglogin' '# END decoupling-loginctl'; do
    cp "$fixture/old" "$current"
    printf '%s\n' "$line" >> "$current"
    cp "$current" "$fixture/bad"
    if run update <<< yes; then fail "accepted conflict: $line"; fi
    cmp "$current" "$fixture/bad"
done
cp "$fixture/expected" "$current"
run disable
cmp "$current" "$fixture/original"
printf '%s\n' 'Private PAM update fixture passed.'
