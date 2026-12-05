# dinit-user-service-manager

Sessiond launches `/usr/libexec/user-service-manager --ready-fd FD` as the
user, in its managed service cgroup. The launcher follows Artix userspawn's
`dinit --user` convention and execs dinit in the foreground; userspawn itself
is not needed. Do not start a second manager for the same UID. Use either
this provider or `s6-user-service-manager` (the system init choice is independent).

On first use, the launcher creates a missing
`${XDG_CONFIG_HOME:-$HOME/.config}/dinit.d/boot` and `boot.d/`. Existing
`boot` files, service definitions and enablement are not replaced. Dinit uses
its standard user service search paths and `$XDG_RUNTIME_DIR/dinitctl`. The
launcher waits for the control-socket FD notification and then for `boot`
to reach started before notifying sessiond. A failing required dependency
prevents readiness; dinit's `waits-for` dependencies are optional by design
and need only finish their startup attempt.

The SGLogin installer selects stock `dbus-dinit-user`. A newly seeded boot target
requires the vendor services listed in `/usr/lib/dinit.d/user/boot.d`, which
includes the packaged D-Bus service when installed. With an existing `boot`,
include those dependencies yourself if you want the same startup behavior.
D-Bus uses the usual `$XDG_RUNTIME_DIR/bus`; sessiond doesn't synthesize an
address. If you selected audio in the SGLogin installer, it installs stock
`pipewire-pulse-dinit` and `wireplumber-dinit`. Run as the logged-in user:

```sh
dinitctl --user enable pipewire-pulse
dinitctl --user enable wireplumber
```

These enable PipeWire through their own dependencies. On last-session teardown
sessiond stops and drains the manager's service scope using its ordinary
lifecycle rules; no userspawn signal hooks or separate cgroup cleanup are used.
