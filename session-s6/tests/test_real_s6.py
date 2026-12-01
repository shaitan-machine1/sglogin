# SPDX-License-Identifier: GPL-3.0-only
"""Opt-in real s6 lifecycle with disposable commands, never a real desktop."""
import ast
import json
import os
from pathlib import Path
import shutil
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import time

module, graphs = map(Path, sys.argv[1:])
tools = os.environ.get('SGLOGIN_TEST_S6_BINDIR')
if not tools or any(not (Path(tools) / name).is_file() for name in
                    ('s6-svscan', 's6-svscanctl', 's6-rc', 's6-rc-init', 's6-rc-compile')):
    print('SKIP: supply explicit SGLOGIN_TEST_S6_BINDIR containing real s6/s6-rc tools')
    sys.exit(77)

MOCK = '''#!/usr/bin/env python3
import json,os,signal,time
from pathlib import Path
name=Path(__file__).name
root=Path(os.environ['FIXTURE_ROOT'])
fd=int(os.environ['SEAT_CONTEXTD_AUTHORITY_FD'])
assert fd >= 64
os.fstat(fd)
os.set_inheritable(fd,False)
assert 'SGLOGIN_SESSION_NOTIFY_FD' not in os.environ
try: os.fstat(3)
except OSError: pass
else: raise AssertionError('notification descriptor leaked into compositor')
def log(event):
    with open(root/'events','a') as out: out.write(name+' '+event+'\\n')
def stop(*_):
    log('stop')
    raise SystemExit(0)
signal.signal(signal.SIGTERM,stop)
signal.signal(signal.SIGINT,stop)
if name == 'niri':
    assert os.environ['LIBSEAT_BACKEND'] == 'seat-contextd'
    counter=root/'counter'
    count=int(counter.read_text())+1 if counter.exists() else 1
    counter.write_text(str(count))
    if count == 1:
        log('crash-before-ready')
        raise SystemExit(42)
    directory=Path(os.environ['SGLOGIN_SESSION_DIRECTORY'])
    temporary=directory/'display.tmp'
    temporary.write_text(json.dumps({'WAYLAND_DISPLAY':'fixture-wayland','NIRI_SOCKET':'fixture-niri'}))
    temporary.chmod(0o600)
    temporary.replace(directory/'display.env')
else:
    assert os.environ['WAYLAND_DISPLAY'] == 'fixture-wayland'
    assert os.environ['NIRI_SOCKET'] == 'fixture-niri'
log('ready')
while True: time.sleep(.05)
'''

with tempfile.TemporaryDirectory(prefix='real-session-s6-') as tmp:
    root = Path(tmp)
    binary = root / 'bin'
    binary.mkdir()
    runtime = root / 'runtime'
    runtime.mkdir(mode=0o700)
    data = root / 'graphs'
    data.mkdir()
    # Stage generated graph assets explicitly supplied by CTest. No installation
    # or assumed source-checkout layout, and no real desktop executable is used.
    original = module.read_text()
    parsed = ast.parse(original)
    old_bindir = next(ast.literal_eval(node.value) for node in parsed.body
                      if isinstance(node, ast.Assign)
                      and any(isinstance(t, ast.Name) and t.id == 'BINDIR' for t in node.targets))
    shutil.copytree(graphs / 'noctalia', data / 'noctalia')
    for run in (data / 'noctalia').glob('*/run'):
        run.write_text(run.read_text().replace(old_bindir + '/sglogin-session-service',
                                               str(binary / 'sglogin-session-service')))
    staged = root / 'session.py'
    lines = original.splitlines()
    lines = [('DATADIR = Path(' + repr(str(data)) + ')') if line.startswith('DATADIR = ')
             else ('BINDIR = ' + repr(str(binary))) if line.startswith('BINDIR = ')
             else line for line in lines]
    staged.write_text('\n'.join(lines) + '\n')
    service = binary / 'sglogin-session-service'
    service.write_text('#!/bin/sh\nexec ' + shlex.quote(sys.executable) + ' ' + shlex.quote(str(staged)) + ' service "$@"\n')
    service.chmod(0o755)
    for name in ('niri', 'noctalia'):
        path = binary / name
        path.write_text(MOCK)
        path.chmod(0o755)
    readfd, writefd = os.pipe()
    env = dict(os.environ, PATH=str(binary) + ':' + tools + ':' + os.environ['PATH'],
               FIXTURE_ROOT=str(root), XDG_RUNTIME_DIR=str(runtime),
               SEAT_CONTEXTD_AUTHORITY_FD=str(readfd))
    process = None
    try:
        with (root / 'stderr').open('w+') as stderr:
            process = subprocess.Popen([sys.executable, str(staged), 'launch', 'noctalia'],
                                       env=env, pass_fds=(readfd,), stderr=stderr)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise AssertionError('launcher exited: ' + (root / 'stderr').read_text())
                if (root / 'events').exists() and 'noctalia ready' in (root / 'events').read_text():
                    break
                time.sleep(.05)
            else:
                raise AssertionError('real supervisor readiness timeout: ' + (root / 'stderr').read_text())
            directory, = runtime.glob('sglogin-*')
            with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
                peer.settimeout(5)
                peer.connect(str(directory / 'control'))
                peer.sendall(b'SGSTOP1\n')
                assert peer.recv(32) == b'ACCEPT1\n'
            assert process.wait(timeout=20) == 0, (root / 'stderr').read_text()
            events = (root / 'events').read_text().splitlines()
            assert events.count('niri crash-before-ready') == 1, events
            assert events.count('niri ready') == 1, events
            assert events.count('noctalia ready') == 1, events
            assert events.index('noctalia stop') < events.index('niri stop'), events
            assert not directory.exists()
            os.fstat(readfd)  # original capability remains caller-owned
            print('PASS: real s6 restart/readiness, high authority FD, notification isolation and ordered logout')
    finally:
        if process is not None and process.poll() is None:
            process.send_signal(signal.SIGTERM)
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        os.close(readfd)
        os.close(writefd)
