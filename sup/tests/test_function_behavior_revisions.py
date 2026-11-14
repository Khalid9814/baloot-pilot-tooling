"""Changed behavior has an explicit digest while original extraction stays recorded."""
import ast
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from sup.checks.function_extraction import verify


class FunctionBehaviorRevision(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        entry=b'def f(value):\n    return value\n'
        (self.root/'entry.py').write_bytes(entry)
        (self.root/'domain.py').write_bytes(b'def f(_module_context, /, value):\n    return value + 1\n')
        self.row=dict(name='f',module='domain.py',body_sha256=hashlib.sha256(b'    return value\n').hexdigest(),
                      behavior_body_sha256=hashlib.sha256(b'    return value + 1\n').hexdigest(),
                      behavior_reason='Explicit reviewed behavior change.',
                      signature=ast.dump(ast.parse(entry).body[0].args,include_attributes=False))
        self.record=dict(entry_sha256=hashlib.sha256(entry).hexdigest(),functions=[self.row])

    def check(self):
        (self.root/'certificate.json').write_text(json.dumps(self.record))
        return verify(self.root,'entry.py','certificate.json')

    def test_original_digest_is_retained_but_changed_behavior_is_verified(self):
        original=self.row['body_sha256']
        self.assertEqual(self.check(),1)
        self.assertEqual(self.row['body_sha256'],original)
        self.assertNotEqual(original,self.row['behavior_body_sha256'])

    def test_revision_requires_reason_and_exact_new_body(self):
        self.row['behavior_reason']=''
        with self.assertRaisesRegex(ValueError,'needs a reason'):self.check()
        self.row['behavior_reason']='Reviewed change'
        (self.root/'domain.py').write_bytes(b'def f(_module_context, /, value):\n    return value + 2\n')
        with self.assertRaisesRegex(ValueError,'changed function body'):self.check()

    def test_without_explicit_revision_original_body_is_still_required(self):
        self.row.pop('behavior_body_sha256')
        with self.assertRaisesRegex(ValueError,'changed function body'):self.check()
