"""Hosted private-worker capture/CAS tests; no SSH, models or live state.

Only the worker -> central wire is a fixture payload. The actual worker helper,
retained preimages, filesystem mutations and replay receipts are exercised.
"""
import base64
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import psutil
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from task_close import accounting as a,worker_projections as worker,worker_projection_working as working_writer


class WorkerProjections(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.state=Path(temporary.name)/'worker-state';self.state.mkdir();(self.state/'claims').mkdir()
        environment=patch.dict(os.environ,BALOOT_HOST='sknana',BALOOT2_SHADOW='0')
        environment.start();self.addCleanup(environment.stop)
        self.lease=dict(task_code='S1',generation='1'*32,host='sknana',packet='TASK_CODE: S1\n',
                        identity=dict(pid=os.getpid(),boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                                      created=psutil.Process().create_time()),pr=7,phase='bound')
        self.holder=dict(self.lease,slot=1)
        self.names=['claims/slot1','task-lease-slot1.json','priority-task.inflight-slot1-source.ABC123.md',
                    'priority-task.taken-slot1-DEF456.md','working-7']
        (self.state/'claims/slot1').write_text('slot 1: chosen item\nTASK_CODE: S1\nTASK_CUSTODY: '+json.dumps(self.lease)+'\n')
        (self.state/'task-lease-slot1.json').write_text(json.dumps(self.lease))
        (self.state/self.names[2]).write_bytes(self.lease['packet'].encode())
        (self.state/self.names[3]).write_bytes(self.lease['packet'].encode())
        (self.state/'working-7').write_bytes((str(os.getpid())+'\n').encode())

    def capture(self,names=None):
        return worker.capture(self.state,self.holder,self.names if names is None else names)

    def plan(self,targets=None,**identity_changes):
        identity=dict(repo=a.REPO,task_code='S1',generation='1'*32,
                      packet_sha256=hashlib.sha256(self.lease['packet'].encode()).hexdigest(),
                      pr=7,branch='codex/s1',head='a'*40,base_repo=a.REPO,base_ref='main',
                      terminal='merged',merge_sha='b'*40)
        identity.update(identity_changes);event_id=a.digest(identity)
        task={k:identity[k] for k in ('task_code','generation','packet_sha256','pr')}
        task.update(host='sknana',phase='closing',terminal_event=event_id)
        return dict(schema='worker-projection-plan/v1',host='sknana',event_id=event_id,
                    identity=identity,task=task,targets=self.capture() if targets is None else targets)

    def raw(self): return {n:(self.state/n).read_bytes() for n in self.names if (self.state/n).exists()}

    def test_capture_preserves_actual_bytes_and_code_owned_generation_binding(self):
        before=self.raw();snapshots=self.capture()
        self.assertEqual(len(snapshots),len(self.names))
        row=json.loads((self.state/'.task-close/worker-projections'/('1'*32+'.json')).read_text())
        self.assertEqual(row['holder']['slot'],1);self.assertEqual(row['holder']['host'],'sknana')
        for snapshot in snapshots:
            self.assertEqual(set(snapshot),{'host','path','sha256','task_code','generation'})
            value=row['files'][snapshot['path']]
            self.assertEqual(base64.b64decode(value['data']),before[snapshot['path']])
            self.assertEqual(snapshot['sha256'],hashlib.sha256(before[snapshot['path']]).hexdigest())
        self.assertIn('origin_binding',row)

    def test_exact_terminal_plan_retires_owned_paths_and_replays_same_receipt(self):
        plan=self.plan();receipt=worker.apply(self.state,self.holder,plan)
        self.assertEqual(receipt['status'],'retired');self.assertEqual(receipt['event_id'],plan['event_id'])
        self.assertEqual(receipt['plan_sha256'],a.digest(plan))
        self.assertEqual(receipt['targets'],plan['targets'])
        self.assertEqual({v['path'] for v in receipt['receipts']},set(self.names))
        self.assertFalse(any((self.state/name).exists() for name in self.names))
        self.assertEqual(worker.apply(self.state,self.holder,plan),receipt)
        pending=worker.pending(self.state)
        self.assertEqual(pending[0]['receipts'],[receipt])
        self.assertEqual(pending[0]['holder']['generation'],'1'*32)

    def test_changed_foreign_marker_holds_whole_batch_without_deleting_others(self):
        plan=self.plan();(self.state/'claims/slot1').write_bytes(b'new foreign task\n');before=self.raw()
        receipt=worker.apply(self.state,self.holder,plan)
        self.assertEqual(receipt['status'],'held');self.assertIn('foreign projection',receipt['reason'])
        self.assertEqual(self.raw(),before)

    def test_new_slot_generation_prevents_old_cleanup_even_unchanged_claim_bytes(self):
        plan=self.plan();replacement=dict(self.lease,generation='2'*32,task_code='NEXT')
        (self.state/'task-lease-slot1.json').write_text(json.dumps(replacement));before=self.raw()
        receipt=worker.apply(self.state,self.holder,plan)
        self.assertEqual(receipt['status'],'held');self.assertIn('foreign worker slot',receipt['reason'])
        self.assertEqual(self.raw(),before)

    def test_same_bytes_new_inode_is_foreign_and_not_deleted(self):
        plan=self.plan();path=self.state/'claims/slot1';replacement=self.state/'replacement'
        replacement.write_bytes(path.read_bytes());os.replace(replacement,path);before=self.raw()
        self.assertEqual(worker.apply(self.state,self.holder,plan)['status'],'held')
        self.assertEqual(self.raw(),before)

    def test_missing_owned_projection_is_a_positive_absence_receipt(self):
        plan=self.plan();(self.state/self.names[2]).unlink()
        receipt=worker.apply(self.state,self.holder,plan)
        self.assertEqual(receipt['status'],'retired')
        self.assertEqual(next(v for v in receipt['receipts'] if v['path']==self.names[2])['status'],'absent')

    def test_unlink_crash_before_receipt_replays_owned_absence(self):
        plan=self.plan();original=worker.unlink_exact;failed=False
        def crash(state,name,expected):
            nonlocal failed
            original(state,name,expected)
            if not failed:failed=True;raise OSError('after unlink before receipt')
        with patch.object(worker,'unlink_exact',side_effect=crash),self.assertRaises(OSError):
            worker.apply(self.state,self.holder,plan)
        receipt=worker.apply(self.state,self.holder,plan)
        self.assertEqual(receipt['status'],'retired')
        self.assertTrue(any(v['status']=='absent' for v in receipt['receipts']))

    def test_completed_old_receipt_never_touches_new_slot_on_replay(self):
        plan=self.plan();receipt=worker.apply(self.state,self.holder,plan)
        (self.state/'claims/slot1').write_bytes(b'NEXT new owner\n')
        (self.state/'task-lease-slot1.json').write_text(json.dumps(dict(self.lease,generation='2'*32)))
        before=self.raw()
        self.assertEqual(worker.apply(self.state,self.holder,plan),receipt)
        self.assertEqual(self.raw(),before)

    def test_uncaptured_and_changed_digest_targets_cannot_authorize_unlink(self):
        targets=self.capture()
        for altered in (dict(targets[0],path='claims/slot2'),dict(targets[0],sha256='f'*64),
                        dict(targets[0],host='khalidWorks')):
            with self.subTest(altered=altered),self.assertRaises(ValueError):
                worker.apply(self.state,self.holder,self.plan([altered]))
        self.assertEqual(len(self.raw()),len(self.names))

    def test_plan_requires_current_central_closing_generation_packet_and_event(self):
        plan=self.plan()
        alterations=(('task','phase','bound'),('task','generation','2'*32),
                     ('task','packet_sha256','f'*64),('task','terminal_event','f'*64))
        for section,key,value in alterations:
            bad=copy.deepcopy(plan);bad[section][key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):worker.apply(self.state,self.holder,bad)
        bad=copy.deepcopy(plan);bad['event_id']='f'*64
        with self.assertRaises(ValueError):worker.apply(self.state,self.holder,bad)
        self.assertEqual(len(self.raw()),len(self.names))

    def test_terminal_plan_blocks_later_capture_and_different_plan(self):
        plan=self.plan();(self.state/'claims/slot1').write_bytes(b'foreign\n')
        self.assertEqual(worker.apply(self.state,self.holder,plan)['status'],'held')
        with self.assertRaisesRegex(ValueError,'terminal plan'):
            self.capture(['working-7'])
        changed=copy.deepcopy(plan);changed['targets']=changed['targets'][:-1]
        with self.assertRaisesRegex(ValueError,'immutable'):
            worker.apply(self.state,self.holder,changed)
        another=self.plan(plan['targets'],terminal='closed',merge_sha=None)
        with self.assertRaisesRegex(ValueError,'another terminal event'):
            worker.apply(self.state,self.holder,another)

    def test_initial_capture_needs_positive_slot_binding_not_filename(self):
        (self.state/'task-lease-slot1.json').unlink()
        with self.assertRaisesRegex(ValueError,'positive local task-slot binding'):
            self.capture(['claims/slot1'])
        self.assertFalse((self.state/'.task-close/worker-projections').exists())

    def test_capture_working_after_release_uses_retained_origin_binding(self):
        self.capture(['claims/slot1'])
        (self.state/'task-lease-slot1.json').unlink()
        snapshots=self.capture(['working-7'])
        self.assertEqual({v['path'] for v in snapshots},{'claims/slot1','working-7'})

    def test_capture_refuses_foreign_slot_pr_process_and_unfixed_families(self):
        for name in ('claims/slot2','working-8','../merged','current','claims/slot1/child',
                     'priority-task.taken-slot11-other.md','priority-task.inflight-slot1-../../other.md'):
            with self.subTest(name=name),self.assertRaises(ValueError):self.capture([name])
        (self.state/'working-7').write_bytes((str(os.getpid()+1)+'\n').encode())
        with self.assertRaisesRegex(ValueError,'another process owner'):self.capture(['working-7'])
        self.assertFalse((self.state/'.task-close/worker-projections').exists())

    def test_symlink_file_directory_and_nonregular_projection_are_not_absence(self):
        path=self.state/'working-7';path.unlink();path.symlink_to(self.state/self.names[2])
        with self.assertRaises((ValueError,OSError)):self.capture(['working-7'])
        path.unlink();os.mkfifo(path)
        with self.assertRaisesRegex(ValueError,'regular bounded'):self.capture(['working-7'])
        path.unlink();(self.state/'claims/slot1').unlink();(self.state/'claims').rmdir()
        outside=self.state/'outside';outside.mkdir();(outside/'slot1').write_bytes(b'foreign')
        (self.state/'claims').symlink_to(outside,target_is_directory=True)
        with self.assertRaises((ValueError,OSError)):self.capture(['claims/slot1'])
        self.assertEqual((outside/'slot1').read_bytes(),b'foreign')

    def test_apply_symlink_replacement_retains_all_other_targets(self):
        plan=self.plan();path=self.state/'working-7';path.unlink();path.symlink_to(self.state/self.names[2])
        receipt=worker.apply(self.state,self.holder,plan)
        self.assertEqual(receipt['status'],'held');self.assertTrue(path.is_symlink())
        self.assertTrue((self.state/'claims/slot1').exists())

    def test_shadow_default_and_central_host_cannot_capture_or_apply(self):
        plan=self.plan()
        for env in (dict(BALOOT2_SHADOW='1'),dict(BALOOT_HOST='khalidWorks')):
            with patch.dict(os.environ,env):
                with self.assertRaises(ValueError):self.capture()
                with self.assertRaises(ValueError):worker.apply(self.state,self.holder,plan)
        environment=dict(os.environ);environment.pop('BALOOT2_SHADOW')
        with patch.dict(os.environ,environment,clear=True),self.assertRaises(ValueError):self.capture()
        self.assertEqual(len(self.raw()),len(self.names))

    def bound_repair_holder(self):
        holder=dict(self.holder,host='khalidWorks',
                    identity=dict(pid=4321,boot='creator-remote-boot',created=42.0),
                    claim=dict(host='sknana',pid=os.getpid(),generation='3'*32,
                               identity=dict(self.lease['identity'])))
        return holder

    def test_bound_worker_actor_preserves_canonical_remote_creator_identity(self):
        holder=self.bound_repair_holder()
        # The unrelated slot file is not authority over this actual PR claim's
        # working marker. Slot/packet projections remain unavailable below.
        snapshots=worker.capture(self.state,holder,['working-7'])
        frozen=worker.pending(self.state)[0]['holder']
        self.assertEqual(frozen['host'],'khalidWorks');self.assertEqual(frozen['identity'],holder['identity'])
        self.assertEqual(frozen['claim']['host'],'sknana');self.assertEqual(frozen['claim']['pid'],os.getpid())
        self.assertEqual(snapshots[0]['host'],'sknana')
        receipt=worker.apply(self.state,frozen,self.plan(snapshots))
        self.assertEqual(receipt['status'],'retired');self.assertEqual(receipt['targets'],snapshots)
        self.assertTrue((self.state/'task-lease-slot1.json').exists())
        self.assertTrue((self.state/'claims/slot1').exists())

    def test_bound_claim_cannot_assign_slot_or_packet_files_without_matching_task_binding(self):
        holder=self.bound_repair_holder()
        for name in ('claims/slot1','task-lease-slot1.json',self.names[2]):
            with self.subTest(name=name),self.assertRaises(ValueError):
                worker.capture(self.state,holder,[name])
        self.assertFalse((self.state/'.task-close/worker-projections').exists())

    def test_capture_requires_exact_actual_ancestor_for_claim_and_creator(self):
        for holder in (copy.deepcopy(self.holder),self.bound_repair_holder()):
            if holder.get('claim'):holder['claim']['identity']['created']+=1
            else:holder['identity']['created']+=1
            with self.subTest(claim=bool(holder.get('claim'))),self.assertRaisesRegex(ValueError,'actual local process'):
                worker.capture(self.state,holder,['working-7'])
        self.assertFalse((self.state/'.task-close/worker-projections').exists())

    def test_periodic_apply_and_pending_replay_frozen_capture_without_requiring_live_creator(self):
        snapshots=self.capture();holder=worker.pending(self.state)[0]['holder'];plan=self.plan(snapshots)
        with patch.object(worker,'actual_actor',side_effect=ValueError('creator already stopped')) as actor:
            self.assertEqual(worker.pending(self.state)[0]['holder'],holder)
            self.assertEqual(worker.apply(self.state,holder,plan)['status'],'retired')
        actor.assert_not_called()

    def test_legacy_untyped_or_foreign_claim_body_is_not_adopted_from_slot_name(self):
        for raw in ('slot 1: old item\n',
                    'TASK_CODE: OTHER\nTASK_CUSTODY: '+json.dumps(self.lease)+'\n',
                    'TASK_CODE: S1\nTASK_CUSTODY: '+json.dumps(dict(self.lease,generation='2'*32))+'\n'):
            (self.state/'claims/slot1').write_text(raw)
            with self.subTest(raw=raw),self.assertRaisesRegex(ValueError,'claim projection'):
                self.capture(['claims/slot1'])
        self.assertFalse((self.state/'.task-close/worker-projections').exists())

    def test_durable_before_unlink_intent_contains_exact_captured_target(self):
        snapshots=self.capture();plan=self.plan(snapshots);unlink=worker.unlink_exact;seen=[]
        def inspect(state,name,expected):
            record=json.loads((self.state/'.task-close/worker-projections'/('1'*32+'.json')).read_text())
            journal=record['plans'][plan['event_id']]
            self.assertEqual(journal['steps'][name]['status'],'pending')
            self.assertEqual(journal['steps'][name]['sha256'],expected['sha256'])
            self.assertEqual(base64.b64decode(record['files'][name]['data']),base64.b64decode(expected['data']))
            seen.append(name);return unlink(state,name,expected)
        with patch.object(worker,'unlink_exact',side_effect=inspect):
            receipt=worker.apply(self.state,self.holder,plan)
        self.assertEqual(set(seen),set(self.names));self.assertEqual(receipt['status'],'retired')

    def working_first(self):
        (self.state/'working-7').unlink()
        return worker.working(self.state,self.bound_repair_holder())

    def working_handoff(self,first):
        claim=copy.deepcopy(first['holder']['claim']);claim['generation']='4'*32
        proof=dict(schema='worker-projection-handoff/v1',before_holder=first['holder'],
                   before_targets=first['projections'],after_claim=claim)
        return dict(first['holder'],claim=claim,handoff=proof)

    def test_working_first_publication_writes_actor_pid_and_is_idempotent(self):
        first=self.working_first();before=worker.read_projection(self.state,'working-7')
        self.assertEqual(base64.b64decode(before['data']),(str(os.getpid())+'\n').encode())
        self.assertEqual(first['holder']['host'],'khalidWorks');self.assertEqual(first['handoff'],None)
        self.assertEqual(worker.working(self.state,first['holder']),first)
        self.assertEqual(worker.read_projection(self.state,'working-7'),before)

    def test_working_cannot_adopt_unknown_existing_matching_pid(self):
        before=(self.state/'working-7').read_bytes()
        with self.assertRaisesRegex(ValueError,'cannot adopt foreign'):
            worker.working(self.state,self.bound_repair_holder())
        self.assertEqual((self.state/'working-7').read_bytes(),before)
        self.assertFalse((self.state/'.task-close/worker-projections').exists())

    def test_working_accepts_only_positive_own_existing_exact_preimage(self):
        holder=self.bound_repair_holder();snapshots=worker.capture(self.state,holder,['working-7'])
        before=worker.read_projection(self.state,'working-7')
        result=worker.working(self.state,holder)
        self.assertEqual(result['projections'],snapshots)
        self.assertEqual(worker.read_projection(self.state,'working-7'),before)

    def test_positive_claim_handoff_retires_old_actor_context_and_returns_central_cas_proof(self):
        first=self.working_first();before=worker.read_projection(self.state,'working-7')
        holder=self.working_handoff(first);second=worker.working(self.state,holder)
        after=worker.read_projection(self.state,'working-7')
        self.assertNotEqual(before['stamp']['ino'],after['stamp']['ino'])
        self.assertEqual(second['handoff'],holder['handoff'])
        row=json.loads((self.state/'.task-close/worker-projections'/('1'*32+'.json')).read_text())
        self.assertEqual(len(row['history']),1);self.assertEqual(row['history'][0]['before_holder'],first['holder'])
        self.assertEqual(row['history'][0]['before_image'],before)
        self.assertNotIn('handoff',row['holder']);self.assertNotIn('handoff',row['history'][0]['before_holder'])
        self.assertEqual(worker.working(self.state,holder),second)
        self.assertEqual(worker.read_projection(self.state,'working-7'),after)
        self.assertEqual(worker.pending(self.state)[0]['holder'],second['holder'])

    def test_claim_a_cleanup_release_then_claim_b_handoff_accepts_owned_absence(self):
        first=self.working_first();(self.state/'working-7').unlink()
        second=worker.working(self.state,self.working_handoff(first))
        self.assertEqual(second['holder']['claim']['generation'],'4'*32)
        self.assertTrue((self.state/'working-7').exists())

    def test_working_crash_after_rename_before_capture_replays_only_prepared_inode(self):
        first=self.working_first();holder=self.working_handoff(first);install=working_writer.install
        def crash(state,name,intent):
            install(state,name,intent);raise OSError('after physical rename before capture')
        with patch.object(working_writer,'install',side_effect=crash),self.assertRaises(OSError):
            worker.working(self.state,holder)
        physical=worker.read_projection(self.state,'working-7')
        pending=worker.pending(self.state)[0]['working_pending']
        self.assertEqual(pending[0]['holder']['claim']['generation'],'4'*32)
        completed=worker.working(self.state,holder)
        self.assertEqual(worker.read_projection(self.state,'working-7'),physical)
        self.assertEqual(completed['holder']['claim']['generation'],'4'*32)
        self.assertEqual(worker.pending(self.state)[0]['working_pending'],[])

    def test_working_crash_before_rename_keeps_old_projection_and_replays_intent(self):
        first=self.working_first();holder=self.working_handoff(first);before=worker.read_projection(self.state,'working-7')
        with patch.object(working_writer,'install',side_effect=OSError('after intent before rename')),self.assertRaises(OSError):
            worker.working(self.state,holder)
        self.assertEqual(worker.read_projection(self.state,'working-7'),before)
        self.assertEqual(worker.working(self.state,holder)['holder']['claim']['generation'],'4'*32)

    def test_working_replay_never_claims_foreign_same_bytes_replacement(self):
        first=self.working_first();holder=self.working_handoff(first);install=working_writer.install
        def crash(state,name,intent):
            install(state,name,intent);raise OSError('after rename')
        with patch.object(working_writer,'install',side_effect=crash),self.assertRaises(OSError):
            worker.working(self.state,holder)
        path=self.state/'working-7';replacement=self.state/'foreign-replacement'
        replacement.write_bytes(path.read_bytes());os.replace(replacement,path)
        before=worker.read_projection(self.state,'working-7')
        with self.assertRaisesRegex(ValueError,'foreign working'):
            worker.working(self.state,holder)
        self.assertEqual(worker.read_projection(self.state,'working-7'),before)

    def test_working_handoff_requires_exact_central_before_holder_target_and_after_claim(self):
        first=self.working_first();valid=self.working_handoff(first);before=worker.read_projection(self.state,'working-7')
        variants=[]
        changed=copy.deepcopy(valid);changed['handoff']['before_targets'][0]['sha256']='f'*64;variants.append(changed)
        changed=copy.deepcopy(valid);changed['handoff']['before_holder']['slot']=2;variants.append(changed)
        changed=copy.deepcopy(valid);changed['handoff']['after_claim']=dict(changed['handoff']['after_claim'],generation='5'*32);variants.append(changed)
        changed=copy.deepcopy(valid);changed['handoff']['before_holder']['handoff']={};variants.append(changed)
        for holder in variants:
            with self.subTest(holder=holder),self.assertRaisesRegex(ValueError,'positive claim handoff'):
                worker.working(self.state,holder)
        self.assertEqual(worker.read_projection(self.state,'working-7'),before)

    def test_working_handoff_preserves_original_task_identity_and_old_slot_owners(self):
        snapshots=self.capture();before_holder=worker.pending(self.state)[0]['holder']
        claim=dict(host='sknana',pid=os.getpid(),generation='6'*32,identity=dict(self.lease['identity']))
        target=next(value for value in snapshots if value['path']=='working-7')
        proof=dict(schema='worker-projection-handoff/v1',before_holder=before_holder,before_targets=[target],after_claim=claim)
        holder=dict(before_holder,slot=2,claim=claim,handoff=proof)
        changed=worker.working(self.state,holder)
        pending=worker.pending(self.state)[0]
        self.assertEqual(changed['holder']['identity'],before_holder['identity'])
        self.assertEqual(changed['holder']['slot'],2)
        self.assertIn('claims/slot1',[v['path'] for v in pending['projections']])
        receipt=worker.apply(self.state,changed['holder'],self.plan(pending['projections']))
        self.assertEqual(receipt['status'],'retired')
        self.assertFalse(any((self.state/name).exists() for name in self.names))

    def test_unresolved_working_intent_keeps_terminal_plan_held(self):
        first=self.working_first();holder=self.working_handoff(first)
        with patch.object(working_writer,'install',side_effect=OSError('outcome unresolved')),self.assertRaises(OSError):
            worker.working(self.state,holder)
        before=worker.read_projection(self.state,'working-7')
        receipt=worker.apply(self.state,first['holder'],self.plan(first['projections']))
        self.assertEqual(receipt['status'],'held');self.assertIn('unresolved',receipt['reason'])
        self.assertEqual(worker.read_projection(self.state,'working-7'),before)

    def test_working_cli_uses_same_canonical_envelope(self):
        (self.state/'working-7').unlink()
        holder=self.bound_repair_holder()
        result=worker.main(['working',str(self.state),json.dumps(holder)])
        self.assertEqual(set(result),{'holder','projections','handoff'})
        self.assertEqual(result['holder']['host'],'khalidWorks')
        self.assertEqual(result['projections'][0]['path'],'working-7')

    def test_first_bound_pr_working_preserves_unbound_creator_slot_capture(self):
        self.lease['pr']=None;self.holder=dict(self.lease,slot=1)
        (self.state/'task-lease-slot1.json').write_text(json.dumps(self.lease))
        (self.state/'claims/slot1').write_text('TASK_CODE: S1\nTASK_CUSTODY: '+json.dumps(self.lease)+'\n')
        (self.state/'working-7').unlink()
        snapshots=self.capture(['claims/slot1','task-lease-slot1.json'])
        before=worker.pending(self.state)[0]['holder']
        claim=dict(host='sknana',pid=os.getpid(),generation='7'*32,identity=dict(self.lease['identity']))
        result=worker.working(self.state,dict(before,pr=7,claim=claim))
        self.assertEqual(result['handoff'],None);self.assertEqual(result['holder']['pr'],7)
        pending=worker.pending(self.state)[0]
        self.assertTrue(all(value in pending['projections'] for value in snapshots))
        self.assertEqual(len(pending['projections']),3)

    def test_terminal_plan_blocks_working_even_with_positive_old_handoff(self):
        first=self.working_first();holder=self.working_handoff(first)
        self.assertEqual(worker.apply(self.state,first['holder'],self.plan(first['projections']))['status'],'retired')
        with self.assertRaisesRegex(ValueError,'terminal plan'):
            worker.working(self.state,holder)
        self.assertFalse((self.state/'working-7').exists())

    def test_periodic_pending_rotates_bounded_cohorts_without_lifetime_cap(self):
        holder=worker.holder_context(self.bound_repair_holder())
        for index in range(70):
            current=dict(holder,generation=f'{index+1:032x}')
            row=dict(schema='worker-projection-capture/v1',holder=current,files={},owners={},plans={},
                     history=[],working_ops={},origin_binding=None,origin_claim=current['claim'])
            a.store(self.state,worker.row_path(current),row)
        first=worker.pending(self.state);second=worker.pending(self.state)
        self.assertEqual(len(first),64);self.assertEqual(len(second),64)
        identities={item['holder']['generation'] for item in first+second}
        self.assertEqual(len(identities),70)
        self.assertTrue((self.state/'.task-close/worker-projection-cursor.json').exists())

    def test_bad_capture_is_retained_and_reported_while_independent_item_continues(self):
        self.capture(['working-7'])
        path=self.state/'.task-close/worker-projections'/('0'*32+'.json');path.write_text('{bad-json')
        items=worker.pending(self.state)
        self.assertTrue(any(item['status']=='held' and item['holder'] is None for item in items))
        self.assertTrue(any(item['status']=='pending' and item['holder']['generation']=='1'*32 for item in items))
        self.assertEqual(path.read_text(),'{bad-json')
        self.assertTrue((self.state/'.task-close/worker-projection-errors'/path.name).exists())

    def test_direct_cli_argument_adapter_and_bounded_stdin_use_same_local_apis(self):
        snapshots=worker.main(['capture',str(self.state),'1','7',json.dumps(self.lease),*self.names])
        self.assertEqual(len(snapshots),len(self.names))
        holder=worker.pending(self.state)[0]['holder'];plan=self.plan(snapshots)
        stream=io.TextIOWrapper(io.BytesIO(json.dumps(plan).encode()))
        with patch.object(sys,'stdin',stream):
            receipt=worker.main(['apply',str(self.state),json.dumps(holder)])
        self.assertEqual(receipt['status'],'retired')
        self.assertEqual(worker.main(['pending',str(self.state)])[0]['receipts'],[receipt])
        oversized=io.TextIOWrapper(io.BytesIO(b'x'*(4*worker.LIMIT+1)))
        with patch.object(sys,'stdin',oversized),self.assertRaisesRegex(ValueError,'byte bound'):
            worker.main(['apply',str(self.state),json.dumps(holder)])


if __name__=='__main__':unittest.main()
