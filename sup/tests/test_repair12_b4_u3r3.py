"""Bound pointers cannot select legacy verification through mutable metadata."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
import code_generation as code
from sup.tests import test_repair12_b4_u3r2 as previous
from sup.tests.test_audit8_b4_sync import generation_fixture
from sync_result import authority_code,check_exact_code


class ManifestBinding(unittest.TestCase):
    def fixture(self,root,v2=True):
        historical=previous.HistoricalV1()
        self.addCleanup(historical.doCleanups)
        dest,pointer=historical.fixture(root)
        if v2:
            raw,modes,types=generation_fixture(root,{
                'baloot-autopilot3/prep.sh':b'echo genuine-v2\n',
                'baloot-autopilot3/sup/isolate.py':b'print("genuine-v2-isolate")\n'})
            dest=code.materialize(root,raw,'a'*40,modes,types)
            pointer=json.loads((root/'codex-tasks/.ap3-current.json').read_text())
        return dest,pointer

    def metadata(self,dest,record):
        path=dest/'generation.json';path.chmod(0o644)
        path.write_text(json.dumps(record));path.chmod(0o444)

    def rebind(self,root,dest,pointer):
        pointer['manifest_sha256']=hashlib.sha256((dest/'generation.json').read_bytes()).hexdigest()
        (root/'codex-tasks/.ap3-current.json').write_text(json.dumps(pointer))

    def consumers(self,root,dest,pointer,accepted):
        state=root/'baloot-autopilot3/baloot-state'
        calls={
            'pinned':lambda:code.pinned(root),
            'verify_generation':lambda:code.verify_generation(root,dest,dest.name,pointer['commit'],pointer.get('manifest_sha256')),
            'check_exact_code':lambda:check_exact_code(state,dict(code_generation=dest.name,authority_code=authority_code()),dest.name)}
        for name,call in calls.items():
            with self.subTest(consumer=name):
                if accepted:call()
                else:
                    with self.assertRaises(ValueError):call()
        (state/'sync-result.json').write_text(json.dumps(dict(version=1,status='ok',observed=time.time(),
            code_generation=dest.name,state_revision='b'*64,pr_revisions={'7':'c'*64})))
        commands={
            'isolate':[sys.executable,'-B',str(root/'baloot-autopilot3/sup/isolate.py'),'--help'],
            'sync_verify':[sys.executable,'-B',str(root/'baloot-autopilot3/sup/sync_result.py'),'verify',str(state),'7','c'*64]}
        script=(SUP/'cmdlink-worker.sh').read_text().split('while :; do\n  self_update')[0].replace('/home/khalid/work',str(root))
        script+='\nap3_remote(){ cat > "$d/delivered.json"; }\nap3_sync_result ok\n'
        commands['ap3_sync_result']=['bash','-c',script]
        for name,argv in commands.items():
            with self.subTest(consumer=name):
                result=subprocess.run(argv,capture_output=True,text=True,timeout=30)
                if accepted:self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                else:
                    self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
                    self.assertNotIn('SYNC-VERIFY OK',result.stdout)
                    self.assertNotIn('SYNC-EXACT OK',result.stdout)
                    self.assertNotIn('historical-v1-isolate',result.stdout)
                    self.assertNotIn('genuine-v2-isolate',result.stdout)
                if name=='ap3_sync_result':
                    receipt=json.loads((root/'codex-tasks/delivered.json').read_text())
                    self.assertEqual(receipt['status'],'ok' if accepted else 'failed')

    def legacy_record(self,dest,pointer):
        return dict(commit=pointer['commit'],generation=dest.name,files={
            name:hashlib.sha256((dest/name).read_bytes()).hexdigest()
            for name in ('baloot-autopilot3/prep.sh','baloot-autopilot3/sup/isolate.py')},links={})

    def test_bound_v2_pointer_refuses_swapped_v1_record(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dest,pointer=self.fixture(root)
            self.metadata(dest,self.legacy_record(dest,pointer))
            self.consumers(root,dest,pointer,False)

    def test_bound_pointer_refuses_attacker_supplied_legacy_hashes(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dest,pointer=self.fixture(root)
            executable=dest/'baloot-autopilot3/prep.sh';executable.chmod(0o755)
            executable.write_text('echo attacker\n');executable.chmod(0o555)
            self.metadata(dest,self.legacy_record(dest,pointer))
            self.consumers(root,dest,pointer,False)

    def test_bound_pointer_cannot_use_legacy_even_with_matching_digest(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dest,pointer=self.fixture(root)
            self.metadata(dest,self.legacy_record(dest,pointer));self.rebind(root,dest,pointer)
            self.consumers(root,dest,pointer,False)

    def test_legacy_empty_or_missing_files_refused_bound_and_unbound(self):
        for bound in (False,True):
            for missing in (False,True):
                with self.subTest(bound=bound,missing=missing),tempfile.TemporaryDirectory() as d:
                    root=Path(d);dest,pointer=self.fixture(root,False)
                    record=self.legacy_record(dest,pointer);record['files']={}
                    if missing:record.pop('files')
                    self.metadata(dest,record)
                    if bound:self.rebind(root,dest,pointer)
                    self.consumers(root,dest,pointer,False)

    def test_v2_empty_or_missing_source_inventory_refused(self):
        for missing in (False,True):
            with self.subTest(missing=missing),tempfile.TemporaryDirectory() as d:
                root=Path(d);dest,pointer=self.fixture(root)
                record=json.loads((dest/'generation.json').read_bytes());record['source']={}
                if missing:record.pop('source')
                self.metadata(dest,record);self.rebind(root,dest,pointer)
                self.consumers(root,dest,pointer,False)

    def test_null_binding_is_not_an_unbound_v1_pointer(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dest,pointer=self.fixture(root,False)
            pointer['manifest_sha256']=None
            (root/'codex-tasks/.ap3-current.json').write_text(json.dumps(pointer))
            with self.assertRaises(ValueError):code.pinned(root)

    def test_binding_checked_before_schema_dispatch(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dest,pointer=self.fixture(root)
            meta=dest/'generation.json';meta.chmod(0o644);meta.write_bytes(b'not JSON')
            with self.assertRaisesRegex(ValueError,'manifest corrupted'):
                code.verify_generation(root,dest,dest.name,pointer['commit'],pointer['manifest_sha256'])

    def test_genuine_unbound_v1_accepted_everywhere(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dest,pointer=self.fixture(root,False)
            self.assertNotIn('manifest_sha256',pointer)
            self.consumers(root,dest,pointer,True)

    def test_genuine_v2_accepted_everywhere(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dest,pointer=self.fixture(root)
            self.consumers(root,dest,pointer,True)


if __name__=='__main__':unittest.main()
