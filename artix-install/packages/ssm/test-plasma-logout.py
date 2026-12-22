#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Exercise a staged plasma-shutdown with simulated peers on one private bus.

Usage: python3 test-plasma-logout.py /absolute/path/to/plasma-shutdown
Requires dbus-daemon, dbus-python and PyGObject. No real power calls.
"""
import os
from pathlib import Path
import select
import subprocess as sp
import sys
import tempfile
import time

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib


class KSMServer(dbus.service.Object):
    @dbus.service.method('org.kde.KSMServerInterface', out_signature='b')
    def closeSession(self):
        self.events.append('ksm')
        if self.ksm == 'error':
            raise dbus.DBusException('fixture KSMServer error')
        return self.ksm == 'accept'

    @dbus.service.method('org.kde.KSMServerInterface')
    def resetLogout(self):
        self.events.append('reset')


class NativeKSMServer(dbus.service.Object):
    @dbus.service.method('org.qtproject.Qt.QCoreApplication')
    def quit(self):
        self.events.append('native-ksm')


class KWin(dbus.service.Object):
    @dbus.service.method('org.kde.KWin.Session', out_signature='b')
    def closeWaylandWindows(self):
        self.events.append('wayland')
        return self.accept

    @dbus.service.method('org.kde.KWin.Session')
    def quit(self):
        self.events.append('native-kwin')


class Login1(dbus.service.Object):
    @dbus.service.method('org.freedesktop.login1.Manager', in_signature='b')
    def PowerOff(self, interactive):
        assert interactive
        assert not self.helper_has_run.exists(), 'helper ran before simulated power acceptance'
        self.events.append('power')
        if not self.accept:
            raise dbus.DBusException('fixture power denial')


def inside(executable):
    DBusGMainLoop(set_as_default=True)
    session = dbus.SessionBus()
    owned = [dbus.service.BusName(name, bus=session, do_not_queue=True) for name in
             ('org.kde.ksmserver', 'org.kde.KWin', 'org.freedesktop.login1')]
    ksm = KSMServer(owned[0], '/KSMServer')
    native = NativeKSMServer(owned[0], '/MainApplication')
    kwin = KWin(owned[1], '/Session')
    login = Login1(owned[2], '/org/freedesktop/login1')
    context = GLib.MainContext.default()

    def dispatch_until(test):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            while context.pending():
                context.iteration(False)
            if test():
                return
            time.sleep(.01)
        raise AssertionError('timed out dispatching mock peers')

    with tempfile.TemporaryDirectory(prefix='plasma-logout-') as path:
        root = Path(path)
        config = root / 'config'
        config.mkdir()
        (config / 'ksmserverrc').write_text('[General]\nloginMode=emptySession\n')
        marker = root / 'executed'
        helper = root / 'end-session'
        env = dict(os.environ, HOME=path, XDG_CONFIG_HOME=str(config), XDG_CONFIG_DIRS=str(root / 'absent'),
                   DBUS_SYSTEM_BUS_ADDRESS=os.environ['DBUS_SESSION_BUS_ADDRESS'])

        def test(kind, expected, *, runtime=True, ksm_result='accept', wayland=True, power=False, allow_power=True):
            marker.unlink(missing_ok=True)
            helper.unlink(missing_ok=True)
            if kind == 'dangling':
                helper.symlink_to(root / 'does-not-exist')
            elif kind != 'absent':
                script = '#!/does-not-exist\n' if kind == 'bad-exec' else (
                    f'#!/bin/sh\ntouch {marker}\nexit {3 if kind == "failure" else 0}\n')
                helper.write_text(script)
                helper.chmod(0o600 if kind == 'not-executable' else 0o700)
            local = env.copy()
            if runtime is True:
                local['SESSION_RUNTIME_DIR'] = path
            elif runtime is False:
                local.pop('SESSION_RUNTIME_DIR', None)
            else:
                local['SESSION_RUNTIME_DIR'] = runtime
            ksm.ksm, kwin.accept, login.accept = ksm_result, wayland, allow_power
            login.helper_has_run = marker
            events = []
            for obj in (ksm, native, kwin, login):
                obj.events = events
            with (root / 'shutdown.log').open('w+') as log, sp.Popen([executable], env=local, stdout=log, stderr=log) as proc:
                try:
                    dispatch_until(lambda: session.name_has_owner('org.kde.Shutdown') or proc.poll() is not None)
                    assert proc.poll() is None
                    method = 'logoutAndShutdown' if power else 'logout'
                    sp.run(['gdbus', 'call', '--session', '--dest', 'org.kde.Shutdown', '--object-path',
                            '/Shutdown', '--method', 'org.kde.Shutdown.' + method], check=True, timeout=5,
                           stdout=sp.DEVNULL)
                    dispatch_until(lambda: proc.poll() is not None)
                    dispatch_until(lambda: 'reset' not in expected or 'reset' in events)
                    log.seek(0)
                    evidence = log.read()
                    assert events == [event for event in expected if event != 'helper'], (kind, events, evidence)
                    assert marker.exists() == ('helper' in expected), (kind, events, evidence)
                finally:
                    if proc.poll() is None:
                        proc.kill()

        test('success', ['ksm', 'wayland', 'helper'])
        test('success', ['ksm', 'wayland', 'power', 'helper'], power=True)
        test('success', ['ksm', 'wayland', 'power', 'reset'], power=True, allow_power=False)
        test('success', ['ksm'], ksm_result='veto')
        test('success', ['ksm', 'wayland', 'reset'], wayland=False)
        test('success', ['ksm', 'reset'], ksm_result='error')
        test('dangling', ['ksm', 'wayland', 'reset'], power=True)
        test('not-executable', ['ksm', 'wayland', 'reset'], power=True)
        test('bad-exec', ['ksm', 'wayland', 'reset'])
        test('failure', ['ksm', 'wayland', 'reset', 'helper'])
        test('absent', ['ksm', 'wayland', 'reset'], runtime='not-absolute')
        test('absent', ['ksm', 'wayland', 'native-ksm', 'native-kwin'])
        test('absent', ['ksm', 'wayland', 'native-ksm', 'native-kwin'], runtime=False, ksm_result='error')
    print('Plasma native/supervised logout, veto, helper failures and simulated power passed')


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--inside':
        inside(Path(sys.argv[2]))
    else:
        binary = Path(sys.argv[1]).resolve(strict=True)
        # Always spawn a private bus with no external D-Bus activation.
        with tempfile.TemporaryDirectory(prefix='plasma-logout-bus-') as directory:
            config = Path(directory) / 'bus.conf'
            config.write_text('''<busconfig><type>session</type><auth>EXTERNAL</auth>
<listen>unix:tmpdir=/tmp</listen><policy context="default"><allow own="*"/>
<allow send_destination="*"/><allow receive_sender="*"/></policy></busconfig>''')
            with sp.Popen(['dbus-daemon', f'--config-file={config}', '--nofork', '--print-address=1'],
                          stdout=sp.PIPE, text=True) as bus:
                try:
                    assert select.select([bus.stdout], [], [], 5)[0]
                    address = bus.stdout.readline().strip()
                    assert address.startswith('unix:')
                    sp.run([sys.executable, __file__, '--inside', binary],
                           env=dict(os.environ, DBUS_SESSION_BUS_ADDRESS=address), check=True)
                finally:
                    bus.terminate()
