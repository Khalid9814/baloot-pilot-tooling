"""Worker owner authorization consumes only a bound transferred generation."""
import base64
from contextlib import redirect_stderr
import fcntl
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from sup.tests.support.p044_owner_evidence import prepare_owner_evidence

# LIBRARY_ADMISSION: Isolated worker state | tempfile@3.12 | TemporaryDirectory |
#     Python 3.12 tempfile docs checked 2026-11-25 | sup/tests/test_p0_45_owner_evidence_consumer.py
# LIBRARY_ADMISSION: CLI boundary | subprocess@3.12 | run and sys.executable |
#     Python 3.12 subprocess docs checked 2026-11-25 | sup/tests/test_p0_45_owner_evidence_consumer.py
# LIBRARY_ADMISSION: Evidence fixtures | json/base64/hashlib@3.12 | loads, encode/decode, sha256 |
#     Python 3.12 library docs checked 2026-11-26 | sup/tests/test_p0_45_owner_evidence_consumer.py
# LIBRARY_ADMISSION: Recovery lock check | fcntl/threading@3.12 | flock and Thread |
#     Python 3.12 library docs checked 2026-11-26 | sup/tests/test_p0_45_owner_evidence_consumer.py


class WorkerOwnerEvidenceConsumer(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.tasks = self.root / 'tasks'
        self.state = self.root / 'worker'
        self.state.mkdir()
        self.fixture = prepare_owner_evidence(self.tasks, self.state)
        (self.state / 'fix-round-limit').write_bytes(b'8\n')
        self.record = self.snapshot()

    def environment(self):
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        env['PILOT_EVIDENCE_TASKS'] = str(self.tasks)
        env['LEDGER'] = str(self.fixture['ledger'])
        env['BALOOT_OWNER_LEDGER'] = str(self.fixture['ledger'])
        env['OWNER_CHAIN'] = str(self.fixture['chain'])
        env['OWNER_CHAIN_CHECKPOINT'] = str(self.fixture['checkpoint'])
        return env

    def snapshot(self):
        import decision_inventory
        files = decision_inventory.snapshot(self.state)['files']
        evidence = {
            'ledger_b64': base64.b64encode(self.fixture['ledger'].read_bytes()).decode(),
            'chain_b64': base64.b64encode(self.fixture['chain'].read_bytes()).decode(),
            'checkpoint_b64': base64.b64encode(self.fixture['checkpoint'].read_bytes()).decode(),
            'telegram_receipts': {
                uid: base64.b64encode(path.read_bytes()).decode()
                for uid, path in self.fixture['receipts'].items()},
        }
        evidence['generation'] = hashlib.sha256(json.dumps(
            evidence, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
        return dict(version=1, generation=decision_inventory.snapshot_digest(files),
                    files=files, owner_evidence=evidence)

    def reconcile(self, record=None):
        payload = json.dumps(self.record if record is None else record)
        return self.reconcile_payload(payload)

    def reconcile_payload(self, payload):
        command = [sys.executable, '-B', str(SUP / 'decision_inventory.py'),
                   'reconcile', str(self.state)]
        return subprocess.run(
            command, input=payload, text=True,
            capture_output=True, env=self.environment(), timeout=15)

    def reconcile_without_jsonschema(self, payload):
        script = '\n'.join((
            'import builtins,runpy,sys',
            'original=builtins.__import__',
            'def unavailable(name,*args,**kwargs):',
            '    if name == "jsonschema":',
            '        raise ImportError()',
            '    return original(name,*args,**kwargs)',
            'builtins.__import__=unavailable',
            'sys.argv=[sys.argv[1],"reconcile",sys.argv[2]]',
            'runpy.run_path(sys.argv[0],run_name="__main__")'))
        return subprocess.run([sys.executable, '-B', '-c', script,
                               str(SUP / 'decision_inventory.py'), str(self.state)],
                              input=payload, text=True, capture_output=True,
                              env=self.environment(), timeout=15)

    def install(self):
        result = self.reconcile()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr, '')

    def owner_rows(self):
        import importlib.util
        path = SUP / 'owner-ledger-chain.py'
        spec = importlib.util.spec_from_file_location('p045_chain', path)
        chain = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(chain)
        raw = self.record['owner_evidence']['chain_b64']
        return chain, chain.decode(base64.b64decode(raw).decode())

    def owner_block(self, rows):
        from owner_channel import MARKER
        for row in rows:
            block = json.loads(row[4])
            if MARKER.search(block):
                return block
        self.fail('fixture has no transferred Telegram owner block')

    def test_valid_transferred_approval_binds_publication(self):
        self.install()
        binding = json.loads((self.state / 'decision-owner-evidence.binding.json').read_text())
        self.assertEqual(binding['inventory_sha256'], hashlib.sha256(
            (self.state / 'decision-inventory.json').read_bytes()).hexdigest())
        self.assertEqual(binding['evidence_sha256'], hashlib.sha256(
            (self.state / 'decision-owner-evidence.json').read_bytes()).hexdigest())

    def test_worker_missing_envelope_refuses(self):
        self.install()
        (self.state / 'decision-owner-evidence.json').unlink()
        self.assert_worker_refusal()
        self.install()
        (self.state / 'decision-owner-evidence.binding.json').unlink()
        self.assert_worker_refusal()

    def test_worker_binding_schema_refuses_extra_missing_and_nonhex(self):
        self.install()
        import owner_channel
        _, rows = self.owner_rows()
        path = self.state / 'decision-owner-evidence.binding.json'
        valid = json.loads(path.read_bytes())
        mutations = (
            dict(valid, extra='value'),
            {'inventory_sha256': valid['inventory_sha256']},
            dict(valid, evidence_sha256='g' + valid['evidence_sha256'][1:]),
        )
        for binding in mutations:
            with self.subTest(binding=binding):
                path.write_text(json.dumps(binding))
                with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
                    owner_channel.require(self.owner_block(rows), rows, state=self.state)
        path.write_text(json.dumps(valid))

    def test_interrupted_publications_refuse(self):
        import owner_channel
        _, rows = self.owner_rows()
        for keep in ('decision-owner-evidence.binding.json',
                     'decision-owner-evidence.json'):
            self.install()
            for path in self.state.glob('decision-owner-evidence*'):
                if path.name != keep:
                    path.unlink()
            (self.state / 'decision-inventory.json').unlink()
            with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
                owner_channel.require(self.owner_block(rows), rows, state=self.state)

    def assert_worker_refusal(self):
        import owner_channel
        _, rows = self.owner_rows()
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.owner_block(rows), rows, state=self.state)

    def test_complete_stale_local_chain_refuses(self):
        self.install()
        import owner_channel
        _, rows = self.owner_rows()
        stale = [list(row) for row in rows]
        stale[-1][1] = '1-1'
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.owner_block(rows), stale, state=self.state)

    def test_reordered_post_seed_chain_accepts_transferred_approval(self):
        self.fixture = prepare_owner_evidence(self.tasks, self.state, receipt_count=2)
        self.record = self.snapshot()
        chain, rows = self.owner_rows()
        blocks = [(row[1], json.loads(row[4])) for row in rows]
        blocks[-2:] = reversed(blocks[-2:])
        reordered = chain.encode(chain.chain_rows(blocks))
        self.fixture['chain'].write_text(reordered, encoding='utf-8')
        reordered_rows = chain.decode(reordered)
        inventory_rows = chain.inventory(
            self.fixture['ledger'].read_text(encoding='utf-8'),
            chain.seed_plan(reordered))
        checkpoint = json.loads(self.fixture['checkpoint'].read_text(encoding='utf-8'))
        checkpoint['head'] = reordered_rows[-1][3]
        self.fixture['checkpoint'].write_text(json.dumps(checkpoint), encoding='utf-8')
        chain.verify(reordered, inventory_rows, expected_head=checkpoint['head'])
        self.record = self.snapshot()
        self.install()
        import owner_channel
        owner_channel.require(self.owner_block(reordered_rows), reordered_rows, state=self.state)

    def test_later_revocation_supersedes_prior_worker_chain(self):
        self.install()
        import importlib.util
        import owner_channel
        _, old_rows = self.owner_rows()
        path = SUP / 'owner-ledger-chain.py'
        spec = importlib.util.spec_from_file_location('p045_revocation_chain', path)
        chain = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(chain)
        ledger = self.fixture['ledger'].read_text()
        ledger += ('- 2026-11-25T00:05:00Z OWNER chat P044-REVOCATION Question: '
                   '«Revoke the prior fixture approval?» Answer verbatim: «I revoke it»\n')
        self.fixture['ledger'].write_text(ledger)
        rows = chain.inventory(ledger, chain.seed_plan(self.fixture['chain'].read_text()))
        self.fixture['chain'].write_text(chain.encode(rows))
        new_record = self.snapshot()
        result = self.reconcile(new_record)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.owner_block(old_rows), old_rows, state=self.state)

    def test_checkpoint_must_name_verified_chain_head(self):
        record = json.loads(json.dumps(self.record))
        evidence = record['owner_evidence']
        checkpoint = json.loads(base64.b64decode(evidence['checkpoint_b64']))
        checkpoint['head'] = '0' * 64
        evidence['checkpoint_b64'] = base64.b64encode(json.dumps(checkpoint).encode()).decode()
        evidence.pop('generation')
        evidence['generation'] = hashlib.sha256(json.dumps(
            evidence, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
        result = self.reconcile(record)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr.strip(), 'REFUSE sync: owner evidence invalid')

    def test_worker_receipts_come_from_sidecar(self):
        self.install()
        _, rows = self.owner_rows()
        shutil.rmtree(self.state / 'owner-telegram')
        import owner_channel
        owner_channel.require(self.owner_block(rows), rows, state=self.state)
        sidecar = json.loads((self.state / 'decision-owner-evidence.json').read_text())
        uid = self.fixture['update_id']
        sidecar['telegram_receipts'][uid] = base64.b64encode(b'{}').decode()
        (self.state / 'decision-owner-evidence.json').write_text(json.dumps(sidecar, sort_keys=True))
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.owner_block(rows), rows, state=self.state)

    def test_consumer_binds_evidence_to_decision_generation(self):
        self.install()
        import owner_channel
        _, rows = self.owner_rows()
        inventory_path = self.state / 'decision-inventory.json'
        inventory = json.loads(inventory_path.read_bytes())
        inventory['files']['fix-round-limit'] = base64.b64encode(b'9\n').decode()
        import decision_inventory
        inventory['generation'] = decision_inventory.snapshot_digest(inventory['files'])
        (self.state / 'fix-round-limit').write_bytes(b'9\n')
        inventory_path.write_text(json.dumps(inventory, sort_keys=True))
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.owner_block(rows), rows, state=self.state)

    def test_owner_evidence_uses_read_provider(self):
        self.install()
        import owner_channel
        _, rows = self.owner_rows()
        paths = [self.state / 'decision-inventory.json',
                 self.state / 'decision-owner-evidence.json',
                 self.state / 'decision-owner-evidence.binding.json',
                 self.state / 'fix-round-limit']
        contents = {path.name: path.read_bytes() for path in paths}
        seen = set()

        def provider(path, missing=None):
            key = path.name if path.parent != self.state / 'owner-telegram' else (
                'owner-telegram/' + path.name)
            seen.add(key)
            return contents.get(key, missing)

        for path in self.state.iterdir():
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        owner_channel.require(self.owner_block(rows), rows, state=self.state,
                              read_file=provider)
        self.assertTrue(set(contents).issubset(seen))

    def test_provider_only_worker_publication_rejects_stale_rows(self):
        self.install()
        import owner_channel
        _, rows = self.owner_rows()
        stale = [list(row) for row in rows]
        stale[-1][1] = '1-1'
        paths = [self.state / 'decision-inventory.json',
                 self.state / 'decision-owner-evidence.json',
                 self.state / 'decision-owner-evidence.binding.json',
                 self.state / 'fix-round-limit']
        contents = {path.name: path.read_bytes() for path in paths}
        receipt = self.fixture['receipts'][self.fixture['update_id']]
        contents[receipt.name] = receipt.read_bytes()

        def provider(path, missing=None):
            return contents.get(path.name, missing)

        for path in self.state.iterdir():
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.owner_block(rows), stale, state=self.state,
                                  read_file=provider)

    def test_central_owner_approval_replays_from_audit_inputs(self):
        import owner_channel
        _, rows = self.owner_rows()
        block = self.owner_block(rows)
        (self.state / 'owner-approval-mode').write_bytes(b'both\n')
        paths = [self.state / 'owner-approval-mode',
                 self.state / 'owner-telegram' / f"{self.fixture['update_id']}.json"]
        inputs = {}

        def live_reader(path, missing=None):
            try:
                data = path.read_bytes()
            except FileNotFoundError:
                raise
            inputs[str(path)] = data
            return data

        owner_channel.require(block, rows, state=self.state, read_file=live_reader)
        from plan_audit import Replay

        class SavedInputs:
            def __init__(self, values):
                self.items = dict(values)

            def read(self, source):
                if source not in self.items:
                    raise ValueError('input missing from snapshots: ' + source)
                return self.items[source]

        replay = Replay.__new__(Replay)
        replay.snapshots = SavedInputs(inputs)
        replay.inputs = {}
        owner_channel.require(block, rows, state=self.state, read_file=replay.file)
        self.assertEqual(replay.inputs, inputs)

    def test_owner_evidence_reader_does_not_reacquire_claimlock(self):
        self.install()
        import owner_channel
        _, rows = self.owner_rows()
        lock = (self.state / '.claimlock.mutex').open('a')
        fcntl.flock(lock, fcntl.LOCK_EX)
        errors = []

        def recover():
            try:
                owner_channel.require(self.owner_block(rows), rows, state=self.state)
            except Exception as error:
                errors.append(error)

        thread = threading.Thread(target=recover)
        thread.start()
        thread.join(timeout=0.5)
        blocked_while_locked = thread.is_alive()
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()
        thread.join(timeout=1)
        self.assertFalse(blocked_while_locked, 'owner evidence reader waited for a second claim lock')
        self.assertEqual(errors, [])

    def test_concurrent_publish_before_binding_fails_closed(self):
        import decision_inventory
        original = decision_inventory.reconcile

        def publish_between(state, record):
            original(state, record)
            (state / 'fix-round-limit').write_bytes(b'9\n')
            decision_inventory.publish_current(state)

        stderr = StringIO()
        with patch.object(decision_inventory, 'reconcile', side_effect=publish_between):
            with redirect_stderr(stderr):
                with self.assertRaises(decision_inventory.InventoryUnavailable):
                    decision_inventory.reconcile_worker(self.state, self.record)
        self.assertIn('REFUSE sync: owner evidence invalid', stderr.getvalue())
        self.assertFalse((self.state / 'decision-owner-evidence.binding.json').exists())

    def test_central_publish_current_state_keeps_central_behavior(self):
        import decision_inventory
        import owner_channel
        record = decision_inventory.publish_current(self.state)
        self.assertTrue(record['files'])
        archive = self.fixture['receipts'][self.fixture['update_id']]
        archive.chmod(0o600)
        _, rows = self.owner_rows()
        previous = os.environ.get('BALOOT_HOST')
        os.environ['BALOOT_HOST'] = 'sknana'
        try:
            owner_channel.require(self.owner_block(rows), rows, state=self.state)
        finally:
            if previous is None:
                os.environ.pop('BALOOT_HOST', None)
            else:
                os.environ['BALOOT_HOST'] = previous

    def test_central_telegram_only_keeps_grandfathered_behavior(self):
        import owner_channel
        _, rows = self.owner_rows()
        boundary = {'rows': len(rows), 'head': rows[-1][3]}
        (self.state / 'owner-approval-mode').write_text('telegram-only\n')
        (self.state / 'owner-approval-cutover.json').write_text(json.dumps(boundary))
        block = json.loads(rows[0][4])
        owner_channel.require(block, rows, state=self.state, selected_span=rows[0][1])

    def test_worker_publication_triggers_without_host_env(self):
        self.install()
        import owner_channel
        _, rows = self.owner_rows()
        shutil.rmtree(self.state / 'owner-telegram')
        previous = os.environ.pop('BALOOT_HOST', None)
        try:
            owner_channel.require(self.owner_block(rows), rows, state=self.state)
        finally:
            if previous is not None:
                os.environ['BALOOT_HOST'] = previous

    def test_worker_markerless_legacy_block_refuses(self):
        self.install()
        import owner_channel
        _, rows = self.owner_rows()
        block = json.loads(rows[0][4])
        block = block.replace(' OWNER chat ', ' OWNER chat ', 1)
        block = block.split(' TELEGRAM ', 1)[0] + ' Question: «legacy» Answer verbatim: «yes»'
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(block, rows, state=self.state)

    def test_owner_evidence_digest_refuses(self):
        record = json.loads(json.dumps(self.record))
        record['owner_evidence']['ledger_b64'] = base64.b64encode(
            base64.b64decode(self.record['owner_evidence']['ledger_b64']) + b'\n').decode()
        result = self.reconcile(record)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr.strip(), 'REFUSE sync: owner evidence invalid')
        self.assertFalse((self.state / 'decision-inventory.json').exists())

    def test_consumer_enforces_wire_schema(self):
        record = json.loads(json.dumps(self.record))
        record['unexpected'] = True
        result = self.reconcile(record)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr.strip(), 'REFUSE sync: owner evidence invalid')

    def test_duplicate_json_key_refuses(self):
        payload = json.dumps(self.record)
        payload = payload[:-1] + ',"version":1}'
        result = self.reconcile_payload(payload)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr.strip(), 'REFUSE sync: owner evidence invalid')

    def test_noncanonical_base64_refuses(self):
        record = json.loads(json.dumps(self.record))
        evidence = record['owner_evidence']
        evidence['ledger_b64'] += ' '
        evidence.pop('generation')
        evidence['generation'] = hashlib.sha256(json.dumps(
            evidence, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
        result = self.reconcile(record)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr.strip(), 'REFUSE sync: owner evidence invalid')

    def test_empty_and_zero_marker_refuse(self):
        import importlib.util
        record = json.loads(json.dumps(self.record))
        evidence = record['owner_evidence']
        ledger = base64.b64decode(evidence['ledger_b64']).decode()
        ledger = ledger.replace('update_id=900000001', 'update_id=0')
        receipt = json.loads(self.fixture['archive'])
        receipt['update_id'] = 0
        receipt_raw = json.dumps(receipt, ensure_ascii=False, separators=(',', ':')).encode()
        old_digest = hashlib.sha256(self.fixture['archive']).hexdigest()
        new_digest = hashlib.sha256(receipt_raw).hexdigest()
        ledger = ledger.replace(old_digest, new_digest)
        chain_path = SUP / 'owner-ledger-chain.py'
        spec = importlib.util.spec_from_file_location('p045_zero_chain', chain_path)
        chain = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(chain)
        rows = chain.inventory(ledger, chain.seed_plan(base64.b64decode(
            evidence['chain_b64']).decode()))
        evidence['chain_b64'] = base64.b64encode(chain.encode(rows).encode()).decode()
        checkpoint = json.loads(base64.b64decode(evidence['checkpoint_b64']))
        checkpoint['head'] = rows[-1][3]
        evidence['checkpoint_b64'] = base64.b64encode(json.dumps(checkpoint).encode()).decode()
        evidence['ledger_b64'] = base64.b64encode(ledger.encode()).decode()
        evidence['telegram_receipts'] = {'0': base64.b64encode(receipt_raw).decode()}
        evidence.pop('generation')
        evidence['generation'] = hashlib.sha256(json.dumps(
            evidence, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
        result = self.reconcile(record)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr.strip(), 'REFUSE sync: owner evidence invalid')

    def test_missing_jsonschema_is_fail_closed(self):
        result = self.reconcile_without_jsonschema(json.dumps(self.record))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr.strip(), 'REFUSE sync: owner evidence invalid')

    def test_receipt_keys_equal_marker_ids(self):
        record = json.loads(json.dumps(self.record))
        evidence = record['owner_evidence']
        evidence['telegram_receipts']['900000099'] = base64.b64encode(b'{}').decode()
        evidence.pop('generation')
        evidence['generation'] = hashlib.sha256(json.dumps(
            evidence, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
        result = self.reconcile(record)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr.strip(), 'REFUSE sync: owner evidence invalid')

    def test_empty_decision_inventory_refuses(self):
        record = json.loads(json.dumps(self.record))
        record['files'] = {}
        record['generation'] = hashlib.sha256(b'{}').hexdigest()
        result = self.reconcile(record)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr.strip(), 'REFUSE sync: owner evidence invalid')

    def test_reconcile_stdin_bound(self):
        payload = json.dumps(self.record) + (' ' * (18 * 1024 * 1024 + 1))
        result = self.reconcile_payload(payload)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr.strip(), 'REFUSE sync: owner evidence invalid')

    def test_library_reconcile_legacy_record_still_accepted(self):
        import decision_inventory
        state = self.root / 'legacy'
        state.mkdir()
        record = decision_inventory.snapshot(state)
        record['files'] = {'fix-round-limit': base64.b64encode(b'8\n').decode()}
        record['generation'] = decision_inventory.snapshot_digest(record['files'])
        decision_inventory.reconcile(state, record)
        self.assertFalse((state / 'decision-owner-evidence.binding.json').exists())


if __name__ == '__main__':
    unittest.main()
