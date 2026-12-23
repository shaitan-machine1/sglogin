#!/usr/bin/env python3
"""Smoke-test packaged Niri logins with Noctalia and real local audio.

Use a staged SSM package root and explicit paths to tooling/artifacts. Invoke
in a disposable user, mount and network namespace; see README.md. The real
seat wrappers use a recording broker; Niri runs nested on headless Weston.
No PAM, host system bus, physical devices, or sleep actions.
"""
import argparse
import contextlib
import errno
import importlib.util
import os
import re
import select
import shlex
import shutil
import socket
import subprocess as sp
import sys
import tempfile
import time
import wave
from pathlib import Path

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location('ssm_graph_fixture', Path(__file__).with_name('test-graph.py'))
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


def broker(address, journal):
    import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    class SeatContext(dbus.service.Object):
        @dbus.service.method('org.SGLogin.SeatContextd.Manager', in_signature='sayh', out_signature='h')
        def OpenService(self, service, payload, authority):
            assert service == 'seat-deviced' and not payload
            fd = authority.take()
            try:
                identity = os.readlink(f'/proc/self/fd/{fd}')
                assert identity.startswith('socket:['), identity
                stream, peer = socket.socketpair()
                with stream, peer, journal.open('a') as log:
                    peer.sendall(b'fixture-seatd\n')
                    log.write(identity + '\n')
                    return dbus.types.UnixFd(stream)
            finally:
                os.close(fd)

    DBusGMainLoop(set_as_default=True)
    bus = dbus.bus.BusConnection(address)
    name = dbus.service.BusName('org.SGLogin.SeatContextd', bus=bus, do_not_queue=True)
    server = SeatContext(name, '/org/SGLogin/SeatContextd')
    print('ready', flush=True)
    try:
        GLib.MainLoop().run()
    finally:
        server.remove_from_connection()


def audio_probe():
    import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    class Probe(dbus.service.Object):
        @dbus.service.method('org.sglogin.AudioProbe', out_signature='bb')
        def Check(self):
            runtime = Path(os.environ['SESSION_RUNTIME_DIR'])
            assert os.environ['PIPEWIRE_RUNTIME_DIR'] == str(runtime)
            assert os.environ['PULSE_RUNTIME_PATH'] == str(runtime / 'pulse')
            assert not {'PULSE_SERVER', 'PIPEWIRE_REMOTE', 'NOTIFY_FD', 'SEAT_CONTEXTD_AUTHORITY_FD'} & os.environ.keys()
            return tuple(sp.run(command, capture_output=True, timeout=3).returncode == 0 for command in
                         [('pw-cli', 'info', '0'), ('pactl', 'info')])

    DBusGMainLoop(set_as_default=True)
    name = dbus.service.BusName('org.sglogin.AudioProbe', bus=dbus.SessionBus(), do_not_queue=True)
    probe = Probe(name, '/AudioProbe')
    try:
        GLib.MainLoop().run()
    finally:
        probe.remove_from_connection()


def prepare(root, args):
    shutil.copytree(args.stage / 'usr/share/dinit.d/ssm', root / 'ssm')
    shutil.copytree(args.stage / 'usr/share/dinit/session', root / 'hooks')
    config = root / 'config'
    (config / 'niri').mkdir(parents=True)
    (config / 'niri/config.kdl').write_text(f'''hotkey-overlay {{ skip-at-startup; }}
xwayland-satellite {{ path "{args.satellite}"; }}
''')
    hardware = config / 'wireplumber/wireplumber.conf.d'
    hardware.mkdir(parents=True)
    (hardware / '99-test-no-hardware.conf').write_text('''wireplumber.profiles = {
  main = {
    hardware.audio = disabled
    hardware.bluetooth = disabled
    hardware.video-capture = disabled
  }
}
''')
    # Record only this fixture's Xwayland invocation, not host processes.
    server = shutil.which('Xwayland', path='/usr/bin')
    assert server, 'Xwayland is required'
    xwayland = root / 'bin/Xwayland'
    xwayland.parent.mkdir()
    xwayland.write_text(f'''#!/bin/sh
set -eu
LOG_RUNTIME=${{SESSION_RUNTIME_DIR:-$XDG_RUNTIME_DIR}}
printf '%s\\n' "$@" > "$LOG_RUNTIME/Xwayland.args"
exec {shlex.quote(server)} "$@"
''')
    xwayland.chmod(0o755)
    parent_socket = root / 'weston/fixture-parent'
    runner = root / 'nested-compositor'
    runner.write_text(f'''#!/usr/bin/bash
set -euo pipefail
[[ $LIBSEAT_BACKEND == seatd && -S /proc/$$/fd/${{SEATD_FD:?}} && ! -v SEAT_CONTEXTD_AUTHORITY_FD ]]
[[ ! -v XAUTHORITY ]]
read -r -u "$SEATD_FD" greeting
[[ $greeting == fixture-seatd ]]
fd=$SEATD_FD
exec {{fd}}>&-
unset SEATD_FD LIBSEAT_BACKEND
for link in /proc/$$/fd/*; do
    [[ $(readlink "$link" || :) != "$FIXTURE_AUTHORITY_ID" ]]
done
args=()
for arg do
    case $arg in
        --session|--no-environment-import) ;;
        *) args+=("$arg") ;;
    esac
done
export WAYLAND_DISPLAY=${{FIXTURE_PARENT_DISPLAY:-{parent_socket}}}
exec {args.niri} --config {config / 'niri/config.kdl'} "${{args[@]}}" >> "$SESSION_RUNTIME_DIR/niri.log" 2>&1
''')
    runner.chmod(0o755)
    shell = root / 'noctalia-launch'
    shell.write_text(f'''#!/bin/sh
export WAYLAND_DEBUG=client
exec {shlex.quote(str(args.noctalia / 'usr/bin/noctalia'))} >> "$SESSION_RUNTIME_DIR/noctalia.log" 2>&1
''')
    shell.chmod(0o755)
    for file in [*(root / 'ssm/niri').rglob('*'), root / 'hooks/niri/on-exit']:
        if file.is_file():
            text = file.read_text().replace('/usr/share/dinit.d/ssm', str(root / 'ssm'))
            text = text.replace('/usr/share/dinit/session', str(root / 'hooks'))
            text = re.sub(r'/usr/bin/(dinit|dinitctl)\b', lambda m: str(args.dinit / m[1]), text)
            file.write_text(text.replace('/usr/bin/without-seat', str(args.without_seat))
                            .replace('/usr/bin/with-device', str(args.with_device))
                            .replace('/usr/bin/niri', str(runner)))
    for name in ('noctalia', 'pipewire', 'wireplumber', 'pipewire-pulse'):
        path = root / 'ssm' / name
        path.write_text(path.read_text().replace('/usr/bin/without-seat', str(args.without_seat))
                        .replace('/usr/bin/noctalia', str(shell)))
    for path in ('home', 'weston', 'data', 'shared'):
        (root / path).mkdir(mode=0o700)
    services = root / 'data/dbus-1/services'
    services.mkdir(parents=True)
    (services / 'org.sglogin.AudioProbe.service').write_text(
        '[D-BUS Service]\nName=org.sglogin.AudioProbe\n'
        f'Exec={sys.executable} -B {Path(__file__).resolve()} --audio-probe\n')
    return parent_socket


def session_client_env(session):
    runtime = session.root
    display = ':' + session.display().name[2:-5]
    env = session.env | {'WAYLAND_DISPLAY': str(runtime / 'wayland'), 'DISPLAY': display,
        'NIRI_SOCKET': str(runtime / 'niri.sock'), 'DBUS_SESSION_BUS_ADDRESS': f'unix:path={runtime}/bus',
        'PIPEWIRE_RUNTIME_DIR': str(runtime), 'PULSE_RUNTIME_PATH': str(runtime / 'pulse')}
    env.pop('SEAT_CONTEXTD_AUTHORITY_FD')
    env.pop('XAUTHORITY')
    return env


def start_dmenu(requests, exe, env):
    child = requests.enter_context(sp.Popen([exe, 'dmenu', '--prompt', 'fixture'], env=env,
                                           stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE))
    requests.callback(child.terminate)
    child.stdin.write(b'choice\n')
    child.stdin.close()
    child.stdin = None
    return child


def verify_session_endpoints(root, args, first, second):
    exe = args.noctalia / 'usr/bin/noctalia'
    envs = [session_client_env(session) for session in (first, second)]
    # The first client must follow its absolute Wayland path, not the other
    # login's runtime or a shared directory.
    envs[0]['SESSION_RUNTIME_DIR'] = str(second.root)
    envs[0].pop('XDG_RUNTIME_DIR')

    def msg(index, *command, check=True):
        return sp.run([exe, 'msg', *command], env=envs[index], capture_output=True, timeout=5, check=check)

    for index, session in enumerate((first, second)):
        fixture.wait_for(lambda: msg(index, 'log-level-status', check=False).returncode == 0,
                         'login-local command socket')
        fixture.wait_for((session.root / 'noctalia-dmenu-wayland.sock').is_socket, 'login-local dmenu socket')
        assert (session.root / 'noctalia-wayland.sock').is_socket()
        assert (session.root / 'noctalia-wayland.lock').is_file()
        duplicate = sp.run([exe], env=session_client_env(session), capture_output=True, timeout=5)
        assert duplicate.returncode == 1 and b'already running' in duplicate.stderr, duplicate.stderr

    with contextlib.ExitStack() as requests:
        children = []
        for index, session in enumerate((first, second)):
            shell_log = session.root / 'noctalia.log'
            initial = shell_log.read_text().count('get_layer_surface')
            child = start_dmenu(requests, exe, envs[index])
            fixture.wait_for(lambda: shell_log.read_text().count('get_layer_surface') > initial,
                             f'dmenu opened a launcher in login {index + 1}')
            children.append(child)
        for index, child in enumerate(children):
            msg(index, 'panel-close', 'launcher')
            out, err = child.communicate(timeout=5)
            assert child.returncode == 1 and not out and not err, (child.returncode, out, err)
            assert all(other.poll() is None for other in children[index + 1:]), 'closed another login’s dmenu'

    for display, error in (('wayland', b'XDG_RUNTIME_DIR'), (str(root / ('x' * 108)), b'socket path too long')):
        for command in (['msg', 'log-level-status'], ['dmenu']):
            result = sp.run([exe, *command], env=envs[0] | {'WAYLAND_DISPLAY': display},
                            capture_output=True, input=b'', timeout=5)
            assert result.returncode == 1 and error in result.stderr, result
    assert not list((root / 'shared').glob('noctalia*'))
    print('Both same-UID logins have isolated endpoints; absolute paths need only WAYLAND_DISPLAY for IPC lookup',
          flush=True)


def verify(root, args, session, children, env):
    fixture.wait_for(session.ready, 'real nested Niri readiness')
    assert (root / 'broker.log').read_text().splitlines() == [session.env['FIXTURE_AUTHORITY_ID']]
    runtime = session.root
    lock = session.display()
    display = ':' + lock.name[2:-5]
    client_env = session_client_env(session)

    def call(*command, check=True, timeout=7, **overrides):
        return sp.run(command, env=client_env | overrides, capture_output=True, timeout=timeout, check=check)

    def msg(*command, **kw):
        return call(args.noctalia / 'usr/bin/noctalia', 'msg', *command, **kw)

    def snapshot(path):
        call(args.niri, 'msg', 'action', 'screenshot-screen', '--show-pointer=false', '--path', path)
        fixture.wait_for(lambda: path.is_file() and path.stat().st_size > 100, f'capture {path.name}')
        for _ in range(8):
            image = call('ffmpeg', '-v', 'error', '-i', path, '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-', check=False)
            if image.returncode == 0:
                return image.stdout
            time.sleep(.1)
        raise AssertionError(image.stderr)

    server_args = runtime / 'Xwayland.args'
    assert not server_args.exists(), 'Xwayland started before the first X11 connection'
    call('xprop', '-root')
    command = server_args.read_text().splitlines()
    assert display in command and '-auth' not in command and '-ac' not in command, command
    assert not (runtime / 'Xauthority').exists(), 'unexpected SSM cookie file'
    print('Reserved display started Xwayland on demand without SSM cookie overrides', flush=True)
    call('wayland-info')
    assert not (runtime / 'pipewire-0').exists() and not (runtime / 'pulse/native').exists()
    assert call('pactl', 'info', check=False, timeout=3).returncode != 0

    def activated_audio():
        reply = call('dbus-send', '--session', '--print-reply', '--reply-timeout=7000',
                     '--dest=org.sglogin.AudioProbe', '/AudioProbe', 'org.sglogin.AudioProbe.Check', timeout=8)
        return re.findall(rb'boolean (true|false)', reply.stdout)

    assert activated_audio() == [b'false', b'false']
    before = snapshot(root / 'before.png')
    session.ctl('enable', 'noctalia')
    shell_log = runtime / 'noctalia.log'
    fixture.wait_for(lambda: shell_log.exists() and 'get_layer_surface' in shell_log.read_text(), 'Noctalia Wayland layer')
    if args.expect_stock_ipc_failure:
        fixture.wait_for(lambda: 'IPC disabled: bind() failed:' in shell_log.read_text(), 'stock IPC path failure')
        assert msg('log-level-status', check=False).returncode != 0
        print('Known non-pass: stock Noctalia IPC cannot use an absolute WAYLAND_DISPLAY', flush=True)
    else:
        fixture.wait_for(lambda: msg('log-level-status', check=False).returncode == 0, 'Noctalia IPC')
    time.sleep(.9)
    after = snapshot(root / 'shell.png')
    assert len(before) == len(after) and sum(a != b for a, b in zip(before, after)) > 3000, 'no visible shell change'
    print('Noctalia rendered with no audio services', flush=True)

    session.ctl('enable', 'pipewire-session')
    fixture.wait_for(lambda: call('pw-cli', 'info', '0', check=False, timeout=3).returncode == 0, 'PipeWire round trip')
    fixture.wait_for(lambda: call('pactl', 'info', check=False, timeout=3).returncode == 0, 'Pulse round trip')
    assert b'Server Name: PulseAudio (on PipeWire' in call('pactl', 'info').stdout
    assert activated_audio() == [b'true', b'true']
    if not args.routing_only:
        module = call('pactl', 'load-module', 'module-null-sink', 'sink_name=ssm_fixture').stdout.decode().strip()
        try:
            clip = root / 'silence.wav'
            with wave.open(str(clip), 'wb') as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(48000)
                wav.writeframes(b'\x00' * 48000)
            call('paplay', '--device=ssm_fixture', clip, timeout=15)
        finally:
            call('pactl', 'unload-module', module)
    assert session.ctl('is-started', 'wireplumber', check=False).returncode == 0
    fixture.wait_for(lambda: 'connected to daemon' in shell_log.read_text(), 'Noctalia joining late audio')
    playback = '' if args.routing_only else ' and null-sink playback'
    print(f'PipeWire/Pulse round trips and Noctalia late audio connection{playback} passed', flush=True)

    second = None
    if not args.expect_stock_ipc_failure:
        second_config = root / 'second-config'
        shutil.copytree(root / 'config', second_config, ignore=shutil.ignore_patterns('dinit.d'))
        second = fixture.Session(root, env | {'XDG_CONFIG_HOME': str(second_config),
                                              'FIXTURE_PARENT_DISPLAY': str(root / 'weston/fixture-second')}, 'niri', 2)
        children.callback(second.cleanup)
        fixture.wait_for(second.ready, 'second same-UID Niri login')
        second.ctl('enable', 'noctalia')
        verify_session_endpoints(root, args, session, second)

    # A dangling helper must not fall back to native quit. Restore the real
    # helper and verify committed quit stops Dinit and the independent audio.
    helper = runtime / 'end-session'
    original = helper.readlink()
    helper.unlink()
    try:
        helper.symlink_to(runtime / 'missing-helper')
        call(args.niri, 'msg', 'action', 'quit', '--skip-confirmation', check=False)
        fixture.wait_for(lambda: 'cannot resolve end-session helper' in (runtime / 'niri.log').read_text(),
                         'dangling helper diagnostic')
        assert session.ready()
    finally:
        helper.unlink()
        helper.symlink_to(original)
    with contextlib.ExitStack() as handles:
        processes = {}
        for service in ('niri', 'private-bus', 'noctalia', 'pipewire', 'pipewire-pulse', 'wireplumber'):
            status = session.ctl('status', service).stdout
            match = re.search(r'^\s*Process ID: (\d+)$', status, re.M)
            assert match, status
            fd = os.pidfd_open(int(match[1]))
            handles.callback(os.close, fd)
            processes[service] = fd
        if args.expect_stock_ipc_failure:
            call(args.niri, 'msg', 'action', 'quit', '--skip-confirmation')
        else:
            msg('session', 'logout')
        assert session.proc.wait(timeout=14) == 0, session.log.read_text()
        for service, fd in processes.items():
            poll = select.poll()
            poll.register(fd, select.POLLIN)
            assert poll.poll(0), f'{service} survived Dinit shutdown'
    assert not lock.exists() and not Path(f'/tmp/.X11-unix/X{display[1:]}').exists()
    # Wayland can leave a socket node even on orderly stop. Here there is no
    # PAM host; Sessiond owns deletion of the whole runtime in a real login.
    for endpoint in ('dinitctl', 'bus', 'niri.sock', 'wayland', 'pipewire-0', 'pulse/native',
                     'noctalia-wayland.sock', 'noctalia-dmenu-wayland.sock'):
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(.5)
            assert client.connect_ex(str(runtime / endpoint)) in (errno.ENOENT, errno.ECONNREFUSED), endpoint
    print('Committed Niri logout stopped Dinit and audio and released X11', flush=True)
    if second is not None:
        assert second.ready()
        alive = sp.run([args.noctalia / 'usr/bin/noctalia', 'msg', 'log-level-status'],
                       env=session_client_env(second), capture_output=True, timeout=5, check=True)
        assert alive.stdout
        assert (second.root / 'noctalia-dmenu-wayland.sock').is_socket()
        second_lock = second.display()
        sp.run([args.noctalia / 'usr/bin/noctalia', 'msg', 'session', 'logout'],
               env=session_client_env(second), capture_output=True, timeout=5, check=True)
        assert second.proc.wait(timeout=14) == 0 and not second_lock.exists()
        print('Each Noctalia logout drained only its own graph', flush=True)


def verify_ordinary_noctalia(args, runtime, env, ipc):
    exe = args.noctalia / 'usr/bin/noctalia'
    name, = [path.name for path in runtime.glob('wayland-*') if path.is_socket()]
    shell_env = env | {'WAYLAND_DISPLAY': name, 'NIRI_SOCKET': str(ipc), 'WAYLAND_DEBUG': 'client',
                       'DBUS_SESSION_BUS_ADDRESS': env['DBUS_SYSTEM_BUS_ADDRESS']}
    assert 'SESSION_RUNTIME_DIR' not in shell_env
    shell_log = runtime / 'noctalia.log'
    with shell_log.open('w') as log, sp.Popen([exe], env=shell_env, stdout=log, stderr=sp.STDOUT) as shell:
        try:
            fixture.wait_for((runtime / f'noctalia-dmenu-{name}.sock').is_socket, 'ordinary dmenu socket')
            assert (runtime / f'noctalia-{name}.sock').is_socket()
            assert (runtime / f'noctalia-{name}.lock').is_file()
            absolute_env = shell_env | {'WAYLAND_DISPLAY': str(runtime / name)}
            absolute_env.pop('XDG_RUNTIME_DIR')
            for client_env in (shell_env, absolute_env):
                result = sp.run([exe, 'msg', 'log-level-status'], env=client_env,
                                capture_output=True, timeout=5, check=True)
                assert result.stdout
            initial = shell_log.read_text().count('get_layer_surface')
            with contextlib.ExitStack() as requests:
                child = start_dmenu(requests, exe, absolute_env)
                fixture.wait_for(lambda: shell_log.read_text().count('get_layer_surface') > initial,
                                 'absolute-path dmenu client opened a launcher on a named display')
                sp.run([exe, 'msg', 'panel-close', 'launcher'], env=absolute_env, capture_output=True, timeout=5, check=True)
                out, err = child.communicate(timeout=5)
                # WAYLAND_DEBUG is for the shell; the client never opens Wayland.
                assert child.returncode == 1 and not out and not err, (child.returncode, out, err)
        finally:
            if shell.poll() is None:
                shell.terminate()
                shell.wait(timeout=10)
    print('Named display retained per-display paths and accepted absolute-path msg and dmenu clients', flush=True)


def verify_ordinary_niri(root, args, parent_socket, env):
    for off in (False, True):
        runtime = root / ('ordinary-off' if off else 'ordinary-on')
        runtime.mkdir(mode=0o700)
        config = runtime / 'config.kdl'
        toggle = ' off;' if off else ''
        config.write_text(f'hotkey-overlay {{ skip-at-startup; }}\n'
                          f'xwayland-satellite {{ path "{args.satellite}";{toggle} }}\n')
        ordinary_env = env | {'XDG_RUNTIME_DIR': str(runtime), 'WAYLAND_DISPLAY': str(parent_socket),
                              'DBUS_SESSION_BUS_ADDRESS': f'unix:path={runtime}/absent-bus'}
        ordinary_env.pop('XAUTHORITY')
        if off:
            ordinary_env['SESSION_RUNTIME_DIR'] = str(runtime)  # existing runtime, truly absent helper
        locks = set(Path('/tmp').glob('.X*-lock'))
        with (runtime / 'niri.log').open('w') as log, sp.Popen(
                [args.niri, '--config', config], env=ordinary_env, stdout=log, stderr=sp.STDOUT) as proc:
            try:
                def ready():
                    assert proc.poll() is None, (runtime / 'niri.log').read_text()
                    ipc = next(runtime.glob('niri.*.sock'), None)
                    return ipc is not None and sp.run(
                        [args.niri, 'msg', 'outputs'], env=ordinary_env | {'NIRI_SOCKET': str(ipc)},
                        capture_output=True, timeout=3).returncode == 0

                fixture.wait_for(ready, 'ordinary Niri IPC readiness')
                allocated = set(Path('/tmp').glob('.X*-lock')) - locks
                if off:
                    assert not allocated, allocated
                else:
                    assert len(allocated) == 1, allocated
                    lock = allocated.pop()
                    assert lock.read_text().strip() == str(proc.pid)
                    assert Path(f'/tmp/.X11-unix/{lock.name[1:-5]}').is_socket()
                ipc = next(runtime.glob('niri.*.sock'))
                if not off and not args.expect_stock_ipc_failure:
                    verify_ordinary_noctalia(args, runtime, ordinary_env, ipc)
                # Native quit can close IPC before delivering the action reply.
                result = sp.run([args.niri, 'msg', 'action', 'quit', '--skip-confirmation'],
                                env=ordinary_env | {'NIRI_SOCKET': str(ipc)}, capture_output=True, timeout=5)
                assert proc.wait(timeout=10) == 0, (result.stderr, (runtime / 'niri.log').read_text())
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=10)
        assert set(Path('/tmp').glob('.X*-lock')) == locks
    print('Ordinary Niri retained display discovery and native quit with no helper', flush=True)


def assert_unused(listener):
    try:
        connection, address = listener.accept()
    except BlockingIOError:
        return
    connection.close()
    raise AssertionError(f'login client contacted shared audio endpoint {listener.getsockname()}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('stage', 'dinit', 'with-device', 'without-seat', 'niri', 'satellite', 'noctalia'):
        parser.add_argument(f'--{option}', required=True, type=lambda p: Path(p).resolve(strict=True))
    parser.add_argument('--routing-only', action='store_true', help='test audio connectivity without playing a sample')
    parser.add_argument('--expect-stock-ipc-failure', action='store_true',
                        help='verify the stock absolute-display IPC failure, then use Niri IPC to log out')
    parser.add_argument('--logs', type=lambda p: Path(p).absolute(), help='new directory to retain logs/screenshots')
    parser.add_argument('--keep-tmp', action='append', type=Path, default=[],
                        help='direct child directory of /tmp to retain as test input (repeatable)')
    args = parser.parse_args()
    # Require an unprivileged user's root mapping, with no host interfaces in
    # view. Private mounts may only obscure fixture paths, never the host /tmp.
    uid_map = Path('/proc/self/uid_map').read_text().split()
    assert os.getuid() == 0 and len(uid_map) == 3 and uid_map[0] == '0' and int(uid_map[1]) > 0 and uid_map[2] == '1'
    assert {name for _, name in socket.if_nameindex()} == {'lo'}, 'unshare the network namespace'
    for path in (args.stage, args.dinit, args.with_device, args.without_seat, args.niri, args.satellite, args.noctalia):
        assert all(c.isalnum() or c in '/._-' for c in str(path)), path
    if args.logs:
        if args.logs.is_relative_to('/tmp'):
            assert any(args.logs.is_relative_to(path.resolve()) and args.logs != path.resolve()
                       for path in args.keep_tmp), 'retain the /tmp directory containing the requested logs'
        args.logs.mkdir(mode=0o700)
    for target in ['/dev/dri', '/dev/input', '/dev/snd']:
        if Path(target).is_dir():
            sp.run(['mount', '-t', 'tmpfs', '-o', 'mode=0755,size=256m', 'tmpfs', target], check=True)
    with (fixture.private_tmp(args.keep_tmp), tempfile.TemporaryDirectory(prefix='ssm-niri-', dir='/tmp') as tmp,
          contextlib.ExitStack() as children):
        root = Path(tmp)
        bus_config = root / 'bus.conf'
        bus_config.write_text('''<busconfig><type>session</type><auth>EXTERNAL</auth>
<listen>unix:tmpdir=/tmp</listen><policy context="default"><allow own="*"/>
<allow send_destination="*"/><allow receive_sender="*"/></policy></busconfig>''')
        address = f'unix:path={root}/recording-system-bus'

        def child(command):
            process = children.enter_context(sp.Popen(command, stdout=sp.PIPE, text=True,
                                                       env={'PATH': '/usr/bin', 'LANG': 'C.UTF-8'}))
            children.callback(process.terminate)
            assert select.select([process.stdout], [], [], 5)[0], command
            return process.stdout.readline().strip()

        assert child(['dbus-daemon', f'--config-file={bus_config}', f'--address={address}', '--nofork',
                      '--print-address=1']).split(',guid=')[0] == address
        assert child([sys.executable, '-B', __file__, '--recording-broker', address, root / 'broker.log']) == 'ready'
        parent_socket = prepare(root, args)
        shared = root / 'shared'
        (shared / 'pulse').mkdir()
        shared_paths = [shared / 'pipewire-0', shared / 'pulse/native']
        for path in shared_paths:
            listener = children.enter_context(socket.socket(socket.AF_UNIX))
            listener.bind(str(path))
            listener.listen()
            listener.setblocking(False)
            children.callback(lambda endpoint=listener: assert_unused(endpoint))
        assets = args.noctalia / 'usr/share/noctalia/assets'
        env = {'PATH': f'{args.dinit}:{root / "bin"}:/usr/bin', 'LANG': 'C.UTF-8', 'HOME': str(root / 'home'),
               'XAUTHORITY': str(root / 'stale-xauthority'),
               'XDG_CONFIG_HOME': str(root / 'config'), 'XDG_CACHE_HOME': str(root / 'cache'),
               'XDG_DATA_HOME': str(root / 'data'), 'XDG_STATE_HOME': str(root / 'state'),
               'XDG_DATA_DIRS': str(root / 'data'), 'XDG_CONFIG_DIRS': str(root / 'no-config'),
               'DBUS_SYSTEM_BUS_ADDRESS': address,
               'NOCTALIA_APP_ASSETS_DIR': str(assets), 'NOCTALIA_ASSETS_DIR': str(assets),
               'LIBGL_ALWAYS_SOFTWARE': '1', 'XWAYLAND_NO_GLAMOR': '1'}
        weston_env = env | {'XDG_RUNTIME_DIR': str(parent_socket.parent),
                            'DBUS_SESSION_BUS_ADDRESS': f'unix:path={root}/absent-parent-bus'}
        with contextlib.ExitStack() as parents:
            parent_logs = []
            sockets = [parent_socket]
            if not args.expect_stock_ipc_failure:
                # An obscured fullscreen client in kiosk-shell may not get
                # frame callbacks. Give each nested Niri its own parent.
                sockets.append(parent_socket.with_name('fixture-second'))
            for endpoint in sockets:
                weston_log = root / f'{endpoint.name}.log'
                parent_logs.append(weston_log)
                log = parents.enter_context(weston_log.open('w'))
                parent = parents.enter_context(sp.Popen(
                    ['weston', '--backend=headless', '--renderer=pixman', '--shell=kiosk', '--fake-seat',
                     '--no-config', '--idle-time=0', f'--socket={endpoint.name}'], env=weston_env,
                    stdout=log, stderr=sp.STDOUT))
                parents.callback(parent.terminate)
                fixture.wait_for(endpoint.is_socket, f'headless Weston {endpoint.name}')
            session = None
            try:
                login_env = env | {'XDG_RUNTIME_DIR': str(root / 'shared')}
                session = fixture.Session(root, login_env, 'niri', 1)
                with contextlib.ExitStack() as other_logins:
                    verify(root, args, session, other_logins, login_env)
                verify_ordinary_niri(root, args, parent_socket, env)
            except BaseException:
                if not args.logs and session is not None:
                    for name in ('dinit.log', 'niri.log', 'noctalia.log'):
                        source = session.root / name
                        if source.is_file():
                            print(source.read_text()[-4000:], file=sys.stderr)
                raise
            finally:
                try:
                    if args.logs:
                        files = [*parent_logs, root / 'before.png', root / 'shell.png', root / 'broker.log']
                        if session is not None:
                            files.extend(session.root / name for name in ('dinit.log', 'niri.log', 'noctalia.log'))
                        for source in files:
                            if source.is_file():
                                shutil.copy2(source, args.logs / source.name)
                        for runtime in (root / 'login.2', root / 'ordinary-on'):
                            for name in ('dinit.log', 'niri.log', 'noctalia.log'):
                                source = runtime / name
                                if source.is_file():
                                    shutil.copy2(source, args.logs / f'{runtime.name}-{name}')
                finally:
                    if session is not None:
                        session.cleanup()


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--recording-broker':
        broker(sys.argv[2], Path(sys.argv[3]))
    elif sys.argv[1:] == ['--audio-probe']:
        audio_probe()
    else:
        main()
