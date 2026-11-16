"""Hosted negative checks for the exact Task chooser behavior revision."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from sup.checks.chooser_task_revision import CERTIFICATE, CERTIFICATE_SHA256
from sup.checks.function_extraction import verify


SOURCE = Path(__file__).resolve().parents[2]


class ChooserTaskRevision(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        certificate = (SOURCE/CERTIFICATE).read_bytes()
        paths = {CERTIFICATE, 'sup/plan-next.py'}
        paths.update(row['module'] for row in json.loads(certificate)['functions'])
        for name in paths:
            target = self.root/name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((SOURCE/name).read_bytes())

    def check(self):
        return verify(self.root, 'sup/plan-next.py', Path(CERTIFICATE))

    def edit(self, name, before, after):
        path = self.root/'sup/plan_next_parts'/name
        data = path.read_bytes()
        self.assertEqual(data.count(before), 1)
        path.write_bytes(data.replace(before, after, 1))

    def test_exact_task_revision_preserves_unchanged_original_certificate(self):
        original = (self.root/CERTIFICATE).read_bytes()
        self.assertEqual(hashlib.sha256(original).hexdigest(), CERTIFICATE_SHA256)
        self.assertEqual(self.check(), 27)
        self.assertEqual((self.root/CERTIFICATE).read_bytes(), original)

    def test_old_constructor_cannot_omit_actual_task_state(self):
        self.edit('live.py', b'live,state=env.state)', b'live)')
        with self.assertRaisesRegex(ValueError, 'chooser Task revision'):
            self.check()

    def test_unrelated_body_change_is_not_hidden_by_task_projection(self):
        self.edit('live.py', b'env.claim_live=live', b'env.claim_live=None')
        with self.assertRaisesRegex(ValueError, 'changed function body: real_env'):
            self.check()

    def test_missing_or_duplicated_lock_installation_refuses(self):
        path = self.root/'sup/plan_next_parts/publication.py'
        original = path.read_bytes()
        line = b'                task_admission.install(env.state,lock_receipt)\n'
        self.assertEqual(original.count(line), 1)
        for replacement in (b'', line+line):
            with self.subTest(replacement=replacement):
                path.write_bytes(original.replace(line, replacement, 1))
                with self.assertRaisesRegex(ValueError, 'chooser Task revision'):
                    self.check()
        path.write_bytes(original)
        self.assertEqual(self.check(), 27)

    def test_current_digest_and_reason_cannot_reseal_the_historical_proof(self):
        path = self.root/CERTIFICATE
        row = json.loads(path.read_bytes())
        function = next(item for item in row['functions'] if item['name']=='real_env')
        function['behavior_body_sha256'] = '0'*64
        function['behavior_reason'] = 'Attempted replacement digest with a reason'
        path.write_text(json.dumps(row))
        with self.assertRaisesRegex(ValueError, 'original chooser certificate was resealed'):
            self.check()
