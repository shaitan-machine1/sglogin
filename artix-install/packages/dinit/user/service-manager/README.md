# dinit-user-service-manager

Sessiond launches `/usr/libexec/user-service-manager --ready-fd FD` as the
user, in its managed service cgroup. The launcher follows Artix userspawn's
`dinit --user` convention and execs dinit in the foreground; userspawn itself
is not needed. Do not start a second manager for the same UID. Use either
this provider or `s6-user-service-manager` (the system init choice is independent).

On first use, the launcher creates a missing
`${XDG_CONFIG_HOME:-$HOME/.config}/dinit.d/boot` and `boot.d/`. Existing
`boot` files, service definitions and enablement are not replaced. Dinit uses
its standard user service search paths and `$XDG_RUNTIME_DIR/dinitctl`. Its
native `--ready-fd` notification tells sessiond the control socket is ready,
not that services in `boot` have started.

The default boot target reads only the user's `boot.d/`. The SGLogin installer
includes stock `dbus-dinit-user`, but the package-managed boot directory is
not read by the default target. Run `dinitctl --user enable dbus` to start the
bus and enable it for future logins. D-Bus uses `$XDG_RUNTIME_DIR/bus`;
sessiond doesn't synthesize an address. If you selected audio in the SGLogin
installer, it installs stock
`pipewire-pulse-dinit` and `wireplumber-dinit`. Run as the logged-in user:

```sh
dinitctl --user enable pipewire-pulse
dinitctl --user enable wireplumber
```

These enable PipeWire through their own dependencies. On last-session teardown
sessiond stops and drains the manager's service scope using its ordinary
lifecycle rules; no userspawn signal hooks or separate cgroup cleanup are used.
