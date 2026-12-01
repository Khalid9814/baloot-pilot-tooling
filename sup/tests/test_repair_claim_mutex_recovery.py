"""Real install-journal recovery at repair lifecycle lock boundaries."""
import fcntl, hashlib, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
import pr_lifecycle as life
import primary_evidence


def seed(state, pr=17, *, absent=False):
    """Leave a genuine committed v2 journal using install_set's builder."""
    state = Path(state)
    names = (f'pr-lifecycle-{pr}.json', f'fixcount-{pr}')
    (state / '.state-install.json').unlink(missing_ok=True)
    for old in state.glob('.state-install-*'):
        if old.is_dir(): __import__('shutil').rmtree(old)
    for name in names: (state / name).unlink(missing_ok=True)
    before = (None if absent else b'{"epoch":0,"count":0,"stopped":false,"signature":"","regate":"","grant":""}',
              None if absent else b'0\n')
    target = (b'{"epoch":1,"count":1,"stopped":false,"signature":"","regate":"","grant":""}', b'1\n')
    for name, raw in zip(names, before):
        if raw is not None: (state / name).write_bytes(raw)
    save = life.save
    def interrupt(path, row, **kw):
        result = save(path, row, **kw)
        if path.name == '.state-install.json' and row['phase'] == 'committed':
            raise OSError('simulated crash after committed journal')
        return result
    with patch.object(life, 'save', side_effect=interrupt), unittest.TestCase().assertRaises(OSError):
        life.install_set(state, dict(zip(names, target)))
    return dict(zip(names, (before, target)))


class ClaimMutexRecovery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / 'state'; self.state.mkdir()
        env_patch = patch.dict(os.environ, {'BALOOT_HOST': 'khalidWorks', 'BALOOT2_SHADOW': '0'})
        env_patch.start(); self.addCleanup(env_patch.stop)
        self.env = dict(os.environ)
        self.env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(ROOT / 'sup'))

    def conflict(self, pr=17, absent=False, state=None):
        state = Path(state or self.state)
        rows = seed(state, pr, absent=absent)
        name, (pre, target) = next(iter(rows.items()))
        changed = b'foreign writer identity\n'
        (state / name).write_bytes(changed)
        self.assertNotIn(changed, (pre, target))
        return rows

    def test_committed_recovery_precedes_read_and_later_write_is_not_replayed(self):
        rows = seed(self.state)
        with life.claim_mutex(self.state):
            self.assertEqual((self.state / 'fixcount-17').read_bytes(), b'1\n')
            row = life.load(self.state, 17); row['count'] = 4
            life.save(self.state / 'pr-lifecycle-17.json', row)
            life.save(self.state / 'fixcount-17', '4\n', text=True)
        self.assertFalse((self.state / '.state-install.json').exists())
        self.assertEqual((self.state / 'fixcount-17').read_bytes(), b'4\n')
        with life.claim_mutex(self.state): self.assertEqual(life.load(self.state, 17)['count'], 4)
        self.assertNotEqual(rows['fixcount-17'][1], b'4\n')

    def test_conflict_refuses_before_protected_writes_for_present_and_none_members(self):
        for absent in (False, True):
            with self.subTest(absent=absent):
                self.conflict(absent=absent)
                (self.state / '.claimlock.mutex').touch()
                before = {p.name: p.read_bytes() for p in self.state.iterdir() if p.is_file()}
                with self.assertRaises(life.InstallRecoveryRefused):
                    with life.claim_mutex(self.state): self.fail('protected operation entered')
                after = {p.name: p.read_bytes() for p in self.state.iterdir() if p.is_file()}
                self.assertEqual(after, before)
                self.assertTrue((self.state / '.state-install.json').exists())
                for path in self.state.iterdir():
                    if path.name.startswith('.state-install-') and path.is_dir(): self.assertTrue(path.exists())

    def test_recovery_io_failure_is_a_typed_refusal(self):
        (self.state / '.state-install.json').mkdir()
        with self.assertRaises(life.InstallRecoveryRefused):
            with life.claim_mutex(self.state): self.fail('protected operation entered')

    def test_recovery_is_inside_mutex_window(self):
        started = __import__('threading').Event(); release = __import__('threading').Event()
        original = life.recover_install_set
        def pause(state):
            started.set()
            if not release.wait(3): raise TimeoutError('test did not release recovery')
            return original(state)
        errors = []
        with patch.object(life, 'recover_install_set', side_effect=pause):
            thread = __import__('threading').Thread(target=lambda: self._claim(errors))
            thread.start(); self.assertTrue(started.wait(2))
            fd = os.open(self.state / '.claimlock.mutex', os.O_RDWR)
            try:
                with self.assertRaises(BlockingIOError): fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally: os.close(fd); release.set()
            thread.join(3)
        self.assertFalse(thread.is_alive()); self.assertEqual(errors, [])

    def _claim(self, errors):
        try:
            with life.claim_mutex(self.state): pass
        except BaseException as exc: errors.append(exc)

    def test_mutex_symlink_and_fifo_refuse_without_following_or_blocking(self):
        mutex = self.state / '.claimlock.mutex'; target = self.state / 'target'; target.touch()
        mutex.symlink_to(target)
        with self.assertRaises(life.InstallRecoveryRefused):
            with life.claim_mutex(self.state): self.fail('symlink accepted')
        mutex.unlink(); os.mkfifo(mutex)
        reader = os.open(mutex, os.O_RDONLY | os.O_NONBLOCK)
        try:
            with self.assertRaises(life.InstallRecoveryRefused):
                with life.claim_mutex(self.state): self.fail('FIFO accepted')
        finally: os.close(reader)

    def test_nonblocking_reconcile_returns_empty_when_mutex_is_contended(self):
        (self.state / 'ESCALATE-17').write_text('retained')
        with (self.state / '.claimlock.mutex').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            result = []; thread = __import__('threading').Thread(
                target=lambda: result.append(primary_evidence.reconcile(self.state, 0)))
            thread.start(); thread.join(1)
            self.assertFalse(thread.is_alive(), 'reconcile waited on a contended mutex')
            self.assertEqual(result, [{}])

    def test_apply_locked_is_lock_neutral_for_fd7_caller(self):
        script = ("import fcntl,os,sys; from pathlib import Path; s=Path(sys.argv[1]); "
                  "fd=os.open(s/'.claimlock.mutex',os.O_RDWR|os.O_CREAT,0o600); os.dup2(fd,7); "
                  "fcntl.flock(7,fcntl.LOCK_EX); "
                  "import pr_lifecycle; pr_lifecycle.apply_locked(s,17,'check')")
        result = subprocess.run([sys.executable, '-B', '-c', script, str(self.state)],
            cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unhold_style_caller_recovers_before_first_lifecycle_read(self):
        seed(self.state)
        script = ("import fcntl,os,sys; from pathlib import Path; import pr_lifecycle as life; "
                  "s=Path(sys.argv[1]); fd=os.open(s/'.claimlock.mutex',os.O_RDWR|os.O_CREAT,0o600); "
                  "fcntl.flock(fd,fcntl.LOCK_EX); original=life.load; observed=[]; "
                  "life.load=lambda state,pr:(observed.append((Path(state)/'fixcount-17').read_bytes()) or original(state,pr)); "
                  "life.apply_locked(s,17,'check'); assert observed==[b'1\\n'],observed")
        result = subprocess.run([sys.executable, '-B', '-c', script, str(self.state)],
            cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=3)
        self.assertEqual(result.returncode, 0, result.stderr)

    def cli(self, module, *args):
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'sup' / module), *map(str, args)],
            cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=8)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(result.stderr.splitlines()), 1, result.stderr)
        self.assertTrue('state install recovery refused' in result.stderr or
                        'state installation pending recovery' in result.stderr, result.stderr)

    def test_cli_refusal_is_one_line_nonzero_for_all_scoped_boundaries(self):
        (self.state / 'ESCALATE-17').write_text('retained')
        (self.state / 'primary-evidence-collection-17.json').write_text('{}')
        snapshot = self.state.parent / 'missing-snapshot.json'
        cases = [('claim_snapshot.py', snapshot, self.state, 17),
                 ('primary_evidence.py', 'begin', self.state / 'primary-evidence.md', 17, 'a' * 40),
                 ('owner_continuation.py', self.state, 17),
                 ('task_custody.py', 'initial-pending', self.state, 'slot-a')]
        for case in cases:
            with self.subTest(module=case[0]):
                self.conflict()
                self.cli(*case)
                # Consume the conflict journal only in this private fixture.
                with patch.object(life, 'recover_install_set', return_value=False):
                    (self.state / '.state-install.json').unlink(missing_ok=True)
                for path in self.state.glob('.state-install-*'):
                    if path.is_dir(): __import__('shutil').rmtree(path)

    def test_scoped_python_entries_refuse_conflict_before_any_body(self):
        from repair_lifecycle.creation import locked
        from owner_continuation import ask_stopped
        for absent in (False, True):
            self.conflict(7, absent)
            with self.assertRaises(life.InstallRecoveryRefused):
                with locked(self.state): self.fail('creation body entered')
            with self.assertRaisesRegex(ValueError, 'state install recovery refused'):
                ask_stopped(self.state, 7)
            for p in self.state.glob('.state-install-*'):
                if p.is_dir(): __import__('shutil').rmtree(p)
            (self.state / '.state-install.json').unlink(missing_ok=True)

    def test_polling_audits_continue_ask_refusal_as_value_error(self):
        from types import SimpleNamespace
        from owner_telegram_parts.polling import PollingMethods
        self.conflict(17)
        state = self.state; audits = []
        poller = PollingMethods(); poller.state = state
        poller._owner_api = SimpleNamespace(re=__import__('re'), subprocess=subprocess)
        poller.audit = lambda *args, **kw: audits.append((args, kw))
        poller.ask_stopped_continuations()
        self.assertEqual(audits, [(('continue-ask-refused',), {'pr': 17})])

    def test_maintenance_adopt_and_credit_refuse_actual_committed_conflict(self):
        from repair_lifecycle import maintenance
        for kind in ('adopt', 'credit'):
            proof = self.state.parent / (kind + '.json')
            row = dict(schema='repair-maintenance/v1', operation=kind,
                repo='Khalid9814/baloot-platform', pr=17, reason='reviewed fixture',
                sources={'fixture': hashlib.sha256(b'fixture').hexdigest()}, unknown=False,
                baseline=0, inventory={})
            raw = json.dumps(row).encode(); proof.write_bytes(raw)
            with self.subTest(kind=kind):
                self.conflict()
                import decision_inventory
                decision_inventory.publish_current(self.state)
                pid = os.getpid()
                generation = 'a' * 32
                claim = self.state / 'claimlock-17'
                claim.mkdir(exist_ok=True)
                (claim / 'holder').write_text(f'khalidWorks {pid}\n')
                (claim / 'generation').write_text(generation + '\n')
                purpose = 'adopt-accounting\n' if kind == 'adopt' else 'credit-rounds\n'
                (claim / 'purpose').write_text(purpose)
                import psutil
                boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
                created = psutil.Process(pid).create_time()
                identity = dict(pid=pid, boot=boot, created=created)
                (claim / 'identity.json').write_text(json.dumps(identity))
                claimed = subprocess.CompletedProcess([], 0, generation, '')
                with patch('subprocess.run', return_value=claimed):
                    with self.assertRaises(life.InstallRecoveryRefused):
                        maintenance.perform(self.state, 17, kind, proof, hashlib.sha256(raw).hexdigest())

    def test_creation_create_refuses_before_intent_write_and_slow_final_recovery_retains_receipt(self):
        from repair_lifecycle import creation
        from sup.tests.test_repair_creation_contract import Creation
        fixture = Creation(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        self.conflict(7, state=fixture.state)
        with self.assertRaises(life.InstallRecoveryRefused): fixture.create()
        self.assertFalse((fixture.state / 'pr-creations').exists()); self.assertEqual(fixture.posts(), [])
        # A deterministic clock advances during the last recovery-aware lock,
        # after provider observation but before initialization/counter writes.
        (fixture.state / '.state-install.json').unlink(missing_ok=True)
        (fixture.state / 'pr-lifecycle-7.json').unlink(missing_ok=True)
        (fixture.state / 'fixcount-7').unlink(missing_ok=True)
        for p in fixture.state.glob('.state-install-*'):
            if p.is_dir(): __import__('shutil').rmtree(p)
        clock = [0.0]; calls = [0]; original = life.claim_mutex
        from contextlib import contextmanager
        @contextmanager
        def delayed(state, **kw):
            calls[0] += 1
            with original(state, **kw):
                if calls[0] == 5: clock[0] = 3.0
                yield
        with patch.object(creation, '_monotonic', side_effect=lambda: clock[0]), \
             patch.object(life, 'claim_mutex', delayed):
            with self.assertRaisesRegex(ValueError, 'final PR identity observation expired'):
                fixture.create()
        self.assertEqual(json.loads(fixture.journal().read_text())['phase'], 'verified')
        self.assertFalse((fixture.state / 'pr-lifecycle-7.json').exists())
        self.assertFalse((fixture.state / 'fixcount-7').exists())

    def test_creation_recovery_admission_and_transfer_refuse_under_shared_lock(self):
        from sup.tests.test_repair12_u4 import InitialPublication
        from repair_lifecycle.creation_recovery import admission, _transfer
        from resource_lifetime import lock_path
        fixture = InitialPublication(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        job = json.loads(fixture.job.read_bytes())
        task_path = fixture.state / 'task-leases' / 'S1.json'; observed = json.loads(task_path.read_bytes())
        self.conflict(7, state=fixture.state)
        with self.assertRaises(life.InstallRecoveryRefused):
            _transfer(fixture.state, job, observed, observed['identity'], True)
        (fixture.state / '.state-install.json').unlink(missing_ok=True)
        for p in fixture.state.glob('.state-install-*'):
            if p.is_dir(): __import__('shutil').rmtree(p)
        lock_path(fixture.run).parent.mkdir(parents=True, exist_ok=True); lock_path(fixture.run).touch()
        self.conflict(7, state=fixture.state)
        with self.assertRaises(life.InstallRecoveryRefused):
            with admission(fixture.state, job, observed, os.getpid()): pass

    def test_all_six_initial_publication_entries_refuse_before_scan_or_write(self):
        from sup.tests.test_repair12_u4 import InitialPublication
        custody = __import__('task_custody')
        for op in ('initial-start', 'initial-result', 'initial-hold', 'initial-done', 'initial-next', 'initial-pending'):
            fixture = InitialPublication(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
            self.conflict(7, state=fixture.state)
            job_before = fixture.job.read_bytes()
            task_path = fixture.state / 'task-leases' / 'S1.json'; task_before = task_path.read_bytes()
            if op == 'initial-start': call = lambda: custody.initial_start(fixture.state, 'S1')
            elif op == 'initial-result': call = lambda: custody.initial_result(fixture.state, 'S1', 1, 'test')
            else:
                args = {'initial-hold': (fixture.state, 'S1', 'test'),
                        'initial-done': (fixture.state, 'S1'),
                        'initial-next': (fixture.state, 1, os.getpid()),
                        'initial-pending': (fixture.state, '1')}[op]
                self.cli('task_custody.py', op, *args)
                self.assertFalse(list(fixture.state.glob('ESCALATE-initial-*')))
                self.assertEqual(fixture.job.read_bytes(), job_before)
                self.assertEqual(task_path.read_bytes(), task_before)
                continue
            with (self.subTest(op=op), patch.object(custody, 'scan_hold', side_effect=AssertionError('scan_hold')),
                  patch.object(custody, 'scan_mutate', side_effect=AssertionError('scan_mutate'))):
                with self.assertRaises(life.InstallRecoveryRefused): call()
            self.assertFalse(list(fixture.state.glob('ESCALATE-initial-*')))
            self.assertEqual(fixture.job.read_bytes(), job_before)
            self.assertEqual(task_path.read_bytes(), task_before)

    def test_primary_collection_refuses_before_collection_record_or_alert_write(self):
        self.conflict(17, state=self.state)
        path = self.state / 'primary-evidence.md'
        with self.assertRaises(life.InstallRecoveryRefused):
            primary_evidence.collection(path, 17, 'a' * 40, 'begin')
        self.assertFalse((self.state / 'primary-evidence-collection-17.json').exists())

    def test_claim_snapshot_owner_and_collection_recover_before_protected_reads(self):
        import claim_snapshot
        from owner_continuation import ask_stopped
        seed(self.state)
        with self.assertRaises(FileNotFoundError):
            claim_snapshot.install(self.state / 'snapshot.json', self.state, 17)
        self.assertFalse((self.state / '.state-install.json').exists())
        self.assertEqual((self.state / 'fixcount-17').read_bytes(), b'1\n')
        seed(self.state)
        ask_stopped(self.state, 17)  # target lifecycle says not stopped
        self.assertFalse((self.state / '.state-install.json').exists())
        seed(self.state)
        primary_evidence.collection(self.state / 'primary-evidence.md', 17, 'a' * 40, 'begin')
        self.assertFalse((self.state / '.state-install.json').exists())
        self.assertTrue((self.state / 'primary-evidence-collection-17.json').exists())

    def test_initial_pending_probes_only_after_committed_recovery(self):
        from sup.tests.test_repair12_u4 import InitialPublication
        fixture = InitialPublication(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        seed(fixture.state, 7)
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'sup/task_custody.py'),
            'initial-pending', str(fixture.state), '1'], cwd=ROOT, env=self.env,
            capture_output=True, text=True, timeout=8)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '1')
        self.assertFalse((fixture.state / '.state-install.json').exists())
        self.assertEqual((fixture.state / 'fixcount-7').read_bytes(), b'1\n')

    def test_reconcile_refusal_is_exact_critical_result_and_preserves_records(self):
        self.conflict()
        (self.state / 'ESCALATE-17').write_text('retained')
        record = self.state / 'primary-evidence-collection-17.json'; record.write_text('{"kept":true}')
        before = record.read_bytes()
        result = primary_evidence.reconcile(self.state, 0)
        self.assertEqual(result, {'state-install-recovery-refused':
            ('CRIT', 'state install recovery refused: state installation pending recovery; invalid or incomplete recovery: state install member changed after journal')})
        self.assertEqual(record.read_bytes(), before); self.assertEqual((self.state / 'ESCALATE-17').read_text(), 'retained')

    def test_existing_ancestors_are_fsynced_on_every_call(self):
        path = self.state / 'a' / 'b'; path.mkdir(parents=True); seen = []; original = os.fsync
        def observe(fd):
            seen.append(Path(os.readlink(f'/proc/self/fd/{fd}'))); return original(fd)
        with patch.object(life.os, 'fsync', side_effect=observe): life.ensure_durable_directory(self.state, path)
        self.assertTrue({self.state, self.state / 'a', path} <= set(seen), seen)

    def test_initial_next_refusal_never_scans_into_hold_or_alert(self):
        from sup.tests.test_repair12_u4 import InitialPublication
        fixture = InitialPublication(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        self.conflict(7)
        self.conflict(7, state=fixture.state)
        original = __import__('task_custody').scan_hold
        with patch('task_custody.scan_hold', side_effect=AssertionError('scan_hold called')), \
             patch('task_custody.scan_mutate', side_effect=AssertionError('scan_mutate called')):
            with self.assertRaises(life.InstallRecoveryRefused):
                __import__('task_custody').initial_next(fixture.state, 1, authority=lambda *args: None)
        self.assertFalse(list(fixture.state.glob('ESCALATE-initial-*')))
        self.assertTrue(fixture.job.exists()); self.assertIsNotNone(original)

    def test_durability_members_can_be_none_and_claim_operation_refuses_exact_conflict(self):
        self.conflict(absent=True)
        self.assertEqual((self.state / 'pr-lifecycle-17.json').read_bytes(), b'foreign writer identity\n')
        with self.assertRaises(life.InstallRecoveryRefused):
            with life.claim_mutex(self.state): pass


if __name__ == '__main__': unittest.main()
