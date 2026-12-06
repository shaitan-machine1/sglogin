# Install SGLogin on Artix Linux

This guide configures a single seat on an existing x86-64 Artix system running
**s6** or **dinit**. It does not switch your init. SGLogin replaces the stock
login1 provider with a partial implementation and installs greetd with
Cage/ReGreet. It installs a user D-Bus service definition but does not enable
it or install a desktop such as Niri. Keep system D-Bus and Artix `base` installed.

## 1. Prepare and install the packages

Work from a recovery TTY **outside VTs 7–11** and verify that you can log in there.
SGLogin reserves those VTs and the seat0 greeter uses VT7. Log out of the old
GUI and free any conflicting VTs. Disable the outgoing greeter, seatd,
Turnstile, elogind, and any dependent services that would interfere with the
switch, as applicable. Record which services you want back afterward. If your
network depends on one of those services, use the local console and arrange
package access before stopping it.

Stopping elogind alone is not enough: stock D-Bus can activate it again on a
login1 request while its activation file is still installed. A package swap
also does not necessarily stop an old process or refresh clients already
running. Leave the stock polkit and UPower D-Bus activation configuration alone.
Plan to reboot after configuring startup.

Update Artix and install `base-devel` and Git:

```sh
sudo pacman -Syu --needed base-devel git
```

The s6 user tooling uses the current s6-rc repository format (s6-rc 0.8.0.2 or
newer); use matching Artix packages rather than mixing a newer frontend with an
older toolchain. On dinit the user manager needs the current Artix `dinit-base`.

From a project checkout, run `./artix-install/install.sh`. To get a checkout:

```sh
git clone https://github.com/shaitan-machine1/sglogin.git
cd sglogin
./artix-install/install.sh
```

Run it as your regular user. Confirm the detected init, then choose a user
manager and optional PipeWire with the numbered menus. User D-Bus is included
with either manager. The installer reads the build and test dependencies
from the selected recipes and, if any are missing, asks pacman to install them in one
interactive `pacman -S` transaction. There is no separate list to install by
hand.

The installer then builds as your user and invokes one interactive `pacman -U`
for the runtime package set. Review both pacman proposals. Neither should
remove `base` or the running init.
If Cage, ReGreet, or another dependency is unavailable, fix your package
sources first; do not bypass pacman's checks. The installer is for a fresh
SGLogin profile, not an upgrade or migration from older SGLogin packages.

The installer saves `sglogin-packages-list` next to `install.sh`. It contains
space-separated names of packages added by the runtime transaction, including
new dependencies, but not preexisting packages or build prerequisites. The
installer won't overwrite an existing list. Keep it for rollback; move it
aside before a subsequent fresh installation. Don't run other package
transactions in parallel with the installer. The script does not edit PAM,
enable services, or reboot.

## 2. Enable sessiond in PAM

```sh
./artix-install/pam.sh status
sudo ./artix-install/pam.sh enable
./artix-install/pam.sh status
```

This adds one marked `session include sessiond-session` before the session
`pam_env` entry in `/etc/pam.d/system-login`. The packaged greetd stacks,
stock console login, and stock SSH session stack reach that shared file. For
SSH, verify `UsePAM yes` and that the `sshd` session includes reach
`system-login`, especially if you customized them. Do not add another include
to greetd or SSH. Deactivate any old session-provider hooks before enabling
sessiond. If the script reports a malformed, unmanaged, or misplaced entry,
inspect the file and keep your recovery session open. `disable` removes only
the exact managed block.

## 3. Test live, then enable at boot

Don't start SGLogin's login1 service if an old elogind still owns the name.
Check from the recovery TTY after the package swap:

```sh
dbus-send --system --print-reply --dest=org.freedesktop.DBus \
  /org/freedesktop/DBus org.freedesktop.DBus.NameHasOwner \
  string:org.freedesktop.login1
```

If it reports `true` before you have started SGLogin, identify the owner. If
you can't safely release the name, skip the live test, use the boot-only
commands for your init, reboot, and test then. Don't run two login1 providers.
When starting greetd, the display may switch to VT7. The packaged `cage -s`
allows `Ctrl+Alt+Fn` to request a switch through seat-deviced on seat0. An
unused reserved VT (such as VT9) is a text console with working kernel VT
shortcuts, but no login prompt. If Cage exits, VT7 returns to that idle mode
once seat-contextd confirms device withdrawal. If the shortcut still fails,
use the recovery shell over SSH to inspect the service logs; a privileged
`chvt` to your recovery TTY requests a switch but does not bypass the device
withdrawal barrier. Upgrade `seat-contextd`, `seat-deviced`, and `libseat`
together and verify the new versions are running before testing. Software-only
VM graphics may need a local renderer setting for Cage; a working VT switch
does not prove that Cage can render.

Test a fresh greetd login and logout back to ReGreet, and test a fresh
SSH login if you use SSH. Keep the original recovery login open until both the
login setup and rollback path are verified.

`seat-contextd` starts the installed providers through `seat-service-providers`
(`seat-service-providers.target` on dinit). No manual provider sequencing is
needed. Contextd is ready once it owns its VTs and D-Bus API. A client opening
an unavailable provider waits within its six-second request deadline.

Greetd waits only for `seat-contextd`. Start `sessiond` for PAM runtime and
user-manager readiness, or start `logind` to also get login1 compatibility.
If the first seated connection needs D-Bus `at_console` policy, wait for
`logind` before starting greetd. Enabling both at boot doesn't order them;
the marker is guaranteed before login1 appears, not before the first login.

When upgrading, remove the obsolete `state_dir` key from a locally modified
`/etc/sessiond.conf` (see the new `.pacnew`, if present) before restarting
sessiond. Remove any old explicit boot selection for `logind-seat-marker`;
`logind-compatd` now creates `/run/systemd/seats/` itself.

### s6

If an older s6 set explicitly enables `logind-seat-marker`, disable that entry
with `sudo s6 set disable logind-seat-marker` before syncing away the old
definition. Import the new definitions without enabling them. `logind` is the
stock bundle name, now containing `logind-compat`.

```sh
sudo s6 repo sync
sudo s6 set commit
sudo s6 live install
sudo s6 live start seat-contextd
sudo s6 live start logind
sudo s6 live start greetd-seat0
sudo s6 live status
```

After the live test passes, explicitly select the boot services:

```sh
sudo s6 set enable -p logind greetd-seat0
sudo s6 set check
sudo s6 apply
sudo s6 live status
```

If the check reports missing Artix infrastructure, inspect and enable the
required stock services explicitly before applying. Do not apply an
inconsistent set. After installing or removing a provider service package,
sync the repository, pull dependencies again, check the set and install the
new compiled database. Package installation alone doesn't update either graph.
For **boot-only** setup, run `s6 repo sync`, `s6 set enable -p`, and `s6 set check`
as above, then run `sudo s6 set commit` and `sudo s6 live install` **instead of
`s6 apply`**. This doesn't start newly enabled services, but a live database
switch can still stop services such as NetworkManager. Run it from the local
recovery TTY, not over SSH alone. Check the installed boot database before
rebooting:

```sh
readlink -f /etc/s6/rc/compiled
sudo s6-rc-db -c /etc/s6/rc/compiled contents default
```

### dinit

If you explicitly enabled the old `logind-seat-marker`, disable it before
upgrading. If the definition has already gone, remove only its stale boot
symlink from the directory where you enabled it.

```sh
sudo dinitctl start seat-contextd
sudo dinitctl start logind
sudo dinitctl start greetd-seat0
sudo dinitctl list
```

After the live test passes:

```sh
for service in logind greetd-seat0; do
    sudo dinitctl enable "$service" || break
done
```

For **boot-only** setup, skip the start commands and use
`sudo dinitctl --offline enable "$service"` in that loop. The `logind` target
requires the ready `logind-compat` process, which pulls in `sessiond`,
`seat-contextd`, and `seat-powerd`. If providers change after the provider
target is loaded, reload `seat-service-providers.target` or boot the updated
graph. A reload isn't a restart: to apply the new startup ordering, stop and
restart the dependent services in a recovery session, or reboot. Use
`sudo dinitctl catlog SERVICE` to inspect startup errors. Leave stock
`networkmanager-dinit` unmodified; NetworkManager watches for login1 to appear
after startup.

### Reboot and verify

Restore the startup settings of other services you temporarily disabled and
still use, not the outgoing login1, seat, manager, or greeter providers. Verify
that `/sbin/init` still resolves to the correct init; on Artix s6 it must resolve
to `/usr/bin/s6-init`. Keep your recovery TTY available, then reboot using your
normal Artix reboot command. Verify a fresh login, graphics/input and logout
again after boot. A D-Bus ownership check alone doesn't verify hardware or
suspend behavior.

## 4. Enable user D-Bus and optional PipeWire

The packages do not enable the user bus in a fresh setup. After logging in,
enable it as your user, without `sudo`.

**s6 user manager:**

```sh
s6 --user repo sync
s6 --user set enable dbus
s6 --user apply
```

**dinit user manager:**

```sh
dinitctl --user enable dbus
```

These commands start the bus and keep it enabled for future logins. Verify it:

```sh
dbus-send --bus="unix:path=${XDG_RUNTIME_DIR:?}/bus" --print-reply \
  --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.ListNames
```

Existing user boot sets are not changed. If an older dinit `boot` file includes
`/usr/lib/dinit.d/user/boot.d`, remove that line to stop using package-provided
boot links. Don't launch a second session bus if you want the desktop to share
this one.

If you selected PipeWire in the installer, enable it as your user. The audio
services pull in D-Bus as a dependency:

**s6 user manager:**

```sh
s6 --user set enable -p pipewire-user
s6 --user apply
```

**dinit user manager:** The installer uses Artix's stock PipeWire services.

```sh
dinitctl --user enable pipewire-pulse
dinitctl --user enable wireplumber
```

The user bus and the system bus are separate. Clients that support the standard
socket can find the user bus at `$XDG_RUNTIME_DIR/bus` without a
`DBUS_SESSION_BUS_ADDRESS` export.

## Uninstall and restore stock elogind

This restores stock Artix login1 services, not the exact pre-install machine.
It removes packages on your saved list. It does not restore seatd or greetd,
remove desktop packages that were already installed, or undo unrelated site
configuration.

1. Keep a recovery TTY open, log out of SGLogin desktops, and disable the PAM
   hook **before removing sessiond**:

   ```sh
   sudo ./artix-install/pam.sh disable
   ./artix-install/pam.sh status
   ```

2. Stop and disable the SGLogin system services you enabled, with the greeter
   and login1 consumers first. On s6, remove `greetd-seat0`, `logind`,
   `logind-compat`, `sessiond`, and the three seat daemons from the boot set
   if selected, check it, then apply. On dinit, disable `greetd-seat0` and
   `logind`, and any separately enabled SGLogin daemon. Stop greetd and login1
   consumers before the seat/session daemons, checking for
   any remaining `logind-compat` process. Disable the `logind` target even if
   it is already stopped; stock `elogind-dinit` owns its own boot link.
   Temporarily disable other services that depend on the outgoing stack if
   required. Don't disable the system D-Bus or core init services.
3. Run the uninstaller as your regular user, passing the saved file as its only
   argument:

   ```sh
   ./artix-install/uninstall.sh ./artix-install/sglogin-packages-list
   ```

   Review the stock replacement and removal prompts. The script replaces
   SGLogin's login1 packages with `elogind` and `elogind-s6` or `elogind-dinit`
   (pacman pulls in `libelogind`). On an s6 system it also swaps
   `sglogin-s6-frontend` back to stock `s6-frontend` if needed. It then removes
   packages still installed from the list and **keeps the file**. For manual
   removal, use the same order: restore the stock packages first, then pass the
   still-installed names to `pacman -R`. If an existing desktop still needs
   the libseat being removed, pacman will block removal. Resolve that dependency
   yourself before retrying; the script won't force it or install seatd.
4. On s6, run `sudo s6 repo sync`, `sudo s6 set enable -p logind`,
   `sudo s6 set check`, and `sudo s6 apply`. On dinit, stock `elogind-dinit`
   supplies the `logind` boot link; verify it is present. Restore the startup
   settings of services you still want, verify `/sbin/init`, then reboot and
   verify stock login1 and a fresh console login. Configure a stock greeter
   separately if you want one.

User-local service definitions, `.pacsave` files and other manual changes may
remain. Review and remove only your SGLogin-specific changes; do not manually
sweep `/run` or `/sys/fs/cgroup`.
