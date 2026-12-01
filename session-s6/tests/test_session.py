# SPDX-License-Identifier: GPL-3.0-only
import importlib.machinery
import importlib.util
import os
import struct
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

MODULE = Path(sys.argv.pop(1))
loader = importlib.machinery.SourceFileLoader('session', str(MODULE))
spec = importlib.util.spec_from_loader(loader.name, loader)
session = importlib.util.module_from_spec(spec)
loader.exec_module(session)

MOCK = '''#!/usr/bin/env python3
import os,sys,time,signal
from pathlib import Path
name=Path(sys.argv[0]).name
with open(os.environ['TEST_LOG'],'a') as f: f.write(name+' '+' '.join(sys.argv[1:])+'\\n')
if name == 's6-svscan':
    assert 'SEAT_CONTEXTD_AUTHORITY_FD' in os.environ
    assert int(os.environ['SEAT_CONTEXTD_AUTHORITY_FD']) >= 64
    os.fstat(int(os.environ['SEAT_CONTEXTD_AUTHORITY_FD']))
    Path(sys.argv[1],'pid').write_text(str(os.getpid()))
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    while True: time.sleep(.1)
else:
    assert 'SEAT_CONTEXTD_AUTHORITY_FD' not in os.environ
if name == 's6-rc' and '-d' in sys.argv:
    time.sleep(.6)
    if os.environ.get('FAIL_DOWN'): sys.exit(9)
if name == 's6-svscanctl':
    os.kill(int(Path(sys.argv[2],'pid').read_text()),signal.SIGTERM)
'''


class LauncherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='session-fixture-')
        self.root = Path(self.tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.runtime = self.root / 'runtime'
        self.runtime.mkdir(mode=0o700)
        self.source = self.root / 'source'
        self.source.mkdir()
        for tool in ('s6-svscan', 's6-svscanctl', 's6-rc', 's6-rc-init', 's6-rc-compile'):
            file = self.bin / tool
            file.write_text(MOCK)
            file.chmod(0o755)
        self.readfd, self.writefd = os.pipe()
        self.env = dict(os.environ, PATH=str(self.bin) + ':' + os.environ['PATH'],
                        XDG_RUNTIME_DIR=str(self.runtime), SEAT_CONTEXTD_AUTHORITY_FD=str(self.readfd),
                        TEST_LOG=str(self.root / 'log'))
        self.children = []

    def tearDown(self):
        for child in self.children:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=10)
            child.stderr.close()
        os.close(self.readfd)
        os.close(self.writefd)
        self.tmp.cleanup()

    def start(self, profile='plasma', **env):
        before = set(self.runtime.iterdir())
        command = [sys.executable, str(MODULE), 'launch', profile]
        if profile == 'plain': command += ['--scan-source', str(self.source)]
        child = subprocess.Popen(command, env=dict(self.env, **env), pass_fds=(self.readfd,), stderr=subprocess.PIPE)
        self.children.append(child)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            new = {p for p in set(self.runtime.iterdir()) - before if p.name.startswith('sglogin-')}
            if new:
                directory = new.pop()
                if (directory / 'scan/pid').exists():
                    time.sleep(.15)
                    return child, directory
            if child.poll() is not None:
                self.fail(child.stderr.read().decode())
            time.sleep(.02)
        self.fail('startup timeout')

    def request(self, directory, message=session.STOP):
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
            peer.settimeout(3)
            peer.connect(str(directory / 'control'))
            peer.sendall(message)
            return peer.recv(32)

    def test_accept_before_down_duplicate_and_owned_paths(self):
        child, directory = self.start()
        start = time.monotonic()
        self.assertEqual(self.request(directory), session.ACK)
        self.assertLess(time.monotonic() - start, .4)
        self.assertIsNone(child.poll())
        self.assertEqual(self.request(directory), session.ACK)
        self.assertEqual(child.wait(timeout=10), 0)
        log = (self.root / 'log').read_text()
        self.assertIn(f's6-rc -l {directory}/live -d change plasma-session', log)
        self.assertEqual(log.count('-d change plasma-session'), 1)
        self.assertIn(f's6-svscanctl -t {directory}/scan', log)
        self.assertFalse(directory.exists())
        self.assertTrue(self.runtime.exists())

    def test_malformed_does_not_stop(self):
        child, directory = self.start()
        self.assertEqual(self.request(directory, b'SGSTOP1\nextra'), b'')
        self.assertIsNone(child.poll())
        self.assertEqual(self.request(directory, b'X' * 1000), b'')
        self.assertEqual(self.request(directory), session.ACK)
        self.assertEqual(child.wait(timeout=10), 0)

    def test_reject_descriptor_bearing_stop(self):
        child, directory = self.start()
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
            peer.settimeout(3)
            peer.connect(str(directory / 'control'))
            peer.sendmsg([session.STOP], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, struct.pack('i', self.readfd))])
            self.assertEqual(peer.recv(32), b'')
        self.assertIsNone(child.poll())
        self.assertEqual(self.request(directory), session.ACK)
        self.assertEqual(child.wait(timeout=10), 0)

    def test_noctalia_uses_only_its_fixed_bundle(self):
        child, directory = self.start('noctalia')
        self.assertEqual(self.request(directory), session.ACK)
        self.assertEqual(child.wait(timeout=10), 0)
        log = (self.root / 'log').read_text()
        self.assertIn('-u change noctalia-session', log)
        self.assertIn('-d change noctalia-session', log)
        self.assertNotIn('change plasma-session', log)

    def test_filtered_activation_never_starts_graph_or_shared_manager(self):
        data = self.root / 'data'
        services = data / 'dbus-1/services'
        services.mkdir(parents=True)
        names = ('org.freedesktop.systemd1', 'org.kde.Startup', 'org.kde.Solid.PowerManagement', 'org.example.Ordinary')
        for name in names:
            (services / (name + '.service')).write_text('[D-BUS Service]\nName=' + name + '\nExec=/bin/false\n')
        (services / 'invalid.service').write_text('[D-BUS Service]\nName=../escape\nExec=/bin/false\n')
        parent = self.root / 'private'
        parent.mkdir(mode=0o700)
        result = session.activation_directory(parent, [data], 'plasma')
        self.assertEqual({p.name for p in result.iterdir()}, {'org.example.Ordinary.service'})
        self.assertFalse((parent / 'escape.service').exists())

    def test_private_bus_cannot_inherit_supervisor_capability(self):
        child, directory = self.start()
        children = Path(f'/proc/{child.pid}/task/{child.pid}/children').read_text().split()
        tree = int((directory / 'scan/pid').read_text())
        bus = next(int(pid) for pid in children if int(pid) != tree)
        bus_env = Path(f'/proc/{bus}/environ').read_bytes()
        self.assertNotIn(b'SEAT_CONTEXTD_AUTHORITY_FD=', bus_env)
        supervisor_env = Path(f'/proc/{tree}/environ').read_bytes().split(b'\x00')
        authority = next(item.split(b'=', 1)[1] for item in supervisor_env if item.startswith(b'SEAT_CONTEXTD_AUTHORITY_FD='))
        self.assertGreaterEqual(int(authority), 64)
        self.assertFalse(Path(f'/proc/{bus}/fd/{int(authority)}').exists())
        self.assertEqual(self.request(directory), session.ACK)
        self.assertEqual(child.wait(timeout=10), 0)

    def test_two_logins_plain_no_cross_teardown(self):
        one, directory1 = self.start('plain')
        two, directory2 = self.start('plain')
        self.assertNotEqual(directory1, directory2)
        helper_env = dict(self.env, SGLOGIN_SESSION_CONTROL=str(directory1 / 'control'))
        helper = subprocess.run([sys.executable, str(MODULE), 'stop'], env=helper_env, timeout=5)
        self.assertEqual(helper.returncode, 0)
        self.assertEqual(one.wait(timeout=10), 0)
        self.assertIsNone(two.poll())
        self.assertTrue((directory2 / 'bus').exists())
        self.assertEqual(self.request(directory2), session.ACK)
        self.assertEqual(two.wait(timeout=10), 0)
        self.assertNotIn('s6-rc ', (self.root / 'log').read_text())

    def test_down_failure_not_reported_success(self):
        child, directory = self.start(FAIL_DOWN='1')
        self.assertEqual(self.request(directory), session.ACK)
        self.assertEqual(child.wait(timeout=10), 1)
        self.assertIn('s6-svscanctl -t', (self.root / 'log').read_text())

    def test_control_failure_and_no_arbitrary_stop_arguments(self):
        env = dict(self.env, SGLOGIN_SESSION_CONTROL=str(self.root / 'missing'))
        result = subprocess.run([sys.executable, str(MODULE), 'stop'], env=env, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        result = subprocess.run([sys.executable, str(MODULE), 'stop', 'other-session'], env=env, capture_output=True)
        self.assertNotEqual(result.returncode, 0)

    def test_shared_authority_original_retained_cloexec(self):
        old = os.environ.get(session.AUTH)
        os.environ[session.AUTH] = str(self.readfd)
        try:
            os.set_inheritable(self.readfd, True)
            self.assertEqual(session.authority(), self.readfd)
            self.assertFalse(os.get_inheritable(self.readfd))
            self.assertEqual(os.environ[session.AUTH], str(self.readfd))
            os.fstat(self.readfd)
            self.assertNotIn(session.AUTH, session.clean_environment())
        finally:
            if old is None: os.environ.pop(session.AUTH, None)
            else: os.environ[session.AUTH] = old

if __name__ == '__main__':
    unittest.main()
