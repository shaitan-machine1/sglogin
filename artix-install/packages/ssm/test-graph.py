#!/usr/bin/env python3
"""Run packaged graphs on stock Dinit, private /tmp and bus, with fixture desktops.

Invocation: unshare --user --map-root-user --mount --net --propagation private \
    python3 test-graph.py STAGED_PACKAGE_ROOT DINIT_BIN_DIR WITHOUT_SEAT

Stage the four SSM package archives in the same *disposable* root outside /tmp.
Requires Python dbus/GLib bindings, mount, and the real without-seat binary.
The fixture uses a socketpair, not a live broker, DRM/input, PAM, or power.
"""
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path


def actor(role):
    import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    root = Path(os.environ['XDG_RUNTIME_DIR'])
    assert 'SEAT_CONTEXTD_AUTHORITY_FD' not in os.environ
    cookie = os.environ.get('FIXTURE_AUTHORITY_ID')
    if cookie:
        for fd in Path('/proc/self/fd').iterdir():
            try:
                assert os.readlink(fd) != cookie, f'authority leaked to {role}'
            except FileNotFoundError:
                pass
    if role == 'foreign-kded':
        (root / 'duplicate-kded').touch()
        return 42
    if role == 'activation':
        assert 'NOTIFY_FD' not in os.environ, 'bus readiness marker leaked to activation'
        values = {k: os.environ.get(k) for k in ['DISPLAY', 'XWAYLAND_DISPLAY', 'WAYLAND_DISPLAY',
                                                'XAUTHORITY', 'DBUS_SESSION_BUS_ADDRESS']}
        (root / 'activation.json').write_text(json.dumps(values))
    if role in ('niri', 'kwin'):
        args = sys.argv[3:]
        flags = ['--session', '--no-environment-import', '--wayland-socket', '--ipc-socket', '--x11-display'] \
            if role == 'niri' else ['--drm', '--managed-libseat', '--socket', '--reserved-xwayland-display']
        assert all(flag in args for flag in flags), args
        if role == 'niri':
            assert 'XAUTHORITY' not in os.environ
        assert os.environ['DISPLAY'] in args and os.environ['WAYLAND_DISPLAY'] in args, args
        with (root / 'compositor-starts').open('a') as out:
            out.write(str(os.getpid()) + '\n')
        if (root / 'fail-compositor').exists():
            return 42
        fd = int(os.environ['NOTIFY_FD'])
        if (root / 'gate-readiness').exists():
            while (root / 'gate-readiness').exists():
                time.sleep(.05)
        os.write(fd, b'\n')
        os.close(fd)
    elif role == 'ksmserver':
        assert sys.argv[3:] == ['--ice-address', os.environ['SESSION_MANAGER'],
                                '--ice-authority', os.environ['ICEAUTHORITY']]
        assert os.environ['SESSION_MANAGER'].endswith(f':{root}/ksmserver.sock')
    elif role == 'noctalia':
        return 19
    names = {'activation': ['org.sglogin.Fixture'], 'kded': ['org.kde.kded6'],
             'ksmserver': ['org.kde.ksmserver'],
             'plasmashell': ['org.kde.plasmashell', 'org.kde.ActivityManager']}
    if role in names:
        DBusGMainLoop(set_as_default=True)
        bus = dbus.SessionBus()
        # Retain name objects through the dispatch loop.
        registered = [dbus.service.BusName(name, bus=bus, do_not_queue=True) for name in names[role]]
        assert len(registered) == len(names[role])
        GLib.MainLoop().run()
    else:
        signal.pause()
    return 0


def wait_for(test, label, timeout=12):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if test():
            return
        time.sleep(.05)
    raise AssertionError(f'timed out waiting for {label}')


class Session:
    def __init__(self, root, env, desktop, sid, *, failure=False, gate=False):
        session_id = f'{sid:032x}'
        # Niri must not require Neosession's matching SID and runtime basename.
        self.root = root / (f'login.{sid}' if desktop == 'niri' else session_id)
        self.root.mkdir(mode=0o700)
        if failure:
            (self.root / 'fail-compositor').touch()
        if gate:
            (self.root / 'gate-readiness').touch()
        self.env = env | {'XDG_RUNTIME_DIR': str(self.root), 'XDG_SESSION_ID': session_id}
        self.socket = self.root / 'dinitctl'
        self.log = self.root / 'dinit.log'
        with socket.socketpair()[0] as authority, self.log.open('w') as output:
            self.env['SEAT_CONTEXTD_AUTHORITY_FD'] = str(authority.fileno())
            self.env['FIXTURE_AUTHORITY_ID'] = os.readlink(f'/proc/self/fd/{authority.fileno()}')
            self.proc = sp.Popen([root / 'ssm' / desktop / 'run'], env=self.env,
                                 stdin=sp.DEVNULL, stdout=output, stderr=sp.STDOUT,
                                 pass_fds=(authority.fileno(),))

    def ctl(self, *command, check=True):
        return sp.run(['dinitctl', '--user', '--socket-path', self.socket, *command],
                      env=self.env, capture_output=True, text=True, timeout=12, check=check)

    def alive(self):
        assert self.proc.poll() is None, self.log.read_text()

    def display(self):
        locks = list(Path('/tmp').glob('.X*-lock'))
        owned = [lock for lock in locks if lock.read_text().strip() == str(self.proc.pid)]
        assert len(owned) == 1, (owned, self.log.read_text())
        return owned[0]

    def ready(self):
        self.alive()
        return self.ctl('is-started', 'desktop-ready', check=False).returncode == 0

    def end(self):
        sp.run([self.root / 'end-session'], env=self.env, stdout=sp.DEVNULL, check=True, timeout=12)
        self.proc.wait(timeout=12)

    def cleanup(self):
        if self.proc.poll() is None:
            try:
                self.end()
            except (OSError, sp.SubprocessError):
                self.proc.terminate()
                self.proc.wait(timeout=12)


def stage(source, root, without):
    shutil.copytree(source / 'usr/share/dinit.d/ssm', root / 'ssm')
    fake = root / 'executables'
    fake.mkdir()
    actor_cmd = f'{sys.executable} {Path(__file__).resolve()} --actor'
    for exe, role in [('niri', 'niri'), ('kwin_wayland', 'kwin'), ('ksmserver', 'ksmserver'),
                      ('kded6', 'kded'), ('plasmashell', 'plasmashell'), ('noctalia', 'noctalia'),
                      ('pipewire', 'pipewire'), ('wireplumber', 'wireplumber'), ('pipewire-pulse', 'pulse'),
                      ('org_kde_powerdevil', 'powerdevil'), ('polkit-kde-authentication-agent-1', 'polkit')]:
        path = fake / exe
        path.write_text(f'#!/bin/sh\nexec {actor_cmd} {role} "$@"\n')
        path.chmod(0o755)
    path = fake / 'with-device'
    path.write_text(f'''#!/usr/bin/bash
set -eu
[[ -S /proc/$$/fd/${{SEAT_CONTEXTD_AUTHORITY_FD:?}} ]]
exec {without} "$@"
''')
    path.chmod(0o755)
    probe = fake / 'check-home'
    probe.write_text('''#!/usr/bin/bash
set -eu
[[ . -ef $HOME ]] || { printf '%s started in %s, not %s\\n' "$1" "$PWD" "$HOME" >&2; exit 78; }
: > "$XDG_RUNTIME_DIR/$1"
shift
exec "$@"
''')
    probe.chmod(0o755)
    for file in (root / 'ssm').rglob('*'):
        if file.is_file():
            text = file.read_text().replace('/usr/share/dinit.d/ssm', str(root / 'ssm'))
            # Probe the entry cwd before the command can change it. Include
            # scripted stop commands and optional services, but not Plasma.
            relative = file.relative_to(root / 'ssm')
            if relative.parts[0] == 'niri' or len(relative.parts) == 1:
                text = re.sub(r'^(command|stop-command) = ',
                              lambda match: f'{match[0]}{probe} cwd-{file.name}-{match[1]} ',
                              text, flags=re.M)
            text = text.replace('/usr/bin/without-seat', str(without))
            for exe in fake.iterdir():
                for prefix in ('/usr/bin', '/usr/lib'):
                    # Match executable paths only, not file names/suffixes.
                    for after in (' ', '\n'):
                        text = text.replace(f'{prefix}/{exe.name}{after}', str(exe) + after)
            file.write_text(text)
    config = root / 'data/dbus-1/services'
    config.mkdir(parents=True)
    for name, role in [('org.sglogin.Fixture', 'activation'), ('org.kde.kded6', 'foreign-kded')]:
        (config / f'{name}.service').write_text(f'[D-BUS Service]\nName={name}\nExec={actor_cmd} {role}\n')


def verify_activation(session, lock, *, xauthority=None):
    address = f'unix:path={session.root}/bus'
    sp.run(['dbus-send', f'--bus={address}', '--print-reply', '--reply-timeout=5000',
            '--dest=org.sglogin.Fixture', '/', 'org.freedesktop.DBus.Peer.Ping'],
           check=True, stdout=sp.DEVNULL, timeout=7)
    values = json.loads((session.root / 'activation.json').read_text())
    display = ':' + lock.name[2:-5]
    assert values['DBUS_SESSION_BUS_ADDRESS'].split(',guid=')[0] == address, values
    assert {k: v for k, v in values.items() if k != 'DBUS_SESSION_BUS_ADDRESS'} == {
        'DISPLAY': display, 'XWAYLAND_DISPLAY': display, 'WAYLAND_DISPLAY': 'wayland-1',
        'XAUTHORITY': xauthority}, values


def check_graphs(root, dinit, source, without):
    stage(source, root, without)
    (root / 'home').mkdir(mode=0o700)
    env = os.environ | {'PATH': f'{dinit}:{os.environ["PATH"]}', 'XDG_CONFIG_HOME': str(root / 'config'),
                        'XDG_DATA_DIRS': str(root / 'data'), 'HOME': str(root / 'home'),
                        'DBUS_SYSTEM_BUS_ADDRESS': f'unix:path={root}/nonexistent-system-bus',
                        'DISPLAY': ':8', 'XAUTHORITY': str(root / 'stale-xauthority'),
                        'DINIT_SOCKET_PATH': '/no/dinit'}
    sessions = []

    def start(desktop, *, overrides=None, **kw):
        session = Session(root, env | (overrides or {}), desktop, len(sessions) + 1, **kw)
        sessions.append(session)
        return session

    foreign_lock = Path('/tmp/.X99-lock')
    foreign_lock.write_text('unrelated X lock\n')
    unrelated = (socket.socket(socket.AF_UNIX), socket.socket(socket.AF_UNIX))
    unrelated[0].bind('/tmp/.X11-unix/X100')
    unrelated[1].bind('\0/tmp/.X11-unix/X101')
    for endpoint in unrelated:
        endpoint.listen()
    try:
        a = start('niri', gate=True)
        wait_for(lambda: (a.root / 'compositor-starts').exists(), 'initial compositor exec')
        assert not a.ready(), a.log.read_text()
        (a.root / 'gate-readiness').unlink()
        wait_for(a.ready, 'initial compositor readiness')
        lock_a = a.display()
        assert lock_a.name == '.X102-lock' and stat.S_IMODE(lock_a.stat().st_mode) == 0o444
        verify_activation(a, lock_a)
        a.ctl('enable', 'pipewire-session')
        a.ctl('enable', 'noctalia', check=False)
        for service in ('niri', 'private-bus', 'session-watch', 'xdisplay', 'noctalia',
                        'pipewire', 'pipewire-pulse', 'wireplumber'):
            marker = a.root / f'cwd-{service}-command'
            wait_for(marker.exists, f'{service} starting in HOME')
        assert a.ready(), a.log.read_text()
        b = start('niri')
        wait_for(b.ready, 'second compositor readiness')
        lock_b = b.display()
        assert lock_b != lock_a
        verify_activation(b, lock_b)
        wait_for(lambda: b.ctl('is-started', 'wireplumber', check=False).returncode == 0,
                 'persisted optional audio selection')
        a.end()
        assert (a.root / 'cwd-xdisplay-stop-command').is_file(), a.log.read_text()
        assert not lock_a.exists() and lock_b.exists() and b.ready()
        b.ctl('disable', 'pipewire-session')
        b.ctl('enable', 'pipewire-session')
        b.ctl('stop', '--force', '--no-wait', 'niri')
        b.proc.wait(timeout=12)
        assert not lock_b.exists(), b.log.read_text()
        c = start('niri', failure=True)
        c.proc.wait(timeout=12)
        assert '[FAILED] niri' in c.log.read_text(), c.log.read_text()
        assert list(Path('/tmp').glob('.X*-lock')) == [foreign_lock]

        # Force the reservation's controller write to fail after linking its
        # lock. The real xdisplay script must roll back just its own lock.
        inject = root / 'reject-setenv'
        inject.mkdir()
        ctl = inject / 'dinitctl'
        ctl.write_text(f'''#!/bin/sh
for arg do
    [ "$arg" != setenv ] || exit 42
done
exec {dinit / 'dinitctl'} "$@"
''')
        ctl.chmod(0o755)
        failed_reservation = start('niri', overrides={'PATH': f'{inject}:{env["PATH"]}'})
        failed_reservation.proc.wait(timeout=12)
        assert '[FAILED] xdisplay' in failed_reservation.log.read_text(), failed_reservation.log.read_text()
        assert list(Path('/tmp').glob('.X*-lock')) == [foreign_lock]
        assert not list(Path('/tmp').glob('.sglogin-xlock.*'))

        user = Path(env['XDG_CONFIG_HOME']) / 'dinit.d/ssm/niri'
        (user / 'niri').write_text('type = internal\n')
        shadowed = start('niri')
        assert shadowed.proc.wait(timeout=5) == 1 and 'ambiguous definition: niri' in shadowed.log.read_text()
        (user / 'niri').unlink()

        p = start('plasma', gate=True)
        wait_for(lambda: (p.root / 'compositor-starts').exists(), 'Plasma compositor exec')
        # KDED's stock Exec= must not spawn a duplicate, even if requested
        # before the Dinit service is ready. Dinit owns the eventual startup.
        with sp.Popen(['dbus-send', f'--bus=unix:path={p.root}/bus', '--print-reply',
                       '--reply-timeout=8000', '--dest=org.kde.kded6', '/',
                       'org.freedesktop.DBus.Peer.Ping'], stdout=sp.DEVNULL) as requester:
            time.sleep(.2)
            (p.root / 'gate-readiness').unlink()
            assert requester.wait(timeout=10) == 0
        assert not (p.root / 'duplicate-kded').exists()
        wait_for(p.ready, 'Plasma core readiness')
        lock_p = p.display()
        verify_activation(p, lock_p, xauthority=str(p.root / 'Xauthority'))
        bus_stat = (p.root / 'bus').stat()
        starts = p.root / 'compositor-starts'
        p.ctl('signal', 'KILL', 'kwin')
        wait_for(lambda: len(starts.read_text().splitlines()) >= 2 and p.ready(), 'Plasma core recovery')
        assert p.display() == lock_p and (p.root / 'bus').stat().st_ino == bus_stat.st_ino
        p.end()
        assert not lock_p.exists(), p.log.read_text()
        assert foreign_lock.read_text() == 'unrelated X lock\n'
        assert Path('/tmp/.X11-unix/X100').is_socket()
        for address in ('/tmp/.X11-unix/X100', '\0/tmp/.X11-unix/X101'):
            with socket.socket(socket.AF_UNIX) as client:
                client.connect(address)
    except BaseException:
        for session in sessions:
            print(session.log.read_text(), file=sys.stderr)
        raise
    finally:
        for session in reversed(sessions):
            session.cleanup()
        for endpoint in unrelated:
            endpoint.close()


def main():
    source, dinit, without = (Path(arg).resolve(strict=True) for arg in sys.argv[1:])
    assert not any(path.is_relative_to('/tmp') for path in (source, dinit, without, Path(__file__).resolve()))
    # Refuse to obscure host /tmp without a distinct mount+network namespace.
    # The documented unshare invocation supplies this; the PID 1 namespace's
    # descriptors are intentionally not touched (and may be unreadable).
    assert os.readlink('/proc/self/ns/user') != 'user:[4026531837]', 'unshare the user namespace first'
    sp.run(['mount', '-t', 'tmpfs', '-o', 'mode=1777', 'tmpfs', '/tmp'], check=True)
    try:
        Path('/tmp/.X11-unix').mkdir(mode=0o1777)
        with tempfile.TemporaryDirectory(prefix='ssm-', dir='/var/tmp') as work:
            check_graphs(Path(work), dinit, source, without)
        print('Private Dinit graphs, activation, reservation, failure and recovery passed')
    finally:
        sp.run(['umount', '/tmp'], check=True)


if __name__ == '__main__':
    if sys.argv[1] == '--actor':
        sys.exit(actor(sys.argv[2]))
    main()
