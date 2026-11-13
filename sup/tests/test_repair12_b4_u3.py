"""B4 U3: dependency admission, executable integrity and exact custody recovery."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
import code_generation as code
from state_generation import install,snapshot,revision
from claim_identity import custody_observation
from sup.tests.test_audit8_b4_sync import SyncTests,bundle_fixture


class BundleAdmission(unittest.TestCase):
    def test_each_required_dependency_and_stale_speed_api_refuse(self):
        from landing import REQUIRED
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);bundle_fixture(root)
            contents,_,modes,types=code.source_payload(root,commit='a'*40)
            code.validate_bundle(contents,modes,types)
            for name in REQUIRED:
                with self.subTest(missing=name):
                    partial=dict(contents);del partial['codex-tasks/devtools/'+name]
                    with self.assertRaisesRegex(ValueError,'missing devtools companion'):
                        code.validate_bundle(partial,modes,types)
            for name in code.BUNDLE_REQUIRED:
                with self.subTest(missing=name):
                    partial=dict(contents);del partial[name]
                    with self.assertRaisesRegex(ValueError,'missing tooling bundle dependency'):
                        code.validate_bundle(partial,modes,types)
            with self.assertRaisesRegex(ValueError,'missing tooling bundle dependency'):
                code.materialize(root,{'baloot-autopilot3/prep.sh':b'partial'},'a'*40)
            self.assertFalse((root/'codex-tasks/.ap3-current.json').exists())
            for raw in (b'def client_or_docs_only(changed): return False\ndef area_skip(a,b): pass\ndef preexisting_on_main(a,b,c,d,e): pass\n',
                        b'def client_or_docs_only(changed): return False\ndef area_skip(a,b,c): pass\ndef preexisting_on_main(a,b): pass\n'):
                with self.subTest(api=raw):
                    incompatible=dict(contents,**{'codex-tasks/devtools/gate_speed.py':raw})
                    with self.assertRaisesRegex(ValueError,'import/API smoke failed'):code.validate_bundle(incompatible,modes,types)

    def test_wire_install_checks_hash_perfect_incompatible_bundle_before_any_write(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);script=SyncTests().fixture(root)
            env=dict(os.environ,PATH=str(root/'bin')+':'+os.environ['PATH'],LOCAL_WORK=str(root/'local'),REMOTE_WORK=str(root/'remote'))
            command=script+'''
ap3_sync_code || exit
cp "$d/.ap3-current.json" "$d/before.json"
cp "$d/devtools/gate_speed.py" "$d/before.py"
python3 -c "$AP3_SYNC_PY" pack "$REMOTE_WORK" > "$d/bundle.tar" || exit
python3 - "$d/bundle.tar" <<'CORRUPT'
import hashlib,io,json,sys,tarfile
path=sys.argv[1]
with tarfile.open(path) as t: rows={m.name:t.extractfile(m).read() for m in t}
n='codex-tasks/devtools/gate_speed.py';rows[n]=b'def area_skip(a): pass\\n'
manifest=json.loads(rows['manifest.json']);manifest[n]['sha256']=hashlib.sha256(rows[n]).hexdigest()
rows['manifest.json']=json.dumps(manifest).encode()
with tarfile.open(path,'w') as t:
 for n,raw in rows.items():
  info=tarfile.TarInfo(n);info.size=len(raw);t.addfile(info,io.BytesIO(raw))
CORRUPT
if python3 -c "$AP3_SYNC_PY" install "$LOCAL_WORK" "$d/bundle.tar"; then exit 70; fi
cmp "$d/before.json" "$d/.ap3-current.json" && cmp "$d/before.py" "$d/devtools/gate_speed.py" || exit
# Even the old independent command must refuse this partial source as a bundle.
echo 'def area_skip(a): pass' > "$REMOTE_WORK/codex-tasks/devtools/gate_speed.py"
if run_handler 'sync-devtools gate.py'; then exit 71; fi
cmp "$d/before.json" "$d/.ap3-current.json" && cmp "$d/before.py" "$d/devtools/gate_speed.py"
'''
            result=subprocess.run(['bash','-c',command],env=env,capture_output=True,text=True,timeout=40)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)


class ExecutableIntegrity(unittest.TestCase):
    def fixture(self,root):
        from sup.tests.test_audit8_b4_sync import generation_fixture
        extras={'baloot-autopilot3/prep.sh':b'echo /home/khalid/work/codex-tasks/devtools/gate.py\n',
             'baloot-autopilot3/sup/alias.py':b'helper.py','baloot-autopilot3/sup/helper.py':b'print(1)\n'}
        raw,modes,types=generation_fixture(root,extras)
        modes.update({n:0o755 for n in extras});types.update({n:'file' for n in extras});types['baloot-autopilot3/sup/alias.py']='symlink'
        return code.materialize(root,raw,'a'*40,modes,types),raw,modes,types

    def test_reuse_is_readonly_and_every_integrity_failure_keeps_pointer(self):
        for fault in ('bytes','mode','link','manifest','forged-manifest-and-pointer','forged-extra-field','extra','directory-mode','pointer-path'):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as d:
                root=Path(d);dest,raw,modes,types=self.fixture(root)
                pointer=root/'codex-tasks/.ap3-current.json';before=pointer.read_bytes()
                self.assertEqual(code.materialize(root,raw,'a'*40,modes,types),dest)
                self.assertEqual(code.pinned(root),dest)
                self.assertEqual(dest.stat().st_mode&0o777,0o555)
                self.assertEqual((dest/'baloot-autopilot3/prep.sh').stat().st_mode&0o777,0o555)
                file=dest/'baloot-autopilot3/prep.sh';metadata=dest/'generation.json'
                if fault=='bytes':file.chmod(0o755);file.write_text('different executable');file.chmod(0o555)
                elif fault=='mode':file.chmod(0o444)
                elif fault=='link':
                    parent=dest/'baloot-autopilot3/sup';parent.chmod(0o755)
                    link=parent/'alias.py';link.unlink();link.symlink_to('/tmp/foreign');parent.chmod(0o555)
                elif fault in ('manifest','forged-manifest-and-pointer','forged-extra-field'):
                    metadata.chmod(0o644);record=json.loads(metadata.read_text())
                    if fault=='manifest':record['source'].pop('baloot-autopilot3/prep.sh')
                    elif fault=='forged-extra-field':record['unbound']='tampered'
                    else:
                        name='baloot-autopilot3/prep.sh';new=b'echo attacker\n'
                        record['source'][name]=hashlib.sha256(new).hexdigest();record['originals'][name]=base64.b64encode(new).decode()
                    metadata.write_text(json.dumps(record));metadata.chmod(0o444)
                    if fault.startswith('forged'):
                        row=json.loads(pointer.read_text());row['manifest_sha256']=hashlib.sha256(metadata.read_bytes()).hexdigest();pointer.write_text(json.dumps(row))
                elif fault=='extra':
                    dest.chmod(0o755);(dest/'extra.py').write_text('new');dest.chmod(0o555)
                elif fault=='directory-mode':(dest/'baloot-autopilot3/sup').chmod(0o755)
                else:
                    row=json.loads(pointer.read_text());row['path']=str(root/'elsewhere'/dest.name);pointer.write_text(json.dumps(row))
                tampered_pointer=pointer.read_bytes()
                with self.assertRaises((ValueError,OSError)):code.pinned(root)
                if fault!='pointer-path':
                    with self.assertRaises((ValueError,OSError)):code.materialize(root,raw,'a'*40,modes,types)
                    self.assertEqual(pointer.read_bytes(),tampered_pointer)
                if not fault.startswith('forged') and fault!='pointer-path':self.assertEqual(pointer.read_bytes(),before)

    def test_exact_attestation_verifies_all_executable_bytes(self):
        from sync_result import check_exact_code,authority_code
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dest,_,_,_=self.fixture(root);state=root/'baloot-autopilot3/baloot-state';state.mkdir(parents=True)
            manifest=dict(code_generation=dest.name,authority_code=authority_code())
            check_exact_code(state,manifest,dest.name)
            launched=subprocess.run([sys.executable,'-B',str(dest/'baloot-autopilot3/sup/code_generation.py'),str(root),'prep.sh'],capture_output=True,text=True)
            self.assertEqual(launched.returncode,0,launched.stderr)
            self.assertIn(str(dest/'codex-tasks/devtools/gate.py'),launched.stdout)
            import time
            (state/'sync-result.json').write_text(json.dumps(dict(version=1,status='ok',observed=time.time(),
                code_generation=dest.name,state_revision='b'*64,pr_revisions={'7':'c'*64})))
            argv=[sys.executable,'-B',str(SUP/'sync_result.py'),'verify',str(state),'7','c'*64]
            before=subprocess.run(argv,capture_output=True,text=True)
            self.assertEqual(before.returncode,0,before.stderr);self.assertIn('SYNC-EXACT OK',before.stdout)
            path=dest/'baloot-autopilot3/prep.sh';path.chmod(0o755);path.write_text('different executable');path.chmod(0o555)
            with self.assertRaisesRegex(ValueError,'integrity verification failed'):check_exact_code(state,manifest,dest.name)
            generated=subprocess.run([sys.executable,'-B',str(dest/'baloot-autopilot3/sup/code_generation.py'),str(root),'prep.sh'],capture_output=True,text=True)
            self.assertNotEqual(generated.returncode,0);self.assertNotIn('different executable',generated.stdout)
            after=subprocess.run(argv,capture_output=True,text=True)
            self.assertNotEqual(after.returncode,0);self.assertNotIn('SYNC-EXACT OK',after.stdout)


class ExactCustody(unittest.TestCase):
    def run_case(self,state,central=None):
        raw=b'central evidence';files={'evidence-7.md':dict(data=base64.b64encode(raw).decode(),sha256=hashlib.sha256(raw).hexdigest())}
        incoming=dict(version=1,files=files,revision=revision(files),release_custody=central)
        with patch.dict(os.environ,BALOOT_HOST='sknana'):
            return install(state,incoming,snapshot(state),exact_pr=7)['reconciliation']

    def test_dead_local_claim_and_legacy_pid_retire_with_retained_bytes(self):
        for claim in (True,False):
            with self.subTest(claim=claim),tempfile.TemporaryDirectory() as d:
                state=Path(d);central=custody_observation(state,7)
                (state/'working-7').write_text('999999999')
                if claim:
                    marker=state/'claimlock-7';marker.mkdir();(marker/'holder').write_text('sknana 999999999')
                    (marker/'identity.json').write_text(json.dumps(dict(pid=999999999,boot='prior',created=1)))
                row=self.run_case(state,central)
                self.assertEqual(row['custody']['status'],'retired-stale-custody')
                self.assertFalse((state/'working-7').exists());self.assertFalse((state/'claimlock-7').exists())
                self.assertEqual((state/'evidence-7.md').read_bytes(),b'central evidence')
                saved=json.loads((state/row['custody']['backup']).read_text())
                self.assertEqual(base64.b64decode(saved['files']['working-7']),b'999999999')

    def test_changed_retained_marker_backup_refuses_retirement(self):
        from claim_identity import retire_observed
        from pr_lifecycle import save
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);(state/'working-7').write_text('999999999')
            observed=custody_observation(state,7)
            folder=state/'.state-conflicts';folder.mkdir()
            save(folder/('custody-7-'+observed['identity']+'.json'),dict(observed,files={}))
            with self.assertRaisesRegex(ValueError,'backup differs'):
                retire_observed(state,7,observed)
            self.assertEqual((state/'working-7').read_text(),'999999999')

    def test_dead_central_and_worker_markers_do_not_veto_each_other(self):
        from sync_result import export_exact
        from state_generation import pr_revision
        with tempfile.TemporaryDirectory() as d:
            central=Path(d)/'central';worker=Path(d)/'worker';central.mkdir();worker.mkdir()
            (central/'working-7').write_text('999999999');(worker/'working-7').write_text('999999999')
            (central/'evidence-7.md').write_text('central evidence')
            wanted=pr_revision(snapshot(central),7)
            with patch.object(code,'source_generation',return_value=dict(generation='a'*64)):
                manifest=export_exact(central,7,wanted,'a'*64)
            self.assertEqual(manifest['release_custody']['present'],[])
            self.assertFalse((central/'working-7').exists())
            self.assertTrue(list((central/'.state-conflicts').glob('custody-7-*.json')))
            result=self.run_case(worker,manifest['release_custody'])
            self.assertEqual(result['custody']['status'],'retired-stale-custody')
            self.assertEqual((worker/'evidence-7.md').read_text(),'central evidence')

    def test_active_unknown_replacement_and_host_disagreement_remain_deferred(self):
        for fault in ('active','legacy-unknown','replacement','central-replacement','host-disagreement','missing-central'):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as d:
                state=Path(d);central=custody_observation(state,7)
                marker=state/'working-7';marker.write_text(str(os.getpid()) if fault=='active' else 'unknown' if fault=='legacy-unknown' else '999999999')
                if fault in ('replacement','host-disagreement'):
                    claim=state/'claimlock-7';claim.mkdir();(claim/'holder').write_text(('khalidWorks' if fault=='host-disagreement' else 'sknana')+' 999999998')
                    (claim/'identity.json').write_text(json.dumps(dict(pid=999999998,boot='prior',created=1)))
                if fault=='central-replacement':central=dict(central,present=['claimlock-7'])
                if fault=='missing-central':central=None
                row=self.run_case(state,central)
                self.assertIn('evidence-7.md',row['deferred']);self.assertTrue(marker.exists());self.assertFalse((state/'evidence-7.md').exists())
                self.assertEqual(row['custody']['retry_after_seconds'],30)
                self.assertEqual(row['custody']['status'],'active-custody' if fault=='active' else 'central-active-or-unknown-custody' if fault in ('central-replacement','missing-central') else 'unknown-custody')

if __name__=='__main__':unittest.main()
