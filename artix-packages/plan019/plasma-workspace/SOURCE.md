# Recipe provenance

Adapted from https://gitea.artixlinux.org/packages/plasma-workspace.git at
`6a4d9a59d76a78737d7e84b8dd6773ea8ff4bc5b`. Original packaging notices and
`recipe-upstream.LICENSE` are retained; native additions are GPL-3.0-only.

The source is the operator-owned fork, selected by an explicit full published
commit. No working-tree/sibling override, moving branch or invented release pin
is used. Final fork revisions are deliberately required, not guessed. The KWin
fork cohort must already contain the two Artix fixes recorded in the release
cohort; this recipe does not apply them twice. Build success is not deployment
or physical desktop acceptance.
