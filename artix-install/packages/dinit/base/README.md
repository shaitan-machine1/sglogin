# Session-capable Artix Dinit

This recipe preserves the stable Artix `dinit-base` / `dinit` split. Desktop
sessions need `dinit-base` with the `dinit-session-scope=1` capability; they
do not need the init package or a change to `/sbin/init`.

The baseline is stable Artix `0.23.0-1`, [recipe revision `338387c`][artix],
with no patches to Dinit source. It builds upstream `v0.23.0` (`1da9c8f`),
uses Artix's `dinit-init` wrapper and upgrade notice, and obtains package hooks
from Artix `alpm-hooks` `3.2` (`8ff7143`). The pinned source commit in
`PKGBUILD` is published on the operator fork's `master` and adds `--session`
and the exit hook. The base package still contains
the manager, client, checker and monitor; the init package contains shutdown
commands, the wrapper and hooks. The installed source notices record the
GPL-3.0-only derivative and upstream Apache-2.0 material.

`dinitctl --session` targets `$SESSION_RUNTIME_DIR/dinitctl`,
`dinitctl --user` targets the per-user manager, and a bare `dinitctl` targets
the system manager, even for an unprivileged caller. Existing intentional
system/user socket overrides still apply outside `--session`.

[artix]: https://gitea.artixlinux.org/packages/dinit/src/commit/338387c477b98fb759f718adfefed497ea29452d
