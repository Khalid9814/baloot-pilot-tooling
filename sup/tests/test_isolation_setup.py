"""Bubblewrap setup attribution must never grant the agent a /newroot bypass."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from isolation_audit import access_events, seal, sha, verify
from isolation_policy import digest, surface
from sup.tests.test_isolation import fixture_config


LIVE = Path('/home/khalid/work/baloot-autopilot3/baloot-state/isolation/'
            '20261112T022949Z-c54948b2d9ca')


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = fixture_config(self.root)
        # Round 2 audits execs too: the fixture shell needs its declared mount.
        self.config['ro'].append('/bin')
        self.config.update(surface(self.config))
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

    def staging_sequence(self):
        # Exact bwrap setup from trace.3680739, before mounting /newroot.
        return ('1.110 chdir("/tmp")         = 0\n'
                '1.120 mkdir("newroot", 0755) = 0\n'
                '1.130 mount("newroot", "newroot", NULL, MS_MGC_VAL|MS_BIND|MS_REC|MS_SILENT, NULL) = 0\n'
                '1.140 mkdir("oldroot", 0755) = 0\n'
                '1.150 pivot_root("/tmp", "oldroot") = 0\n'
                '1.160 chdir("/")            = 0\n')

    def test_staging_pivot_keeps_exact_declared_setup_until_final_pivot(self):
        self.setup.write_text(self.staging_sequence()+self.setup.read_text().replace(
            '1.500 clone', '1.450 pivot_root(".", ".")  = 0\n1.500 clone'))
        events = self.certify()
        verify(self.root)
        self.assertEqual([e['setup_path'] for e in events if e.get('phase') == 'bwrap-setup'],
                         ['/usr', '/dev/null'])

    def test_staging_pivot_never_grants_agent_or_post_handoff_access(self):
        setup = self.staging_sequence()+self.setup.read_text()
        agent = self.agent.read_text()
        outside = 'openat(AT_FDCWD, "/newroot/usr", O_RDONLY|O_CLOEXEC|O_PATH) = 3</newroot/usr>\n'
        for phase in ('after-final-pivot', 'after-clone', 'command-before-exec', 'agent'):
            with self.subTest(phase=phase):
                self.setup.write_text(setup.replace('1.500 clone',
                    '1.350 pivot_root(".", ".") = 0\n'+
                    ('1.400 '+outside if phase == 'after-final-pivot' else '')+'1.500 clone'))
                self.agent.write_text(agent)
                if phase == 'after-clone':
                    self.insert(self.setup, '1.550 '+outside.rstrip())
                elif phase == 'command-before-exec':
                    self.agent.write_text('1.550 '+outside+agent)
                elif phase == 'agent':
                    self.insert(self.agent, '2.000 openat(AT_FDCWD, "/etc/shadow", O_RDONLY) = 3</etc/shadow>')
                events = self.certify()
                denied = [e for e in events if e.get('opened') and e['would_deny']]
                self.assertEqual(len(denied), 1)
                self.assertNotIn('phase', denied[0])
                with self.assertRaisesRegex(ValueError, 'escaped'): verify(self.root)

    def test_staging_pivot_requires_exact_successful_sequence_once(self):
        sequence = self.staging_sequence()
        original = self.setup.read_text()
        for bad in (sequence.replace('"/tmp", "oldroot"', '"/other", "oldroot"'),
                    sequence.replace('pivot_root("/tmp", "oldroot") = 0',
                                     'pivot_root("/tmp", "oldroot") = -1 EPERM'),
                    sequence.replace('1.120 mkdir("newroot", 0755) = 0\n', ''),
                    sequence.replace('chdir("/")            = 0', 'chdir("/") = -1 EPERM'),
                    sequence+sequence):
            with self.subTest(sequence=bad):
                self.setup.write_text(bad+original)
                self.certify()
                with self.assertRaisesRegex(ValueError, 'escaped'): verify(self.root)

    def test_undeclared_setup_denies(self):
        self.setup.write_text(self.setup.read_text().replace('/newroot/usr', '/newroot/etc/shadow'))
        events = self.certify()
        self.assertTrue(next(e for e in events if e['time'] == '1.200')['would_deny'])
        with self.assertRaisesRegex(ValueError, 'escaped'): verify(self.root)

    def test_setup_receipt_requires_rederivation_and_matching_hashes(self):
        self.certify()
        stale = json.loads((self.root / 'access.json').read_text())
        for event in stale:
            if event.get('phase') == 'bwrap-setup':
                event.pop('phase')
                event.pop('setup_path')
                event['would_deny'] = True
        (self.root / 'access.json').write_text(json.dumps(stale))
        seal(self.root, self.config, 'setup', 'prove', 0, True)
        with self.assertRaisesRegex(ValueError, 'derived access log differs'): verify(self.root)
        events, complete = access_events(self.root, self.config, 'prove')
        (self.root / 'access.json').write_text(json.dumps(events))
        with self.assertRaisesRegex(ValueError, 'modified'): verify(self.root)
        seal(self.root, self.config, 'setup', 'prove', 0, complete)
        verify(self.root)

    def test_setup_attribution_never_exempts_execs_or_signals(self):
        original = self.setup.read_text()
        for call in ('execve("/newroot/usr", [], 0x0)',
                     'execveat(5</newroot/usr>, "", [], 0x0, AT_EMPTY_PATH)',
                     'kill(102, SIGTERM)', 'tkill(102, SIGTERM)',
                     'tgkill(102, 102, SIGTERM)', 'pidfd_send_signal(5, SIGTERM, NULL, 0)'):
            with self.subTest(call=call):
                self.setup.write_text(original.replace('1.500 clone', '1.400 ' + call + ' = 0\n1.500 clone'))
                events, complete = access_events(self.root, self.config, 'prove')
                event = next(e for e in events if e['time'] == '1.400')
                self.assertTrue(event['would_deny'])
                self.assertNotIn('phase', event)
                self.assertEqual(complete, event.get('executed', False))
                (self.root / 'access.json').write_text(json.dumps(events))
                # Even a claimed successful receipt cannot bypass raw evidence.
                seal(self.root, self.config, 'setup', 'prove', 0, True)
                with self.assertRaisesRegex(ValueError, 'escaped|incomplete'): verify(self.root)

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
            # Round 2 adds exec/signal events; compare old events by identity,
            # never zip them against the expanded event stream.
            self.assertTrue(complete)
            previous = {(e['pid'], e['raw']): e for e in old}
            retained = [e for e in events if (e['pid'], e['raw']) in previous]
            self.assertEqual(len(old), len(retained))
            added = [e for e in events if (e['pid'], e['raw']) not in previous]
            self.assertEqual(len(added), 56)
            self.assertTrue(all(e['syscall'] in ('execve', 'kill') for e in added))
            changes = [(previous[(e['pid'], e['raw'])], e) for e in retained
                       if previous[(e['pid'], e['raw'])] != e]
            self.assertEqual(len(changes), 32)
            for a, b in changes:
                self.assertEqual(a['pid'], '4037386')
                self.assertTrue(a['opened'] and a['would_deny'])
                self.assertFalse(b['would_deny'])
                self.assertEqual(b['phase'], 'bwrap-setup')
                self.assertEqual(b['setup_path'], a['path'].removeprefix('/newroot'))
                self.assertEqual(a, {**{k: v for k, v in b.items() if k not in ('phase', 'setup_path')},
                                     'would_deny': True})
            self.assertFalse(any(e['would_deny'] and (e.get('opened') or e.get('connected') or e.get('executed')) for e in events))
            signals = [e for e in events if e.get('signalled')]
            self.assertEqual(len(signals), 1)
            self.assertFalse(signals[0]['would_deny'])
            self.assertEqual(signals[0]['target_pids'], ['4047637'])
            self.assertNotIn('phase', signals[0])
            # Internal signals now certify, but stale derived data still fails.
            seal(root, config, receipt['run_id'], receipt['mode'], 0, True)
            with self.assertRaisesRegex(ValueError, 'derived access log differs'): verify(root)
            (root / 'access.json').write_text(json.dumps(events))
            with self.assertRaisesRegex(ValueError, 'modified'): verify(root)
            # Preserve raw traces, config, proxy and commands; only a freshly
            # derived and sealed access log can certify the internal signal.
            seal(root, config, receipt['run_id'], receipt['mode'], 0, complete)
            verify(root)
        self.assertEqual(before, {p.name: sha(p) for p in LIVE.iterdir() if p.is_file()})


if __name__ == '__main__':
    unittest.main()
