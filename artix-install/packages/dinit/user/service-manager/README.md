# dinit-user-service-manager

Sessiond launches `/usr/libexec/user-service-manager --ready-fd FD` as the
user, in its managed service cgroup. The launcher follows Artix userspawn's
`dinit --user` convention and execs dinit in the foreground; userspawn itself
is not needed. Do not start a second manager for the same UID. This provider
works with either s6 or Dinit as system init. Manage user services with
`dinitctl --user`.

On first use, the launcher creates a missing
`${XDG_CONFIG_HOME:-$HOME/.config}/dinit.d/boot` and `boot.d/`. Existing
`boot` files, service definitions and enablement are not replaced. Dinit uses
its standard user service search paths and `$XDG_RUNTIME_DIR/dinitctl`. Its
native `--ready-fd` notification tells sessiond the control socket is ready,
not that services in `boot` have started.

The default boot target reads only the user's `boot.d/`, not the package-managed
boot directory. The SGLogin installer does not install optional user services.
If needed, install stock `dbus-dinit-user` through pacman and run
`dinitctl --user enable dbus` as the logged-in user. D-Bus uses
`$XDG_RUNTIME_DIR/bus`; Sessiond doesn't synthesize an address. For shared
user audio, install stock `pipewire-pulse-dinit` and `wireplumber-dinit`, then
run as the logged-in user:

```sh
dinitctl --user enable pipewire-pulse
dinitctl --user enable wireplumber
```

These enable PipeWire through their own dependencies. On last-session teardown
sessiond stops and drains the manager's service scope using its ordinary
lifecycle rules; no userspawn signal hooks or separate cgroup cleanup are used.
