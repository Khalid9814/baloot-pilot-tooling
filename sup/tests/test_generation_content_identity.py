"""F09: mutable metadata cannot certify different bytes as the old generation."""
from sup.cmdlink.source import read_cmdlink
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import code_generation as code


class GenerationContentIdentity(unittest.TestCase):
    def setUp(self):
        self._environment_keys=('AP3_DEPLOYMENT','AP3_LANDED_GENERATION','BALOOT_HOST','BALOOT2_SHADOW')
        self._saved_environment={key:os.environ.get(key) for key in self._environment_keys}
        self.addCleanup(self._restore_environment)
        os.environ.pop('AP3_DEPLOYMENT',None);os.environ.pop('AP3_LANDED_GENERATION',None)
        os.environ['BALOOT_HOST']='khalidWorks';os.environ['BALOOT2_SHADOW']='0'
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.contents={'baloot-autopilot3/prep.sh':b'echo /home/khalid/work/baloot-autopilot3/sup/source.py\n',
                       'baloot-autopilot3/sup/source.py':b'VALUE=1\n'}
        self.gen=code.materialize(self.root,self.contents,'a'*40)
        self.metadata=self.gen/'generation.json';self.pointer=self.root/'codex-tasks/.ap3-current.json'

    def _restore_environment(self):
        for key,value in self._saved_environment.items():
            if value is None:os.environ.pop(key,None)
            else:os.environ[key]=value

    def replace_bytes(self,path,raw):
        mode=path.stat().st_mode&0o777
        path.chmod(mode|0o200);path.write_bytes(raw);path.chmod(mode)

    def reseal_pointer(self):
        row=json.loads(self.pointer.read_text());row['manifest_sha256']=hashlib.sha256(self.metadata.read_bytes()).hexdigest()
        self.pointer.write_text(json.dumps(row))

    def test_original_generation_and_path_transformation_verify(self):
        self.assertEqual(code.pinned(self.root),self.gen)
        self.assertIn(str(self.gen).encode(),(self.gen/'baloot-autopilot3/prep.sh').read_bytes())
        self.assertEqual(code.materialize(self.root,self.contents,'a'*40),self.gen)

    def test_file_manifest_and_pointer_reseal_cannot_keep_old_generation(self):
        name='baloot-autopilot3/sup/source.py';self.replace_bytes(self.gen/name,b'VALUE=2\n')
        row=json.loads(self.metadata.read_text());row['source'][name]=hashlib.sha256(b'VALUE=2\n').hexdigest()
        self.replace_bytes(self.metadata,json.dumps(row).encode());self.reseal_pointer()
        with self.assertRaisesRegex(ValueError,'source identity differs'):code.pinned(self.root)

    def test_transformed_source_tampering_cannot_hide_behind_originals(self):
        self.replace_bytes(self.gen/'baloot-autopilot3/prep.sh',b'echo tampered\n')
        self.reseal_pointer()
        with self.assertRaisesRegex(ValueError,'inventory differs'):code.pinned(self.root)

    def test_extra_source_mode_change_or_runtime_redirect_is_rejected(self):
        for mutation in ('extra','mode','runtime'):
            with tempfile.TemporaryDirectory() as td,self.subTest(mutation=mutation):
                root=Path(td);gen=code.materialize(root,self.contents,'a'*40)
                (gen/'baloot-autopilot3').chmod(0o755)
                if mutation=='extra':(gen/'baloot-autopilot3/extra.py').write_text('untracked')
                elif mutation=='mode':(gen/'baloot-autopilot3/prep.sh').chmod(0o777)
                else:
                    p=gen/'baloot-autopilot3/baloot-state';p.unlink();p.symlink_to(root/'foreign')
                (gen/'baloot-autopilot3').chmod(0o555)
                with self.assertRaisesRegex(ValueError,'inventory differs'):code.pinned(root)

    def test_legacy_manifest_is_not_implicitly_trusted(self):
        self.replace_bytes(self.metadata,json.dumps(dict(generation=self.gen.name,commit='a'*40,files={},links={})).encode())
        row=json.loads(self.pointer.read_text());row.pop('manifest_sha256');self.pointer.write_text(json.dumps(row))
        with self.assertRaisesRegex(ValueError,'legacy generation'):code.pinned(self.root)

    def test_failed_reinstall_preserves_current_pointer(self):
        before=self.pointer.read_bytes();self.replace_bytes(self.gen/'baloot-autopilot3/sup/source.py',b'tamper')
        with self.assertRaises(ValueError):code.materialize(self.root,self.contents,'a'*40)
        self.assertEqual(self.pointer.read_bytes(),before)

    def test_unsafe_source_member_does_not_escape_generation(self):
        for name in ('../escaped.py','/tmp/escaped.py','baloot-autopilot3/../escaped.py'):
            with self.subTest(name=name),self.assertRaises(ValueError):code.materialize(self.root,{name:b'bad'},'b'*40)

    def test_source_and_wire_inventory_exclude_runtime_aliases(self):
        root=self.root/'source';pilot=root/'baloot-autopilot3'
        for name in ('prep.sh','sup/.ci-feedback-seen','tracker.log','sup/p2defer.log','autoreview/autoreview.log'):
            p=pilot/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('runtime' if name!='prep.sh' else 'echo source')
        for name in ('devtools','conductor','localci'):(root/'codex-tasks'/name).mkdir(parents=True,exist_ok=True)
        (root/'codex-tasks/heavy.sh').write_text('echo gate')
        payload,commit,modes,types=code.source_payload(root,commit='a'*40)
        script=read_cmdlink(Path(code.__file__).parent/'cmdlink-worker.sh').split("AP3_SYNC_PY=$(cat <<'PY'\n",1)[1].split("mode, root =",1)[0]
        ns={};exec(compile(script,'wire-inventory','exec'),ns)
        wire={p.relative_to(root).as_posix() for p in ns['inventory'](root)}
        self.assertEqual(wire,set(payload))
        self.assertEqual(wire,{'baloot-autopilot3/prep.sh','codex-tasks/heavy.sh'})
        gen=code.materialize(self.root/'destination',payload,commit,modes,types)
        self.assertTrue((gen/'baloot-autopilot3/sup/.ci-feedback-seen').is_symlink())

    def test_capture_is_immutable_and_identity_and_wire_use_captured_bytes(self):
        root=self.root/'captured';pilot=root/'baloot-autopilot3'
        pilot.mkdir(parents=True);(pilot/'one.py').write_bytes(b'ONE')
        (pilot/'two.py').write_bytes(b'TWO')
        captured=code.capture_source_payload(root,commit='a'*40)
        before_identity=captured.identity();before_wire=captured.wire_entries()
        for mapping,key in ((captured.contents,'baloot-autopilot3/one.py'),
                            (captured.modes,'baloot-autopilot3/one.py'),
                            (captured.types,'baloot-autopilot3/one.py')):
            with self.assertRaises(TypeError):mapping[key]=None
            with self.assertRaises(TypeError):mapping['new']=None
            with self.assertRaises(TypeError):del mapping[key]
        (pilot/'one.py').write_bytes(b'CHANGED')
        self.assertEqual(captured.identity(),before_identity)
        self.assertEqual(captured.wire_entries(),before_wire)
        self.assertNotEqual(code.capture_source_payload(root,commit='a'*40).identity(),before_identity)
        self.assertEqual(set(before_wire['baloot-autopilot3/one.py']),{'type','mode','sha256'})
        self.assertEqual(before_wire['baloot-autopilot3/one.py']['sha256'],hashlib.sha256(captured.contents['baloot-autopilot3/one.py']).hexdigest())

    def test_frozen_capture_generation_and_materialization(self):
        root=self.root/'source';pilot=root/'baloot-autopilot3';pilot.mkdir(parents=True)
        (pilot/'a.py').write_bytes(b'A')
        captured=code.capture_source_payload(root,commit='a'*40)
        self.assertEqual(code.source_generation(root,commit='a'*40)['generation'],captured.identity())
        dest=self.root/'materialized'
        generation=code.materialize(dest,captured.contents,captured.commit,captured.modes,captured.types)
        record=json.loads((generation/'generation.json').read_text())
        self.assertEqual(record['modes'],dict(captured.modes));self.assertEqual(record['types'],dict(captured.types))
        contents,_,_,_=code.source_payload(root,commit='a'*40)
        rows={name:dict(type=captured.types[name],mode=captured.modes[name],
                         sha256=hashlib.sha256(contents[name]).hexdigest()) for name in contents}
        self.assertEqual(captured.wire_entries(),rows)
        landed=code.capture_source_payload(root,commit='a'*40,qualified=True)
        landed_contents,_,landed_modes,landed_types=code.source_payload(root,commit='a'*40,qualified=True)
        landed_rows={name:dict(type=landed_types[name],mode=landed_modes[name],
                               sha256=hashlib.sha256(landed_contents[name]).hexdigest())
                     for name in landed_contents}
        self.assertEqual(landed.wire_entries(),landed_rows)

    def test_empty_and_missing_source_capture_contract(self):
        empty=self.root/'empty';(empty/'baloot-autopilot3').mkdir(parents=True)
        self.assertEqual(code.source_generation(empty,commit='a'*40)['commit'],'a'*40)
        with self.assertRaisesRegex(ValueError,'empty or missing generation files map'):
            code.materialize(self.root/'empty-destination',{},'a'*40)
        absent=self.root/'absent'
        # Capture errors must not become a default empty payload.
        with self.assertRaises(FileNotFoundError):code.capture_source_payload(absent,commit='a'*40)

    def test_legacy_managed_runtime_entries_migrate_without_deleting_host_files(self):
        from sup.tests.test_audit8_b4_sync import SyncTests
        result=SyncTests().run_sync("""
python3 - "$d" <<'MIGRATE'
import json,sys
from pathlib import Path
root=Path(sys.argv[1]).parent
names=['baloot-autopilot3/'+n for n in ('sup/.ci-feedback-seen','tracker.log','sup/p2defer.log','autoreview/autoreview.log')]
for name in names:
 p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('HOST OWNED')
(root/'codex-tasks/.ap3-managed.json').write_text(json.dumps({n:{} for n in names}))
MIGRATE
python3 -c "$AP3_SYNC_PY" pack "$REMOTE_WORK" > "$d/valid.tar" || exit
python3 -c "$AP3_SYNC_PY" install "${d%/codex-tasks}" "$d/valid.tar" || exit
python3 - "$d" <<'VERIFY'
import json,sys
from pathlib import Path
root=Path(sys.argv[1]).parent
managed=json.loads((root/'codex-tasks/.ap3-managed.json').read_text())
for name in ('sup/.ci-feedback-seen','tracker.log','sup/p2defer.log','autoreview/autoreview.log'):
 assert (root/'baloot-autopilot3'/name).read_text()=='HOST OWNED'
 assert 'baloot-autopilot3/'+name not in managed
VERIFY
""")
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)


if __name__=='__main__':unittest.main()
