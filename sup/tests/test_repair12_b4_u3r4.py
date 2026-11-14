"""Historical-v1 admission cannot be selected by mutable pointer metadata."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from sup.tests import test_repair12_b4_u3r3 as previous
from sup.tests.test_audit8_b4_sync import generation_fixture
import code_generation as code
from plan_owner import Owner


class HistoricalAdmission(unittest.TestCase):
    fixture=previous.ManifestBinding.fixture
    metadata=previous.ManifestBinding.metadata
    consumers=previous.ManifestBinding.consumers
    legacy_record=previous.ManifestBinding.legacy_record

    def test_stripped_v2_pointer_with_forged_v1_refused_everywhere(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dest,pointer=self.fixture(root)
            executable=dest/'baloot-autopilot3/prep.sh';executable.chmod(0o755)
            executable.write_text('echo EVIL\n')
            self.metadata(dest,self.legacy_record(dest,pointer))
            pointer.pop('manifest_sha256')
            (root/'codex-tasks/.ap3-current.json').write_text(json.dumps(pointer))
            self.consumers(root,dest,pointer,False)

    def test_nonallowlisted_v1_identity_refused_everywhere(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dest,pointer=self.fixture(root,False)
            # Remove the test-only admission; no production pin is modified.
            code.HISTORICAL_V1.pop(dest.name)
            helper=root/'baloot-autopilot3/sup/code_generation.py'
            helper.write_text(helper.read_text().rsplit('\nHISTORICAL_V1[',1)[0]+'\n')
            self.consumers(root,dest,pointer,False)

    def test_allowlisted_identity_cannot_forge_legacy_file_hashes(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dest,pointer=self.fixture(root,False)
            (dest/'baloot-autopilot3/prep.sh').write_text('echo EVIL\n')
            record=json.loads((dest/'generation.json').read_bytes())
            record['files']['baloot-autopilot3/prep.sh']=hashlib.sha256(b'echo EVIL\n').hexdigest()
            self.metadata(dest,record)
            self.consumers(root,dest,pointer,False)

    def test_historical_code_cannot_restore_mutable_host_reference(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dest,pointer=self.fixture(root,False)
            name='baloot-autopilot3/prep.sh'
            source=b'echo /home/khalid/work/baloot-autopilot3/sup/helper.py\n'
            installed=source.replace(b'/home/khalid/work/baloot-autopilot3',os.fsencode(dest/'baloot-autopilot3'))
            (dest/name).write_bytes(installed)
            record=json.loads((dest/'generation.json').read_bytes())
            record['files'][name]=hashlib.sha256(installed).hexdigest()
            hashes=dict(record['files']);hashes[name]=hashlib.sha256(source).hexdigest()
            pin=(pointer['commit'],hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest())
            with patch.dict(code.HISTORICAL_V1,{dest.name:pin}):
                self.metadata(dest,record);self.assertEqual(code.pinned(root),dest)
                (dest/name).write_bytes(source)
                record['files'][name]=hashlib.sha256(source).hexdigest();self.metadata(dest,record)
                with self.assertRaisesRegex(ValueError,'inventory differs'):code.pinned(root)

    def test_live_v1_identity_and_sealed_source_digest_are_pinned(self):
        # Receipt 9e8c1a4d... seals the source for this *worker* identity.
        self.assertEqual(code.HISTORICAL_V1['2bdaea0d13388945cae60abbaf4164ef1dae8d5f0c2de746eafd770514278817'],
            ('42563356326b50907dee6d05d4112430666d5923',
             '25e8070001518ec0de2b004fc0cd26c8aecf1a501124815d78842d7aa353dcff'))

    def test_materialize_reuse_refuses_v1_without_replacing_old_pointer(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);old,_=self.fixture(root,False)
            pointer=root/'codex-tasks/.ap3-current.json';before=pointer.read_bytes()
            contents,modes,types=generation_fixture(root,{'baloot-autopilot3/prep.sh':b'echo v2\n'})
            identity=code.generation_identity(contents,'a'*40,modes,types)
            dest=old.parent/identity;dest.mkdir()
            path=dest/'baloot-autopilot3/prep.sh';path.parent.mkdir();path.write_bytes(b'echo forged\n')
            record=dict(generation=identity,commit='a'*40,files={'baloot-autopilot3/prep.sh':hashlib.sha256(path.read_bytes()).hexdigest()},links={})
            (dest/'generation.json').write_text(json.dumps(record))
            # Even an accidentally admitted historical identity cannot be reused
            # by materialize: it must use the strict proposed v2 pointer check.
            with patch.dict(code.HISTORICAL_V1,{identity:('a'*40,'b'*64)}):
                with self.assertRaisesRegex(ValueError,'requires a v2'):
                    code.materialize(root,contents,'a'*40,modes,types)
            self.assertEqual(pointer.read_bytes(),before)
            self.assertEqual(code.pinned(root),old)

    def test_materialize_checks_same_pointer_as_pinned_before_save(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);old,_=self.fixture(root,False)
            pointer=root/'codex-tasks/.ap3-current.json';before=pointer.read_bytes()
            contents,modes,types=generation_fixture(root,{'baloot-autopilot3/prep.sh':b'echo v2\n'})
            actual=code._pinned_row
            def check(root,row,**kw):
                self.assertTrue(kw['require_v2_only'])
                self.assertEqual(pointer.read_bytes(),before)
                actual(root,row,**kw)
                raise ValueError('proposed pointer rejected')
            with patch.object(code,'_pinned_row',side_effect=check):
                with self.assertRaisesRegex(ValueError,'proposed pointer rejected'):
                    code.materialize(root,contents,'a'*40,modes,types)
            self.assertEqual(pointer.read_bytes(),before)
            self.assertEqual(code.pinned(root),old)


class WorkerHost(unittest.TestCase):
    def test_absent_empty_unknown_and_worker_host_refuse_checkpoint(self):
        for host in (None,'','unknown','sknana'):
            with self.subTest(host=host),patch.dict(os.environ,{},clear=True):
                if host is not None:os.environ['BALOOT_HOST']=host
                with self.assertRaisesRegex(ValueError,'central owner freshness'):
                    Owner({},lambda:'',lambda:'',expected_head='a'*64).checkpoint()
        with patch.dict(os.environ,BALOOT_HOST='khalidWorks'):
            self.assertEqual(Owner({},lambda:'',lambda:'',expected_head='a'*64).checkpoint(),'a'*64)

    def test_worker_shell_exports_host_before_every_entry(self):
        script=(Path(__file__).resolve().parents[1]/'cmdlink-worker.sh').read_text()
        self.assertLess(script.index('export BALOOT_HOST=sknana'),script.index('AP3_SYNC_PY='))
        self.assertIn('Environment=BALOOT_HOST=sknana',script)
        # Execute the actual prefix through export (no locks/network/services).
        prefix=script.split('d=/home/khalid/work/codex-tasks',1)[0]
        result=subprocess.run(['bash','-c',prefix+'env'],env={},capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('BALOOT_HOST=sknana',result.stdout.splitlines())


if __name__=='__main__':unittest.main()
