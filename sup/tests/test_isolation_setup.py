"""Bubblewrap setup attribution must never grant the agent a /newroot bypass."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from isolation_audit import access_events, seal, sha, verify
from isolation_policy import digest
from sup.tests.test_isolation import fixture_config


LIVE = Path('/home/khalid/work/baloot-autopilot3/baloot-state/isolation/'
            '20261112T022949Z-c54948b2d9ca')


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = fixture_config(self.root)
        (self.root / 'config.json').write_text(json.dumps(self.config))
        # The production argv mentions the marker before the shell opens it.
        (self.root / 'trace.100').write_text(
            '1.000 execve("/usr/bin/bwrap", ["bwrap", "--ro-bind", "marker", '
            '"/run/iso-agent-start"], 0x0 /* 0 vars */) = 0\n'
            '1.100 clone(child_stack=NULL, flags=CLONE_NEWNS|CLONE_NEWUSER|CLONE_NEWPID|SIGCHLD) = 101\n'
            '4.000 +++ exited with 0 +++\n')
        self.setup = self.root / 'trace.101'
        self.setup.write_text(
            '1.200 openat(AT_FDCWD</>, "/newroot/usr", O_RDONLY|O_CLOEXEC|O_PATH) = 5</newroot/usr>\n'
            '1.300 openat(AT_FDCWD</>, "/newroot/dev/null", O_RDONLY|O_CLOEXEC|O_PATH) = 5</newroot/dev/null>\n'
            '1.500 clone(child_stack=NULL, flags=SIGCHLD) = 2 /* 102 in strace\'s PID NS */\n'
            '4.000 +++ killed by SIGKILL +++\n')
        self.agent = self.root / 'trace.102'
        self.agent.write_text(
            '1.600 execve("/bin/sh", ["/bin/sh"], 0x0 /* 0 vars */) = 0\n'
            '1.700 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n'
            '1.800 execve("/usr/bin/node", ["node"], 0x0 /* 0 vars */) = 0\n'
            '4.000 +++ exited with 0 +++\n')
        rows = [dict(seq=1, event='start'), dict(seq=2, event='complete', ok=True)]
        for row in rows:
            row.update(run_id='setup', config_hash=digest(self.config))
        (self.root / 'proxy.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows))
        (self.root / 'commands.json').write_text(json.dumps(dict(
            version=1, agent_failed=False, commands=[dict(exit_code=0, status='completed')])))

    def certify(self, mode='prove'):
        events, complete = access_events(self.root, self.config, mode)
        self.assertTrue(complete)
        (self.root / 'access.json').write_text(json.dumps(events))
        seal(self.root, self.config, 'setup', mode, 0, complete)
        return events

    def insert(self, trace, line):
        trace.write_text(trace.read_text().replace('4.000 +++', line + '\n4.000 +++'))

    def test_declared_setup_passes(self):
        for mode in ('prove', 'enforce'):
            with self.subTest(mode=mode):
                events = self.certify(mode)
                verify(self.root)
                setup = [e for e in events if e['pid'] == '101']
                self.assertEqual(len(setup), 2)
                self.assertEqual([e['setup_path'] for e in setup], ['/usr', '/dev/null'])
                self.assertTrue(all(e['phase'] == 'bwrap-setup' and not e['would_deny'] for e in setup))

    def test_undeclared_setup_denies(self):
        self.setup.write_text(self.setup.read_text().replace('/newroot/usr', '/newroot/etc/shadow'))
        events = self.certify()
        self.assertTrue(next(e for e in events if e['time'] == '1.200')['would_deny'])
        with self.assertRaisesRegex(ValueError, 'escaped'): verify(self.root)

    def test_agent_after_exec_denies(self):
        original = self.agent.read_text()
        for path in ('/etc/shadow', '/newroot/usr', '/newroot/dev/null'):
            with self.subTest(path=path):
                self.agent.write_text(original)
                self.insert(self.agent, f'2.000 openat(AT_FDCWD, "{path}", O_RDONLY|O_CLOEXEC|O_PATH) = 3<{path}>')
                self.certify()
                with self.assertRaisesRegex(ValueError, 'escaped'): verify(self.root)

    def test_setup_pid_cannot_keep_exemption_after_boundary(self):
        original = self.setup.read_text()
        for boundary in (
                '1.350 execve("/usr/bin/node", ["node"], 0x0) = 0',
                '1.350 execveat(3</usr/bin/node>, "", [], 0x0, AT_EMPTY_PATH) = 0',
                '1.350 execve("/absent", [], 0x0) = -1 ENOENT',
                '1.350 pivot_root(".", ".") = 0',
                '1.350 chroot("/newroot") = 0',
                '1.350 clone(child_stack=NULL, flags=SIGCHLD) = -1 EAGAIN',
                '1.350 clone3({flags=SIGCHLD}, 88) = -1 ENOSYS',
                '1.350 fork() = -1 EAGAIN',
                '1.350 vfork() = -1 EAGAIN'):
            with self.subTest(boundary=boundary):
                self.setup.write_text(original.replace('1.500 clone', boundary + '\n'
                    '1.400 openat(AT_FDCWD, "/newroot/usr", O_RDONLY|O_CLOEXEC|O_PATH) = 3</newroot/usr>\n1.500 clone'))
                self.certify()
                with self.assertRaisesRegex(ValueError, 'escaped'): verify(self.root)

    def test_non_setup_opens_and_descendants_denied(self):
        original = self.setup.read_text()
        for before, after in (
                ('O_RDONLY|O_CLOEXEC|O_PATH', 'O_RDONLY'),
                ('O_RDONLY|O_CLOEXEC|O_PATH', 'O_WRONLY|O_PATH'),
                ('/newroot/usr', '/newroot/usr/undeclared-child'),
                ('/newroot/usr', '/newroot/run/unlisted'),
                ('/newroot/dev/null', '/newroot/dev/unlisted'),
                ('/newroot/usr', '/newrootish/usr')):
            with self.subTest(after=after):
                self.setup.write_text(original.replace(before, after))
                self.certify()
                with self.assertRaisesRegex(ValueError, 'escaped'): verify(self.root)

    def test_open_result_outside_newroot_is_never_mapped(self):
        self.setup.write_text(self.setup.read_text().replace('5</newroot/usr>', '5</etc/shadow>'))
        self.certify()
        with self.assertRaisesRegex(ValueError, 'escaped'): verify(self.root)

    def test_only_initial_bwrap_namespace_child_qualifies(self):
        launcher = self.root / 'trace.100'
        original = launcher.read_text()
        for before, after in (('/usr/bin/bwrap', '/usr/bin/node'),
                              ('CLONE_NEWNS|', ''),
                              ('1.100 clone', '1.050 execve("/usr/bin/node", [], 0x0) = 0\n1.100 clone')):
            with self.subTest(after=after):
                launcher.write_text(original.replace(before, after))
                self.certify()
                with self.assertRaisesRegex(ValueError, 'escaped'): verify(self.root)

    def test_later_bwrap_exec_is_not_setup(self):
        self.insert(self.agent, '2.000 execve("/usr/bin/bwrap", ["bwrap"], 0x0) = 0\n'
            '2.100 openat(AT_FDCWD, "/newroot/usr", O_RDONLY|O_CLOEXEC|O_PATH) = 3</newroot/usr>')
        self.certify()
        with self.assertRaisesRegex(ValueError, 'escaped'): verify(self.root)

    def test_command_child_before_exec_does_not_inherit_setup(self):
        self.agent.write_text('1.550 openat(AT_FDCWD, "/newroot/usr", '
            'O_RDONLY|O_CLOEXEC|O_PATH) = 3</newroot/usr>\n' + self.agent.read_text())
        events = self.certify()
        self.assertTrue(next(e for e in events if e['time'] == '1.550')['would_deny'])
        with self.assertRaisesRegex(ValueError, 'escaped'): verify(self.root)

    def test_declared_writable_and_login_bind_targets_pass(self):
        targets = (self.config['cwd'], self.config['codex_home'] + '/auth.json')
        for i, target in enumerate(targets):
            line = f'1.4{i}0 openat(AT_FDCWD</>, "/newroot{target}", O_RDONLY|O_CLOEXEC|O_PATH) = 5</newroot{target}>'
            self.setup.write_text(self.setup.read_text().replace('1.500 clone', line + '\n1.500 clone'))
        events = self.certify()
        verify(self.root)
        self.assertTrue(set(targets).issubset({e.get('setup_path') for e in events}))

    def test_shadow_does_not_get_setup_exemption(self):
        events = self.certify('shadow')
        self.assertTrue(all(e['would_deny'] for e in events if e['pid'] == '101'))
        with self.assertRaisesRegex(ValueError, 'shadow'): verify(self.root)

    def test_strings_cannot_supply_setup_flags_or_boundaries(self):
        self.setup.write_text(self.setup.read_text().replace('1.500 clone',
            '1.350 openat(AT_FDCWD, "execve( pivot_root( clone(", O_RDONLY) = -1 ENOENT\n1.500 clone'))
        self.certify()
        verify(self.root)
        self.setup.write_text(self.setup.read_text().replace('O_RDONLY|O_CLOEXEC|O_PATH', 'O_RDONLY')
            .replace('"/newroot/usr"', '"/newroot/usr O_PATH"'))
        self.certify()
        with self.assertRaisesRegex(ValueError, 'escaped'): verify(self.root)


class LiveEvidenceTests(unittest.TestCase):
    @unittest.skipUnless(LIVE.is_dir(), 'read-only live evidence is available only on the investigation host')
    def test_live_copy_requires_rederivation_and_new_receipt(self):
        before = {p.name: sha(p) for p in LIVE.iterdir() if p.is_file()}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'evidence'
            shutil.copytree(LIVE, root)
            config = json.loads((root / 'config.json').read_text())
            receipt = json.loads((root / 'receipt.json').read_text())
            # The launcher sealed this run as failed after the original denial.
            with self.assertRaisesRegex(ValueError, 'launcher did not certify'):
                verify(root)
            old = json.loads((root / 'access.json').read_text())
            events, complete = access_events(root, config, receipt['mode'])
            self.assertTrue(complete)
            changes = [(a, b) for a, b in zip(old, events) if a != b]
            self.assertEqual(len(old), len(events))
            self.assertEqual(len(changes), 32)
            for a, b in changes:
                self.assertEqual(a['pid'], '4037386')
                self.assertTrue(a['opened'] and a['would_deny'])
                self.assertFalse(b['would_deny'])
                self.assertEqual(b['phase'], 'bwrap-setup')
                self.assertEqual(b['setup_path'], a['path'].removeprefix('/newroot'))
                self.assertEqual(a, {**{k: v for k, v in b.items() if k not in ('phase', 'setup_path')},
                                     'would_deny': True})
            self.assertFalse(any(e['would_deny'] and (e.get('opened') or e.get('connected')) for e in events))
            # Updating just the receipt still rejects stale derived events.
            seal(root, config, receipt['run_id'], receipt['mode'], 0, complete)
            with self.assertRaisesRegex(ValueError, 'derived access log differs'): verify(root)
            (root / 'access.json').write_text(json.dumps(events))
            with self.assertRaisesRegex(ValueError, 'modified'): verify(root)
            # Test-only replay: preserve raw traces, config, proxy and commands.
            seal(root, config, receipt['run_id'], receipt['mode'], 0, complete)
            verify(root)
        self.assertEqual(before, {p.name: sha(p) for p in LIVE.iterdir() if p.is_file()})


if __name__ == '__main__':
    unittest.main()
