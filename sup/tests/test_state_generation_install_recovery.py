"""Crash recovery guarantees for the public state_generation.install path."""
import base64
import hashlib
import json
from pathlib import Path
import sys
import subprocess
import tempfile
import threading
import unittest
import io
import contextlib
import os
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pr_lifecycle
import state_generation
from repair_projection import installed
from sup.tests.test_repair_counter_projection import adopted


def record(raw):
    return dict(data=base64.b64encode(raw).decode(), sha256=hashlib.sha256(raw).hexdigest())


class InstallRecovery(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name) / 'state'; self.state.mkdir()
        # This fixture exercises whole-set install recovery, not counter
        # authority. Keep its incoming files ordinary worker-installable data.
        self.names = ('fixture-record-17.json', 'repair-notes-17.md')
        self.old = {name: ('old ' + name).encode() for name in self.names}
        for name, raw in self.old.items(): (self.state / name).write_bytes(raw)
        self.baseline = state_generation.snapshot(self.state, 'sknana')
        self.new = {name: ('new ' + name).encode() for name in self.names}
        self.incoming = dict(version=1, files={name: record(raw) for name, raw in self.new.items()},
                             deleted=[], equal_hashes={}, counter_projections={})

    def install(self):
        return state_generation.install(self.state, self.incoming, self.baseline, worker_output=True)

    def assert_old(self):
        for name, raw in self.old.items(): self.assertEqual((self.state / name).read_bytes(), raw)

    def assert_new(self):
        for name, raw in self.new.items(): self.assertEqual((self.state / name).read_bytes(), raw)

    def test_crash_before_journal_keeps_old_set(self):
        original = pr_lifecycle.save
        def fail(path, value, **kwargs):
            if path.name == '.state-install.json': raise OSError('before journal')
            return original(path, value, **kwargs)
        with patch.object(pr_lifecycle, 'save', side_effect=fail), self.assertRaises(OSError): self.install()
        state_generation.snapshot(self.state, 'sknana'); self.assert_old()

    def test_crash_after_prepared_rolls_back_and_next_install_commits(self):
        original = pr_lifecycle.save
        def fail(path, value, **kwargs):
            result = original(path, value, **kwargs)
            if path.name == '.state-install.json' and value['phase'] == 'prepared': raise OSError('after prepared')
            return result
        with patch.object(pr_lifecycle, 'save', side_effect=fail), self.assertRaises(OSError): self.install()
        self.assertTrue((self.state / '.state-install.json').exists())
        with self.assertRaisesRegex(ValueError, 'pending recovery'):
            state_generation.snapshot(self.state, 'sknana')
        self.assert_old()
        self.assertTrue((self.state / '.state-install.json').exists())
        self.install(); self.assert_new()

    def test_mid_apply_failure_recovers_to_new_set(self):
        original = pr_lifecycle.os.replace; fired = False
        def fail(src, dst):
            nonlocal fired
            if Path(dst).name == self.names[0] and not fired:
                fired = True; raise OSError('mid apply')
            return original(src, dst)
        with patch.object(pr_lifecycle.os, 'replace', side_effect=fail), self.assertRaises(ValueError): self.install()
        self.assertTrue(pr_lifecycle.recover_install_set(self.state))
        state_generation.snapshot(self.state, 'sknana'); self.assert_new()

    def test_crash_after_apply_before_cleanup_recovers_idempotently(self):
        original = Path.unlink; fired = False
        def fail(path, *args, **kwargs):
            nonlocal fired
            if Path(path).name == '.state-install.json' and not fired:
                fired = True; raise OSError('after apply')
            return original(path, *args, **kwargs)
        with patch.object(Path, 'unlink', fail), self.assertRaises(ValueError): self.install()
        self.assertTrue(pr_lifecycle.recover_install_set(self.state))
        self.assert_new()
        self.assertFalse(pr_lifecycle.recover_install_set(self.state))

    def test_snapshot_refuses_journal_without_recovery(self):
        original = pr_lifecycle.save
        def fail(path, value, **kwargs):
            result = original(path, value, **kwargs)
            if path.name == '.state-install.json' and value['phase'] == 'committed': raise OSError('committed')
            return result
        with patch.object(pr_lifecycle, 'save', side_effect=fail), self.assertRaises(OSError): self.install()
        self.assert_old()
        journal = self.state / '.state-install.json'
        root_name = json.loads(journal.read_text())['directory']
        stage = self.state / root_name
        with self.assertRaisesRegex(ValueError, 'pending recovery'):
            state_generation.snapshot(self.state, 'sknana')
        self.assertTrue(journal.exists())
        self.assertTrue(stage.exists())
        self.assertTrue(pr_lifecycle.recover_install_set(self.state))
        state_generation.snapshot(self.state, 'sknana')
        self.assert_new()
        self.assertFalse((self.state / '.state-install.json').exists())

    def test_lifecycle_check_recovers_committed_set_before_later_writes(self):
        self.leave_journal('committed')
        self.assertTrue((self.state / '.state-install.json').exists())

        # The ordinary claim/lifecycle boundary must finish the committed
        # generation before it can read lifecycle state or permit a claim.
        pr_lifecycle.transact(self.state, 17, 'check')
        self.assert_new()
        self.assertFalse((self.state / '.state-install.json').exists())

        # A write made after recovery must remain authoritative on later calls;
        # no stale committed journal may replay over it.
        later = b'later lifecycle-adjacent write'
        (self.state / self.names[0]).write_bytes(later)
        pr_lifecycle.transact(self.state, 17, 'stop')
        self.assertEqual((self.state / self.names[0]).read_bytes(), later)

    def test_lifecycle_mutation_fails_closed_when_recovery_fails(self):
        with patch.object(pr_lifecycle, 'recover_install_set', side_effect=ValueError('pending recovery')):
            with self.assertRaisesRegex(ValueError, 'pending recovery'):
                pr_lifecycle.transact(self.state, 17, 'stop')
        self.assertFalse((self.state / 'pr-lifecycle-17.json').exists())

    def test_committed_recovery_refuses_newer_maintenance_write(self):
        self.leave_journal('committed')
        newer = b'maintenance save after interrupted install\n'
        pr_lifecycle.save(self.state / self.names[0], newer.decode(), text=True, durable=True)
        journal = self.state / '.state-install.json'
        before = journal.read_bytes()
        failure = None
        try:
            pr_lifecycle.recover_install_set(self.state)
        except ValueError as exc:
            failure = exc
        self.assertIsNotNone(failure)
        self.assertRegex(str(failure), 'pending recovery.*changed after journal')
        self.assertEqual((self.state / self.names[0]).read_bytes(), newer)
        self.assertEqual(journal.read_bytes(), before)
        self.assertTrue(journal.exists())

    def test_committed_recovery_validates_last_sorted_member_before_replacing_any(self):
        self.leave_journal('committed')
        last = self.names[-1]
        newer = b'newer write to the last sorted member\n'
        (self.state / last).write_bytes(newer)
        with self.assertRaisesRegex(ValueError, 'pending recovery.*changed after journal'):
            pr_lifecycle.recover_install_set(self.state)
        self.assertEqual((self.state / self.names[0]).read_bytes(), self.old[self.names[0]])
        self.assertEqual((self.state / last).read_bytes(), newer)
        self.assertTrue((self.state / '.state-install.json').exists())

    def test_prepared_rollback_refuses_mismatch_and_restores_own_target(self):
        self.leave_journal('prepared')
        journal = self.state / '.state-install.json'
        (self.state / self.names[0]).write_bytes(self.new[self.names[0]])
        self.assertTrue(pr_lifecycle.recover_install_set(self.state))
        self.assert_old()
        self.assertFalse(journal.exists())

        self.leave_journal('prepared')
        newer = b'newer unrelated writer\n'
        (self.state / self.names[0]).write_bytes(newer)
        with self.assertRaisesRegex(ValueError, 'pending recovery.*changed during rollback'):
            pr_lifecycle.recover_install_set(self.state)
        self.assertEqual((self.state / self.names[0]).read_bytes(), newer)
        self.assertTrue(journal.exists())

    def test_cli_validates_root_before_recovery(self):
        alias = Path(self.temp.name) / 'state-alias'
        alias.symlink_to(self.state, target_is_directory=True)
        missing = Path(self.temp.name) / 'not-bound'
        for op in ('snapshot', 'baseline', 'exchange'):
            with self.subTest(op=op, root='symlink'):
                args = [op, str(alias)]
                if op == 'baseline': args.append(str(Path(self.temp.name) / 'baseline.json'))
                if op == 'exchange': args.append('khalidWorks')
                with patch.object(sys, 'argv', ['state_generation.py', *args]), \
                     patch.object(sys, 'stdin', io.StringIO('{}')), \
                     patch.object(pr_lifecycle, 'recover_install_set') as recover:
                    with self.assertRaisesRegex(ValueError, 'symlink state root'):
                        state_generation.main()
                recover.assert_not_called()
            with self.subTest(op=op, root='missing'):
                args = [op, str(missing)]
                if op == 'baseline': args.append(str(Path(self.temp.name) / 'baseline.json'))
                if op == 'exchange': args.append('khalidWorks')
                with patch.object(sys, 'argv', ['state_generation.py', *args]), \
                     patch.object(sys, 'stdin', io.StringIO('{}')), \
                     patch.object(pr_lifecycle, 'recover_install_set') as recover:
                    with self.assertRaises(FileNotFoundError):
                        state_generation.main()
                recover.assert_not_called()

    def test_lock_free_snapshot_does_not_sweep_live_install_stages(self):
        for pause_after_prepared in (False, True):
            with self.subTest(pause_after_prepared=pause_after_prepared):
                # Start each case from the same stable old generation.
                for name, raw in self.old.items(): (self.state / name).write_bytes(raw)
                entered = threading.Event(); release = threading.Event(); outcomes = []
                original = pr_lifecycle.save
                def pause(path, value, **kwargs):
                    if path.name == '.state-install.json' and value['phase'] == 'prepared':
                        if pause_after_prepared: original(path, value, **kwargs)
                        entered.set()
                        if not release.wait(5): raise TimeoutError('test did not release install')
                        if not pause_after_prepared: return original(path, value, **kwargs)
                        return None
                    return original(path, value, **kwargs)
                def run_install():
                    try: self.install()
                    except BaseException as exc: outcomes.append(exc)
                with patch.object(pr_lifecycle, 'save', side_effect=pause):
                    writer = threading.Thread(target=run_install)
                    writer.start()
                    self.assertTrue(entered.wait(5), 'install did not reach prepared boundary')
                    journal = self.state / '.state-install.json'
                    if pause_after_prepared:
                        root = self.state / json.loads(journal.read_text())['directory']
                        with self.assertRaisesRegex(ValueError, 'pending recovery'):
                            state_generation.snapshot(self.state, 'sknana')
                        self.assertTrue(journal.exists())
                        self.assertTrue(root.exists())
                    else:
                        roots = list(self.state.glob('.state-install-*'))
                        self.assertTrue(roots)
                        state_generation.snapshot(self.state, 'sknana')
                        self.assertTrue(all(root.exists() for root in roots))
                    release.set(); writer.join(5)
                    self.assertFalse(writer.is_alive(), 'install remained wedged')
                self.assertEqual(outcomes, [])
                self.assertFalse((self.state / '.state-install.json').exists())
                self.assert_new()

    def test_journal_flushes_are_durable(self):
        original = pr_lifecycle.save; calls = []
        def observe(path, value, **kwargs):
            if path.name == '.state-install.json': calls.append((value['phase'], kwargs.get('durable')))
            return original(path, value, **kwargs)
        with patch.object(pr_lifecycle, 'save', side_effect=observe): self.install()
        self.assertEqual(calls, [('prepared', True), ('committed', True)])

    def test_preimage_stages_are_fsynced_before_prepared_journal_save(self):
        original_fsync = pr_lifecycle.os.fsync
        original_save = pr_lifecycle.save
        events = []; pre_stages = []
        def observe_fsync(fd):
            try: path = Path(os.readlink('/proc/self/fd/' + str(fd)))
            except OSError: path = None
            events.append(('fsync', path))
            return original_fsync(fd)
        def observe_save(path, value, **kwargs):
            if path.name == '.state-install.json' and value['phase'] == 'prepared':
                pre_stages.extend(self.state / row['pre_stage'] for row in value['members'].values() if row['pre_stage'])
                events.append(('prepared-save', None))
            return original_save(path, value, **kwargs)
        with patch.object(pr_lifecycle.os, 'fsync', side_effect=observe_fsync), \
             patch.object(pr_lifecycle, 'save', side_effect=observe_save):
            self.install()
        prepared = next(index for index, event in enumerate(events) if event[0] == 'prepared-save')
        flushed_before_save = {path for kind, path in events[:prepared] if kind == 'fsync'}
        self.assertTrue(pre_stages)
        self.assertTrue(set(pre_stages) <= flushed_before_save)

    def test_new_nested_ancestors_are_fsynced_before_journal_unlink(self):
        name = 'plan-pr-agreement-observations/197/observation.json'
        ancestors = [self.state / 'plan-pr-agreement-observations',
                     self.state / 'plan-pr-agreement-observations' / '197']
        events = []
        original_fsync = pr_lifecycle.os.fsync
        original_unlink = Path.unlink
        def observe_fsync(fd):
            try: path = Path(os.readlink('/proc/self/fd/' + str(fd)))
            except OSError: path = None
            events.append(('fsync', path))
            return original_fsync(fd)
        def observe_unlink(path, *args, **kwargs):
            if Path(path).name == '.state-install.json': events.append(('journal-unlink', Path(path)))
            return original_unlink(path, *args, **kwargs)
        with patch.object(pr_lifecycle.os, 'fsync', side_effect=observe_fsync), \
             patch.object(Path, 'unlink', observe_unlink):
            pr_lifecycle.install_set(self.state, {name: b'observation'})
        unlink_index = next(index for index, event in enumerate(events) if event[0] == 'journal-unlink')
        flushed_before_unlink = {path for kind, path in events[:unlink_index] if kind == 'fsync'}
        self.assertTrue(set(ancestors) <= flushed_before_unlink, repr(events))
        self.assertIn(self.state, flushed_before_unlink)
        self.assertEqual((self.state / name).read_bytes(), b'observation')

    def test_public_install_fsyncs_nested_parents_before_journal_save(self):
        name = 'plan-pr-agreement-observations/197/observation.json'
        before = state_generation.snapshot(self.state, 'sknana')
        incoming = dict(version=1, files={name: record(b'observation')}, deleted=[], equal_hashes={})
        ancestors = [self.state / 'plan-pr-agreement-observations',
                     self.state / 'plan-pr-agreement-observations' / '197']
        events = []
        original_fsync = pr_lifecycle.os.fsync
        original_save = pr_lifecycle.save
        def observe_fsync(fd):
            try: path = Path(os.readlink('/proc/self/fd/' + str(fd)))
            except OSError: path = None
            events.append(('fsync', path))
            return original_fsync(fd)
        def observe_save(path, value, **kwargs):
            if path.name == '.state-install.json' and value['phase'] == 'prepared':
                events.append(('prepared-save', None))
            return original_save(path, value, **kwargs)
        with patch.object(pr_lifecycle.os, 'fsync', side_effect=observe_fsync), \
             patch.object(pr_lifecycle, 'save', side_effect=observe_save):
            state_generation.install(self.state, incoming, before, worker_output=True)
        save_index = next(index for index, event in enumerate(events) if event[0] == 'prepared-save')
        flushed_before_save = {path for kind, path in events[:save_index] if kind == 'fsync'}
        self.assertTrue(set(ancestors) <= flushed_before_save, repr(events))
        self.assertIn(self.state, flushed_before_save)

    def test_empty_and_identical_sets_skip_journaling_and_preserve_inode(self):
        path = self.state / self.names[0]; inode = path.stat().st_ino
        original = pr_lifecycle.save; calls = []
        def observe(path, value, **kwargs):
            if path.name == '.state-install.json': calls.append(value['phase'])
            return original(path, value, **kwargs)
        with patch.object(pr_lifecycle, 'save', side_effect=observe):
            pr_lifecycle.install_set(self.state, {})
            pr_lifecycle.install_set(self.state, {self.names[0]: self.old[self.names[0]]})
        self.assertEqual(calls, [])
        self.assertEqual(path.stat().st_ino, inode)

    def test_install_routes_through_install_set(self):
        original = pr_lifecycle.install_set; calls = []
        def observe(*args, **kwargs): calls.append(True); return original(*args, **kwargs)
        with patch.object(pr_lifecycle, 'install_set', side_effect=observe): self.install()
        self.assertTrue(calls)

    def leave_journal(self, phase):
        original = pr_lifecycle.save
        def interrupt(path, value, **kwargs):
            result = original(path, value, **kwargs)
            if path.name == '.state-install.json' and value['phase'] == phase:
                raise OSError('simulated process interruption')
            return result
        with patch.object(pr_lifecycle, 'save', side_effect=interrupt), self.assertRaises(OSError):
            self.install()

    def test_cli_snapshot_baseline_exchange_recover_prepared_and_committed_journals(self):
        remote = json.dumps(state_generation.snapshot(self.state, 'sknana'))
        for op in ('snapshot', 'baseline', 'exchange'):
            for phase, expected in (('prepared', 'old'), ('committed', 'new')):
                with self.subTest(op=op, phase=phase):
                    (self.state / '.state-install.json').unlink(missing_ok=True)
                    for root in self.state.glob('.state-install-*'):
                        import shutil; shutil.rmtree(root)
                    for name, raw in self.old.items(): (self.state / name).write_bytes(raw)
                    self.leave_journal(phase)
                    baseline_path = Path(self.temp.name) / 'baseline.json'
                    args = [op, str(self.state)]
                    if op == 'baseline': args.append(str(baseline_path))
                    if op == 'exchange': args.append('khalidWorks')
                    output = io.StringIO()
                    with patch.object(sys, 'argv', ['state_generation.py', *args]), \
                         patch.object(sys, 'stdin', io.StringIO(remote)), \
                         contextlib.redirect_stdout(output):
                        state_generation.main()
                    (self.assert_old if expected == 'old' else self.assert_new)()
                    self.assertFalse((self.state / '.state-install.json').exists())
                    if op == 'baseline': self.assertTrue(json.loads(baseline_path.read_text())['files'])
                    state_generation.snapshot(self.state, 'sknana')

    def test_revision_cli_refuses_pending_journal_without_waiting_for_mutex(self):
        self.leave_journal('prepared')
        journal = self.state / '.state-install.json'
        journal_before = journal.read_bytes()
        root = self.state / json.loads(journal_before)['directory']
        stage_before = {p.name: p.read_bytes() for p in root.iterdir()}
        with (self.state / '.claimlock.mutex').open('a') as lock:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
            result = subprocess.run(
                [sys.executable, str(Path(state_generation.__file__)), 'revision', str(self.state), '17'],
                capture_output=True, text=True, timeout=3,
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('pending recovery', result.stderr)
        self.assert_old()
        self.assertEqual(journal.read_bytes(), journal_before)
        self.assertEqual({p.name: p.read_bytes() for p in root.iterdir()}, stage_before)

    def test_forged_directory_stage_and_member_are_rejected(self):
        for field, value in (('directory', '../victim'), ('directory', '.'),
                             ('stage', '../victim/0'), ('member', '../victim')):
            with self.subTest(field=field):
                # Build a well-bound journal so each specific malformed value is what fails validation.
                name = 'fixture-record-17.json' if field != 'member' else '../victim/keep'
                directory = '.state-install-' + '1' * 32
                stage = directory + '/0'
                if field == 'directory': directory = value; stage = value + '/0'
                if field == 'stage': stage = value
                root = self.state / ('.state-install-' + '1' * 32); root.mkdir(exist_ok=True)
                (root / '0').write_bytes(self.new['fixture-record-17.json'])
                members = {name: dict(stage=stage, target_sha256=hashlib.sha256(self.new['fixture-record-17.json']).hexdigest(),
                    pre_sha256=None, pre_stage=None)}
                binding = hashlib.sha256(json.dumps(dict(directory=directory, members=members), sort_keys=True, separators=(',', ':')).encode()).hexdigest()
                row = dict(version=2, phase='committed', directory=directory, members=members, binding_sha256=binding)
                (self.state / '.state-install.json').write_text(json.dumps(row))
                victim = self.state.parent / 'victim'; victim.mkdir(exist_ok=True); (victim / 'keep').write_text('safe')
                with self.assertRaisesRegex(ValueError, 'invalid or incomplete'):
                    pr_lifecycle.recover_install_set(self.state)
                self.assertTrue((victim / 'keep').exists())
                (self.state / '.state-install.json').unlink()
                import shutil; shutil.rmtree(root)

    def test_orphan_stage_is_swept(self):
        orphan = self.state / ('.state-install-' + 'a' * 32); orphan.mkdir(); (orphan / '0').write_bytes(b'x')
        nested = self.state / 'owner-grants'; nested.mkdir()
        recovery_tmp = nested / ('.state-recover-' + 'b' * 32); recovery_tmp.write_bytes(b'x')
        pr_lifecycle.recover_install_set(self.state)
        self.assertFalse(orphan.exists())
        self.assertFalse(recovery_tmp.exists())

    def test_derived_receipt_bookkeeping_is_idempotent_after_replay(self):
        (self.state / 'fixcount-7').write_text('1\n')
        adopted(self.state, baseline=1)
        source = state_generation.snapshot(self.state, 'khalidWorks')
        incoming = dict(files=source['files'], counter_projections=source['counter_projections'])
        installed(self.state, incoming, set())
        receipt = self.state / '.counter-projections' / '7.json'
        first = receipt.read_bytes()
        installed(self.state, incoming, set())
        self.assertEqual(receipt.read_bytes(), first)


if __name__ == '__main__': unittest.main()
