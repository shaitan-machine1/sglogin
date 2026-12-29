#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Executed only inside check-openrc-graph.sh's disposable PID/mount namespace.
set -euo pipefail
[[ $$ != 1 && $(ps -p 1 -o comm=) == bwrap && ! -e /sys/fs/cgroup && ! -e /run/openrc ]] || exit 2
trap 'echo "OpenRC fixture failed at line $LINENO ($1)" >&2; grep . /run/events >&2 || :; [[ ! -f /run/dbus-errors ]] || tail -10 /run/dbus-errors >&2' ERR
scenario=$1
mkdir -p /run/openrc /run/dbus /run/lock
printf 'default\n' > /run/openrc/softlevel
printf 'rc_sys="prefix"\nrc_logger="NO"\nrc_parallel="YES"\n' > /etc/rc.conf
printf '%032x\n' 1 > /etc/machine-id
printf 'root:x:0:0:root:/root:/bin/sh\n' > /etc/passwd
printf 'root:x:0:\n' > /etc/group
printf 'passwd: files\ngroup: files\n' > /etc/nsswitch.conf
: > /etc/fstab
: > /run/events

# Only the private bus and SGLogin stubs are actually started.
for svc in cgroups localmount udev; do
    printf '%s\n' '#!/usr/bin/openrc-run' 'start() { :; }' 'stop() { :; }' > "/etc/init.d/$svc"
done
cat > /etc/init.d/dbus <<'EOF'
#!/usr/bin/openrc-run
supervisor=supervise-daemon
command=/fixture/start-bus
error_log=/run/dbus-errors
depend() { need localmount; }
EOF
cat > /fixture/start-bus <<'EOF'
#!/bin/sh
sleep .5
exec /usr/bin/dbus-daemon --nofork --config-file=/fixture/dbus.conf
EOF
cat > /fixture/dbus.conf <<'EOF'
<busconfig>
  <type>system</type>
  <listen>unix:path=/run/dbus/system_bus_socket</listen>
  <policy context="default">
    <allow user="*"/>
    <allow send_destination="*"/>
    <allow receive_sender="*"/>
    <allow own="*"/>
  </policy>
</busconfig>
EOF
chmod +x /etc/init.d/{cgroups,localmount,udev,dbus} /fixture/start-bus

if [[ $scenario != device && $scenario != both ]]; then
    rm /etc/init.d/seat-deviced /etc/sglogin/openrc/seat-service-providers.d/seat-deviced
fi
if [[ $scenario != power && $scenario != both ]]; then
    rm /etc/init.d/{seat-powerd,logind-compat} /etc/sglogin/openrc/seat-service-providers.d/seat-powerd
fi

has_event() { grep -qE "^$1 $2 " /run/events; }
absent() { if has_event "$@"; then return 1; fi; }
await_event() {
    for ((i=0; i<160; i++)); do
        if has_event "$@"; then return 0; fi
        sleep .05
    done
    return 1
}
precedes() {
    local first second
    first=$(grep -nm1 -E "^$1( |$)" /run/events); second=$(grep -nm1 -E "^$2( |$)" /run/events)
    [[ ${first%%:*} -lt ${second%%:*} ]]
}

if [[ $scenario == both ]]; then
    # Verify stock NetworkManager's virtual dependency using the real script,
    # but don't execute the service or its start hooks.
    rc-update add logind-compat default
    rc-service --dry-run NetworkManager start > /run/depend
    grep -w logind-compat /run/depend
    rc-update del logind-compat default

    if rc-service sessiond start; then exit 1; fi
    absent start sessiond
    touch /run/unified
    rc-service sessiond start
    has_event ready sessiond
    absent start seat-contextd
    absent start logind-compat
    rc-service sessiond stop

    # An already-owned name without an API reply isn't readiness.
    touch /run/hold-seat-powerd
    rc-service greetd-seat0 start &
    starting=$!
    await_event owned seat-powerd
    sleep .2
    absent start seat-contextd
    absent start greetd-seat0
    rm /run/hold-seat-powerd
    wait "$starting"
else
    rc-service greetd-seat0 start
fi
await_event start greetd-seat0
precedes 'ready seat-contextd' 'start greetd-seat0'
absent start logind-compat
if [[ $scenario == device || $scenario == both ]]; then
    await_event start seat-deviced
    rc-service seat-deviced status
else
    absent start seat-deviced
fi
if [[ $scenario == power || $scenario == both ]]; then
    precedes 'ready seat-powerd' 'start seat-contextd'
else
    absent start seat-powerd
fi
if [[ $scenario == device ]]; then
    # Change only the membership, keeping the service definition and cache.
    rc-service seat-deviced stop
    rm /etc/sglogin/openrc/seat-service-providers.d/seat-deviced
    rc-update -u
    : > /run/events
    rc-service greetd-seat0 start
    await_event start greetd-seat0
    absent start seat-deviced
fi
[[ $scenario == both ]] || exit 0

# Crash a supervised daemon and verify that the replacement answers its API.
old=$(awk '$1=="owned" && $2=="seat-contextd" {print $3; exit}' /run/events)
kill -KILL "$old"
for ((i=0; i<160; i++)); do
    new=$(awk '$1=="owned" && $2=="seat-contextd" {v=$3} END {print v}' /run/events)
    [[ -n $new && $new != "$old" ]] && break
    sleep .05
done
[[ -n $new && $new != "$old" ]]
dbus-send --system --print-reply --dest=org.SGLogin.SeatContextd /org/SGLogin/SeatContextd \
    org.freedesktop.DBus.Introspectable.Introspect >/dev/null

# A different PID owning the name cannot satisfy the supervised service.
/usr/bin/logind-compatd &
other=$!
await_event owned logind-compat
if rc-service logind-compat start; then exit 1; fi
[[ ! -e /run/openrc/started/logind-compat && ! -e /run/supervise-logind-compat.pid ]]
kill -TERM "$other"
wait "$other"
rc-service logind-compat start
compat_pid=$(awk '$1=="owned" && $2=="logind-compat" {v=$3} END {print v}' /run/events)
rc-service greetd-seat1 start
await_event start greetd-seat1
rc-service seat-powerd stop
precedes 'stop greetd-seat0' 'stop seat-contextd'
precedes 'stop greetd-seat1' 'stop seat-contextd'
precedes "stop logind-compat $compat_pid" 'stop seat-contextd'
precedes 'stop seat-contextd' 'stop seat-powerd'
[[ ! -e /run/openrc/started/logind-compat ]]
