"""Corrected Telegram receipts must replay entirely from inventoried evidence."""
import json
from pathlib import Path
import sys
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from plan_audit import Replay
from plan_evidence import Provider
from plan_owner import CHAIN, Owner


class RetainedSnapshots:
    def __init__(self, items):
        self.items = dict(items)
        self.used = set()

    def read(self, source):
        self.used.add(source)
        return self.items[source]


class OwnerCorrectionEvidence(unittest.TestCase):
    def test_corrected_receipt_binding_is_inventoried_and_replays_after_deletion(self):
        from sup.tests.test_owner_question_correction import OwnerQuestionCorrection
        scenario = OwnerQuestionCorrection('test_corrected_receipt_verifies_and_edited_correction_archive_fails')
        scenario.setUp()
        self.addCleanup(scenario.doCleanups)
        _, _, question = scenario.corrected()
        reference = question['receipt']['reference']
        binding_path = scenario.state/'owner-telegram-state.json'

        provider = Provider.__new__(Provider)
        provider.state = scenario.state
        provider.inputs = {}
        owner = self.owner(provider.file, scenario)
        self.assertEqual(owner.block(reference), question['receipt']['block'])
        self.assertIn(str(binding_path), provider.inputs)

        snapshots = RetainedSnapshots(provider.inputs)
        replay = Replay.__new__(Replay)
        replay.snapshots = snapshots
        replay.inputs = {}
        replay_owner = self.owner(replay.file, scenario)
        binding_path.unlink()
        self.assertEqual(replay_owner.block(reference), question['receipt']['block'])
        self.assertIn(str(binding_path), replay.inputs)

    @staticmethod
    def owner(read_file, scenario):
        ledger = scenario.root/'ledger'
        chain = scenario.root/'chain.tsv'
        checkpoint = scenario.root/'chain.tsv.checkpoint.json'
        return Owner(json.loads((scenario.root/'plan.json').read_text()),
                     lambda: read_file(ledger).decode(),
                     lambda: read_file(chain).decode(),
                     expected_head=lambda: CHAIN.checkpoint_head(checkpoint, read_file),
                     state=scenario.state, read_file=read_file)
