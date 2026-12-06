#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Exercise packaged edges with stub processes; never use a system supervisor."""
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess as sp
import sys
import tempfile
import time


def check(init, definitions):
    assert os.geteuid() != 0, 'use an unprivileged fixture supervisor'
    with tempfile.TemporaryDirectory(prefix='provider-order-') as directory:
        root = Path(directory)
        sv = root / 'services'
        sv.mkdir()
        runner = root / 'run'
        runner.write_text('''#!/bin/sh
set -eu
cd "$1"
name=$2
if [ "$name" = seat-powerd ]; then
    [ ! -e reject-power ] || exit 1
    touch entered-power
    while [ ! -e release-power ]; do sleep .02; done
fi
touch "started-$name"
case $name in
    seat-contextd|sessiond)
        mkdir "running-$name"  # overlap would fail startup
        trap 'sleep .15; rmdir "running-$name"; exit' TERM
        printf '\\n' >&3
        while :; do sleep .02; done ;;
    seat-powerd|logind-compat) printf '\\n' >&3 ;;
esac
exec sleep 60
''')
        runner.chmod(0o755)
        services = ('seat-deviced', 'seat-powerd', 'seat-contextd', 'sessiond',
                    'logind-compat', 'greetd-seat0', 'greetd-seat1')
        group = 'seat-service-providers'
        for name in services:
            command = shlex.join([str(runner), str(root), name])
            if init == 's6':
                src = definitions / name
                dst = sv / name
                shutil.copytree(src, dst)
                for edge in (dst / 'dependencies.d').iterdir():
                    if edge.name not in (*services, group):
                        edge.unlink()  # drop stock infrastructure; never run it here
                (dst / 'run').write_text('#!/bin/sh\nexec ' + command + '\n')
                (dst / 'run').chmod(0o755)
                if name == 'seat-powerd':
                    (dst / 'timeout-up').write_text('1200\n')
            else:
                lines = []
                for line in (definitions / name).read_text().splitlines():
                    if line.startswith('command ='):
                        line = 'command = ' + command
                    elif line.startswith('depends-on =') and line.split()[-1] not in (*services, group + '.target'):
                        continue
                    elif line.startswith('start-timeout =') and name == 'seat-powerd':
                        line = 'start-timeout = 1'
                    lines.append(line)
                (sv / name).write_text('\n'.join(lines) + '\n')

        def wait_for(path):
            until = time.monotonic() + 4
            while not path.exists():
                assert time.monotonic() < until, f'timed out waiting for {path.name}'
                time.sleep(.02)

        if init == 's6':
            shutil.copytree(definitions / group, sv / group)
            scan, live, compiled = (root / name for name in ('scan', 'live', 'compiled'))
            scan.mkdir()
            sp.run(['s6-rc-compile', compiled, sv], check=True, timeout=5)
            supervisor = sp.Popen(['s6-svscan', scan], start_new_session=True)
            try:
                wait_for(scan / '.s6-svscan/control')
                sp.run(['s6-rc-init', '-c', compiled, '-l', live, scan], check=True, timeout=5)
            except BaseException:
                os.killpg(supervisor.pid, signal.SIGKILL)
                supervisor.wait()
                raise
            change = ['s6-rc', '-l', live, '-t', '3500']
            start = [*change, '-u', 'change']
            stop = [*change, '-d', 'change']
            shutdown = ['s6-svscanctl', '-t', scan]
            down = ['s6-rc', '-l', live, '-t', '3000', '-da', 'change']
        else:
            for node in (group + '.target', group + '.d'):
                src = definitions / node
                if src.is_dir():
                    shutil.copytree(src, sv / node, symlinks=True)
                else:
                    shutil.copyfile(src, sv / node)
            (sv / 'boot').write_text('type = internal\n')
            control = root / 'socket'
            supervisor = sp.Popen(['dinit', '--user', '-d', sv, '-p', control], start_new_session=True)
            try:
                wait_for(control)
            except BaseException:
                os.killpg(supervisor.pid, signal.SIGKILL)
                supervisor.wait()
                raise
            ctl = ['dinitctl', '--user', '-p', control]
            start = [*ctl, 'start']
            stop = [*ctl, 'stop']
            shutdown = ['dinitctl', '--user', '-p', control, 'shutdown']
            down = None

        transition = None
        try:
            # Starting a greeter with compat installed still does not start compat.
            transition = sp.Popen([*start, 'greetd-seat0'])
            wait_for(root / 'entered-power')
            assert not (root / 'started-seat-contextd').exists()
            assert not (root / 'started-greetd-seat0').exists()
            (root / 'release-power').touch()
            assert transition.wait(timeout=5) == 0
            sp.run([*start, 'greetd-seat1'], check=True, timeout=5)
            for name in services:
                if name in ('sessiond', 'logind-compat'):
                    assert not (root / ('started-' + name)).exists()
                else:
                    wait_for(root / ('started-' + name))

            # An ordered stop/start must let the old context and session
            # processes exit, even with deliberately slow shutdown handlers.
            # Keep contextd explicitly active while stopping its last greeter.
            sp.run([*start, 'seat-contextd'], check=True, timeout=5)
            for name in ('greetd-seat0', 'greetd-seat1'):
                sp.run([*stop, name], check=True, timeout=5)
            for name in ('seat-contextd', 'sessiond'):
                sp.run([*start, name], check=True, timeout=5)
                assert (root / ('running-' + name)).is_dir()
                sp.run([*stop, name], check=True, timeout=5)
                assert not (root / ('running-' + name)).exists()
                sp.run([*start, name], check=True, timeout=5)
            if down:
                sp.run(down, check=True, timeout=5)
            else:
                for name in ('sessiond', 'seat-contextd', group + '.target', 'seat-powerd'):
                    sp.run([*stop, name], check=True, timeout=5)
            for path in root.glob('started-*'):
                path.unlink()
            (root / 'reject-power').touch()
            assert sp.run([*start, 'greetd-seat0'], timeout=6).returncode != 0
            assert not (root / 'started-seat-contextd').exists()
            assert not (root / 'started-greetd-seat0').exists()
        finally:
            if transition is not None and transition.poll() is None:
                transition.kill()
                transition.wait()
            try:
                sp.run(shutdown, timeout=4, check=True)
                supervisor.wait(timeout=4)
            finally:
                if supervisor.poll() is None:
                    os.killpg(supervisor.pid, signal.SIGKILL)
                    supervisor.wait()
        print(f'{init}: greeter ordering, required provider failure, and ordered restart passed')


if __name__ == '__main__':
    assert sys.argv[1] in ('s6', 'dinit')
    check(sys.argv[1], Path(sys.argv[2]))
