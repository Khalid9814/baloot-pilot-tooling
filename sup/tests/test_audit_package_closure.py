"""Hosted replay qualification: historical packages and hostile artifact layouts."""
import copy
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import plan_audit as audit


class Packages(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.repo=self.root/'tooling'
        self.sources={
            'plan_audit.py':b'from replaypkg import provider\nimport namespace.leaf\n',
            'plan_receipt.py':b'pass\n',
            'owner-ledger-chain.py':b'pass\n',
            'ledger-approval-check.sh':b'exit 0\n',
            'replaypkg/__init__.py':b'from . import marker\n',
            'replaypkg/provider.py':b'from .nested import leaf\nSCRIPT="worker.sh"\n',
            'replaypkg/marker.py':b'pass\n',
            'replaypkg/nested/__init__.py':b'from .. import child\n',
            'replaypkg/nested/leaf.py':b'from ..child import VALUE\n',
            'replaypkg/child.py':b'VALUE=1\n',
            'replaypkg/worker.sh':b'exit 0\n',
            'namespace/leaf.py':b'pass\n',
            # Python prefers the package; neither this shadow nor an unrelated
            # module belongs to the historical executable closure.
            'replaypkg.py':b'raise AssertionError("shadow")\n',
            'unused.py':b'raise AssertionError("unused")\n',
        }
        self.expected=set(self.sources)-{'unused.py','replaypkg.py'}
        for name,raw in self.sources.items():
            path=self.repo/'sup'/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
        self.git('init','-q');self.git('add','.')
        self.git('-c','user.name=fixture','-c','user.email=f@example.test','commit','-qm','historical packages')
        self.artifact=self.root/'snapshot';self.code=self.artifact/'code'
        entries=[]
        for name in sorted(self.expected):
            path=self.code/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(self.sources[name])
            entries.append(dict(file=name,sha256=hashlib.sha256(self.sources[name]).hexdigest()))
        self.a=dict(code=entries,pilot_commit=self.git('rev-parse','HEAD'))
        run=subprocess.run
        def pinned(args,**kwargs):
            args=[arg.replace('--git-dir=/home/khalid/work/ap3-tooling.git','--git-dir='+str(self.repo/'.git')) for arg in args]
            return run(args,**kwargs)
        self.pinned=patch.object(audit.subprocess,'run',side_effect=pinned)
        self.pinned.start();self.addCleanup(self.pinned.stop)

    def git(self,*args):
        return subprocess.run(['git','-C',str(self.repo),*args],check=True,capture_output=True,text=True).stdout.strip()

    def test_historical_package_closure_includes_initializers_relative_children_and_scripts(self):
        self.assertEqual(set(audit.runtime_code('.',self.sources.__getitem__,self.sources)),self.expected)
        with patch.object(audit,'CODE',audit.CODE+['future_package/extra.py']):
            self.assertTrue(audit.code_valid(self.artifact,self.a))

    def test_nested_tampering_fails_even_when_manifest_digest_is_rewritten(self):
        for name in ('replaypkg/nested/leaf.py','replaypkg/__init__.py','replaypkg/worker.sh'):
            with self.subTest(name=name):
                path=self.code/name;path.write_bytes(b'changed\n')
                self.assertFalse(audit.code_valid(self.artifact,self.a))
                altered=copy.deepcopy(self.a)
                next(row for row in altered['code'] if row['file']==name)['sha256']=hashlib.sha256(b'changed\n').hexdigest()
                self.assertFalse(audit.code_valid(self.artifact,altered))
                path.write_bytes(self.sources[name])

    def test_extra_initializers_bytecode_shadow_files_and_empty_directories_fail(self):
        for name in ('namespace/__init__.py','replaypkg/nested/injected.py','replaypkg/__pycache__/provider.cpython-311.pyc','unused.py'):
            with self.subTest(name=name):
                path=self.code/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'hostile')
                self.assertFalse(audit.code_valid(self.artifact,self.a));path.unlink()
                if path.parent.name=='__pycache__':path.parent.rmdir()
        extra=self.code/'empty';extra.mkdir()
        self.assertFalse(audit.code_valid(self.artifact,self.a));extra.rmdir()
        self.assertTrue(audit.code_valid(self.artifact,self.a))

    def test_required_initializer_cannot_be_omitted_from_both_manifest_and_files(self):
        name='replaypkg/__init__.py';(self.code/name).unlink()
        altered=copy.deepcopy(self.a);altered['code']=[row for row in altered['code'] if row['file']!=name]
        self.assertFalse(audit.code_valid(self.artifact,altered))

    def test_manifest_member_must_be_canonical_and_unique(self):
        for name in ('../escape.py','/tmp/escape.py','replaypkg//child.py','./plan_audit.py',
                     'replaypkg/../plan_audit.py','replaypkg\\child.py','bad\x00.py'):
            with self.subTest(name=name):
                altered=copy.deepcopy(self.a);altered['code'][0]['file']=name
                self.assertFalse(audit.code_valid(self.artifact,altered))
                with self.assertRaises(ValueError):audit.code_bytes(self.code,name)
        altered=copy.deepcopy(self.a);altered['code'].append(altered['code'][0])
        self.assertFalse(audit.code_valid(self.artifact,altered))

    def test_code_members_and_all_code_root_ancestors_reject_symlinks(self):
        leaf=self.code/'replaypkg/marker.py';leaf.unlink();leaf.symlink_to(self.repo/'sup/replaypkg/marker.py')
        self.assertFalse(audit.code_valid(self.artifact,self.a))
        with self.assertRaises(OSError):audit.code_bytes(self.code,'replaypkg/marker.py')
        leaf.unlink();leaf.write_bytes(self.sources['replaypkg/marker.py'])
        package=self.code/'replaypkg';saved=self.root/'saved-package';package.rename(saved);package.symlink_to(saved,target_is_directory=True)
        self.assertFalse(audit.code_valid(self.artifact,self.a))
        with self.assertRaises(OSError):audit.code_bytes(self.code,'replaypkg/marker.py')
        package.unlink();saved.rename(package)
        alias=self.root/'alias';alias.symlink_to(self.artifact,target_is_directory=True)
        self.assertFalse(audit.code_valid(alias,self.a))
        with self.assertRaises(OSError):audit.code_bytes(alias/'code','plan_audit.py')
        saved=self.root/'saved-code';self.code.rename(saved);self.code.symlink_to(saved,target_is_directory=True)
        self.assertFalse(audit.code_valid(self.artifact,self.a))

    def test_git_symlink_is_not_an_approved_package_source(self):
        source=self.repo/'sup/replaypkg/marker.py';source.unlink();source.symlink_to('child.py')
        self.git('add','.');self.git('-c','user.name=fixture','-c','user.email=f@example.test','commit','-qm','symlink fixture')
        altered=copy.deepcopy(self.a);altered['pilot_commit']=self.git('rev-parse','HEAD')
        self.assertFalse(audit.code_valid(self.artifact,altered))


class CopyBoundary(unittest.TestCase):
    def fixture(self):
        from sup.tests.test_enforce_0c_audit import CaseI
        fixture=CaseI();fixture.setUp();self.addCleanup(fixture.tearDown);return fixture

    def test_replay_copy_rechecks_nested_digest_after_code_validator(self):
        fixture=self.fixture()
        name=next(row['file'] for row in fixture.a['code'] if '/' in row['file'])
        (fixture.root/'code'/name).write_bytes(b'changed after validation\n')
        # Fixture bypasses Git validation deliberately: the copy boundary must
        # independently reject these bytes before it can launch a subprocess.
        with patch.object(audit.subprocess,'run',side_effect=AssertionError('must not execute')):
            with self.assertRaisesRegex(ValueError,'code changed before replay'):
                fixture.verify(recompute=None)

    def test_replay_copy_rejects_extra_package_initializer_after_code_validator(self):
        fixture=self.fixture();extra=fixture.root/'code/unmanifested';extra.mkdir()
        (extra/'__init__.py').write_bytes(b'raise AssertionError("must not execute")\n')
        with patch.object(audit.subprocess,'run',side_effect=AssertionError('must not execute')):
            with self.assertRaisesRegex(ValueError,'unmanifested replay module'):
                fixture.verify(recompute=None)
