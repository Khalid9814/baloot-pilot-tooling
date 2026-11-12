"""Owner start waiver preserves the actual decision, never arbitrary plans/chains."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(SUP))
from plan_owner import CHAIN
from plan_receipt import APPROVED
from sup.tests import test_owner_ledger_chain as fixtures

START = '- 2026-11-11T20:54:52Z OWNER chat PLAN-START-WITHOUT-RECEIPT Question: «أبدأ الخطة الحين بدون الإيصال؟ (نعم / لا)» Answer verbatim: «نعم»'
APPROVAL = '- 2026-11-11T08:05:41Z OWNER chat PLAN-APPROVAL v53 Question: «تعتمد الخطة v53؟» Answer verbatim: «اعتمد الخطة» (master-plan-v53.json sha256 ' + APPROVED + ').'


class OwnerOverride(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name); self.pilot = root / 'pilot'; (self.pilot / 'baloot-state').mkdir(parents=True)
        self.tasks = root / 'tasks'; self.tasks.mkdir()
        self.marker = self.pilot / 'baloot-state/plan-start-override'; self.marker.write_text('2026-11-11T20:54:52Z\n')
        seed = fixtures.OwnerChain(); seed.setUp()
        self.ledger = seed.ledger + APPROVAL + '\n' + START + '\n'
        self.plan = dict(seed.plan, _source_sha256=APPROVED)
        self.rows = CHAIN.inventory(self.ledger, self.plan)
        (self.tasks / 'claude-ledger.md').write_text(self.ledger)
        self.chain = self.tasks / 'owner-answers.chain.tsv'; self.chain.write_text(CHAIN.encode(self.rows))
        CHAIN.record_checkpoint(CHAIN.checkpoint_path(self.chain),self.rows[-1][3],'fixture:supervisor-echo')
        spec = importlib.util.spec_from_file_location('audit8_override', SUP / 'plan-next.py')
        self.pn = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.pn)

    def waiver(self, plan=None):
        with patch.object(self.pn, 'PILOT', self.pilot), patch.object(self.pn, 'TASKS', self.tasks):
            return self.pn.executable_problems(self.plan if plan is None else plan, self.tasks / 'missing-receipt', [])

    def test_a6_1_a5_21_valid_start_survives_but_timestamp_in_broken_chain_is_not_authority(self):
        self.assertEqual(self.waiver(), [])
        text = self.chain.read_text(); self.chain.write_text(text.replace(self.rows[-1][3], '0'*64))
        self.assertTrue(self.waiver())
        self.chain.write_text('2026-11-11T20:54:52Z')
        self.assertTrue(self.waiver())

    def test_a6_2_waiver_does_not_approve_arbitrary_plan_or_missing_plan_approval(self):
        self.assertEqual(self.waiver(), [])
        self.assertTrue(self.waiver(dict(self.plan, _source_sha256='b'*64)))
        self.assertTrue(self.waiver(dict(slices=[], authority=dict(status='APPROVED'))))
        ledger = self.ledger.replace(APPROVAL + '\n', '')
        (self.tasks / 'claude-ledger.md').write_text(ledger)
        self.chain.write_text(CHAIN.encode(CHAIN.inventory(ledger, self.plan)))
        self.assertTrue(self.waiver())

    def test_actual_shared_approval_timestamp_does_not_disable_owner_start(self):
        # Actual ledger: the v53 approval and ask-now answers share a timestamp.
        ledger = self.ledger + '- 2026-11-11T08:05:41Z OWNER chat ask-now answers Answer verbatim: «staging»\n'
        (self.tasks / 'claude-ledger.md').write_text(ledger)
        self.chain.write_text(CHAIN.encode(CHAIN.inventory(ledger, self.plan)))
        self.assertEqual(self.waiver(), [])
