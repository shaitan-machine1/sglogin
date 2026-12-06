#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Collect corresponding source from the same makepkg --cleanbuild tree.
set -euo pipefail
[[ $# == 2 && $EUID != 0 && $1 == /* && $2 == /* ]] || {
    echo 'usage: collect-source.sh /absolute/makepkg/src /absolute/new-source.tar.zst' >&2
    exit 2
}
src=$1
out=$2
recipe=$(cd -- "$(dirname -- "$0")" && pwd)
[[ ! -e $out && ! -L $out ]]
commit=$(git -C "$src/logind-compat" rev-parse HEAD)
grep -Fxq "_commit=$commit" "$recipe/PKGBUILD"
lock=$src/logind-compat/elogind/upstream.lock
field() { awk -F= -v k="$1" '$1 == k {print $2}' "$lock"; }
tag=$(field tag)
[[ $(git -C "$src/elogind" rev-parse "refs/tags/$tag^{tag}") == "$(field tag_object)" ]]
[[ $(git -C "$src/elogind" rev-parse "refs/tags/$tag^{commit}") == "$(field commit)" ]]
kit=$(mktemp -d)
archive=$(mktemp "${out}.XXXXXXXX")
trap 'rm -rf -- "$kit"; rm -f -- "$archive"' EXIT
mkdir "$kit/logind-compat"
git -C "$src/logind-compat" archive "$commit" | tar -xf - -C "$kit/logind-compat"
git -C "$src/elogind" bundle create "$kit/elogind.bundle" "refs/tags/$tag"
cp -a "$src/rust-vendor" "$kit/logind-compat/vendor"
mkdir -p "$kit/logind-compat/.cargo"
awk '/^directory = / { $0 = "directory = \"vendor\"" } {print}' "$src/cargo-vendor.toml" > "$kit/logind-compat/.cargo/config.toml"
cp "$recipe/PKGBUILD" "$recipe/collect-source.sh" "$kit/"
install -Dm644 /usr/share/licenses/rust/COPYRIGHT-library.html.rustc "$kit/Rust-library.html"
printf '%s\n' 'Use the C/Rust toolchain and build dependencies in PKGBUILD.' \
    'Rebuild offline from this directory (toolchain and build dependencies already available):' \
    '  git clone --bare ./elogind.bundle elogind.git' \
    '  cd logind-compat' \
    '  ELOGIND_GIT_SOURCE="$PWD/../elogind.git" CARGO_NET_OFFLINE=true make all' \
    'The SDK stage is target/elogind/stage. It contains the converted hybrid library, NSS module, headers, and SDK notices.' \
    'The unmodified sources in elogind.bundle retain their upstream licenses.' \
    'Use the Artix makepkg flags for the pinned profile.' \
    > "$kit/README"
tar -C "$kit" -c --zstd -f "$archive" .
chmod 644 "$archive"
ln -- "$archive" "$out"
sha256sum "$out"
