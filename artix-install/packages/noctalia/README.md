# Noctalia for Artix with absolute Wayland socket support

This recipe adapts the stable Artix [`noctalia` 5.6.0-1 recipe][artix], based
on upstream `v5.6.0` (`a5444b9a2c2bc7c1aed5c59298a268e45de14055`) with no
upstream source patches in the Artix recipe. It keeps the `noctalia` package
name, dependencies and installed CLI. The exact source commit published on
the fork's `main` and its archive checksum are pinned in `PKGBUILD`. The
optional Dinit service requires the `noctalia-session-runtime=1` capability
provided by this build; installing either package does not enable the service.

The shell and its clients derive the endpoints from `WAYLAND_DISPLAY`. An
absolute path is used directly; a display name is resolved under
`XDG_RUNTIME_DIR`. When unset, the display name defaults to `wayland-0`.
For example, a Wayland socket named `wayland` gives `noctalia-wayland.sock`,
`noctalia-dmenu-wayland.sock`, and `noctalia-wayland.lock` beside it.
Neither `noctalia msg` nor `noctalia dmenu` needs a new option. To target a
login from outside it, set `WAYLAND_DISPLAY` to its absolute Wayland socket
path. Noctalia does not use `SESSION_RUNTIME_DIR` to select the endpoints.

See the [DESC desktop fixture instructions](https://github.com/shaitan-machine1/desc#isolated-smoke-tests)
for staged coverage of two same-user logins and ordinary startup.

[artix]: https://gitea.artixlinux.org/packages/noctalia/src/commit/91be735c77891067857b857bc4ac721a11771d3d
