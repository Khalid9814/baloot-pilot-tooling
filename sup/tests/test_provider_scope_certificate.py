"""Static extraction revisions must retain the Provider's original proof binding."""
import copy
import json
from pathlib import Path
import unittest
from sup.checks.provider_extraction import verify_unit


class ProviderScopeCertificate(unittest.TestCase):
    def test_public_context_revision_is_bound_to_original_and_required_for_new_body(self):
        root=Path(__file__).resolve().parents[2]
        certificate=json.loads((root/'sup/plan_evidence_parts/extraction.json').read_bytes())
        unit=next(u for u in certificate['units'] if u['class_name']=='Provider')
        revisions=json.loads((root/'sup/checks/method-behavior-revisions.json').read_bytes())
        revision=next(r for r in revisions if r['entry']==unit['path'] and r['name']=='pure_split')
        original=next(r for r in unit['methods'] if r['name']=='pure_split')
        self.assertEqual(revision['original_sha256'],original['sha256'])
        self.assertEqual(verify_unit(root,unit,revisions),47)
        with self.assertRaisesRegex(ValueError,'original method bytes'):verify_unit(root,unit,[])
        for changed in ({'original_sha256':'0'*64},{'reason':''}):
            bad=copy.deepcopy(revisions)
            next(r for r in bad if r['entry']==unit['path'] and r['name']=='pure_split').update(changed)
            with self.subTest(changed=changed),self.assertRaisesRegex(ValueError,'original proof'):
                verify_unit(root,unit,bad)
