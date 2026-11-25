"""Explicit behavior revisions preserve the sealed original method certificate."""
import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from sup.checks.owner_telegram_extraction import verify

ROOT=Path(__file__).resolve().parents[2]


class MethodRevision(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        (self.root/'sup/checks').mkdir(parents=True)
        shutil.copytree(ROOT/'sup/owner_telegram_parts',self.root/'sup/owner_telegram_parts')
        shutil.copyfile(ROOT/'sup/owner_telegram.py',self.root/'sup/owner_telegram.py')
        shutil.copyfile(ROOT/'sup/checks/entry-behavior-revisions.json',self.root/'sup/checks/entry-behavior-revisions.json')
        self.record=json.loads((ROOT/'sup/owner_telegram_parts/extraction.json').read_bytes())
        self.record['units']=[u for u in self.record['units'] if u['class_name']=='Bridge']
        (self.root/'sup/owner_telegram_parts/extraction.json').write_text(json.dumps(self.record))
        self.revisions=json.loads((ROOT/'sup/checks/method-behavior-revisions.json').read_bytes())
        self.path=self.root/'sup/checks/method-behavior-revisions.json'
        self.path.write_text(json.dumps(self.revisions))

    def test_current_behavior_is_explicit_and_original_hash_remains_pinned(self):
        self.assertEqual(verify(self.root),{'Bridge':48})
        original=next(r for r in self.record['units'][0]['methods'] if r['name']=='ask')['sha256']
        self.assertEqual(self.revisions[0]['original_sha256'],original)
        self.assertNotEqual(self.revisions[0]['adapted_sha256'],original)

    def test_revision_cannot_claim_a_different_original_method(self):
        changed=copy.deepcopy(self.revisions);changed[0]['original_sha256']='a'*64
        self.path.write_text(json.dumps(changed))
        with self.assertRaisesRegex(ValueError,'does not bind original'):verify(self.root)

    def test_changed_behavior_without_revision_is_rejected(self):
        self.path.unlink()
        with self.assertRaisesRegex(ValueError,'method bytes differ'):verify(self.root)

    def test_revision_does_not_permit_additional_method_tampering(self):
        p=self.root/'sup/owner_telegram_parts/delivery.py'
        p.write_text(p.read_text().replace("context_sha = None","context_sha = 'tampered'",1))
        with self.assertRaisesRegex(ValueError,'method bytes differ'):verify(self.root)
