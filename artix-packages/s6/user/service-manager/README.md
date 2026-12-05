# s6-user-service-manager

`/usr/libexec/user-service-manager --ready-fd FD` starts one foreground s6-rc
manager for the invoking user. It writes one newline after the installed
`default` bundle is up and remains in the foreground to supervise shutdown.
It is selected by sessiond; do not run a second manager for the same user.

Service sources, from lowest to highest precedence:

1. `/etc/s6/user/sv` (package definitions);
2. `/etc/s6/user/adminsv` (administrator overrides);
3. `${XDG_CONFIG_HOME:-$HOME/.config}/s6/sv` (user overrides).

The s6 repository and installed database live under
`${XDG_DATA_HOME:-$HOME/.local/share}/s6`; only scanner, live state and scratch
space live under `$XDG_RUNTIME_DIR/s6`. The first start bootstraps a `default`
bundle and enables `dbus` if `dbus-s6-user` is installed. Other service
packages do not enable themselves. With the matching
s6 frontend, use `s6 --user set enable -p SERVICE` and `s6 --user apply` to
change the installed boot set. The manager reads that installed set on
subsequent starts, not pending edits.
