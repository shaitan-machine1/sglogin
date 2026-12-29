# SPDX-License-Identifier: GPL-3.0-only
# Sourced by the Artix installer and uninstaller. Do not infer PID 1 from
# installed packages: Dinit may be present just as a user service manager.
detect_system_init() {
    local wrapper pid1_exe
    IFS= read -r pid1 < /proc/1/comm || fail 'Could not read the running init from /proc/1/comm.'
    case $pid1 in
        s6-svscan) init=s6 ;;
        dinit) init=dinit ;;
        openrc-init|init)
            # OpenRC's process can be named init when booted via /sbin/init.
            [[ -s /run/openrc/softlevel ]] || fail "PID 1 is $pid1, but OpenRC is not managing a live runlevel."
            if pid1_exe=$(readlink -f -- /proc/1/exe 2>/dev/null); then
                [[ $pid1_exe == /usr/bin/openrc-init ]] || fail "Unexpected executable for OpenRC PID 1: $pid1_exe."
            fi
            init=openrc ;;
        *) fail "Unsupported PID 1: $pid1. Run this on a booted Artix s6, Dinit, or OpenRC target." ;;
    esac
    wrapper=$(readlink -f -- /sbin/init) || fail 'Could not resolve /sbin/init.'
    [[ $wrapper == "/usr/bin/$init-init" && -x $wrapper ]] ||
        fail "/sbin/init does not resolve to the expected executable /usr/bin/$init-init; no packages were changed."
}
