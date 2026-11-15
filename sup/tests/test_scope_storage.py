"""Hosted immutable stage-1 artifacts; no producer, install, phase or model calls."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scope_production import contract as c,storage
from sup.tests.scope_contract_fixture import Provider


class ScopeStorage(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.p=Provider(self.root)

    def test_retain_is_content_addressed_idempotent_and_captured_by_narrow_resolver(self):
        value=dict(kind='SOURCE_CONTEXT',references=['fixture only'])
        ref=storage.retain(self.p.state,value)
        self.assertEqual(ref,storage.retain(self.p.state,value))
        self.assertEqual(ref['evidence_url'],c.PREFIX+ref['evidence_sha256'])
        self.assertEqual(c.record_artifact(self.p,ref),value)
        path=self.p.state/'plan-scope-artifacts'/(ref['evidence_sha256']+'.json')
        self.assertEqual(self.p.inputs[str(path)],c.encoded(value))
        self.assertFalse((self.p.state/'plan-scopes').exists())
        path.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'bytes/hash differ'):c.read_artifact(self.p,ref['evidence_url'])
        with self.assertRaisesRegex(ValueError,'collision'):storage.retain(self.p.state,value)

    def test_symlink_directory_and_existing_target_are_refused(self):
        target=self.root/'target';target.mkdir()
        link=self.p.state/'plan-scope-artifacts';link.symlink_to(target,target_is_directory=True)
        with self.assertRaisesRegex(ValueError,'symlinked'):storage.retain(self.p.state,dict(value=1))
        self.assertEqual(list(target.iterdir()),[])
        link.unlink()
        destination=self.root/'destination';destination.write_bytes(b'original')
        alias=self.root/'alias';alias.symlink_to(destination)
        with self.assertRaisesRegex(ValueError,'symlinked'):storage.immutable(alias,b'new')
        with self.assertRaisesRegex(ValueError,'symlinked'):storage.atomic(alias,b'new')
        self.assertEqual(destination.read_bytes(),b'original')

    def test_atomic_replace_and_immutable_collision_preserve_contract(self):
        directory=storage.regular_directory(self.root/'regular');path=directory/'record'
        storage.atomic(path,b'first');storage.atomic(path,b'second')
        self.assertEqual(path.read_bytes(),b'second')
        storage.immutable(path,b'second')
        with self.assertRaisesRegex(ValueError,'collision'):storage.immutable(path,b'other')
        self.assertEqual(path.read_bytes(),b'second')
        self.assertEqual(sorted(p.name for p in directory.iterdir()),['record'])

    def test_byte_budget_and_bad_content_address_refuse_before_publication(self):
        with patch.object(storage,'MAX_TOTAL_BYTES',4),self.assertRaisesRegex(ValueError,'byte budget'):
            storage.retain(self.p.state,dict(too='large'))
        self.assertFalse((self.p.state/'plan-scope-artifacts').exists())
        with self.assertRaisesRegex(ValueError,'identity'):c.read_artifact(self.p,'scope-artifact:../escape')
        ref=storage.retain(self.p.state,dict(value=1))
        with patch.object(c,'MAX_TOTAL_BYTES',1),self.assertRaisesRegex(ValueError,'bytes/hash'):
            c.read_artifact(self.p,ref['evidence_url'])


if __name__=='__main__':unittest.main()
