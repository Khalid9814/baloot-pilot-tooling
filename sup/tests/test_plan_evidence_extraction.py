"""Evidence extraction keeps transport injection and static merged identity."""
from pathlib import Path
import subprocess
import tempfile
import importlib.util
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from sup.checks.owner_telegram_extraction import verify
from sup import plan_evidence as evidence


class EvidenceExtraction(unittest.TestCase):
    def test_public_file_method_can_be_borrowed_by_a_foreign_provider(self):
        provider=SimpleNamespace(inputs={})
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'evidence';path.write_bytes(b'bound bytes')
            self.assertEqual(evidence.Provider.file(provider,path),b'bound bytes')
            self.assertEqual(provider.inputs[str(path)],b'bound bytes')
            self.assertEqual(evidence.Provider.file(provider,path.with_name('missing'),missing=b''),b'')
        self.assertEqual(set(vars(provider)),{'inputs'})

    def test_unregistered_import_uses_its_own_public_context(self):
        spec=importlib.util.spec_from_file_location('private_evidence_fixture',evidence.__file__)
        alternate=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(alternate)
        provider=SimpleNamespace(inputs={})
        with patch.object(alternate,'Path',side_effect=ValueError('alternate dependency')):
            with self.assertRaisesRegex(ValueError,'alternate dependency'):
                alternate.Provider.file(provider,'unused')
        self.assertEqual(set(vars(provider)),{'inputs'})

    def test_borrowed_method_uses_public_injected_dependencies(self):
        provider=SimpleNamespace(inputs={})
        with patch.object(evidence,'Path',side_effect=ValueError('public dependency')):
            with self.assertRaisesRegex(ValueError,'public dependency'):
                evidence.Provider.file(provider,'unused')
        self.assertFalse(hasattr(provider,'_evidence_api'))

    def test_all_original_method_bodies_are_preserved(self):
        self.assertEqual(verify(Path(__file__).resolve().parents[2],
                               'sup/plan_evidence_parts/extraction.json'),{'Provider':47})

    def test_public_transport_and_source_root_remain_injectable(self):
        provider=evidence.Provider.__new__(evidence.Provider)
        provider.repo=Path('/fixture/repo');provider.inputs={}
        result=subprocess.CompletedProcess([],0,'out','')
        with patch.object(evidence,'SUP',Path('/fixture/sup')), \
             patch.object(evidence.subprocess,'run',return_value=result) as run:
            self.assertIs(provider.git('status'),result)
        self.assertEqual(run.call_args.args[0][1],'/fixture/sup/pilot_git.py')
        self.assertIn('git:["status"]',provider.inputs)

    def test_merged_binding_retains_staticmethod_contract(self):
        row=dict(merged_at='fixture',merge_commit_sha='a'*40,head=dict(sha='b'*40))
        self.assertEqual(evidence.Provider.merged_binding(row),['a'*40,'b'*40])
        self.assertIsInstance(evidence.Provider.__dict__['merged_binding'],staticmethod)
