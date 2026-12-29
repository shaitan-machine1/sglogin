# SGLogin packages for Artix

These recipes build independently installable session and seat components and a
scoped login1 compatibility profile. Use stock Artix polkit, NetworkManager and
UPower. The existing daemon-based profile can use stock Niri and Noctalia
with the maintained C libseat. The separate [DESC Dinit desktop entries](desc/README.md)
use pinned Niri and Plasma forks, Sessiond’s login runtime and the
session-capable Dinit build. They do not require changing system init. The
client library matches the Artix libelogind 257.16 ABI. The login1 daemon API
is scoped; the new entries do not establish full Plasma or logind parity.

Build and fixture results do not authorize changes on an installed target.
This profile keeps stock Artix polkit and its unmodified
`/etc/polkit-1/rules.d/99-artix.rules`. That rule grants the ordinary login1
poweroff, reboot and suspend actions independently of session activity. SGLogin
ships no duplicate rule; inhibitor checks and separate polkit actions still apply.

For installation, service commands, and rollback, see the [Artix installation guide](../README.md).

## Packages

| Recipe | Outputs |
| --- | --- |
| `sessiond` | Local SDK, single PAM module, shared-resource daemon and `sessionctl` recovery |
| `multiseatd` | `seat-contextd`, `seat-deviced`, `seat-powerd`; one process per daemon, not per seat |
| `libseat` | Maintained C libseat with the seat-contextd backend; no seatd daemon |
| `greetd` | `greetd-multiseatd`, based on upstream greetd with native context integration |
| `logind-compat` | Scoped login1 daemon, `loginctl` (power and locking), and the Artix-compatible SDK and NSS module |
| `s6/system-services` | `sglogin-seat-group-s6`, `sessiond-s6`, `seat-contextd-s6`, `seat-deviced-s6`, `seat-powerd-s6`, `logind-compat-s6`, and optional `greetd-seat0-s6` and `greetd-seat1-s6` |
| `dinit/base` | `dinit-session-scope` (session-capable manager and client; provides `dinit-base`); `dinit` (optional init-specific binaries and hooks) |
| `dinit/system-services` | `sglogin-seat-group-dinit`, `sessiond-dinit`, `seat-contextd-dinit`, `seat-deviced-dinit`, `seat-powerd-dinit`, `logind-compat-dinit`, and optional `greetd-seat0-dinit` and `greetd-seat1-dinit` |
| `openrc/system-services` | `sglogin-openrc-common`, `sglogin-seat-group-openrc`, `sessiond-openrc`, `seat-contextd-openrc`, `seat-deviced-openrc`, `seat-powerd-openrc`, `logind-compat-openrc`, and optional `greetd-seat0-openrc` and `greetd-seat1-openrc` |
| `dinit/user/service-manager` | `dinit-user-service-manager`; pair with stock Artix `dbus-dinit-user` and optional stock audio services |
| `niri`, `kwin`, `plasma-workspace` | Pinned `niri-sglogin`, `kwin-sglogin`, and `plasma-workspace-sglogin` builds; ordinary launches and opt-in supervised modes |
| `noctalia` | Stable Artix recipe pinned to the fork with IPC beside the Wayland socket; retains the ordinary `noctalia` package and CLI |
| `desc` | `desc`, `desc-dinit`, `niri-desc`, `plasma-desc`, and independently installable `noctalia-desc-dinit` and `pipewire-desc-dinit` |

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
this profile. `logind-compat` requires `seat-contextd` and `seat-powerd`.
It reads Sessiond’s local scope inventory without requiring or starting the
Sessiond daemon. It provides `logind`, `libelogind`,
`libelogind.so=0-64`, and
`liblogind=257.16`, with matching headers, linker name, pkg-config file and
upstream NSS module. It does not provide `libsystemd.so.0` or the stock
elogind daemon. Its `elogind` package provide meets stock Artix
NetworkManager's dependency on login1; it does not imply a full daemon API.
Stock Artix `sdbus-cpp` and the base-system clients bind directly to the
hybrid `libelogind.so.0`; no replacement transport is needed. Installing the
NSS file does not enable it in `nsswitch.conf`. Keep Artix `base` installed.

## System startup

Install only the system service packages for the active init, and use
[dinit-user-service-manager](dinit/user/service-manager/README.md) with any of
the supported system inits. Enable `sessiond` separately. On s6, keep the stock Artix
`s6-frontend` for system administration. The core installer does not install
optional user services.

### s6

SGLogin service names have no `-srv` suffix and the recipes ship no dedicated
`-log` services. Stock Artix dependency names are unchanged.

Stock NetworkManager waits for the `logind` bundle and compatd readiness.
`seat-contextd` requires the `seat-service-providers` bundle, whose membership
is installed by the provider service packages. Bundles with no providers are
valid. Package changes require a repository sync and a new compiled set.

The daemon creates `/run/systemd/seats` on every start before claiming login1
and notifying init, not necessarily before the first seated session. The marker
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
`greetd-seat0` and/or `greetd-seat1` service. `seat-contextd` requires
`seat-service-providers.target`, with `depends-on.d` entries owned by its
provider service packages. After a package changes membership, a loaded target
must be reloaded or the new graph loaded at boot. `logind` pulls in the ready
compatd and its native prerequisites. The processes log to dinit's buffers
(`dinitctl catlog SERVICE`).

Leave the stock `NetworkManager` service unmodified. It has no startup
ordering against `logind` on dinit; NetworkManager watches the login1 D-Bus
name and requests its inhibitor when the name becomes available. Do not
install stock `elogind-dinit` alongside `logind-compat-dinit`.

### OpenRC

The packages install services under `/etc/init.d` without adding them to a
runlevel. Enable `sessiond`, `logind-compat`, and the desired `greetd-seat0`
and/or `greetd-seat1` explicitly. `logind-compat` provides OpenRC's virtual
`logind` for stock NetworkManager; leave its script unchanged. Do not install
stock `elogind-openrc` or `seatd-openrc` alongside `logind-compat-openrc`.
Use Artix's stock `dbus`, `udev`, `localmount`, and `cgroups` services, with
unified cgroup v2 at `/sys/fs/cgroup` for Sessiond.

`seat-service-providers` declares a `need` for each installed provider member
registered under `/etc/sglogin/openrc/seat-service-providers.d`. The empty
group is valid; it does not check provider sockets. After changing provider
packages on a running OpenRC system, refresh its dependency cache with
`rc-update -u` before starting the stopped seat stack. The
four D-Bus daemons are marked started only after their **supervised child**
answers a bounded introspection call. There is no `notify=fd:3` on these
services because OpenRC 0.64.4 closes the notification pipe before an
automatic respawn. `seat-deviced` has no additional readiness check. Daemon
output is sent to syslog when one is running, tagged by the service name.

### All profiles

Installed `seat-deviced` and `seat-powerd` are independent prerequisites of
`seat-contextd`. The group waits for the providers' init startup conditions,
not socket probes. `seat-powerd` is ready after initializing and owning
`org.SGLogin.SeatPowerd`; `seat-deviced` doesn't notify socket readiness. `seat-contextd` opens control sockets on demand. A manifest can
exist independently of a provider's init package.

Each greeter depends directly only on `seat-contextd`. The `logind-compat`
service depends on ready `seat-contextd` and `seat-powerd`; it has no ordering
relative to greetd or sessiond. The marker is not a separate service or
sessiond prerequisite. Use the seat-powerd and logind-compat package versions
from the same update: the native inhibitor list changed, but login1 did not.

The supplied greetd PAM stacks reach Artix's `system-login` stack, as do
stock console and PAM-enabled SSH logins. `artix-install/pam.sh enable` takes
no profile; it adds the central `session include sessiond-session` before
session `pam_env`. Do not add entrypoint-specific copies. Installing a
package does not change the PAM selection. An intact managed block that
still includes `neosession-session` is changed only by explicit, confirmed
`pam.sh update`; an already-correct entry is a no-op. The older installer
and installation guide are not cutover instructions for this cohort.

Before cutover, verify that the effective `/etc/pam.d/sessiond-session`
loads `session required pam_sessiond.so`, not the old split modules; check
any package-provided `.pacnew` separately. Verify `/etc/pam.d/sessiond-user`
still selects the private non-recursive manager stack and remove the obsolete
`runtime_parent` setting from `/etc/sessiond.conf` before starting the new
daemon. These files can retain old contents on upgrade. No running login
is migrated. Sessiond alone must own `/run/user/<uid>`; do not run another
runtime manager there. PAM opens the login locally; a daemon outage or
optional shared runtime failure leaves `XDG_RUNTIME_DIR` unset.

Root can use `sessionctl reconcile-sessions` for abandoned login scopes and
login runtimes without a bus. `sessionctl cleanup-user-runtime UID` asks the
running daemon to retry normal shared runtime cleanup; it requires no ready
login or linger and drains the manager first. Neither command sweeps X11.

Reserve VTs 7–11 for seat-contextd and
leave a separate recovery VT/SSH path. These are target configuration choices,
not effects of running a package build. The profile doesn't ship a udev rule
for VT modes or a Weston desktop entry. A manually installed VT rule is
not removed by upgrading the packages.

In the stock Niri login, configure Noctalia without the default uncoordinated
fallbacks. The separate supervised Niri entry uses login1 power requests and
Niri’s committed quit helper. Its optional Noctalia service requires the
session-runtime-capable build in this package set:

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
SGLOGIN_ROOT_RUNNER=sudo tests/check-openrc-graph.sh "$HOME/.cache/sglogin-artix-fixtures"
```

The graph tests verify and extract pinned Artix service archives, build only
the respective SGLogin service recipe, and test ordering under disposable
supervisors with stub commands. They use bubblewrap for namespace isolation;
they don't install packages or start any stock service. The OpenRC test also
needs a C compiler and libdbus development files for its private-bus stubs.
It checks optional provider membership, readiness, supervision after a crash,
reverse stop ordering, and stock NetworkManager's virtual `logind` dependency.
After populating the archive cache, run the isolated Dinit user-manager test
with bubblewrap:

```sh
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
The unmodified upstream source in the archive retains its licenses. The hybrid
library, separate NSS module, and public SDK headers build from the converted
copy and are distributed under `GPL-3.0-only`. Keep the GPL text and applicable
third-party notices with the distribution.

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
