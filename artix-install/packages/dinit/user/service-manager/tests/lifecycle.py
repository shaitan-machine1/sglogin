#!/usr/bin/env python3
"""Run only inside check-dinit-user.sh's disposable, unprivileged fixture."""
# SPDX-License-Identifier: GPL-3.0-only
import os
from pathlib import Path
import select
import socket
import subprocess
import time


HOME = Path(os.environ['HOME'])
RUNTIME = Path(os.environ['XDG_RUNTIME_DIR'])
SERVICES = HOME / '.config/dinit.d'
BOOT = SERVICES / 'boot'
SOCKET = RUNTIME / 'dinitctl'
BUS = RUNTIME / 'bus'
MANAGER = '/usr/libexec/user-service-manager'


def await_condition(check, message):
    until = time.monotonic() + 5
    while not check():
        assert time.monotonic() < until, message
        time.sleep(.02)


def run_manager(check):
    # Use the same transport as sessiond's credential-stage readiness FD.
    ready, launcher = socket.socketpair()
    rfd, wfd = ready.fileno(), launcher.fileno()
    with (HOME / 'manager.log').open('w+') as log:
        try:
            manager = subprocess.Popen([MANAGER, '--ready-fd', str(wfd)], pass_fds=(wfd,),
                                       stdout=log, stderr=log)
        finally:
            launcher.close()
        try:
            check(manager, rfd)
        except Exception:
            log.seek(0)
            print(log.read(), flush=True)
            raise
        finally:
            ready.close()
            if manager.poll() is None:
                manager.terminate()
            manager.wait(timeout=6)
    await_condition(lambda: not SOCKET.exists() and not BUS.exists(),
                    'stale dinit control or user bus socket after teardown')


def expect_ready(manager, fd):
    assert select.select([fd], [], [], 5)[0], 'missing sessiond readiness'
    data = b''
    while True:
        assert select.select([fd], [], [], 1)[0], 'readiness FD did not close'
        chunk = os.read(fd, 4096)
        if not chunk:
            break
        data += chunk
    assert data == os.fsencode(SOCKET) + b'\0'
    assert os.readlink(f'/proc/{manager.pid}/exe') == '/usr/bin/dinit'
    assert manager.poll() is None


def default_boot(manager, fd):
    expect_ready(manager, fd)
    assert (SERVICES / 'boot.d').is_dir()
    assert BOOT.read_bytes() == Path('/usr/share/dinit-user-service-manager/boot').read_bytes()
    assert not BUS.exists(), 'package-installed service started without enablement'
    status = subprocess.check_output(['dinitctl', '--user', 'list'], text=True, timeout=5)
    assert 'dbus' not in status, status
    subprocess.run(['dinitctl', '--user', 'enable', 'dbus'], check=True, timeout=5)
    assert (SERVICES / 'boot.d/dbus').is_symlink()
    check_bus()


def check_bus():
    await_condition(BUS.exists, 'user bus socket did not appear')
    subprocess.run(['gdbus', 'call', '--address', f'unix:path={BUS}',
                    '--dest', 'org.freedesktop.DBus', '--object-path', '/org/freedesktop/DBus',
                    '--method', 'org.freedesktop.DBus.ListNames'], check=True, timeout=5)


def enabled_boot(manager, fd):
    expect_ready(manager, fd)
    check_bus()


def delayed_boot(manager, fd):
    await_condition(lambda: SOCKET.exists() and (HOME / 'entered').exists(),
                    'dinit did not reach the delayed startup')
    # Socket readiness must arrive even though the required service is still blocked.
    expect_ready(manager, fd)
    assert BOOT.read_text() == custom
    (HOME / 'release').touch()
    subprocess.run(['dinitctl', '--user', 'start', 'boot'], check=True, timeout=5)
    check_bus()


if __name__ == '__main__':
    assert os.getuid() != 0 and HOME == Path('/home/test') and RUNTIME == Path('/run/user/1000')
    assert not SERVICES.exists() and not SOCKET.exists()
    run_manager(default_boot)
    run_manager(enabled_boot)

    custom = BOOT.read_text() + 'depends-on = slow\n'
    BOOT.write_text(custom)
    slow = SERVICES / 'slow'
    slow.write_text(f'type = process\ncommand = {HOME}/delay\nready-notification = pipefd:3\n')
    delay = HOME / 'delay'
    delay.write_text('#!/bin/sh\ntouch "$HOME/entered"\n'
                     'while [ ! -f "$HOME/release" ]; do sleep .02; done\n'
                     'printf "\\n" >&3\nexec 3>&-\nexec sleep 60\n')
    delay.chmod(0o700)
    run_manager(delayed_boot)

    print('dinit user manager: explicit user bus enablement, socket readiness, and teardown passed')
