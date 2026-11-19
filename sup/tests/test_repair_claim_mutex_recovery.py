"""Recovery-aware claim mutex and durability boundary regressions."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pr_lifecycle


class ClaimMutexRecovery(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name) / 'state'
        self.state.mkdir()

    def test_recovery_runs_only_after_mutex_is_held(self):
        observed = []
        def recover(state):
            fd = os.open(Path(state) / '.claimlock.mutex', os.O_RDONLY)
            try:
                import fcntl
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                observed.append(True)
            finally:
                os.close(fd)
        with patch.object(pr_lifecycle, 'recover_install_set', side_effect=recover):
            with pr_lifecycle.claim_mutex(self.state):
                self.assertTrue(observed)

    def test_value_and_io_recovery_errors_are_typed_refusals(self):
        for error in (ValueError('conflicting committed journal'), OSError('recovery read failed')):
            with self.subTest(error=type(error).__name__), \
                 patch.object(pr_lifecycle, 'recover_install_set', side_effect=error), \
                 self.assertRaises(pr_lifecycle.InstallRecoveryRefused):
                with pr_lifecycle.claim_mutex(self.state):
                    self.fail('protected operation entered after refusal')

    def test_symlink_and_nonregular_mutex_are_refused(self):
        mutex = self.state / '.claimlock.mutex'
        target = self.state / 'target'
        target.touch()
        mutex.symlink_to(target)
        with self.assertRaises(pr_lifecycle.InstallRecoveryRefused):
            with pr_lifecycle.claim_mutex(self.state):
                self.fail('symlink mutex accepted')
        mutex.unlink()
        mutex.mkdir()
        with self.assertRaises(pr_lifecycle.InstallRecoveryRefused):
            with pr_lifecycle.claim_mutex(self.state):
                self.fail('directory mutex accepted')

    def test_nonblocking_contention_returns_without_waiting(self):
        import fcntl
        mutex = self.state / '.claimlock.mutex'
        mutex.touch()
        with mutex.open('a') as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                with pr_lifecycle.claim_mutex(self.state, blocking=False):
                    pass

    def test_apply_locked_remains_lock_neutral_under_caller_lock(self):
        import fcntl
        mutex = self.state / '.claimlock.mutex'
        script = """import fcntl,sys\nfrom pathlib import Path\ns=Path(sys.argv[1]); f=(s/'.claimlock.mutex').open('a'); fcntl.flock(f,fcntl.LOCK_EX)\nimport pr_lifecycle\npr_lifecycle.apply_locked(s,17,'check')\n"""
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(Path(__file__).resolve().parents[1]))
        result = subprocess.run([sys.executable, '-B', '-c', script, str(self.state)],
                                env=env, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr.decode())

    def test_creation_adapter_refuses_before_protected_code(self):
        from repair_lifecycle.creation import locked
        with patch.object(pr_lifecycle, 'recover_install_set', side_effect=ValueError('bad journal')):
            with self.assertRaises(pr_lifecycle.InstallRecoveryRefused):
                with locked(self.state):
                    self.fail('creation entered after recovery refusal')

    def test_snapshot_install_refuses_before_snapshot_read(self):
        import claim_snapshot
        with patch.object(pr_lifecycle, 'recover_install_set', side_effect=ValueError('bad journal')):
            with self.assertRaises(pr_lifecycle.InstallRecoveryRefused):
                claim_snapshot.install(self.state / 'missing-snapshot.json', self.state, 17)

    def test_collection_and_owner_refuse_before_protected_reads(self):
        import primary_evidence
        from owner_continuation import ask_stopped
        record = self.state / 'primary-evidence-collection-17.json'
        with patch.object(pr_lifecycle, 'recover_install_set', side_effect=OSError('recovery io')):
            with self.assertRaises(pr_lifecycle.InstallRecoveryRefused):
                primary_evidence.collection(record, 17, 'a' * 40, 'begin')
            with self.assertRaisesRegex(ValueError, 'state install recovery refused'):
                ask_stopped(self.state, 17)
        self.assertFalse(record.exists())

    def test_reconcile_refusal_is_one_exact_critical_alert_without_mutation(self):
        import primary_evidence
        alert = self.state / 'ESCALATE-17'
        alert.write_text('retained')
        with patch.object(pr_lifecycle, 'recover_install_set', side_effect=ValueError('conflicting journal')):
            result = primary_evidence.reconcile(self.state, 0)
        self.assertEqual(result, {'state-install-recovery-refused':
                                  ('CRIT', 'state install recovery refused: conflicting journal')})
        self.assertEqual(alert.read_text(), 'retained')

    def test_initial_pending_cli_refuses_before_probe_or_write(self):
        (self.state / '.state-install.json').write_text('{')
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1',
                   PYTHONPATH=str(Path(__file__).resolve().parents[1]))
        result = subprocess.run([sys.executable, '-B', 'sup/task_custody.py',
                                 'initial-pending', str(self.state), 'slot-a'],
                                env=env, capture_output=True, text=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertIn('state install recovery refused:', result.stderr)
        self.assertFalse((self.state / 'initial-publications').exists())

    def test_existing_directory_and_all_ancestors_are_fsynced(self):
        nested = self.state / 'a' / 'b'
        nested.mkdir(parents=True)
        seen = []
        original = os.fsync
        def observe(fd):
            seen.append(Path(os.readlink(f'/proc/self/fd/{fd}')))
            return original(fd)
        with patch.object(pr_lifecycle.os, 'fsync', side_effect=observe):
            pr_lifecycle.ensure_durable_directory(self.state, nested)
        self.assertTrue({self.state, self.state / 'a', nested} <= set(seen), seen)


if __name__ == '__main__':
    unittest.main()
