# SPDX-License-Identifier: GPL-3.0-only
# Sourced by the SGLogin openrc-run services.
supervisor=supervise-daemon
respawn_delay=1
respawn_max=3
respawn_period=60
retry=TERM/10/KILL/2
# Logging must not break the daemon's output pipe on systems without syslog.
output_logger="/usr/bin/logger --socket-errors=off -t ${RC_SVCNAME}"
error_logger="$output_logger"

start_pre() {
    if [ "${require_cgroup2:-no}" = yes ] &&
       [ "$(stat -f -c %T /sys/fs/cgroup 2>/dev/null)" != cgroup2fs ]; then
        eerror 'Sessiond requires unified cgroup v2 at /sys/fs/cgroup.'
        return 1
    fi
    # Artix's stock dbus service can be marked started before it can answer.
    [ -n "${ready_name:-}" ] || return 0
    if ! timeout -k 1 10 /usr/lib/sglogin/openrc-wait-dbus; then
        eerror 'The system D-Bus did not become ready.'
        return 1
    fi
}

start_post() {
    [ -n "${ready_name:-}" ] || return 0
    # OpenRC 0.64.4 supervise-daemon's notify FD works for the first
    # child but is closed on respawn. Check the child's API instead.
    if ! timeout -k 1 "$ready_timeout" /usr/lib/sglogin/openrc-wait-dbus "$ready_name" "$ready_path"; then
        eerror "${RC_SVCNAME} did not become ready on the system bus."
        supervise_stop || eerror "Could not stop the failed ${RC_SVCNAME} supervisor."
        return 1
    fi
}
