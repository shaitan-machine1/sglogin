# Dinit desktop sessions

Select **Niri (SSM)** or **Plasma (SSM)** in a seat-aware greetd login with
running seat services and maintained libseat. Installing an entry does not
edit PAM, start a system service, or change init.

PAM supplies an absolute, login-owned `SESSION_RUNTIME_DIR` (mode `0700`).
Trusted parent aliases are allowed. SSM passes through any inherited
`XDG_RUNTIME_DIR` without validating it.
Each login runs `dinit --session`, with its control socket, private D-Bus,
absolute Wayland socket, compositor IPC and logs in `SESSION_RUNTIME_DIR`.
The per-user manager remains at `$XDG_RUNTIME_DIR/dinitctl`; neither manager
controls the other's graph. The shared `ssm` package depends on
`dinit-session-scope`; it does not pull in the `dinit` init package.
Launchers and helpers live under `/usr/libexec/ssm/`. SSM explicitly passes
the selected desktop's service directories to Dinit.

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
common=/usr/share/dinit.d/session
services="$common/$desktop"
user="${XDG_CONFIG_HOME:-$HOME/.config}/dinit.d/ssm/$desktop"
dinitctl --user --offline --services-dir "$services" --services-dir "$services/boot.d" \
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
without an extra auth cookie. Niri does not auto-restart. The optional
Noctalia service requires the [package with absolute Wayland socket support](../noctalia/README.md).
The shell, `noctalia msg`, and `noctalia dmenu` use sockets beside the Wayland
socket selected by `WAYLAND_DISPLAY`. The single-instance lock is there as
well. The launcher already points `WAYLAND_DISPLAY` into the login's
`SESSION_RUNTIME_DIR`, so existing shortcuts and scripts need no flag
changes. `noctalia msg session logout` asks Niri to quit and stops only that
login's graph.

Plasma launches `kwin_wayland --drm --libseat` and waits for its readiness
notification and KSMServer's D-Bus responsiveness before starting the shell.
The shell and ActivityManager checks do not prove panels are rendered or
the seat is foreground. The stock KDE polkit agent and PowerDevil are required;
KDED uses on-demand D-Bus activation. KWin and KSMServer restart after a
crash; dependents can restart, but old client connections are not preserved.
This is not `startplasma`: it does not run `plasma-workspace/env/*.sh`, general
XDG autostart, saved-session restoration, or systemd scopes.

The public X11 display stays reserved for the login, including across KWin
restarts. Plasma's launcher reserves a separate setup display for each KWin
run and passes both listeners and matching cookies via KWin's FD options. It
waits for KWin, releases the setup display, and reports KWin's exit status to
Dinit, which alone decides whether to restart it.

Both desktops use `/usr/libexec/ssm/xdisplay` to reserve or release one lock at a
time. Release leaves the lock in place if an X11 socket remains after a brief
wait. It does not remove listeners or the runtime, or verify lockfile identity.
A SIGKILL of Dinit or the KWin launcher can prevent their respective cleanup.
Later logins skip occupied numbers; a surviving public listener can prevent a
same-login KWin restart. If `:99`–`:120` is exhausted, inspect locks and listeners
before manual removal. Neither PAM nor `sessionctl` sweeps X11 reservations.

KSMServer publishes the login-local ICE endpoint and authority exclusively.
KWin's private Xwayland EIS helper may still put its PID-specific lock in the
shared runtime; the explicit Wayland, X11 authority and ICE paths do not
redirect KWin-internal helpers. Inspect the graph and runtime logs (`niri.log`, `kwin.log`, `ksmserver.log`,
`bus.log`) before the login runtime is removed.

## Building and testing

From this directory, build the four recipes as a normal user. For build-only
validation in a disposable checkout, with Artix packaging tools available:

```sh
for recipe in ssm-package niri plasma session-services; do
  (cd "$recipe" && makepkg --cleanbuild --nodeps) || break
done
```

`ssm-package/` builds `ssm`, `niri/` and `plasma/` build their respective desktop
entries, and `session-services/` builds the independently installable
`noctalia-ssm-srv` and `pipewire-ssm-srv` packages. Both desktop entries pin
the shared helper version they use.

### Isolated smoke tests

Stage all five SSM packages together, without installing them. Use the
session-capable Dinit build, Python with D-Bus/GLib bindings, and real seat
wrappers. The fixture mounts a private `/tmp`; to pass inputs staged there,
keep them under an explicit direct child directory using `--keep-tmp`.

```sh
work=/tmp/desktop-test  # a disposable directory containing staged inputs
unshare --user --map-root-user --mount --net --propagation private \
  python3 test-graph.py --keep-tmp "$work" \
  "$work/ssm-stage" "$work/dinit-bin" "$work/seat-bin/without-seat"
```

The graph test uses stand-ins for compositor processes. For real nested Niri,
use Weston with headless pixman and `--fake-seat`, the session-capable Noctalia
package, Xwayland, `xprop`, `wayland-info`, `ffmpeg` and the PipeWire/Pulse tools:

```sh
unshare --user --map-root-user --mount --net --propagation private \
  python3 test-niri-noctalia.py --keep-tmp "$work" \
  --stage "$work/ssm-stage" --dinit "$work/dinit-bin" \
  --with-device "$work/seat-bin/with-device" \
  --without-seat "$work/seat-bin/without-seat" \
  --niri "$work/niri-bin/niri" --satellite "$work/niri-bin/xwayland-satellite" \
  --noctalia "$work/noctalia-stage" --logs "$work/new-smoke-logs"
```

The default test checks two same-UID logins and verifies that a shell
started with a named display accepts `msg` and dmenu clients using the
equivalent absolute path. `--expect-stock-ipc-failure` can reproduce the
stock Noctalia failure with absolute Wayland paths; it is not acceptance of
the pinned package.
`--routing-only` checks local audio round trips without playing a sample. Both tests omit PAM
and actual seat/device access. `test-plasma-logout.py /path/to/plasma-shutdown`
separately covers the staged shutdown executable with a simulated power peer.
