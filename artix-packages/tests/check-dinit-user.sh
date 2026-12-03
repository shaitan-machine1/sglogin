#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
recipes=$PWD
cache=${1:?usage: check-dinit-user.sh /absolute/archive-cache}
[[ $cache == /* && $# == 1 && $EUID != 0 ]] || { echo 'Use an absolute cache path and run as a regular user.' >&2; exit 2; }
for tool in bwrap python gdbus setpriv; do
    command -v "$tool" >/dev/null || { echo "SKIP: missing $tool" >&2; exit 77; }
done
[[ ${SGLOGIN_ROOT_RUNNER-} == sudo ]] || { echo 'SKIP: set SGLOGIN_ROOT_RUNNER=sudo' >&2; exit 77; }
sandbox=(sudo -n bwrap --unshare-pid --unshare-net --unshare-ipc --die-with-parent --new-session)
if ! "${sandbox[@]}" --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib /lib64 /usr/bin/true; then
    echo 'SKIP: disposable root namespaces unavailable' >&2
    exit 77
fi

work=$(mktemp -d "${TMPDIR:-/tmp}/sglogin-dinit-user.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
source tests/stage-dinit-cohort.sh
stage=$work/stage
stage_dinit_cohort "$recipes" "$cache" "$stage"
src=$work/recipes
build=$src/dinit/user/service-manager
mkdir -p "$build"
cp LICENSE "$src/"
cp -a dinit/user/service-manager/{PKGBUILD,user-service-manager,boot,sglogin-user-manager,README.md} "$build/"
(cd "$build" && PKGDEST="$build" makepkg --cleanbuild --nodeps --noconfirm)
bsdtar -xf "$build/"dinit-user-service-manager-*.pkg.tar.zst -C "$stage"

printf '%s\n' 'root:x:0:0:root:/root:/bin/sh' 'tester:x:1000:1000:tester:/home/test:/bin/sh' > "$work/passwd"
printf '%s\n' 'root:x:0:' 'tester:x:1000:' > "$work/group"
"${sandbox[@]}" --overlay-src /usr --overlay-src "$stage/usr" --ro-overlay /usr \
    --ro-bind "$stage/usr/lib/dinit.d" /usr/lib/dinit.d --tmpfs /usr/local \
    --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib /lib64 --dev /dev --proc /proc \
    --dir /etc --ro-bind "$work/passwd" /etc/passwd --ro-bind "$work/group" /etc/group \
    --perms 0755 --dir /etc/dinit.d --ro-bind "$stage/etc/dinit.d/user" /etc/dinit.d/user \
    --tmpfs /home --tmpfs /run --tmpfs /tmp --clearenv --setenv PATH /usr/bin \
    --ro-bind "$recipes/dinit/user/service-manager/tests/lifecycle.py" /test.py --chdir / \
    /usr/bin/bash -ec '
        install -d -m 0700 -o 1000 -g 1000 /home/test /run/user/1000
        export HOME=/home/test XDG_RUNTIME_DIR=/run/user/1000
        exec setpriv --reuid=1000 --regid=1000 --clear-groups --no-new-privs /usr/bin/python /test.py
    '
