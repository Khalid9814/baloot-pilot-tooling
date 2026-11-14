"""Hosted all-text, physical inventory, byte and exact-exception regressions."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from sup.checks.size_guard import check,candidate_bytes,count
from sup.checks.size_inventory import check_tools,vendor_seal
from sup.checks.text_size_policy import BYTE_LIMIT,validate_text_debt,text_bounds
from sup.tests.support.size_policy import policy_parent

SOURCE=Path(__file__).resolve().parents[2]


class AllTextSize(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.context=policy_parent(self.root,SOURCE)

    def errors(self):return check(self.root,self.context['TRUSTED_PR_BASE'])[0]

    def test_every_suffix_and_extensionless_file_has_the_same_boundary(self):
        for name in ('script.pl','module.dart','config.yaml','README.md','plain'):
            path=self.root/name
            with self.subTest(name=name):
                path.write_bytes(b'x\n'*600);self.assertEqual(self.errors(),[])
                path.write_bytes(b'x\n'*600+b'x')
                self.assertIn(name+': 601 > 600',self.errors())
                path.unlink()

    def test_untracked_shipped_file_is_not_hidden_by_git_inventory(self):
        path=self.root/'new-command';path.write_bytes(b'x\n'*601)
        self.assertIn('new-command: 601 > 600',self.errors())
        path.unlink();runtime=self.root/'baloot-state';runtime.mkdir()
        (runtime/'private.json').write_bytes(b'x\n'*900)
        self.assertEqual(self.errors(),[])
        modules=self.root/'node_modules';modules.mkdir()
        (modules/'unknown.txt').write_bytes(b'x\n'*601)
        self.assertIn('node_modules/unknown.txt: 601 > 600',self.errors())

    def test_byte_boundary_uses_bytes_not_lines_or_unicode_characters(self):
        path=self.root/'one-line.txt'
        path.write_bytes(b'x'*BYTE_LIMIT);self.assertEqual(self.errors(),[])
        path.write_bytes(b'x'*(BYTE_LIMIT+1))
        self.assertTrue(any('bytes >' in error for error in self.errors()))
        path.write_text('é'*(BYTE_LIMIT//2+1))
        self.assertTrue(any('bytes >' in error for error in self.errors()))

    def test_nul_does_not_hide_declared_text_or_extensionless_scripts(self):
        cases=('script.pl','module.js','README.md','config.yaml','WORKER.TSX','launcher')
        for name in cases:
            path=self.root/name
            with self.subTest(name=name):
                raw=(b'#!/bin/sh\n' if name=='launcher' else b'')+b'x\n'*601+b'\0'
                path.write_bytes(raw)
                errors,report=check(self.root,self.context['TRUSTED_PR_BASE'])
                self.assertTrue(any(name+': NUL byte in declared text'==error for error in errors),errors)
                self.assertTrue(any(error.startswith(name+': ') and '> 600' in error for error in errors),errors)
                self.assertIn(name,{row['path'] for row in report})
                path.unlink()

    def test_binary_newlines_below_byte_cap_are_not_text_debt(self):
        (self.root/'evidence.bin').write_bytes(b'\0'+b'\n'*601)
        errors,report=check(self.root,self.context['TRUSTED_PR_BASE'])
        self.assertEqual(errors,[]);self.assertEqual(report,[])

    def test_directory_inventory_error_is_a_failure(self):
        with patch('sup.checks.size_inventory.os.walk',side_effect=PermissionError('unreadable directory')):
            self.assertEqual(self.errors(),['candidate inventory: unreadable directory'])

    def test_missing_policy_is_not_an_implicit_empty_exception_set(self):
        (self.root/'sup/checks/other-text-debt.json').unlink()
        with self.assertRaisesRegex(ValueError,'missing required S12'):self.errors()

    def test_inventory_root_must_be_a_real_directory(self):
        from sup.checks.size_inventory import shipped_names
        alias=self.root/'alias';alias.symlink_to(self.root,target_is_directory=True)
        with self.assertRaisesRegex(ValueError,'real directory'):shipped_names(alias)
        with self.assertRaises(OSError):shipped_names(self.root/'absent')

    def test_vendor_exemption_requires_the_exact_trusted_seal(self):
        companion=self.root/'companion';companion.mkdir()
        payload=companion/'vendor.pl';payload.write_bytes(b'x\n'*900)
        manifest=json.dumps(dict(schema=1,files={'vendor.pl':dict(sha256=hashlib.sha256(payload.read_bytes()).hexdigest(),executable=False)})).encode()
        (companion/'manifest.json').write_bytes(manifest)
        def git(*args):return manifest
        self.assertIn('vendor.pl',vendor_seal(self.root,self.root,'trusted',git,candidate_bytes))
        payload.write_bytes(b'changed\n')
        with self.assertRaisesRegex(ValueError,'sealed vendor member differs'):
            vendor_seal(self.root,self.root,'trusted',git,candidate_bytes)
        (companion/'manifest.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError,'manifest differs'):
            vendor_seal(self.root,self.root,'trusted',git,candidate_bytes)


class TextDebt(unittest.TestCase):
    def test_classification_is_shared_by_baseline_and_byte_line_ratchet(self):
        from sup.checks.text_size_policy import text_member,oversized
        from sup.checks.size_guard import base_inventory
        raw=b'x\n'*601+b'\0'
        def git(repository,*args):
            if args[0]=='ls-tree':return b'100644 blob '+b'a'*40+b'\tUPPER.JS\0'
            return raw
        with patch('sup.checks.size_guard.git',side_effect=git):
            record=base_inventory(SOURCE,'trusted')['UPPER.JS']
        self.assertTrue(record['text'])
        self.assertTrue(oversized(dict(record,path='UPPER.JS')))
        self.assertTrue(text_bounds('UPPER.JS',raw,{}, {},count))
        self.assertFalse(text_member('opaque.bin',b'\0'+b'\n'*601))


    def test_debt_bootstrap_binds_to_trusted_bytes_and_cannot_grow_or_revive(self):
        raw=b'x\n'*601;digest=hashlib.sha256(raw).hexdigest()
        row=dict(path='evidence.txt',base_blob='a'*40,count=601,bytes=len(raw),sha256=digest)
        prior={'evidence.txt':dict(blob='a'*40,count=601,bytes=len(raw),sha256=digest,text=True)}
        data=dict(version=2,byte_limit=BYTE_LIMIT,exceptions=[row])
        self.assertEqual(validate_text_debt(data,prior,b'[]',migration_inventory=prior),{'evidence.txt':row})
        with self.assertRaisesRegex(ValueError,'text debt not frozen'):
            validate_text_debt(data,prior,b'[]')
        self.assertEqual(text_bounds('evidence.txt',raw,prior,{'evidence.txt':row},count),[])
        for changed in (dict(row,count=602),dict(row,bytes=len(raw)+1),dict(row,sha256='b'*64),dict(row,path='new.txt')):
            with self.subTest(changed=changed),self.assertRaises(ValueError):
                validate_text_debt(dict(data,exceptions=[changed]),prior,json.dumps(data).encode())
        with self.assertRaisesRegex(ValueError,'cannot add/alter'):
            validate_text_debt(data,prior,json.dumps(dict(data,exceptions=[])).encode())
        self.assertIn('frozen text debt bytes differ',text_bounds('evidence.txt',b'y\n'*601,prior,{'evidence.txt':row},count)[0])
        self.assertIn('remove retired',text_bounds('evidence.txt',b'x\n'*600,prior,{'evidence.txt':row},count)[0])

    def test_generated_worker_exception_requires_current_and_trusted_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'pilot';tools=Path(temp)/'tools'
            source=root/'sup/cmdlink-worker.sh';source.parent.mkdir(parents=True)
            bundle=b'x\n'*644;source.write_bytes(bundle)
            worker=tools/'sknana-tools/cmdlink.sh';worker.parent.mkdir(parents=True);worker.write_bytes(bundle)
            certificate=dict(parent_blob='a'*40,parent_sha256=hashlib.sha256(bundle).hexdigest())
            def git(repository,*args):return json.dumps(certificate).encode() if args[0]=='show' else bundle
            sealed={'sknana-tools/cmdlink.sh':dict(sha256='b'*64,executable=False)}
            def inspect():return check_tools(root,tools,root,'trusted',git,candidate_bytes,sealed,count,BYTE_LIMIT)
            self.assertEqual(inspect()['count'],644)
            worker.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'shipped tools bytes differ'):inspect()
            source.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'generated cmdlink differs'):inspect()
