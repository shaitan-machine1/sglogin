# Per-login s6 source integration

SPDX-License-Identifier: GPL-3.0-only

Build with CMake and install to an explicit prefix. Runtime dependencies: Python
3.11+, dbus-daemon, s6, s6-rc and the native patched Plasma cohort. This directory
contains source assets, not package recipes or authorization to install services.

`sglogin-session-launch plasma` is the trusted entrypoint inside login containment.
It requires `SEAT_CONTEXTD_AUTHORITY_FD` and the sessiond-owned `XDG_RUNTIME_DIR`.
It creates an independent bus, scan/live/control directory. It never stops the
shared per-UID manager. The selected Plasma bundle is always `plasma-session`.
Only the compositor wrapper and PowerDevil receive authority. Bus activation and
ordinary services do not. The launcher retains its original capability and gives
supervision a separate duplicate above the s6 readiness descriptor range.
KWin atomically publishes JSON display metadata (not authority) in
`$SGLOGIN_SESSION_DIRECTORY/display.env`; this gates compositor readiness before
dependents start. Plasma autostart is a single graph launch phase, not a respawning
service. Do not run classic plasma_session too.

`sglogin-session-stop` accepts no arguments. It returns after the launcher accepts
ownership, before dependency-ordered teardown. Failure before acceptance is an
error. No component finish or compositor crash implies logout. Wrapper exits are
restarted by s6 indefinitely. Failed dependency-down commands produce a failed
launcher exit even when subsequent emergency cleanup succeeds.

`sglogin-session-launch noctalia` runs the fixed `noctalia-session` graph: native
Niri publishes display/IPC metadata before Noctalia starts, and both retain
explicitly delegated authority. The Niri compositor is not respawned by a shell
logout; committed logout stops this graph first.

`sglogin-session-launch plain --scan-source /explicit/source` also accepts an
explicit scan tree. Its run entries must retain authority only for selected
trusted services and remove both descriptor and environment from ordinary
children. The scan source is trusted code, not an isolation boundary.
Confirmed logout calls the same argument-free stop helper; plain teardown skips
s6-rc. The launcher never interprets an arbitrary service death as logout.

The 0700 control directory and same-UID credential check prevent cross-user
control, not hostile same-UID interference. A stop request cannot choose commands,
paths, bundles or another login. Session-local display sockets and activation
environment do not change the canonical UID runtime directory.

Run `ctest --test-dir BUILD --output-on-failure` for disposable launcher fixtures.
Set `SGLOGIN_TEST_S6_BINDIR` to an explicit directory containing real s6/s6-rc
executables to enable the real lifecycle test (otherwise status 77, shown as a
skip). It stages generated graph assets and dummy compositor/shell commands in a
temporary directory; it checks crash-before-ready restart, readiness ordering,
authority FD separation, notification noninheritance and ordered intentional stop.
It never starts a desktop, installs services or stops a per-UID manager.
These tests do not certify a physical desktop, lock readiness, DRM or power effects.
