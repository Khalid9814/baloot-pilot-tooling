"""Focused regressions for P0-44 owner evidence edge cases."""
import base64
import json
from pathlib import Path
import subprocess
import sys
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))

from sup.tests import test_p0_44_owner_evidence_transport as transport
from sup.tests.support.p044_owner_evidence import append_manual_owner_row


class OwnerEvidenceGuardTests(unittest.TestCase):
    """Reuse transport fixtures without duplicating its existing tests."""

    def setUp(self):
        transport.OwnerEvidenceTransport.setUp(self)

    snapshot_record = transport.OwnerEvidenceTransport.snapshot_record
    run_snapshot = transport.OwnerEvidenceTransport.run_snapshot
    assert_refused = transport.OwnerEvidenceTransport.assert_refused
    environment = transport.OwnerEvidenceTransport.environment

    def test_out_of_order_extension_uses_chain_order_for_cutover(self):
        chain_module = transport._chain_module()
        append_manual_owner_row(chain_module, self.evidence)
        rows = chain_module.inventory(
            self.evidence['ledger'].read_text(encoding='utf-8'),
            chain_module.seed_plan(self.evidence['chain'].read_text(encoding='utf-8')))
        ordered_blocks = [(row[1], json.loads(row[4])) for row in rows]
        telegram = next(item for item in ordered_blocks if 'P044-FIXTURE-0' in item[1])
        manual = next(item for item in ordered_blocks if 'P044-MANUAL-TEST' in item[1])
        ordered_blocks.remove(telegram)
        ordered_blocks.remove(manual)
        reordered = chain_module.chain_rows(ordered_blocks + [manual, telegram])
        self.evidence['chain'].write_text(chain_module.encode(reordered), encoding='utf-8')
        checkpoint = json.loads(self.evidence['checkpoint'].read_text())
        checkpoint['head'] = reordered[-1][3]
        self.evidence['checkpoint'].write_text(json.dumps(checkpoint))
        (self.central_state / 'owner-approval-mode').write_text('telegram-only\n')
        (self.central_state / 'owner-approval-cutover.json').write_text(json.dumps({
            'rows': len(reordered) - 1, 'head': reordered[-2][3]}))

        record = self.snapshot_record()
        self.assertIn(self.evidence['update_id'], record['owner_evidence']['telegram_receipts'])

    def test_leading_zero_receipt_id_is_refused(self):
        chain_module = transport._chain_module()
        ledger = self.evidence['ledger'].read_text(encoding='utf-8')
        ledger = ledger.replace(
            'update_id=' + self.evidence['update_id'],
            'update_id=0' + self.evidence['update_id'], 1)
        self.evidence['ledger'].write_text(ledger, encoding='utf-8')
        leading_id = '0' + self.evidence['update_id']
        leading_path = self.central_state / 'owner-telegram' / (leading_id + '.json')
        leading_path.write_bytes(self.evidence['archive'])
        rows = chain_module.inventory(
            ledger, chain_module.seed_plan(self.evidence['chain'].read_text(encoding='utf-8')))
        self.evidence['chain'].write_text(chain_module.encode(rows), encoding='utf-8')
        checkpoint = json.loads(self.evidence['checkpoint'].read_text())
        checkpoint['head'] = rows[-1][3]
        self.evidence['checkpoint'].write_text(json.dumps(checkpoint))

        result = self.run_snapshot()
        self.assert_refused(result)

    def test_zero_marker_ledger_carries_verified_empty_receipt_set(self):
        transport.shutil.copyfile(transport.FIXTURE/'claude-ledger.md',self.evidence['ledger'])
        transport.shutil.copyfile(transport.FIXTURE/'owner-answers.chain.tsv',self.evidence['chain'])
        checkpoint=json.loads(self.evidence['checkpoint'].read_text())
        chain=self.evidence['chain'].read_text(encoding='utf-8')
        checkpoint['head']=transport._chain_module().decode(chain)[-1][3]
        self.evidence['checkpoint'].write_text(json.dumps(checkpoint),encoding='utf-8')

        record=self.snapshot_record()

        owner=record['owner_evidence']
        self.assertEqual(owner['telegram_receipts'],{})
        self.assertTrue(base64.b64decode(owner['ledger_b64']))
        self.assertTrue(base64.b64decode(owner['chain_b64']))
        self.assertTrue(base64.b64decode(owner['checkpoint_b64']))
        transport._validate_wire(json.dumps(record,separators=(',',':')).encode())

    def test_missing_owner_evidence_refuses_for_all_production_state_shapes(self):
        source_names = ('PILOT_EVIDENCE_TASKS', 'BALOOT_OWNER_LEDGER', 'LEDGER',
                        'OWNER_CHAIN', 'OWNER_CHAIN_CHECKPOINT')
        cases = (
            ('unbound', {}, False, False),
            ('environment set', {'OWNER_CHAIN': '/missing/chain'}, False, False),
            ('canonical state', {}, True, False),
            ('empty receipt directory', {}, False, True),
        )
        for name, overrides, canonical, empty_receipts in cases:
            with self.subTest(name=name):
                for path in (self.evidence['ledger'], self.evidence['chain'],
                             self.evidence['checkpoint']):
                    path.unlink(missing_ok=True)
                receipt_root = self.central_state / 'owner-telegram'
                transport.shutil.rmtree(receipt_root, ignore_errors=True)
                if empty_receipts:
                    receipt_root.mkdir()
                env = self.environment(P044_ALLOW_UNBOUND_OWNER_EVIDENCE='1')
                for source_name in source_names:
                    env.pop(source_name, None)
                env.update(overrides)
                script = SUP / 'decision_inventory.py'
                if canonical:
                    raw = (SUP / 'decision_inventory.py').read_text()
                    raw = raw.replace('/home/khalid/work', str(self.root))
                    script = self.root / 'decision_inventory_entry.py'
                    script.write_text(raw)
                    canonical_state = self.root / 'ap3-landed/runtime/baloot-state'
                    canonical_state.mkdir(parents=True, exist_ok=True)
                    (canonical_state / 'fix-round-limit').write_text('8\n')
                    state = canonical_state
                    env['PYTHONPATH'] = str(SUP)
                else:
                    state = self.central_state
                result = subprocess.run([sys.executable, '-B', str(script),
                    'snapshot', str(state)], env=env,
                    capture_output=True, text=True, timeout=30)
                self.assert_refused(result)

    def test_missing_chain_with_owner_ledger_refuses(self):
        self.evidence['chain'].unlink()

        self.assert_refused(self.run_snapshot())

    def test_rewritten_mid_chain_block_with_stale_checkpoint_is_refused(self):
        chain_module = transport._chain_module()
        rows = chain_module.decode(self.evidence['chain'].read_text(encoding='utf-8'))
        target = next(row for row in rows if 'P044-FIXTURE-0' in row[4])
        block = json.loads(target[4])
        changed = block.replace('Use the fixture result', 'Altered fixture result')
        self.assertNotEqual(changed, block)
        target[2] = chain_module.digest(changed)
        target[4] = json.dumps(changed, ensure_ascii=False)
        reordered_blocks = [(row[1], json.loads(row[4])) for row in rows]
        fork = chain_module.chain_rows(reordered_blocks)
        self.evidence['chain'].write_text(chain_module.encode(fork), encoding='utf-8')

        self.assert_refused(self.run_snapshot())


if __name__ == '__main__':
    unittest.main()
