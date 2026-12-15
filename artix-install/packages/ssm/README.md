# Dinit desktop sessions

Select **Niri (SSM)** or **Plasma (SSM)** in a seat-aware greetd login with
running seat services and maintained libseat with inherited-stream support.
Installing an entry does not select a PAM profile or start a system service.

For **Niri (SSM)**, the login host must supply a canonical, mode-0700
`XDG_RUNTIME_DIR` owned by the session user and exclusive to that login. Do
not use a runtime shared by all logins of the same UID: socket names are
fixed within it. The launcher checks the path, ownership and mode;
it does not infer whether the directory is shared or require it to be named
after the session ID. Neosession is one provider of this runtime. On Artix,
Niri uses `dinit-base` for the per-login supervisor, not `dinit` as system init.

**Plasma (SSM)** still expects the Neosession runtime and SID convention.
With Neosession, use a login1 provider that can resolve its sessions, such as
SGLogin's logind-compat; a `logind` package provide alone is not proof of that.
Do not run the `sessiond` daemon on the same containment domain as Neosession.

Each login runs its own user Dinit and private D-Bus. The compositor gets a fresh
stream via `with-device`; the bus, optional services and stock Plasma processes
start via `without-seat`. These wrappers do not make Dinit a sandbox. Do not
share the Dinit control socket or seat authority descriptor across logins.
Keep Plasma's X11/ICE cookies private to its login. Do not start another
Xwayland Satellite from the Niri config.

From a terminal **in that login**:

```sh
dinitctl --user list
dinitctl --user enable pipewire-session
dinitctl --user enable noctalia       # for Niri, if installed
dinitctl --user disable noctalia
```

Selections are local to each desktop's `$XDG_CONFIG_HOME/dinit.d/ssm` directory
(or `~/.config/dinit.d/ssm`). Optional services are not enabled automatically.

Every Niri SSM service that runs a command, including optional services, must
set `working-dir = $HOME` in its Dinit service definition. Add the same line to
user-defined process and scripted services. Internal services don't run a
process and don't need it. Dinit defaults to the directory containing each
service definition, regardless of where `dinit --user` starts. Setting this
explicitly also gives applications launched by Niri the usual home directory
unless they choose a different one.

A failed optional service does not end the login. An unrecoverable core stop,
including failure before readiness, shuts down the whole login even if audio
or another optional service is running. Use the desktop's normal committed
logout or the login-local `end-session` helper, not a standalone compositor
kill. The login host owns runtime cleanup; with Neosession, PAM drains
remaining session processes after Dinit exits.

Niri reports readiness after binding the local Wayland and IPC sockets and
listening on the reserved X11 display. It starts Xwayland on demand using
upstream defaults, without configuring a per-login X11 cookie. Upgrade
`niri-ssm` and `niri-sglogin` together; the older launcher passes an option the
new binary no longer accepts.

Plasma starts KWin explicitly in DRM managed-libseat mode; the entry waits
for KDED and KSMServer to dispatch on the private bus before starting the
shell. The entry depends on stock
`plasma-desktop` for its desktop shell package and panel components. The shell and ActivityManager bus
checks do not prove that panels are rendered or that the seat is foreground.
The Plasma bus redirects only KDED activation to its existing Dinit service;
normal Plasma activations use their stock definitions. This is not a complete
stock `startplasma` environment: it does not run `plasma-workspace/env/*.sh`,
general XDG autostart or saved-session restoration, create/update `kdedefaults`,
or enable systemd scopes, the splash, X11 KDED or X11 tray/menu bridges.

The X11 number is reserved in `/tmp` until the compositor stops. A failed
reservation is rolled back; a stale name, socket or uncertain lock is not
adopted or deleted automatically. After a manager crash, a fresh login skips
occupied numbers. Before manually removing stale entries, independently verify
that the owning manager instance has exited and both filesystem and abstract
listeners are absent. A PID alone is not proof. KSMServer likewise fails closed
on an occupied explicit ICE socket; a failed login's runtime is cleaned by PAM
or exact Neosession reconciliation, not by unlinking arbitrary endpoints at
startup.

## Nested Niri/Noctalia smoke test

On a development host, stage the four SSM split packages in one directory
and extract the stock Noctalia package into another. Do not install either for
this test. Use Weston with headless pixman and `--fake-seat` support, Python
3 with D-Bus and GLib bindings, D-Bus, Xwayland, `xprop`, `ffmpeg`, PipeWire,
WirePlumber and PulseAudio clients. Supply Dinit 0.23.0 or newer and built or
extracted SGLogin binaries. Use absolute paths outside `/tmp` (`/tmp` becomes
private tmpfs); for example, as an unprivileged user:

```sh
unshare --user --map-root-user --mount --net --propagation private \
  python3 test-niri-noctalia.py \
  --stage /var/tmp/ssm-stage --dinit /var/tmp/dinit-bin \
  --with-device /var/tmp/seat-bin/with-device \
  --without-seat /var/tmp/seat-bin/without-seat \
  --niri /var/tmp/niri-bin/niri --satellite /var/tmp/niri-bin/xwayland-satellite \
  --noctalia /var/tmp/stock-noctalia --logs /var/tmp/new-smoke-logs
```

The test runs the packaged graph with a recording D-Bus service returning a
synthetic device stream. It verifies wrapper FD handoff, rendered shell and
IPC, on-demand Xwayland on the reserved display, optional audio via a null
sink, and stock `noctalia msg session logout`. It also checks ordinary Niri
launches with automatic X11 allocation and with the upstream config-level
`off` setting. It omits PAM, real seat/device and power handling, and uses
fresh configuration with no logout override.
