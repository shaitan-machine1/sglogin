# dbus-s6-user

This package installs the `dbus` definition under `/etc/s6/user/sv`. It
requires a running per-user s6-rc setup that loads this definition, but does
not require a specific launcher. The SGLogin installer selects it alongside
its s6 user manager, which enables it in a fresh `default` bundle. Existing
user boot sets are not changed.

With the SGLogin user manager, start it for the current login with:

```sh
s6-rc -l "$XDG_RUNTIME_DIR/s6/live" -u change dbus
```

The service reports readiness only after a method call succeeds against the
new `$XDG_RUNTIME_DIR/bus` socket. To persist it in an existing boot set, run
`s6 --user repo sync`, `s6 --user set enable -p dbus`, and `s6 --user apply`.
