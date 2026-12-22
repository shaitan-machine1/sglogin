# Dinit desktop sessions

Select **Niri (SSM)** or **Plasma (SSM)** in a seat-aware greetd login with
running seat services and maintained libseat. Installing an entry does not
edit PAM, start a system service, or change init.

PAM supplies an absolute, login-owned `SESSION_RUNTIME_DIR` (mode `0700`)
and a separate shared `XDG_RUNTIME_DIR`. Trusted parent aliases are allowed.
Each login runs `dinit --session`, with its control socket, private D-Bus,
absolute Wayland socket, compositor IPC and logs in `SESSION_RUNTIME_DIR`.
The per-user manager remains at `$XDG_RUNTIME_DIR/dinitctl`; neither manager
controls the other's graph. Use the matching session-capable `dinit-base`.

`with-device` replaces marked authority with a fresh seatd stream on each
compositor launch. `without-seat` drops marked authority for other services.
Both preserve unrelated FDs, including the compositor readiness pipe.
The launcher must not receive unmarked capabilities; Dinit is not a sandbox.
The exit hook does not receive seat authority or the readiness pipe.
Keep Plasma's X11 and ICE cookies private. Do not start another Xwayland
Satellite from the Niri config.

From a terminal **in that login**:

```sh
dinitctl --session list
dinitctl --session enable pipewire-session
dinitctl --session enable noctalia       # Niri, if installed
dinitctl --session disable noctalia
```

After the selected desktop has initialized its user `boot` service, edit
its saved selections **offline** with the same service directory order:

```sh
desktop=niri                           # or plasma
common=/usr/share/dinit.d/ssm
entry="$common/$desktop"
user="${XDG_CONFIG_HOME:-$HOME/.config}/dinit.d/ssm/$desktop"
dinitctl --user --offline --services-dir "$entry" --services-dir "$entry/boot.d" \
  --services-dir "$common" --services-dir "$user" enable pipewire-session
```

This edits only that desktop's `boot.d`. Nothing is started and
`--session --offline` is invalid. Use `dinitctl --user` for live shared user
services; a bare `dinitctl` targets system services. Optional audio is not
enabled automatically. Session clients and servers use `PIPEWIRE_RUNTIME_DIR`
and `PULSE_RUNTIME_PATH` in the login directory; no fallback to shared audio
is promised while the private servers are off.

Every Niri service that runs a command includes `working-dir = $HOME`.
Add the same line to custom process and scripted services. Dinit otherwise
uses the directory containing the service definition as the working directory.

A failed optional service does not end the login. The only initial Dinit
root is `desktop-boot`; unrecoverable core stop releases the graph even
if audio is selected. A service separately started as another root can
keep Dinit running. On committed quit, Niri and Plasma discover
`$SESSION_RUNTIME_DIR/end-session`; a broken helper is an error, not native
logout. The helper forks a detached shutdown request. A successful fork does
not mean the graph stopped. PAM owns final login runtime cleanup.

Niri reports readiness after binding the local Wayland and IPC sockets and
listening on the reserved X11 display. It uses on-demand Xwayland Satellite
without an extra auth cookie. Niri does not auto-restart. Stock Noctalia
v5.6.0 can render here, but embeds the absolute `WAYLAND_DISPLAY` in its IPC
socket filename, breaking `noctalia msg` (including its IPC logout command).
Use the Niri quit action. There is no Wayland alias or stock Noctalia patch.

Plasma launches `kwin_wayland --drm --libseat` and waits for its readiness
notification and KSMServer's D-Bus responsiveness before starting the shell.
The shell and ActivityManager checks do not prove panels are rendered or
the seat is foreground. The stock KDE polkit agent and PowerDevil are required;
KDED uses on-demand D-Bus activation. KWin and KSMServer restart after a
crash; dependents can restart, but old client connections are not preserved.
This is not `startplasma`: it does not run `plasma-workspace/env/*.sh`, general
XDG autostart, saved-session restoration, or systemd scopes.

Plasma reserves a public X11 display and a paired setup display. KWin receives
both listeners and matching cookies using its existing FD options. Reservations
survive compositor restarts. On exit the Dinit hook releases only the locks
with the recorded identity, not listeners or the runtime. Niri keeps its lock
if a listener still exists after a brief wait. A killed Dinit cannot run its
hook. Later logins skip occupied numbers; a surviving listener may also
prevent same-login KWin restart. If `:99`–`:120` is exhausted, inspect lock
ownership and filesystem and abstract listeners before manual removal.
Neither PAM nor `sessionctl` sweeps X11 reservations.

KSMServer publishes the login-local ICE endpoint and authority exclusively.
KWin's private Xwayland EIS helper may still put its PID-specific lock in the
shared runtime; the explicit Wayland, X11 authority and ICE paths do not
redirect KWin-internal helpers. Inspect the graph and runtime logs (`niri.log`, `kwin.log`, `ksmserver.log`,
`bus.log`) before the login runtime is removed.

## Isolated smoke tests

Stage the four SSM split packages together, without installing them. Use the
session-capable Dinit build, Python with D-Bus/GLib bindings, and real seat
wrappers. Use absolute input paths outside `/tmp` (the fixture mounts a private
tmpfs there).

```sh
unshare --user --map-root-user --mount --net --propagation private \
  python3 test-graph.py /var/tmp/ssm-stage /var/tmp/dinit-bin /var/tmp/seat-bin/without-seat
```

The graph test uses stand-ins for compositor processes. For real nested Niri,
use Weston with headless pixman and `--fake-seat`, extracted stock Noctalia,
Xwayland, `xprop`, `wayland-info`, `ffmpeg` and the PipeWire/Pulse tools:

```sh
unshare --user --map-root-user --mount --net --propagation private \
  python3 test-niri-noctalia.py \
  --stage /var/tmp/ssm-stage --dinit /var/tmp/dinit-bin \
  --with-device /var/tmp/seat-bin/with-device \
  --without-seat /var/tmp/seat-bin/without-seat \
  --niri /var/tmp/niri-bin/niri --satellite /var/tmp/niri-bin/xwayland-satellite \
  --noctalia /var/tmp/stock-noctalia --logs /var/tmp/new-smoke-logs
```

Use `--expect-stock-ipc-failure` to verify the known stock Noctalia IPC
failure while continuing logout checks through Niri IPC. `--routing-only`
checks local audio round trips without playing a sample. Both tests omit PAM
and actual seat/device access. `test-plasma-logout.py /path/to/plasma-shutdown`
separately covers the staged shutdown executable with a simulated power peer.
