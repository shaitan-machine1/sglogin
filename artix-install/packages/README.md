# SGLogin packages for Artix

These recipes build independently installable session and seat components and a
scoped login1 compatibility profile. Use stock Artix polkit, NetworkManager and
UPower. Use stock Niri with the maintained C libseat and stock Noctalia with
stock Artix `sdbus-cpp` and explicit power commands. The client library matches
the Artix libelogind 257.16 ABI; KDE and the full login1 daemon API are not covered.

Build and fixture results do not authorize changes on an installed target.
This profile keeps stock Artix polkit and its unmodified
`/etc/polkit-1/rules.d/99-artix.rules`. That rule grants the ordinary login1
poweroff, reboot and suspend actions independently of session activity. SGLogin
ships no duplicate rule; inhibitor checks and separate polkit actions still apply.

For installation, service commands, and rollback, see the [Artix installation guide](../README.md).

## Packages

| Recipe | Outputs |
| --- | --- |
| `sessiond` | Session daemon, SDK, PAM modules and sessiond PAM includes |
| `multiseatd` | `seat-contextd`, `seat-deviced`, `seat-powerd`; one process per daemon, not per seat |
| `libseat` | Maintained C libseat with the seat-contextd backend; no seatd daemon |
| `greetd` | `greetd-multiseatd`, based on upstream greetd with native context integration |
| `logind-compat` | Scoped login1 daemon, power-only `loginctl`, and the Artix-compatible SDK and NSS module in one package |
| `s6/system-services` | `sessiond-s6`, `seat-contextd-s6`, `seat-deviced-s6`, `seat-powerd-s6`, `logind-compat-s6`, and optional `greetd-seat0-s6` and `greetd-seat1-s6` |
| `s6/user/service-manager` | `s6-user-service-manager` |
| `s6/user/services/{dbus,pipewire}` | `dbus-s6-user`, `pipewire-s6-user` (PipeWire, PulseAudio compatibility and WirePlumber) |
| `s6/frontend` | `sglogin-s6-frontend`, a drop-in package with the user configuration patch |
| `dinit/system-services` | `sessiond-dinit`, `seat-contextd-dinit`, `seat-deviced-dinit`, `seat-powerd-dinit`, `logind-compat-dinit`, and optional `greetd-seat0-dinit` and `greetd-seat1-dinit` |
| `dinit/user/service-manager` | `dinit-user-service-manager`; pair with stock Artix `dbus-dinit-user` and optional stock audio services |

Build the three `multiseatd` outputs from the same recipe revision. The
FD-backed `OpenService` API and the provider control protocol changed together.
Use the pinned greetd and libseat revisions from this cohort and build libseat
against the matching context SDK. See the [seat service provider contract][provider]
and [greeter seat contract][greeter] for FD ownership and cleanup.

[provider]: https://github.com/shaitan-machine1/multiseatd/blob/master/docs/seat-service-provider-contract.md
[greeter]: https://github.com/shaitan-machine1/multiseatd/blob/master/docs/greeter-seat-contract.md

This profile does not ship the retired `loginctl`, `sglogin-polkit`,
`lib-sglogin`, `init-logind-none`, or `sglogin-sdbus-cpp` recipes. The scoped
compat package owns `/usr/bin/loginctl`, `logind-compat-s6` supplies the
`logind` bundle membership, and stock Artix polkit needs no SGLogin patch.
Do not run the old per-seat multiseatd processes or stock elogind alongside
this profile. `logind-compat` requires `sessiond`, `seat-contextd`, and
`seat-powerd`. It provides `libelogind`, `libelogind.so=0-64`, and
`liblogind=257.16`, with matching headers, linker name, pkg-config file and
upstream NSS module. It does not provide `libsystemd.so.0` or the stock
elogind daemon. Its `elogind` package provide meets stock Artix
NetworkManager's dependency on login1; it does not imply a full daemon API.
Stock Artix `sdbus-cpp` and the base-system clients bind directly to the
hybrid `libelogind.so.0`; no replacement transport is needed. Installing the
NSS file does not enable it in `nsswitch.conf`. Keep Artix `base` installed.

## System startup

Install the system service packages for the active init, not both sets. Choose
exactly one `user-service-manager` provider for sessiond. It can be chosen
independently of the system init; see [s6](s6/user/service-manager/README.md)
and [dinit](dinit/user/service-manager/README.md) for user service setup.
The s6 user manager requires s6-rc 0.8.0.2 or newer. Build the patched frontend
against the same s6-rc ABI used on the target.

### s6

SGLogin service names have no `-srv` suffix and the recipes ship no dedicated
`-log` services. Stock Artix dependency names are unchanged.

After infrastructure readiness, both greetd services wait for `seat-contextd`.
`logind-compat` waits for `sessiond`, `seat-contextd`, and `seat-powerd`
readiness. `seat-powerd` notifies s6 after it initializes and owns both native
power D-Bus names; a listening control socket alone is insufficient. This
prevents login1 from appearing before stock NetworkManager can acquire its
sleep-delay inhibitor. There is no order between greetd and compatd. Start
`seat-deviced` and `seat-powerd` concurrently, without a prerequisite on
`seat-contextd`: their packages own its socket manifests and its readiness
checks wait for them to listen. Enable the service for every installed manifest.
Those socket probes do not perform a device or power action.

The compatibility service package adds a `logind-seat-marker` oneshot after
D-Bus and the runtime tmpfs, but before sessiond (and therefore before its
first public seated session). Stock NetworkManager still waits for the
`logind` bundle and compatd readiness. The marker `/run/systemd/seats`
enables stock D-Bus's `at_console` lookup: it reads recorded seats for the
requested UID locally, without sessiond or seat-contextd IPC or foreground
activity checks. It applies on connection policy creation/reload, not per
message. Early connections can retain their pre-marker policy until reloaded
or reconnected. Session enumeration, PAM counting, credential snapshots and
automatic user-bus selection also read local facts. No systemd session
database or `/run/systemd/system` marker is created. UPower
uses its stock root D-Bus activation and installed policy; do not add an
unrestricted override rule. If Noctalia starts before login1 owns its name,
it may miss lock/sleep integration until the shell is started again.

### dinit

Enable `logind` for the complete compatibility profile and enable the desired
`greetd-seat0` and/or `greetd-seat1` service. The two greeters pull in
`seat-deviced`, but if it is installed and no greeter is enabled, enable
`seat-deviced` separately: `seat-contextd` waits for every installed provider
socket. `logind` pulls in the ready compatd and its native prerequisites.
The compat service package also adds the seat marker as a dependency of
`sessiond`; `sessiond-dinit` works without the marker in a native-only setup.
The processes log to dinit's buffers (`dinitctl catlog SERVICE`).

Leave the stock `NetworkManager` service unmodified. It has no startup
ordering against `logind` on dinit; NetworkManager watches the login1 D-Bus
name and requests its inhibitor when the name becomes available. Do not
install stock `elogind-dinit` alongside `logind-compat-dinit`.

### Both profiles

The supplied greetd PAM stacks reach Artix's `system-login` stack, as do
stock console and PAM-enabled SSH logins. Use `artix-install/pam.sh` to add one
central `sessiond-session` include before session `pam_env`; do not add
entrypoint-specific copies. PAM core opens locally, but optional runtime readiness can
fail if a login races sessiond startup. Reserve VTs 7–11 for seat-contextd and
leave a separate recovery VT/SSH path. These are target configuration choices,
not effects of running a package build. The profile doesn't ship a udev rule
for VT modes or a Weston desktop entry. A manually installed VT rule is
not removed by upgrading the packages.

Configure Noctalia without the default uncoordinated fallbacks:

```toml
[shell.session.power]
suspend = "loginctl suspend"
reboot = "loginctl reboot"
shutdown = "loginctl poweroff"
```

## Build validation

Build as a normal user with Artix packaging tools and installed build inputs:

```sh
makepkg --cleanbuild
```

For build-only validation, use disposable recipe and SDK stages, not host
package installation. `makepkg --cleanbuild --nodeps` can use already available
build dependencies. Build `multiseatd` to stage `seat-contextd`'s SDK before
building `libseat` (or use its installed SDK). For an explicitly extracted SDK,
use a temporary `lib-seat-context.pc` with `libdir` and `includedir` set to
the extracted `usr/lib` and `usr/include`, and expose just that file on
`PKG_CONFIG_PATH`. Set `LD_LIBRARY_PATH` to the SDK's staged `usr/lib` for
the Meson tests. Do not set a global pkg-config sysroot if unrelated
dependencies are on the build host. For example, with the archive and a new
empty staging directory supplied explicitly:

```sh
bsdtar -xf "$SEAT_CONTEXTD_PACKAGE" -C "$SDK_STAGE"
mkdir -p "$SDK_STAGE/pc"
awk -v dir="$SDK_STAGE/usr" '
  /^libdir=/ { $0 = "libdir=" dir "/lib" }
  /^includedir=/ { $0 = "includedir=" dir "/include" }
  { print }
' "$SDK_STAGE/usr/lib/pkgconfig/lib-seat-context.pc" > "$SDK_STAGE/pc/lib-seat-context.pc"
# Run from the libseat recipe stage:
PKG_CONFIG_PATH="$SDK_STAGE/pc" LD_LIBRARY_PATH="$SDK_STAGE/usr/lib" \
  makepkg --cleanbuild --nodeps
```

If a pinned source commit has not been published yet, point Git at a local,
explicitly supplied checkout for that build, e.g. with `GIT_CONFIG_COUNT=1`,
`GIT_CONFIG_KEY_0="url.file://$SOURCE_CHECKOUT.insteadOf"`, and
`GIT_CONFIG_VALUE_0` set to the exact HTTPS repository URL in the recipe. Use
fresh build stages when changing this redirection.

Run the mocked installer/rollback test and the pinned system graph tests
from `artix-install/packages` as a regular user:

```sh
tests/check-install-scripts.sh
tests/check-s6-graph.sh "$HOME/.cache/sglogin-artix-fixtures"
SGLOGIN_ROOT_RUNNER=sudo tests/check-dinit-graph.sh "$HOME/.cache/sglogin-artix-fixtures"
```

The graph tests verify and extract pinned Artix service archives and build only
the respective SGLogin service recipe. They don't install packages or start the
system service graph. After populating the archive cache, run the isolated user
manager tests with bubblewrap:

```sh
SGLOGIN_ROOT_RUNNER=sudo tests/check-s6-user.sh "$HOME/.cache/sglogin-artix-fixtures"
SGLOGIN_ROOT_RUNNER=sudo tests/check-dinit-user.sh "$HOME/.cache/sglogin-artix-fixtures"
```

Exit 77 indicates missing prerequisites, not a pass. The `logind-compat`
repository documents separate private-bus and
nested-Wayland fixtures accepting uninstalled package artifacts, including
stock D-Bus policy, PAM/SSH/PTY login, polkit, NetworkManager, UPower and
Niri/Noctalia with stock `sdbus-cpp`. Its zram fixture uses a diskless guest.
Build and nested output success are not physical login or hardware acceptance.

For redistributing the SDK binary, retain the exact package recipe and supply
the matching corresponding-source archive. After `makepkg --cleanbuild`, run
`logind-compat/collect-source.sh /absolute/makepkg/src /absolute/new-source.tar.zst`
as the build user. The archive carries the pinned elogind tag, hybrid source
and patches, vendored Rust crates, recipe, and offline rebuild instructions.
Keep the unmodified NSS and public SDK header notices with the distribution.

Before any target-specific cutover, inspect the complete archive closure with
`pacman -U --print` and verify the archive signatures and pins. The optional
`tests/check-package-plan.c` helper checks dependencies and package conflicts
against the target's inventory without locking the database or committing an
operation. Compile it with:

```sh
cc -Wall -Wextra -Werror tests/check-package-plan.c -lalpm -o /absolute/scratch/check-package-plan
```

Pass the complete set of absolute archive paths and repeat `--remove NAME`
for each installed package the reviewed transaction will replace. On a
stock setup with `init-logind-none` and stand-alone `loginctl`, that may mean
`libelogind`, `init-logind-none`, and `loginctl`. Never remove `base`. This is
not a file-conflict test or authority to install packages, change live
services, or reboot.
