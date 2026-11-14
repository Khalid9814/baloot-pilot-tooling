"""Round 2: landed-v1 compatibility, bound owner proof and worker custody."""
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
import code_generation as code
from sup.tests import owner_fixture
from plan_owner import Owner,CHAIN
from owner_continuation import question,verify_grant
from decision_inventory import snapshot,reconcile,verified
from sup.tests import test_repair12_b4_u3 as original


class HistoricalV1(unittest.TestCase):
    def fixture(self,root):
        fixture=json.loads((SUP/'tests/fixtures/generation-v1.json').read_text().replace('@ROOT@',str(root)))
        pointer=fixture['pointer'];dest=Path(pointer['path']);dest.mkdir(parents=True)
        for name,raw in fixture['members'].items():
            path=dest/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(raw)
        for name,target in fixture['metadata']['links'].items():
            path=dest/name;path.parent.mkdir(parents=True,exist_ok=True);path.symlink_to(target)
        (dest/'generation.json').write_text(json.dumps(fixture['metadata']))
        (root/'codex-tasks/.ap3-current.json').write_text(json.dumps(pointer))
        pilot=root/'baloot-autopilot3';(pilot/'baloot-state').mkdir(parents=True,exist_ok=True)
        shutil.copytree(SUP,pilot/'sup',dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','tests'))
        # This two-file fixture predates receipt pins and is deliberately NOT a
        # production historical identity. Admit it only in this disposable test
        # verifier and its copied CLI module; the real allowlist stays sealed.
        pin=(pointer['commit'],hashlib.sha256(json.dumps(fixture['metadata']['files'],sort_keys=True).encode()).hexdigest())
        admission=patch.dict(code.HISTORICAL_V1,{dest.name:pin});admission.start();self.addCleanup(admission.stop)
        helper=pilot/'sup/code_generation.py'
        with helper.open('a') as output:
            output.write('\nHISTORICAL_V1['+repr(dest.name)+']='+repr(pin)+'\n')
        return dest,pointer

    def test_landed_v1_through_every_consumer_and_resync(self):
        from sync_result import check_exact_code,authority_code
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dest,pointer=self.fixture(root);state=root/'baloot-autopilot3/baloot-state'
            self.assertNotIn('manifest_sha256',pointer)
            metadata=json.loads((dest/'generation.json').read_text())
            self.assertEqual(set(metadata),{'commit','generation','files','links'})
            self.assertEqual(code.pinned(root),dest)
            self.assertEqual(code.verify_generation(root,dest,dest.name,pointer['commit']),dest)
            check_exact_code(state,dict(code_generation=dest.name,authority_code=authority_code()),dest.name)
            isolate=subprocess.run([sys.executable,'-B',str(root/'baloot-autopilot3/sup/isolate.py'),'--help'],capture_output=True,text=True)
            self.assertEqual(isolate.returncode,0,isolate.stderr)
            self.assertEqual(isolate.stdout.strip(),'historical-v1-isolate')
            (state/'sync-result.json').write_text(json.dumps(dict(version=1,status='ok',observed=time.time(),code_generation=dest.name,state_revision='b'*64,pr_revisions={'7':'c'*64})))
            result=subprocess.run([sys.executable,'-B',str(root/'baloot-autopilot3/sup/sync_result.py'),'verify',str(state),'7','c'*64],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr);self.assertIn('SYNC-EXACT OK',result.stdout)
            # Execute the production receipt function; only delivery is a local
            # transport stub. It must not turn an unchanged v1 into failed.
            script=(SUP/'cmdlink-worker.sh').read_text().split('while :; do\n  self_update')[0].replace('/home/khalid/work',str(root))
            script+='\nd='+str(root/'codex-tasks')+'''\nap3_remote(){ cat > "$d/delivered.json"; }
ap3_sync_result ok
'''
            receipt=subprocess.run(['bash','-c',script],capture_output=True,text=True)
            self.assertEqual(receipt.returncode,0,receipt.stdout+receipt.stderr)
            self.assertIn('SYNC-VERIFY OK',receipt.stdout)
            self.assertEqual(json.loads((root/'codex-tasks/delivered.json').read_text())['code_generation'],dest.name)
            # Same source bytes have a separate v2 identity: old immutable
            # destinations never collide with the bootstrap materialization.
            from sup.tests.test_audit8_b4_sync import generation_fixture
            raw,modes,types=generation_fixture(root,{'baloot-autopilot3/prep.sh':b'echo v2\n'})
            new=code.materialize(root,raw,pointer['commit'],modes,types)
            self.assertNotEqual(dest,new);self.assertEqual(code.pinned(root),new)
            self.assertEqual(json.loads((new/'generation.json').read_text())['version'],2)
            self.assertEqual(json.loads((dest/'generation.json').read_text()),metadata)

    def test_production_resync_bootstraps_from_active_v1_pointer(self):
        from sup.tests.test_audit8_b4_sync import SyncTests
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);script=SyncTests().fixture(root)
            old,_=self.fixture(root/'local');before=(old/'generation.json').read_bytes()
            env=dict(os.environ,PATH=str(root/'bin')+':'+os.environ['PATH'],LOCAL_WORK=str(root/'local'),REMOTE_WORK=str(root/'remote'))
            result=subprocess.run(['bash','-c',script+'\nap3_sync_code || exit\nap3_sync_result ok\n'],env=env,capture_output=True,text=True,timeout=40)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn('SYNC-VERIFY OK',result.stdout)
            new=code.pinned(root/'local');self.assertNotEqual(new,old)
            self.assertEqual(json.loads((new/'generation.json').read_bytes())['version'],2)
            self.assertEqual((old/'generation.json').read_bytes(),before)

    def test_v1_bytes_links_pointer_and_commit_tamper_still_refuse(self):
        for fault in ('bytes','link','file-to-symlink','path','commit','identity'):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as d:
                root=Path(d);dest,row=self.fixture(root)
                if fault=='bytes':(dest/'baloot-autopilot3/prep.sh').write_text('tampered')
                elif fault=='link':
                    link=dest/'baloot-autopilot3/baloot-state';link.unlink();link.symlink_to(root/'foreign')
                elif fault=='file-to-symlink':
                    path=dest/'baloot-autopilot3/prep.sh';raw=path.read_bytes();other=root/'same';other.write_bytes(raw);path.unlink();path.symlink_to(other)
                elif fault=='path':row['path']=str(root/'foreign'/dest.name)
                elif fault=='commit':row['commit']='b'*40
                else:row['generation']='b'*64
                (root/'codex-tasks/.ap3-current.json').write_text(json.dumps(row))
                with self.assertRaises((ValueError,OSError)):code.pinned(root)

    def test_v2_cannot_drop_manifest_binding_or_masquerade_as_v1(self):
        from sup.tests.test_repair12_b4_u3 import ExecutableIntegrity
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dest,_,_,_=ExecutableIntegrity().fixture(root)
            pointer=root/'codex-tasks/.ap3-current.json';row=json.loads(pointer.read_text());row.pop('manifest_sha256');pointer.write_text(json.dumps(row))
            with self.assertRaisesRegex(ValueError,'unbound'):code.pinned(root)
            meta=dest/'generation.json';record=json.loads(meta.read_text());record.pop('version');meta.chmod(0o644);meta.write_text(json.dumps(record))
            with self.assertRaises((ValueError,KeyError)):code.pinned(root)


class OwnerProof(unittest.TestCase):
    def fixture(self,root):
        state=root/'state';state.mkdir();(state/'fixcount-7').write_text('5')
        block='- 2026-11-12T00:00:00Z OWNER chat CONTINUE-7 Question: «'+question('Khalid9814/baloot-platform',7,5,2)+'» Answer verbatim: «yes»'
        env=owner_fixture.write(root,block+'\n');env.update(BALOOT_OWNER_LEDGER=env['LEDGER'],BALOOT_HOST='khalidWorks')
        grant=dict(operation='continue',repo='Khalid9814/baloot-platform',pr=7,checkpoint=5,allowance=2,evidence_url='ledger:2026-11-12T00:00:00Z',evidence_sha256=hashlib.sha256(block.encode()).hexdigest())
        (state/'owner-continue-7').write_text(json.dumps(grant))
        return state,env,grant,block

    def test_versioned_inventory_binds_evidence_head_and_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);state,env,grant,_=self.fixture(root)
            with patch.dict(os.environ,env):
                record=snapshot(state);self.assertEqual(record['version'],2)
                proof=record['authority']['owner-continue-7'];self.assertEqual(proof['status'],'local-evidence-verified')
                identity=proof['identity'];self.assertEqual(identity['version'],1)
                self.assertEqual(identity['evidence_sha256'],grant['evidence_sha256'])
                self.assertEqual(identity['head'],identity['checkpoint'])
                reconcile(state,record);self.assertTrue(verified(state,'owner-continue-7'))
                self.assertEqual(verify_grant(state,7,5,5),(grant['evidence_sha256'],7))
                # Matching marker bytes and a byte-only v1 receipt are insufficient.
                from decision_inventory import snapshot_digest
                old=dict(version=1,files=record['files'],generation=snapshot_digest(record['files']))
                reconcile(state,old);self.assertFalse(verified(state,'owner-continue-7'))

    def test_missing_proof_wrong_digest_and_later_revocation_refuse(self):
        for fault in ('ledger','chain','checkpoint','digest','revocation'):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as d:
                root=Path(d);state,env,grant,block=self.fixture(root)
                with patch.dict(os.environ,env):
                    reconcile(state,snapshot(state))
                    if fault=='revocation':
                        owner_fixture.write(root,block+'\n'+block.replace('00:00:00Z','00:01:00Z').replace('«yes»','«no»')+'\n')
                    elif fault=='digest':
                        grant['evidence_sha256']='a'*64;(state/'owner-continue-7').write_text(json.dumps(grant))
                    else:Path(env[{'ledger':'LEDGER','chain':'OWNER_CHAIN','checkpoint':'OWNER_CHAIN_CHECKPOINT'}[fault]]).unlink()
                    with self.assertRaises((OSError,ValueError)):verify_grant(state,7,5,5)
                    self.assertFalse(verified(state,'owner-continue-7'))
                    self.assertEqual(snapshot(state)['authority']['owner-continue-7']['status'],'deferred-needs-owner-proof')

    def test_stale_consistent_chain_cannot_extend_new_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);state,env,grant,block=self.fixture(root)
            ledger=Path(env['LEDGER']);chain=Path(env['OWNER_CHAIN']);old=(ledger.read_bytes(),chain.read_bytes())
            with patch.dict(os.environ,env):
                reconcile(state,snapshot(state))
                owner_fixture.write(root,block+'\n'+block.replace('00:00:00Z','00:01:00Z').replace('«yes»','«no»')+'\n')
                ledger.write_bytes(old[0]);chain.write_bytes(old[1])
                with self.assertRaisesRegex(ValueError,'latest echoed'):verify_grant(state,7,5,5)
                self.assertFalse(verified(state,'owner-continue-7'))

    def test_worker_refuses_complete_but_rolled_back_proof_even_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);state,env,grant,block=self.fixture(root)
            with patch.dict(os.environ,env):record=snapshot(state)
            with patch.dict(os.environ,dict(env,BALOOT_HOST='sknana')):
                reconcile(state,record)
                with self.assertRaisesRegex(ValueError,'central owner freshness'):verify_grant(state,7,5,5)
                self.assertFalse(verified(state,'owner-continue-7'))
                # An explicit local callback is no stronger than a local file.
                owner=Owner({},Path(env['LEDGER']).read_text,Path(env['OWNER_CHAIN']).read_text,expected_head=record['authority']['owner-continue-7']['identity']['head'],state=state)
                with self.assertRaisesRegex(ValueError,'DEFERRED-NEEDS-FILE'):owner.blocks()

    def test_plan_grant_revocation_and_stale_chain_refuse(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);state,env,_,_=self.fixture(root)
            yes='- 2026-11-12T00:00:00Z OWNER chat S Question: «S approve?» Answer verbatim: «yes»\n'
            owner_fixture.write(root,yes);ledger=Path(env['LEDGER']);chain=Path(env['OWNER_CHAIN'])
            owner=Owner({},ledger.read_text,chain.read_text,state=state)
            row=dict(evidence_url='ledger:2026-11-12T00:00:00Z',evidence_sha256=hashlib.sha256(yes.rstrip('\n').encode()).hexdigest())
            with patch.dict(os.environ,env):
                self.assertEqual(owner.approved('S',row)['answer'],'yes');old=(ledger.read_bytes(),chain.read_bytes())
                owner_fixture.write(root,yes+yes.replace('00:00:00Z','00:01:00Z').replace('«yes»','«no»'))
                with self.assertRaisesRegex(ValueError,'superseded'):owner.approved('S',row)
                ledger.write_bytes(old[0]);chain.write_bytes(old[1])
                with self.assertRaisesRegex(ValueError,'latest echoed'):owner.approved('S',row)


class WorkerPublicationCustody(unittest.TestCase):
    def test_publication_host_identity_and_positive_death_are_required(self):
        from claim_identity import custody_observation
        for fault in ('foreign-host','missing-host','active','malformed','symlink','dangling-symlink','dead'):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as d:
                state=Path(d);central=custody_observation(state,7)
                marker=state/'working-7';marker.write_text('999999999')
                identity=dict(pid=999999999,boot='prior',created=1)
                if fault=='active':
                    import psutil
                    identity=dict(pid=os.getpid(),boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),created=psutil.Process().create_time())
                record=dict(host='khalidWorks' if fault=='foreign-host' else 'sknana',identity=identity)
                if fault=='missing-host':record.pop('host')
                publication=state/'publication-7.json'
                publication.write_text('bad-json' if fault=='malformed' else json.dumps(record))
                if fault=='symlink':publication.rename(state/'other.json');publication.symlink_to(state/'other.json')
                if fault=='dangling-symlink':publication.unlink();publication.symlink_to(state/'missing.json')
                before=publication.readlink() if publication.is_symlink() else publication.read_bytes()
                row=original.ExactCustody().run_case(state,central)
                self.assertEqual(publication.readlink() if publication.is_symlink() else publication.read_bytes(),before)
                if fault=='dead':
                    self.assertEqual(row['custody']['status'],'retired-stale-custody');self.assertFalse(marker.exists())
                else:
                    self.assertEqual(row['custody']['status'],'unknown-custody');self.assertTrue(marker.exists())
                    self.assertIn('evidence-7.md',row['deferred']);self.assertFalse((state/'evidence-7.md').exists())

if __name__=='__main__':unittest.main()
