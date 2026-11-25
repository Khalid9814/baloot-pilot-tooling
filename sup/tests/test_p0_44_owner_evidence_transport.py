"""P0-44: the central producer emits one decision and owner evidence generation."""
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
FIXTURE = SUP / 'tests' / 'fixtures' / 'enforce5'


class OwnerEvidenceTransport(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'central-state'
        self.state.mkdir()
        self.tasks = self.root / 'tasks'
        self.tasks.mkdir()
        (self.state / 'fix-round-limit').write_bytes(b'8\n')
        for name in ('claude-ledger.md', 'owner-answers.chain.tsv'):
            shutil.copyfile(FIXTURE / name, self.tasks / name)
        self.checkpoint = self.tasks / 'owner-answers.chain.tsv.checkpoint.json'
        chain_module = self._chain_module()
        head = chain_module.decode((self.tasks / 'owner-answers.chain.tsv').read_text())[-1][3]
        self.checkpoint.write_text(json.dumps(dict(head=head, echo_reference='fixture echo',
            recorded_at='2026-11-25T00:00:00Z')))

    @staticmethod
    def _chain_module():
        import importlib.util
        spec = importlib.util.spec_from_file_location('p044_chain', SUP / 'owner-ledger-chain.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def run_snapshot(self):
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        env.update(PYTHONDONTWRITEBYTECODE='1', LEDGER=str(self.tasks / 'claude-ledger.md'),
            OWNER_CHAIN=str(self.tasks / 'owner-answers.chain.tsv'),
            OWNER_CHAIN_CHECKPOINT=str(self.checkpoint))
        return subprocess.run([sys.executable, '-B', str(SUP / 'decision_inventory.py'),
            'snapshot', str(self.state)], env=env, capture_output=True, text=True, timeout=20)

    def test_snapshot_carries_matching_decision_and_current_owner_generation(self):
        result = self.run_snapshot()
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads(result.stdout)
        self.assertEqual(set(record), {'version', 'generation', 'files', 'owner_evidence'})
        self.assertEqual(base64.b64decode(record['files']['fix-round-limit']), b'8\n')
        evidence = record['owner_evidence']
        self.assertEqual(set(evidence), {'generation', 'ledger_b64', 'chain_b64',
            'checkpoint_b64', 'telegram_receipts'})
        expected = hashlib.sha256(json.dumps({key: value for key, value in evidence.items()
            if key != 'generation'}, sort_keys=True, separators=(',', ':'),
            ensure_ascii=False).encode('utf-8')).hexdigest()
        self.assertEqual(evidence['generation'], expected)
        self.assertEqual(base64.b64decode(evidence['ledger_b64']),
            (self.tasks / 'claude-ledger.md').read_bytes())
        self.assertEqual(base64.b64decode(evidence['chain_b64']),
            (self.tasks / 'owner-answers.chain.tsv').read_bytes())

    def test_missing_or_changed_checkpoint_refuses_without_snapshot(self):
        self.checkpoint.unlink()
        result = self.run_snapshot()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr, 'REFUSE sync: owner evidence invalid\n')

    def test_missing_ledger_refuses_without_snapshot(self):
        (self.tasks / 'claude-ledger.md').unlink()
        result = self.run_snapshot()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr, 'REFUSE sync: owner evidence invalid\n')


if __name__ == '__main__':
    unittest.main()
