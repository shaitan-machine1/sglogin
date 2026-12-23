# Session-runtime-capable Noctalia for Artix

This recipe adapts the stable Artix [`noctalia` 5.6.0-1 recipe][artix], based
on upstream `v5.6.0` (`a5444b9a2c2bc7c1aed5c59298a268e45de14055`) with no
upstream source patches in the Artix recipe. It keeps the `noctalia` package
name, dependencies and installed CLI. The exact source commit published on
the fork's `main` and its archive checksum are pinned in `PKGBUILD`. The
optional Dinit service requires the `noctalia-session-runtime=1` capability
provided by this build; installing either package does not enable the service.

When `SESSION_RUNTIME_DIR` is set, the shell and its clients use
`noctalia.sock` and `noctalia-dmenu.sock` there. The shell's `noctalia.lock`
is scoped to the same directory. The directory must exist and be absolute
and owned by the caller; an invalid value is not a fallback. When the
variable is unset, the usual per-display paths and ordinary startup apply.
Neither `noctalia msg` nor `noctalia dmenu` needs a new option. A caller
outside the login must explicitly supply the desired login directory.

See the [desktop fixture instructions](../ssm/README.md#isolated-smoke-tests)
for staged coverage of two same-user logins and ordinary startup.

[artix]: https://gitea.artixlinux.org/packages/noctalia/src/commit/91be735c77891067857b857bc4ac721a11771d3d
