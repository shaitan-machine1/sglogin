# SGLogin packages for Artix/s6

These recipes build independently installable session and seat components and a
scoped login1 compatibility profile. Use stock Artix polkit, NetworkManager and
UPower. Use upstream Niri with the maintained C libseat and upstream Noctalia
with explicit power commands. KDE and the full elogind API are not covered.

The packages are build- and fixture-tested, not approved for installed cutover.
Artix polkit's shipped `/etc/polkit-1/rules.d/99-artix.rules` grants ordinary
login1 poweroff, reboot and suspend independently of session activity. The
compatibility service respects configured polkit policy; the rule needs a
site policy decision before using this profile with foreground-only defaults.

## Packages

| Recipe | Outputs |
| --- | --- |
| `sessiond` | Session daemon, SDK, PAM modules and sessiond PAM includes |
| `s6-services` | `sessiond-s6` |
| `multiseatd` | `seat-contextd`, `seat-deviced`, `seat-powerd`; one process per daemon, not per seat |
| `seat-services` | `seat-contextd-s6`, `seat-deviced-s6`, `seat-powerd-s6`; optional `greetd-seat0-s6` and `greetd-seat1-s6` |
| `libseat` | Maintained C libseat with the seat-contextd backend; no seatd daemon |
| `greetd` | `greetd-multiseatd`, based on upstream greetd with native context integration |
| `logind-compat` | `logind-compat`, the power-only `loginctl`, and the separate `logind-compat-libelogind` output |
| `logind-compat-s6` | `logind` bundle membership and readiness service; provides `init-logind`, `init-elogind`, and `logind-s6` |
| `sdbus-cpp` | `sglogin-sdbus-cpp`, upstream sdbus-c++ built with private sd-bus for Artix Noctalia; select it instead of stock `sdbus-cpp` |
| `s6-user-service-manager`, `dbus-s6-user`, `pipewire-s6-user`, `s6-frontend` | Existing independently selected user-service integration |
| `weston-desktop-entry` | Optional managed Weston launcher entry |

Retired source recipes: native `loginctl`, `sglogin-polkit`, `lib-sglogin`, and
`init-logind-none`. Do not run the old per-seat multiseatd processes or stock
elogind alongside this profile. Stock polkit remains and the compatibility SDK
only claims the libelogind capability of the supported cohort; it does not
replace `libsystemd`. Stock Artix `sdbus-cpp` also imports ordinary `sd_bus_*`
and `sd_event_*` from `libelogind.so.0`; it cannot load against the partial SDK.
Use the packaged build of unmodified sdbus-c++ with a private static sd-bus
implementation. It installs no systemd library, daemon or service and exports
no `sd_*` symbols into Noctalia's loader namespace. Keep Artix `base` installed.

## Startup

After infrastructure readiness, both greetd services wait for `seat-contextd`.
`logind-compat` waits for `sessiond` and `seat-contextd`. There is no order
between greetd and compatd. Start `seat-deviced` and `seat-powerd` concurrently,
without a prerequisite on `seat-contextd`: their packages own its socket
manifests and its readiness checks wait for them to listen. Enable the service
for every installed manifest. A provider may take a little longer to process
its first request; the socket probe does not perform a device or power action.

The compat service creates/verifies `/run/systemd/seats` before it notifies s6.
Stock NetworkManager waits for the `logind` bundle, which includes that service.
No systemd session database or `/run/systemd/system` marker is created. UPower
uses its stock root D-Bus activation and installed policy; do not add an
unrestricted override rule. If Noctalia starts before login1 owns its name,
it may miss lock/sleep integration until the shell is started again.

The supplied greetd PAM stacks explicitly include `sessiond-session`, before
Artix's ordinary session stack. For other selected entrypoints, arrange that
include explicitly, before session `pam_env`, and do not duplicate it through
a shared include. PAM core opens locally, but optional runtime readiness can
fail if a login races sessiond startup. Reserve VTs 7–11 for seat-contextd and
leave a separate recovery VT/SSH path. These are target configuration choices,
not effects of running a package build.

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

Run the pinned s6 graph test from `artix-packages` as a regular user:

```sh
tests/check-s6-graph.sh "$HOME/.cache/sglogin-artix-fixtures"
```

This verifies and extracts pinned Artix service archives, builds only the SGLogin
s6 recipes, and tests the compiled graph. It starts no services and installs
nothing. The `logind-compat` repository documents separate private-bus and
nested-Wayland fixtures accepting uninstalled package artifacts. Build and
nested output success are not physical login or hardware acceptance.
