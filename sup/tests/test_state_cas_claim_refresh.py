"""Claim refresh baseline, central custody and authority-member regressions."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
import claim_snapshot as worker
from repair_projection import central_snapshot as central
import decision_inventory
import state_generation


def row(raw):
    return dict(data=base64.b64encode(raw).decode(), sha256=hashlib.sha256(raw).hexdigest(), mtime_ns=0)


def save_snapshot(path, records, pr='42'):
    path.write_text(json.dumps(dict(pr=pr, records=records,
        sha256=worker.digest(json.dumps(records, sort_keys=True).encode())), sort_keys=True))


class ClaimRefreshCAS(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.state = self.root / 'worker'; self.state.mkdir()
        self.central_root = self.root / 'central'; self.central_root.mkdir()
        self.central_state = self.central_root / 'baloot-state'; self.central_state.mkdir()
        inventory = decision_inventory.snapshot_locked(self.central_state)
        (self.central_state / 'decision-inventory.json').write_text(json.dumps(inventory))
        self.snapshot = self.root / 'snapshot.json'; self.baseline = self.root / 'baseline.json'

    def source(self, extra=None):
        records = {'evidence-42.md': row(b'central evidence'),
                   'evidence-42.md.identity.json': row(b'{"run":1}')}
        records.update(extra or {})
        save_snapshot(self.snapshot, records)

    def capture(self):
        self.baseline.write_text(json.dumps(worker.capture_baseline(self.state, '42')))

    def test_changed_worker_baseline_refuses_before_any_install(self):
        for change in ('bytes', 'absent-present', 'present-absent', 'grant'):
            with self.subTest(change=change):
                for path in self.state.iterdir():
                    if path.is_file(): path.unlink()
                (self.state / 'evidence-42.md').write_bytes(b'local evidence')
                (self.state / 'evidence-42.md.identity.json').write_bytes(b'{}')
                self.source()
                self.capture()
                if change == 'bytes': (self.state / 'evidence-42.md').write_bytes(b'intervening')
                elif change == 'absent-present': (self.state / 'owner-scope-42').write_bytes(b'{}')
                elif change == 'present-absent':
                    (self.state / 'owner-scope-42').write_bytes(b'{}'); self.capture()
                    (self.state / 'owner-scope-42').unlink()
                else:
                    grant = self.state / 'owner-grants'; grant.mkdir(exist_ok=True)
                    (grant / ('scope-42-' + 'a' * 64 + '.json')).write_bytes(b'{}')
                before = {p.relative_to(self.state).as_posix(): p.read_bytes()
                          for p in self.state.rglob('*') if p.is_file()}
                with self.assertRaisesRegex(ValueError, 'claim state CAS baseline changed'):
                    worker.apply_if_unchanged(self.snapshot, self.state, '42', self.baseline, 'b' * 32)
                after = {p.relative_to(self.state).as_posix(): p.read_bytes()
                         for p in self.state.rglob('*') if p.is_file()}
                self.assertEqual(before, after)

    def test_refresh_transfers_new_scope_lifecycle_and_nested_grant(self):
        grant = 'owner-grants/continue-42-' + 'c' * 64 + '.json'
        for name, raw in ((f'evidence-42.md', b'evidence'),
                          (f'evidence-42.md.identity.json', b'{}'),
                          ('owner-scope-42', b'{"scope":1}'),
                          ('pr-lifecycle-42.json', b'{"version":1}'), (grant, b'{"grant":1}')):
            with self.subTest(name=name):
                self.source({name: row(raw)})
                self.capture()
                result = worker.apply_if_unchanged(self.snapshot, self.state, '42', self.baseline, 'd' * 32)
                path = self.state / name
                self.assertEqual(path.read_bytes(), raw)
                self.assertEqual(result['generation'], 'd' * 32)

    def test_conflicting_local_evidence_is_preserved_before_install(self):
        cases = (("central bytes", 'evidence-42.md', b'losing local evidence', row(b'central evidence')),
                 ("central absence", 'owner-scope-42', b'local scope bytes', None))
        for label, name, local, remote in cases:
            with self.subTest(case=label):
                for path in self.state.iterdir():
                    if path.is_file(): path.unlink()
                live = self.state / name; live.write_bytes(local)
                if name != 'evidence-42.md':
                    (self.state / 'evidence-42.md').write_bytes(b'local evidence')
                (self.state / 'evidence-42.md.identity.json').write_bytes(b'{}')
                records = {'evidence-42.md': row(b'central evidence'),
                           'evidence-42.md.identity.json': row(b'{}')}
                if name != 'evidence-42.md': records[name] = remote
                self.source(records); self.capture()
                original = state_generation.preserve_versions
                observed = []
                def preserve(state, folder, versions, allowed, packed=False):
                    data = versions['local'][name]['data']
                    self.assertEqual((self.state / name).read_bytes(), base64.b64decode(data))
                    observed.append(name)
                    return original(state, folder, versions, allowed, packed=packed)
                with patch.object(state_generation, 'preserve_versions', side_effect=preserve):
                    worker.apply_if_unchanged(self.snapshot, self.state, '42', self.baseline, 'e' * 32)
                self.assertEqual(observed, [name])
                if remote is None: self.assertFalse(live.exists())
                else: self.assertEqual(live.read_bytes(), b'central evidence')
                copies = list((self.state / '.state-conflicts').glob('claim-refresh-*/*.json'))
                values = [json.loads(path.read_text()) for path in copies]
                self.assertTrue(any(local == base64.b64decode(item['data'])
                                    for record in values for item in record['versions']['local'].values()))

    def test_content_consistent_baseline_accepts_future_mtime(self):
        (self.state / 'evidence-42.md').write_bytes(b'local evidence')
        (self.state / 'evidence-42.md.identity.json').write_bytes(b'{}')
        self.source(); self.capture()
        os.utime(self.state / 'evidence-42.md', ns=(4_000_000_000_000_000_000,)*2)
        worker.apply_if_unchanged(self.snapshot, self.state, '42', self.baseline, 'f' * 32)
        self.assertEqual((self.state / 'evidence-42.md').read_bytes(), b'central evidence')

    def test_snapshot_waits_for_central_writer_and_never_returns_mixed_records(self):
        (self.central_state / 'evidence-42.md').write_bytes(b'old evidence')
        (self.central_state / 'evidence-42.md.identity.json').write_bytes(b'old identity')
        lock = (self.central_state / '.claimlock.mutex').open('a')
        import pr_lifecycle
        original = pr_lifecycle.fcntl.flock
        original(lock, pr_lifecycle.fcntl.LOCK_EX)
        reached = threading.Event(); result = []
        def wrapped(file, operation):
            reached.set(); return original(file, operation)
        with patch.object(pr_lifecycle.fcntl, 'flock', side_effect=wrapped):
            thread = threading.Thread(target=lambda: result.append(central.snapshot(self.central_state, '42')))
            thread.start(); arrived = reached.wait(5)
            (self.central_state / 'evidence-42.md').write_bytes(b'new evidence')
            (self.central_state / 'evidence-42.md.identity.json').write_bytes(b'new identity')
            original(lock, pr_lifecycle.fcntl.LOCK_UN); thread.join(5)
        lock.close(); self.assertTrue(arrived); self.assertFalse(thread.is_alive())
        self.assertEqual(worker.decode(result[0]['records']['evidence-42.md']), b'new evidence')
        self.assertEqual(worker.decode(result[0]['records']['evidence-42.md.identity.json']), b'new identity')
        self.assertEqual(result[0]['sha256'], hashlib.sha256(json.dumps(result[0]['records'], sort_keys=True).encode()).hexdigest())

    def test_pending_journal_is_recovered_before_baseline_and_install(self):
        for operation in ('baseline','install'):
            with self.subTest(operation=operation):
                for p in self.state.iterdir():
                    if p.is_file():p.unlink()
                old=b'rolled back evidence';path=self.state/'evidence-42.md';path.write_bytes(old)
                (self.state/'evidence-42.md.identity.json').write_bytes(b'{}')
                self.source();self.capture()
                journal=self.state/'.claim-install-42.json'
                journal.write_text(json.dumps(dict(version=1,pr='42',before={
                    'evidence-42.md':worker.capture(path),
                    'evidence-42.md.identity.json':worker.capture(self.state/'evidence-42.md.identity.json')})))
                path.write_bytes(b'half applied')
                if operation=='baseline':
                    got=worker.capture_baseline(self.state,'42')
                    self.assertEqual(base64.b64decode(got['members']['evidence-42.md']['data']),old)
                else:
                    worker.apply_if_unchanged(self.snapshot,self.state,'42',self.baseline,'a'*32)
                    self.assertEqual(path.read_bytes(),b'central evidence')
                self.assertFalse(journal.exists())

    def test_decision_inventory_is_read_and_validated(self):
        for name,raw in (('fix-round-limit',b'17\n'),('github-ci-only-42',b'authorized\n')):
            (self.central_state/name).write_bytes(raw)
        (self.central_state/'decision-inventory.json').write_text(json.dumps(decision_inventory.snapshot_locked(self.central_state)))
        (self.central_state/'evidence-42.md').write_bytes(b'evidence')
        records=central.snapshot(self.central_state,'42')['records']
        for name,raw in (('fix-round-limit',b'17\n'),('github-ci-only-42',b'authorized\n')):
            self.assertEqual(worker.decode(records[name]),raw)
        (self.central_state/'decision-inventory.json').write_text('{}')
        with self.assertRaisesRegex(ValueError,'invalid decision inventory'):
            central.snapshot(self.central_state,'42')

    def test_central_cli_reports_recovery_refusal_as_unavailable(self):
        import contextlib,io,runpy
        from pr_lifecycle import InstallRecoveryRefused
        error=io.StringIO()
        with patch('decision_inventory.read_view',side_effect=InstallRecoveryRefused('journal pending')), \
             patch.object(sys,'argv',['claim_snapshot.py','central-snapshot',str(self.central_state),'42']), \
             contextlib.redirect_stderr(error),self.assertRaises(SystemExit) as raised:
            runpy.run_path(worker.__file__,run_name='__main__')
        self.assertEqual(raised.exception.code,1)
        self.assertIn('authoritative state unavailable: journal pending',error.getvalue())

    def test_symlink_and_member_moving_during_read_refuse(self):
        from types import SimpleNamespace
        for mode in ('symlink','moved'):
            with self.subTest(mode=mode):
                target=self.central_state/'evidence-42.md';target.unlink(missing_ok=True)
                target.write_bytes(b'evidence')
                (self.central_state/'evidence-42.md.identity.json').write_bytes(b'{}')
                if mode=='symlink':
                    target.unlink();target.symlink_to(self.root/'elsewhere')
                    with self.assertRaisesRegex(ValueError,'symlink state'):central.snapshot(self.central_state,'42')
                else:
                    original=Path.lstat;calls=[0]
                    def moved(path):
                        result=original(path)
                        if path==target:
                            calls[0]+=1
                            if calls[0]==3:return SimpleNamespace(st_mode=result.st_mode,st_size=result.st_size,st_ino=result.st_ino+1,st_mtime_ns=result.st_mtime_ns,st_ctime_ns=result.st_ctime_ns)
                        return result
                    with patch.object(Path,'lstat',moved),self.assertRaisesRegex(ValueError,'state moved during read'):
                        central.snapshot(self.central_state,'42')

    def test_central_reader_includes_scope_lifecycle_and_matching_nested_grants(self):
        grant='owner-grants/scope-42-'+'d'*64+'.json'
        values={'evidence-42.md':b'evidence','owner-scope-42':b'{"scope":1}',
                'pr-lifecycle-42.json':b'{"version":1}',grant:b'{"grant":1}'}
        for name,raw in values.items():
            path=self.central_state/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
        records=central.snapshot(self.central_state,'42')['records']
        for name,raw in values.items():
            self.assertEqual(worker.decode(records[name]),raw)
        self.assertIsNone(records['evidence-42.md.identity.json'])
        self.assertIsNone(records['owner-continue-42'])

    def test_central_snapshot_refuses_fifo_and_oversized_members(self):
        evidence=self.central_state/'evidence-42.md'
        identity=self.central_state/'evidence-42.md.identity.json'
        identity.write_bytes(b'{}')
        os.mkfifo(evidence)
        try:
            with self.assertRaisesRegex(ValueError,'invalid central state member'):
                central.snapshot(self.central_state,'42')
        finally:
            evidence.unlink()
        evidence.write_bytes(b'123456789')
        with patch.object(central,'MAX_FILE',8):
            with self.assertRaisesRegex(ValueError,'invalid central state member'):
                central.snapshot(self.central_state,'42')


if __name__ == '__main__': unittest.main()
