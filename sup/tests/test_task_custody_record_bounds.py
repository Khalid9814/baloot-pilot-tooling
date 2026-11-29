"""Persisted Task custody records are bounded before they affect transitions."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
import task_custody as custody


class CustodyBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name) / 'baloot-state'
        self.state.mkdir()
        for name in ('task-leases', 'initial-publications', 'priority-queue'):
            (self.state / name).mkdir()
        self.repo = self.state.parent / 'baloot-runs' / 'run' / 'repo'
        self.repo.mkdir(parents=True)
        (self.repo / '.autopilot').mkdir()
        self.packet = 'TASK_CODE: B15-550\n'
        (self.repo / '.autopilot/task-packet.md').write_text(self.packet)
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(
            ['git', '-C', str(self.repo), '-c', 'user.name=Fixture', '-c',
             'user.email=fixture@example.invalid', 'add', '.'],
            check=True,
        )
        subprocess.run(
            ['git', '-C', str(self.repo), '-c', 'user.name=Fixture', '-c',
             'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture'],
            check=True,
        )
        subprocess.run(
            ['git', '-C', str(self.repo), 'checkout', '-qb', 'codex/b15-550'],
            check=True,
        )

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
        return path

    def padded(self, path, value, limit=None, oversize=False):
        if limit is None:
            limit = custody.RECORD_LIMIT
        raw = json.dumps(value).encode()
        path.write_bytes(raw + b' ' * (limit - len(raw) + int(oversize)))

    def lease(self, sid='B15-550'):
        return custody.reserve(
            self.state,
            'TASK_CODE: ' + sid + '\n',
            'khalidWorks',
            123,
            identity=dict(pid=123, boot='boot', created=1, observed=1),
        )

    def job_values(self, sid='B15-550'):
        lease = self.lease(sid)
        lease.update(phase='branching', run=str(self.repo.parent))
        custody.save(self.state / 'task-leases' / (sid + '.json'), lease)
        values = {key: '' for key in custody.INITIAL_FIELDS}
        values.update(
            W=str(self.repo.parent),
            SLOT='1',
            PLAN_NEXT=sid,
            TASK_LEASE_RECORD=json.dumps(lease),
            TASK_WORK_BRANCH='codex/' + sid.lower(),
            TASK_BASE_BRANCH='main',
        )
        return lease, values

    def initial_job(self, sid='B15-550'):
        lease, values = self.job_values(sid)
        path = custody.initial_save(self.state, values)
        return lease, values, path

    def test_oversized_lease_refuses_in_reserve_first_read(self):
        path = self.state / 'task-leases/B15-550.json'
        self.padded(path, dict(phase='terminal-held'), oversize=True)
        with patch('task_terminal.problem', return_value=None):
            with self.assertRaisesRegex(
                    ValueError,
                    'regular bounded repair record required: B15-550.json'):
                self.lease()

    def test_oversized_lease_refuses_in_reserve_second_read(self):
        self.write(
            self.state / 'task-leases/B15-550.json',
            dict(phase='terminal-held', task_code='B15-550'),
        )
        real_save = custody.save

        def save_then_pad(path, row):
            real_save(path, row)
            self.padded(Path(path), row, oversize=True)

        with patch('task_terminal.problem', return_value=None):
            with patch.object(custody, 'save', side_effect=save_then_pad):
                with self.assertRaisesRegex(
                        ValueError,
                        'regular bounded repair record required: B15-550.json'):
                    self.lease()

    def test_oversized_lease_refuses_in_update(self):
        row = self.lease()
        path = self.state / 'task-leases/B15-550.json'
        self.padded(path, row, oversize=True)
        with self.assertRaisesRegex(
                ValueError,
                'regular bounded repair record required: B15-550.json'):
            custody.update(self.state, 'B15-550', row['generation'])

    def test_oversized_lease_refuses_in_reconcile_first_snapshot(self):
        self.lease()
        path = self.state / 'task-leases/B15-550.json'
        original = path.read_bytes()
        self.padded(path, json.loads(original), oversize=True)

        def dead(unused_state, unused_host, unused_identity):
            path.write_bytes(original)
            return True

        with patch.object(custody, 'dead', side_effect=dead):
            with self.assertRaisesRegex(
                    ValueError,
                    'regular bounded repair record required: B15-550.json'):
                custody.reconcile(self.state, 'B15-550', lambda unused: False)

    def test_oversized_lease_refuses_in_reconcile_second_snapshot(self):
        self.lease()
        path = self.state / 'task-leases/B15-550.json'

        def effects(unused):
            row = json.loads(path.read_text())
            self.padded(path, row, oversize=True)
            return False

        with patch.object(custody, 'dead', return_value=True):
            with self.assertRaisesRegex(
                    ValueError,
                    'regular bounded repair record required: B15-550.json'):
                custody.reconcile(self.state, 'B15-550', effects)

    def test_oversized_records_keep_protects_conservative(self):
        lease_path = self.state / 'task-leases/held.json'
        self.padded(lease_path, dict(phase='released', run='42'), oversize=True)
        self.assertTrue(custody.protects(self.state, 42))
        lease_path.unlink()
        job_path = self.state / 'initial-publications/held.json'
        self.padded(
            job_path,
            dict(status='bound', values={'W': '42'}),
            oversize=True,
        )
        self.assertTrue(custody.protects(self.state, 42))

    def test_deeply_nested_lease_keeps_reap_run(self):
        pilot = self.state.parent / 'pilot'
        state = pilot / 'baloot-state'
        (state / 'task-leases').mkdir(parents=True)
        (state / 'task-leases/deep.json').write_text('[' * 100000)
        runs = pilot / 'baloot-runs'
        run = runs / 'old-run'
        (run / 'repo').mkdir(parents=True)
        os.utime(run, (1, 1))
        reap_path = ROOT / 'sup/reap.py'
        spec = importlib.util.spec_from_file_location('custody_bounds_reap', reap_path)
        reap = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = reap
        self.addCleanup(sys.modules.pop, spec.name, None)
        spec.loader.exec_module(reap)
        with patch.object(reap, 'used_paths', return_value=[]):
            with patch.object(reap, 'procs', return_value=[]):
                reap.A = str(pilot)
                result = reap.disk(
                    True,
                    runs=str(runs),
                    repo=str(pilot / 'missing'),
                )
                self.assertEqual(result[0], [])

    def test_oversized_lease_alert_does_not_stop_job_scan(self):
        oversized = self.state / 'task-leases/BAD.json'
        self.padded(oversized, dict(task_code='BAD'), oversize=True)
        bad_job = self.write(
            self.state / 'initial-publications/BAD.json',
            self.job_shape('BAD'),
        )
        original = bad_job.read_bytes()
        self.write(self.state / 'task-leases/GOOD.json', dict(task_code='GOOD'))
        good_job = self.write(
            self.state / 'initial-publications/GOOD.json',
            self.job_shape('GOOD'),
        )
        good_original = good_job.read_bytes()
        jobs = list(custody.initial_jobs(self.state, '1'))
        self.assertEqual([path.stem for path, unused in jobs], ['GOOD'])
        alert = json.loads(
            (self.state / 'ESCALATE-initial-BAD.json').read_text()
        )
        self.assertIn('invalid initial publication record: invalid task lease:', alert['reason'])
        self.assertEqual(bad_job.read_bytes(), original)
        self.assertEqual(good_job.read_bytes(), good_original)
        self.assertFalse((self.state / 'terminal-held').exists())

    def test_absent_optional_lease_keeps_initial_publication_yieldable(self):
        self.assertEqual(custody.RECORD_LIMIT, 1048576)
        lease_path = self.state / 'task-leases/B15-550.json'
        with self.assertRaises(FileNotFoundError) as error:
            custody.record_bytes(lease_path)
        self.assertEqual(str(error.exception), str(lease_path))
        job = self.write(
            self.state / 'initial-publications/B15-550.json',
            self.job_shape('B15-550'),
        )
        jobs = list(custody.initial_jobs(self.state, '1'))
        self.assertEqual([path for path, unused in jobs], [job])
        self.assertFalse(
            (self.state / 'ESCALATE-initial-B15-550.json').exists()
        )

    def job_shape(self, sid):
        values = {key: '' for key in custody.INITIAL_FIELDS}
        values.update(W='42', SLOT='1', PLAN_NEXT=sid)
        return dict(task_code=sid, status='pending', attempt=0, values=values)

    def test_oversized_initial_records_refuse_at_every_caller(self):
        path = self.state / 'initial-publications/B15-550.json'
        self.padded(path, self.job_shape('B15-550'), oversize=True)
        self.assertEqual(list(custody.initial_jobs(self.state, '1')), [])
        self.assertTrue(custody.protects(self.state, 42))
        self.reset_records()
        unused_lease, unused_values, path = self.initial_job()
        self.padded(path, json.loads(path.read_text()), oversize=True)
        with self.assertRaisesRegex(
                ValueError, 'initial publication held or in retry backoff'):
            custody.initial_start(self.state, 'B15-550')
        self.reset_records()
        self.test_scan_mutate_bounds_job_and_lease_snapshots()
        self.reset_records()
        self.test_initial_result_uses_bounded_job_reader()
        self.reset_records()
        self.test_initial_save_uses_bounded_existing_job_reader()
        self.reset_records()
        self.test_initial_next_bounds_each_job_and_lease_read()
        self.reset_records()
        self.test_cli_initial_done_uses_bounded_job_reader()

    def test_non_object_roots_and_deep_nesting_are_invalid_records(self):
        path = self.state / 'task-leases/invalid.json'
        for raw in (b'[1]', b'null', b'[' * 100000):
            with self.subTest(raw=raw[:8]):
                path.write_bytes(raw)
                with self.assertRaises(ValueError) as caught:
                    custody.record(path)
                self.assertEqual(str(caught.exception), 'invalid task custody record')

    def test_sparse_legacy_custody_objects_remain_readable(self):
        path = self.write(
            self.state / 'task-leases/sparse.json',
            dict(task_code='C', pr=None),
        )
        self.assertEqual(custody.record(path)[1], dict(task_code='C', pr=None))
        path = self.write(
            self.state / 'initial-publications/sparse.json',
            dict(generation='changed'),
        )
        self.assertEqual(custody.record(path)[1], dict(generation='changed'))

    def test_oversized_recovery_packet_is_refused_without_replacement(self):
        row = self.lease()
        path = self.state / 'task-leases/B15-550.json'
        row.update(host='khalidWorks', identity={}, phase='reserved')
        custody.save(path, row)
        dest = self.state / 'priority-queue/00-recovered-B15-550.md'
        dest.write_bytes(b'x' * (custody.RECORD_LIMIT + 1))
        with patch.object(custody, 'dead', return_value=True):
            with patch.object(custody, 'terminal_pr', return_value=None):
                with self.assertRaises(ValueError) as caught:
                    custody.reconcile(self.state, 'B15-550', lambda unused: False)
        self.assertEqual(
            str(caught.exception),
            'regular bounded repair record required: 00-recovered-B15-550.md',
        )
        self.assertEqual(dest.stat().st_size, custody.RECORD_LIMIT + 1)

    def test_invalid_utf8_recovery_packet_is_refused(self):
        row = self.lease()
        row.update(host='khalidWorks', identity={}, phase='reserved')
        custody.save(self.state / 'task-leases/B15-550.json', row)
        dest = self.state / 'priority-queue/00-recovered-B15-550.md'
        dest.write_bytes(b'\xff')
        with patch.object(custody, 'dead', return_value=True):
            with patch.object(custody, 'terminal_pr', return_value=None):
                with self.assertRaises(UnicodeDecodeError):
                    custody.reconcile(self.state, 'B15-550', lambda unused: False)

    def test_directory_and_dangling_symlink_are_refused(self):
        directory = self.state / 'task-leases/directory.json'
        directory.mkdir()
        dangling = self.state / 'task-leases/dangling.json'
        dangling.symlink_to(self.state / 'missing-target.json')
        for path in (directory, dangling):
            with self.subTest(path=path.name):
                with self.assertRaisesRegex(
                        ValueError,
                        'regular bounded repair record required: ' + path.name):
                    custody.record(path)

    def test_fifo_read_returns_without_blocking(self):
        fifo = self.state / 'task-leases/queue.json'
        os.mkfifo(fifo)
        result = []
        finished = threading.Event()

        def read_fifo():
            try:
                custody.record(fifo)
            except Exception as error:
                result.append(error)
            finally:
                finished.set()

        worker = threading.Thread(target=read_fifo, daemon=True)
        worker.start()
        worker.join(1)
        self.assertTrue(finished.is_set(), 'FIFO read did not return within one second')
        self.assertEqual(len(result), 1)
        self.assertIsInstance(result[0], ValueError)

    def test_scan_mutate_bounds_job_and_lease_snapshots(self):
        lease, values, job = self.initial_job()
        original_job = job.read_bytes()
        self.padded(job, json.loads(original_job), oversize=True)
        oversized_job = job.read_bytes()
        result = custody.scan_mutate(
            self.state,
            job,
            original_job,
            self.write(
                self.state / 'task-leases/B15-550.json', lease,
            ).read_bytes(),
            lambda: self.fail('changed job must not be mutated'),
        )
        self.assertFalse(result)
        self.assertEqual(job.read_bytes(), oversized_job)
        self.padded(job, json.loads(original_job))
        task_path = self.state / 'task-leases/B15-550.json'
        original_lease = task_path.read_bytes()
        self.padded(task_path, lease, oversize=True)
        oversized_lease = task_path.read_bytes()
        result = custody.scan_mutate(
            self.state,
            job,
            job.read_bytes(),
            original_lease,
            lambda: self.fail('changed lease must not be mutated'),
        )
        self.assertFalse(result)
        self.assertEqual(task_path.read_bytes(), oversized_lease)

    def test_scan_mutate_refuses_when_job_vanishes_after_observation(self):
        lease, values, job = self.initial_job()
        raw = job.read_bytes()
        task_raw = (self.state / 'task-leases/B15-550.json').read_bytes()
        job.unlink()
        result = custody.scan_mutate(
            self.state,
            job,
            raw,
            task_raw,
            lambda: self.fail('a vanished job must not be mutated'),
        )
        self.assertFalse(result)

    def test_scan_hold_on_oversized_snapshot_is_refused_without_aborting(self):
        lease, values, job = self.initial_job()
        original_job = job.read_bytes()
        task_path = self.state / 'task-leases/B15-550.json'
        original_lease = task_path.read_bytes()
        self.padded(job, json.loads(original_job), oversize=True)
        oversized_job = job.read_bytes()
        held = custody.scan_hold(
            self.state, job, json.loads(original_job), 'reason', original_job, original_lease,
        )
        self.assertFalse(held)
        self.assertEqual(job.read_bytes(), oversized_job)

    def test_initial_result_uses_bounded_job_reader(self):
        unused, unused_values, path = self.initial_job()
        self.padded(path, json.loads(path.read_text()), oversize=True)
        with self.assertRaisesRegex(
                ValueError,
                'regular bounded repair record required: B15-550.json'):
            custody._initial_result(self.state, 'B15-550', 1, 'test')

    def test_initial_save_uses_bounded_existing_job_reader(self):
        unused, values, path = self.initial_job()
        self.padded(path, json.loads(path.read_text()), oversize=True)
        with self.assertRaisesRegex(
                ValueError,
                'regular bounded repair record required: B15-550.json'):
            custody.initial_save(self.state, values)

    def test_cli_initial_done_uses_bounded_job_reader(self):
        unused, unused_values, path = self.initial_job()
        self.padded(path, json.loads(path.read_text()), oversize=True)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        env['PYTHONPATH'] = str(ROOT / 'sup')
        result = subprocess.run(
            [sys.executable, '-B', str(ROOT / 'sup/task_custody.py'),
             'initial-done', str(self.state), 'B15-550'],
            text=True,
            capture_output=True,
            env=env,
            timeout=5,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            'regular bounded repair record required: B15-550.json',
            result.stderr,
        )
        self.assertFalse(json.loads(path.read_text())['status'] == 'bound')


    def reset_records(self):
        for name in ('task-leases', 'initial-publications', 'priority-queue'):
            directory = self.state / name
            for child in directory.iterdir():
                if child.is_dir() and not child.is_symlink():
                    import shutil
                    shutil.rmtree(child)
                else:
                    child.unlink()

    def test_initial_next_bounds_each_job_and_lease_read(self):
        from contextlib import contextmanager
        import repair_lifecycle.creation as creation
        import repair_lifecycle.creation_recovery as recovery

        stages = (
            'first_job',
            'first_lease',
            'locked_job',
            'locked_lease',
            'final_lease',
        )
        for stage in stages:
            with self.subTest(stage=stage):
                self.reset_records()
                unused_lease, unused_values, job = self.initial_job()
                lease_path = self.state / 'task-leases/B15-550.json'
                originals = {
                    job: job.read_bytes(),
                    lease_path: lease_path.read_bytes(),
                }
                real_jobs = custody.initial_jobs
                real_locked = creation.locked
                real_settle = recovery.settle
                real_record_bytes = custody.record_bytes
                real_read_bytes = Path.read_bytes
                real_read_text = Path.read_text
                real_run = subprocess.run

                def restore_after_read(file_path, result):
                    if file_path in originals:
                        file_path.write_bytes(originals[file_path])
                    return result

                def read_bytes(file_path):
                    result = real_read_bytes(file_path)
                    if file_path in originals and file_path.stat().st_size > custody.RECORD_LIMIT:
                        return restore_after_read(file_path, result)
                    return result

                def read_text(file_path, *args, **kwargs):
                    result = real_read_text(file_path, *args, **kwargs)
                    if file_path in originals and file_path.stat().st_size > custody.RECORD_LIMIT:
                        restore_after_read(file_path, result)
                    return result

                def record_bytes(file_path, *args, **kwargs):
                    try:
                        return real_record_bytes(file_path, *args, **kwargs)
                    finally:
                        if file_path in originals and file_path.stat().st_size > custody.RECORD_LIMIT:
                            file_path.write_bytes(originals[file_path])

                def oversize(file_path):
                    value = json.loads(real_read_text(file_path))
                    self.padded(file_path, value, oversize=True)

                def jobs(*args, **kwargs):
                    for item_path, row in real_jobs(*args, **kwargs):
                        if stage == 'first_job':
                            oversize(job)
                        elif stage == 'first_lease':
                            oversize(lease_path)
                        yield item_path, row

                @contextmanager
                def locked(state):
                    with real_locked(state):
                        yield
                    if stage == 'final_lease':
                        oversize(lease_path)

                def settle(state, sid):
                    result = real_settle(state, sid)
                    if stage == 'locked_job':
                        oversize(job)
                    if stage == 'locked_lease':
                        oversize(lease_path)
                    return result

                def run(args, **kwargs):
                    if args[:4] == ['git', '-C', str(self.repo), 'fetch']:
                        return subprocess.CompletedProcess(args, 0)
                    return real_run(args, **kwargs)

                with patch.object(custody, 'initial_jobs', side_effect=jobs):
                    with patch.object(custody, 'record_bytes', side_effect=record_bytes):
                        with patch.object(creation, 'locked', side_effect=locked):
                            with patch.object(recovery, 'settle', side_effect=settle):
                                with patch.object(Path, 'read_bytes', read_bytes):
                                    with patch.object(Path, 'read_text', read_text):
                                        with patch.object(subprocess, 'run', side_effect=run):
                                            result = custody.initial_next(
                                                self.state,
                                                '1',
                                                authority=lambda *unused: None,
                                            )
                self.assertEqual(result, '')

    def test_exact_cap_record_is_accepted(self):
        path = self.state / 'task-leases/exact.json'
        self.padded(path, dict(ok=True))
        self.assertEqual(path.stat().st_size, custody.RECORD_LIMIT)
        self.assertEqual(custody.record(path)[1], dict(ok=True))

    def test_utf16_custody_record_is_rejected_as_invalid_utf8(self):
        path = self.state / 'task-leases/utf16.json'
        path.write_bytes(json.dumps(dict(phase='reserved')).encode('utf-16'))
        with self.assertRaises(UnicodeDecodeError) as caught:
            custody.record(path)
        self.assertEqual(
            str(caught.exception),
            "'utf-8' codec can't decode byte 0xff in position 0: invalid start byte",
        )

    def test_required_missing_record_keeps_file_not_found(self):
        with self.assertRaises(FileNotFoundError):
            custody.record(self.state / 'task-leases/missing.json')


if __name__ == '__main__':
    unittest.main()
