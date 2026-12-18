# Dinit desktop sessions

Select **Niri (SSM)** or **Plasma (SSM)** in a seat-aware greetd login with
running seat services and maintained libseat with inherited-stream support.
Installing an entry does not select a PAM profile or start a system service.

For either entry, the login host must supply a canonical, mode-0700
`XDG_RUNTIME_DIR` owned by the session user and exclusive to that login. Do
not use a runtime shared by all logins of the same UID: socket names are
fixed within it. The launcher checks the path, ownership and mode;
it cannot infer whether the directory is shared and does not require it to
be named after the session ID. Both entries use `dinit-base` on Artix; Dinit
is not the system init. Neosession is one runtime provider. With Neosession,
use a login1 provider that can resolve its sessions, such as SGLogin's
logind-compat. Do not run the `sessiond` daemon on the same containment domain.

Each login runs its own user Dinit and private D-Bus. `with-device` replaces
marked authority with a fresh seatd stream for the compositor. `without-seat`
only drops the marked authority for the bus, optional services and stock Plasma
processes. Both preserve unrelated FDs, including Dinit's compositor readiness
pipe. The entry must not pass unmarked capabilities; Dinit is not a sandbox.
Do not share the Dinit control socket or seat authority across logins.
Upgrade `seat-contextd` and both installed SSM entries together when moving to
the flagless `with-device` launchers.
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

A failed optional service does not end the login. The only explicit Dinit
root is `desktop-boot`; an unrecoverable core stop releases the graph even
if audio was selected. A service started separately as another root can keep
Dinit running. Use the desktop's normal committed logout or the login-local
`end-session` helper, not a standalone compositor kill. The helper spawns a
detached shutdown request; a successful spawn does not prove Dinit accepted
it. The login host owns final runtime cleanup; with Neosession, PAM drains
remaining processes after Dinit exits.

Niri reports readiness after binding the local Wayland and IPC sockets and
listening on the reserved X11 display. It starts Xwayland on demand using
upstream defaults, without configuring a per-login X11 cookie. The entry
passes its logout helper as `--end-session`; ordinary Niri does not look one
up. Upgrade `niri-ssm` and `niri-sglogin` together. Niri does not auto-restart.

Plasma starts raw `kwin_wayland --drm --libseat` and waits for its startup
notification and KSMServer's D-Bus responsiveness before starting the shell.
`plasma-desktop` provides the desktop shell package and panel components.
The shell and ActivityManager bus checks do not prove panels are rendered
or the seat is foreground. The KDE polkit agent and PowerDevil are required
services, not optional selections. The private bus uses stock activation,
including on-demand KDED. KWin and KSMServer use ordinary Dinit crash
restarts; dependents stop and may start again, and clients are not promised
reconnection to a replacement bus. This is not a complete
stock `startplasma` environment: it does not run `plasma-workspace/env/*.sh`,
general XDG autostart or saved-session restoration, create/update `kdedefaults`,
or enable systemd scopes, the splash, X11 KDED or X11 tray/menu bridges.

Plasma reserves a public X11 display and a paired setup display. The
exec-only KWin launcher supplies both listeners and matching cookies using
KWin's existing FD options. At login termination `xdisplay` releases only
its reservation lockfiles and Dinit environment values. It doesn't inspect
or remove listeners. A hard kill can leave X11 socket nodes in `/tmp` and
cookies in the runtime until runtime cleanup. In the same login, the KWin
launcher removes only its own known leftovers before relaunch; a fresh
login skips occupied numbers. A lingering abstract listener can prevent a
replacement KWin from reaching readiness and end the login. There is no
final X11 cleanup or collision retry. Niri retains its existing reservation
and listener teardown behavior.

The sole KSMServer launcher removes only that login's stale ICE socket and
authority file on restart; KSMServer publishes the replacement exclusively.
For diagnostics before the runtime is removed, inspect the Dinit service
states and runtime logs such as `kwin.log`, `ksmserver.log`, `bus.log`
(Plasma) and `niri.log` (Niri).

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
