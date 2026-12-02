# Artix/s6 integration

See [the Artix package guide](artix-packages/README.md) for the package outputs,
build commands, PAM setup and sample Noctalia configuration. The supported
profile uses upstream Niri and Noctalia, maintained C libseat for devices, and
stock Artix polkit, NetworkManager and UPower. It does not require systemd or
a second logind provider.

## Plan the target configuration

- Keep Artix `base`. The compat daemon, library and s6 outputs take over the
  `elogind`, `libelogind`, and `init-logind`/`logind-s6` package roles for the
  selected cohort. Do not mix stock elogind or the retired SGLogin packages
  with the new profile. Sanity-check the whole package transaction first.
- Use one all-seat `seat-contextd`, `seat-deviced`, and `seat-powerd`. Enable
  services for both installed provider manifests before starting a graph that
  includes `seat-contextd`. Do not start old per-seat multiseatd instances.
- The packaged seat0 service reserves VTs 7–11. Preserve a disjoint recovery
  terminal and SSH access. Verify the target's getty policy and that `/sbin/init`
  resolves to `/usr/bin/s6-init` before any authorized reboot.
- Use the packaged greetd PAM includes. For another login entrypoint add
  `session include sessiond-session` explicitly (once, before session `pam_env`).
  The new `loginctl` has no PAM or seat administration commands.
- `logind-compat-s6` adds its service to Artix's `logind` bundle, which stock
  NetworkManager already waits on. Greetd is not ordered behind that bundle.

Treat package validation, installation and live machine acceptance as separate
steps. In particular, do not infer successful physical login, graphics/input,
lock-before-suspend, or machine shutdown from builds or recording fixtures.
