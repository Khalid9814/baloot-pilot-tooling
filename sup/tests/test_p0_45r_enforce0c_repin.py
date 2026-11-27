"""Prove the explicitly authorized one-key enforce-0c source re-pin."""
import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
OLD_PIN = 'c134244673259417fb3036e1391805c6176ef04751958cd1e4f29e3a146b4b36'
PARENT_MANIFEST_SHA256 = 'f917bcaaa1ed62f345c7687abe13751e02c099358a7b490da745c950460fb955'


class Enforce0CRepin(unittest.TestCase):
    def test_manifest_repins_only_plan_owner_source(self):
        manifest_path = ROOT / 'sup/enforce-0c-manifest.json'
        source_path = ROOT / 'sup/plan_owner.py'
        manifest_bytes = manifest_path.read_bytes()
        manifest_text = manifest_bytes.decode('utf-8')
        manifest = json.loads(manifest_text)
        new_pin = hashlib.sha256(source_path.read_bytes()).hexdigest()
        self.assertEqual(manifest['sources']['sup/plan_owner.py'], new_pin)
        self.assertNotEqual(new_pin, OLD_PIN)
        self.assertEqual(manifest_text.count(new_pin), 1)
        parent_candidate = manifest_text.replace(new_pin, OLD_PIN)
        self.assertEqual(hashlib.sha256(parent_candidate.encode('utf-8')).hexdigest(),
                         PARENT_MANIFEST_SHA256)


if __name__ == '__main__':
    unittest.main()
