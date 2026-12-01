# Recipe provenance

Adapted from https://gitea.artixlinux.org/packages/kwin.git at
`c40617db0dd70cce99a43779d701a783399e9d12`. Original packaging notices and
`recipe-upstream.LICENSE` are retained; native additions are GPL-3.0-only.

The source is the operator-owned fork, selected by an explicit full published
commit. No working-tree/sibling override, moving branch or invented release pin
is used. Final fork revisions are deliberately required, not guessed. The KWin
fork cohort must already contain the two Artix fixes recorded in the release
cohort; this recipe does not apply them twice. Build success is not deployment
or physical desktop acceptance.
