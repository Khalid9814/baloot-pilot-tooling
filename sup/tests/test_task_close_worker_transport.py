"""Hosted component proposals; never executed during source preparation.

Recovery tests isolate the prior GO/kernel proof in original(); the real frozen
worker writes and inode CAS remain active. RPC tests run the actual central CLI
through a private executable SSH stand-in. They do not qualify TaskGO wiring,
provider truth, Completion, or hostname/locality; those need composed tests.
"""
import copy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import psutil

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from task_close import accounting as a,worker_projections as worker
from task_close import publishers,projections,records
from task_close import worker_projection_working as writer,worker_transport as transport
from task_close import worker_transport_recovery as recovery
_task_publish_spec=importlib.util.spec_from_file_location('task_publish',SUP/'task-publish.py')
task_publish=importlib.util.module_from_spec(_task_publish_spec);_task_publish_spec.loader.exec_module(task_publish)


class Recovery(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name);self.state=self.root/'baloot-state';self.state.mkdir()
        env=patch.dict(os.environ,BALOOT_HOST='sknana',BALOOT2_SHADOW='0');env.start();self.addCleanup(env.stop)
        identity=dict(pid=os.getpid(),boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                      created=psutil.Process().create_time())
        self.holder=dict(task_code='S1',generation='1'*32,packet_sha256=worker.sha(b'TASK_CODE: S1\n'),
                         host='khalidWorks',identity=identity,slot=1,pr=7,
                         claim=dict(host='sknana',pid=os.getpid(),generation='2'*32,identity=identity))
        self.go=dict(schema='task-effect-go/v1',scope='authenticated-worker-session/v1',
                     publication_id='3'*32,run_custody_id='4'*64,settlement_token='6'*64,
                     task_code='S1',generation='1'*32,packet_sha256=self.holder['packet_sha256'],
                     mode='working',kind='projection',holder=self.holder,paths=['working-7'],
                     publisheridentity=identity,source_profile_sha256='5'*64)
        self.row=dict(schema='worker-projection-transport/v1',go=self.go,phase='pending',before={},result=None)

    def test_worker_challenge_compares_task_generation_not_claim_generation(self):
        task_generation='1'*32;claim_generation='2'*32
        challenge=dict(schema='worker-task-challenge/v1',publication_id='3'*32,token='4'*64,
            kind='projection',task_code='S1',generation=task_generation,pr=7,
            holder=dict(generation=task_generation,claim=dict(generation=claim_generation)),
            mode='working',paths=['working-7'])
        context=dict(task_code='S1',generation=task_generation)
        task_publish.validate_worker_challenge(challenge,'projection',7,claim_generation,
            context,dict(mode='working',paths=['working-7']))
        challenge['generation']=claim_generation
        with self.assertRaisesRegex(ValueError,'challenge identity'):
            task_publish.validate_worker_challenge(challenge,'projection',7,claim_generation,
                context,dict(mode='working',paths=['working-7']))

    def test_non_projection_worker_challenge_uses_empty_path_list(self):
        generation='1'*32;claim_generation='2'*32
        challenge=dict(schema='worker-task-challenge/v1',publication_id='3'*32,token='4'*64,
            kind='publish',task_code='S1',generation=generation,pr=7,
            holder=dict(generation=generation,claim=dict(generation=claim_generation)),
            mode=None,paths=[])
        task_publish.validate_worker_challenge(challenge,'publish',7,claim_generation,
            dict(task_code='S1',generation=generation),None)

    def test_canonical_holder_comparison_accepts_omitted_none_claim(self):
        central=dict(self.holder,host='sknana',claim=None,handoff=None)
        local=dict(central);local.pop('claim')
        self.assertTrue(transport.same_holder(central,local))
        self.assertFalse(transport.same_holder(dict(central,handoff=dict(id='one')),
            dict(local,handoff=dict(id='two'))))

    def recover(self,row=None):
        row=self.row if row is None else row
        with patch.object(recovery,'original',return_value=(row['go'],worker.holder_context(row['go']['holder']))):
            return recovery.recover(self.state,row)

    def prepared(self,*,installed):
        real=writer.install
        def crash(state,name,intent):
            if installed:real(state,name,intent)
            raise OSError('private fault after prepared intent'+(' and rename' if installed else ''))
        with patch.object(writer,'install',side_effect=crash),self.assertRaises(OSError):
            worker.working(self.state,self.holder)
        return a.load(self.state,worker.row_path(self.holder))

    def test_installed_prepared_inode_recovers_only_metadata_without_live_actor_or_write(self):
        self.prepared(installed=True);path=self.state/'working-7';before=worker.read_projection(self.state,'working-7')
        with patch.object(writer,'install',side_effect=AssertionError('no physical install on recovery')),\
             patch.object(worker,'actual_actor',side_effect=AssertionError('old actor need not remain live')):
            result=self.recover()
        self.assertEqual(worker.read_projection(self.state,'working-7'),before)
        self.assertEqual(path.read_text(),str(os.getpid())+'\n')
        self.assertEqual(result['projections'],[worker.snapshot(self.holder,'working-7',before)])
        captured=a.load(self.state,worker.row_path(self.holder))
        self.assertEqual(next(iter(captured['working_ops'].values()))['complete'],result)
        self.assertEqual(self.recover(),result)

    def test_stage_only_does_not_install_without_original_go(self):
        self.prepared(installed=False)
        with self.assertRaisesRegex(ValueError,'afterimage unknown'):self.recover()
        self.assertFalse((self.state/'working-7').exists())
        self.assertTrue(any(self.state.glob('.worker-working-*')))

    def test_missing_afterimage_is_held_without_recreating_marker(self):
        self.prepared(installed=True);(self.state/'working-7').unlink()
        with self.assertRaisesRegex(ValueError,'afterimage unknown'):self.recover()
        self.assertFalse((self.state/'working-7').exists())

    def test_foreign_bytes_are_retained(self):
        self.prepared(installed=True);(self.state/'working-7').write_bytes(b'FOREIGN\n')
        with self.assertRaisesRegex(ValueError,'afterimage unknown'):self.recover()
        self.assertEqual((self.state/'working-7').read_bytes(),b'FOREIGN\n')

    def test_same_bytes_new_inode_is_unknown_aba(self):
        self.prepared(installed=True);path=self.state/'working-7';new=self.state/'new'
        new.write_bytes(path.read_bytes());os.replace(new,path);before=worker.read_projection(self.state,'working-7')
        with self.assertRaisesRegex(ValueError,'afterimage unknown'):self.recover()
        self.assertEqual(worker.read_projection(self.state,'working-7'),before)

    def test_changed_before_capture_prevents_metadata_adoption(self):
        self.prepared(installed=True);self.row['before']={'working-7':'f'*64}
        with self.assertRaisesRegex(ValueError,'before identity changed'):self.recover()
        self.assertIsNone(next(iter(a.load(self.state,worker.row_path(self.holder))['working_ops'].values()))['complete'])

    def test_terminal_plan_prevents_new_inferred_metadata(self):
        self.prepared(installed=True);captured=a.load(self.state,worker.row_path(self.holder))
        captured['plans']={'f'*64:dict(status='held')};worker.save_capture(self.state,self.holder,captured)
        with self.assertRaisesRegex(ValueError,'terminal plan'):self.recover()

    def test_completed_result_replay_requires_immutable_digest(self):
        result=worker.working(self.state,self.holder);self.row.update(result=result,result_sha256=a.digest(result))
        self.assertEqual(self.recover(),result)
        self.row['result_sha256']='f'*64
        with self.assertRaisesRegex(ValueError,'result bytes changed'):self.recover()

    def test_unknown_empty_capture_is_never_success(self):
        self.row['go']=dict(self.go,mode='capture')
        with self.assertRaisesRegex(ValueError,'unavailable'):self.recover()

    def test_capture_recovery_returns_requested_targets_and_preserves_accumulated_files(self):
        first=worker.working(self.state,self.holder);before=a.load(self.state,worker.row_path(self.holder))
        # A second metadata capture of the same already owned path has an exact
        # retained positive result; absence is not inferred from an empty scan.
        self.row.update(before=recovery.fingerprints(before),go=dict(self.go,mode='capture'))
        worker.capture(self.state,self.holder,['working-7'])
        self.assertEqual(self.recover(),first)
        self.assertEqual(a.load(self.state,worker.row_path(self.holder))['files'],before['files'])

    def test_original_receipt_and_source_must_still_match_before_result_replay(self):
        self.row.update(result={},result_sha256=a.digest({}))
        a.store(self.state,'.task-close/task-effect-go/'+self.go['publication_id']+'.json',self.go)
        with patch.object(recovery.source_profile,'capture',return_value={'digest':'f'*64}),\
             self.assertRaisesRegex(ValueError,'GO/source profile changed'):
            recovery.recover(self.state,self.row)
        changed=dict(self.go,paths=['working-8'])
        a.store(self.state,'.task-close/task-effect-go/'+self.go['publication_id']+'.json',changed)
        with self.assertRaises(ValueError):recovery.recover(self.state,self.row)

    def test_positive_handoff_recovery_preserves_old_holder_history(self):
        old=worker.working(self.state,self.holder);captured=a.load(self.state,worker.row_path(self.holder))
        prior=copy.deepcopy(self.holder);self.holder=copy.deepcopy(prior)
        self.holder['claim']['generation']='6'*32
        proof=dict(schema='worker-projection-handoff/v1',before_holder=prior,before_targets=old['projections'],after_claim=self.holder['claim'])
        supplied=dict(self.holder,handoff=proof)
        self.row.update(before=recovery.fingerprints(captured),go=dict(self.go,holder=supplied))
        real=writer.install
        def crash(state,name,intent):real(state,name,intent);raise OSError('after handoff rename')
        with patch.object(writer,'install',side_effect=crash),self.assertRaises(OSError):worker.working(self.state,supplied)
        result=self.recover();saved=a.load(self.state,worker.row_path(self.holder))
        self.assertEqual(result['holder'],self.holder);self.assertEqual(result['handoff'],proof)
        self.assertEqual(saved['history'][0]['before_holder'],prior)
        self.assertEqual(saved['history'][0]['before_target'],old['projections'][0])
        self.assertEqual(self.recover(),result);self.assertEqual(len(saved['history']),1)

    def test_actual_old_writer_death_after_rename_is_metadata_recoverable(self):
        script=r'''import json,os,sys
from pathlib import Path
import psutil
from task_close import worker_projections as w,worker_projection_working as writer,accounting as a
state=Path(sys.argv[1]);h=json.loads(sys.argv[2]);identity=dict(pid=os.getpid(),boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),created=psutil.Process().create_time())
h['claim'].update(pid=os.getpid(),identity=identity)
real=writer.install
def crash(state,name,intent):
 real(state,name,intent);os._exit(23)
writer.install=crash
w.working(state,h)
'''
        result=subprocess.run([sys.executable,'-c',script,str(self.state),json.dumps(self.holder)],
                              env=dict(os.environ,PYTHONPATH=str(SUP)),capture_output=True,timeout=10)
        self.assertEqual(result.returncode,23,result.stderr)
        saved=a.load(self.state,worker.row_path(self.holder));dead=saved['holder']['claim']['pid']
        self.assertFalse(psutil.pid_exists(dead))
        self.row['go']=dict(self.go,holder=saved['holder'])
        before=worker.read_projection(self.state,'working-7');result=self.recover()
        self.assertEqual(result['holder']['claim']['pid'],dead)
        self.assertEqual(worker.read_projection(self.state,'working-7'),before)


class Settlement(unittest.TestCase):
    setUp=Recovery.setUp
    def bridge(self):
        bridge=object.__new__(transport.Bridge);bridge.state=self.state
        bridge.rpc=unittest.mock.Mock();return bridge

    def completed(self):
        result=worker.working(self.state,self.holder)
        self.row.update(result=result,result_sha256=a.digest(result));return result

    def test_lost_settlement_reply_retains_exact_result_and_replay_uses_same_original_id(self):
        result=self.completed();bridge=self.bridge()
        expected={k:self.go[k] for k in ('publication_id','run_custody_id','task_code','generation','packet_sha256')}
        receipt=dict(expected,schema='worker-projection-settlement/v1',status='settled',result_sha256=a.digest(result))
        bridge.rpc.call.side_effect=[transport.Held('actual reply lost'),receipt]
        with patch.object(recovery,'original',return_value=(self.go,self.holder)):
            with self.assertRaises(transport.Held):bridge.settle(self.row)
            retained=a.load(self.state,transport.journal_path(self.go['publication_id']))
            self.assertEqual(retained['result'],result);self.assertEqual(retained['phase'],'pending')
            self.assertEqual(bridge.settle(retained),receipt)
        calls=bridge.rpc.call.call_args_list
        self.assertEqual(calls[0],calls[1]);self.assertEqual(calls[0].kwargs['holder'],self.go['holder'])
        self.assertEqual(calls[0].kwargs['payload']['result_sha256'],a.digest(result))
        self.assertEqual(a.load(self.state,transport.journal_path(self.go['publication_id']))['phase'],'settled')

    def test_foreign_settlement_receipt_cannot_mark_publication_settled(self):
        self.completed();bridge=self.bridge();bridge.rpc.call.return_value=dict(status='settled',publication_id='f'*32)
        with patch.object(recovery,'original',return_value=(self.go,self.holder)),self.assertRaisesRegex(transport.Held,'unconfirmed'):
            bridge.settle(self.row)
        self.assertEqual(a.load(self.state,transport.journal_path(self.go['publication_id']))['phase'],'pending')

    def test_json_locator_alone_cannot_authorize_new_projection_write(self):
        bridge=self.bridge()
        with patch.dict(os.environ,TASK_EFFECT_PUBLICATION_ID='3'*32,TASK_EFFECT_CUSTODY_ID='4'*64),\
             self.assertRaisesRegex(transport.Held,'code-owned Task GO'):
            bridge.publish(self.holder,'working',['working-7'])
        self.assertFalse((self.state/'working-7').exists())

    def test_declared_foreign_and_duplicate_paths_are_rejected_before_go(self):
        bridge=self.bridge()
        for names in (['working-8'],['working-7','working-7'],['../merged']):
            with self.subTest(names=names),self.assertRaises(ValueError):bridge.publish(self.holder,'capture',names)
        self.assertFalse((self.state/'working-7').exists())


class Flush(unittest.TestCase):
    setUp=Recovery.setUp

    def bridge(self):
        bridge=object.__new__(transport.Bridge);bridge.state=self.state
        bridge.rpc=unittest.mock.Mock();return bridge

    def retired(self):
        result=worker.working(self.state,self.holder)
        identity=dict(repo=a.REPO,task_code='S1',generation='1'*32,packet_sha256=self.holder['packet_sha256'],
                      pr=7,branch='codex/s1',head='a'*40,base_repo=a.REPO,base_ref='main',terminal='merged',merge_sha='b'*40)
        event=a.digest(identity)
        plan=dict(schema='worker-projection-plan/v1',host='sknana',event_id=event,identity=identity,
                  task=dict(task_code='S1',generation='1'*32,packet_sha256=self.holder['packet_sha256'],
                            host='sknana',phase='closing',terminal_event=event,pr=7),targets=result['projections'])
        return worker.apply(self.state,self.holder,plan)

    def test_retained_terminal_receipt_replays_ack_without_new_plan_or_unlink(self):
        receipt=self.retired();(self.state/'working-7').write_bytes(b'NEW OWNER\n')
        bridge=self.bridge();bridge.rpc.call.return_value=receipt
        result=bridge.flush()
        self.assertEqual(result[0]['status'],'acked');self.assertEqual(result[0]['receipt'],receipt)
        self.assertEqual(bridge.rpc.call.call_args.args[0],'projection-ack')
        self.assertEqual(bridge.rpc.call.call_count,1)
        self.assertEqual((self.state/'working-7').read_bytes(),b'NEW OWNER\n')
        self.assertEqual(bridge.flush(),[])

    def test_lost_ack_retries_same_receipt_then_retains_positive_terminal_marker(self):
        receipt=self.retired();bridge=self.bridge()
        bridge.rpc.call.side_effect=[transport.Held('lost ACK reply'),receipt]
        first=bridge.flush();self.assertEqual(first[0]['status'],'held')
        self.assertIsNone(a.load(self.state,'.task-close/worker-transport-terminal/'+'1'*32+'.json'))
        second=bridge.flush();self.assertEqual(second[0]['receipt'],receipt)
        self.assertEqual(bridge.rpc.call.call_args_list[0],bridge.rpc.call.call_args_list[1])
        self.assertFalse((self.state/'working-7').exists())

    def test_deadline_rotation_does_not_starve_later_publications(self):
        bridge=self.bridge();publications=[format(n,'032x') for n in range(1,131)]
        for pub in publications:a.store(self.state,transport.journal_path(pub),dict(self.row,go=dict(self.go,publication_id=pub)))
        a.store(self.state,'.task-close/worker-transport-queue.json',dict(items=['publication:'+p for p in publications],last=None))
        clock=[0];seen=[]
        def fail(row):seen.append(row['go']['publication_id']);clock[0]=30;raise transport.Held('private transport timeout')
        with patch.object(worker,'pending',return_value=[]),patch.object(bridge,'settle',side_effect=fail),\
             patch.object(transport.time,'monotonic',side_effect=lambda:clock[0]):
            bridge.flush();clock[0]=0;bridge.flush()
        self.assertEqual(seen,publications[:2])
        queue=a.load(self.state,'.task-close/worker-transport-queue.json')
        self.assertEqual(len(queue['items']),130);self.assertEqual(queue['items'][-2:],['publication:'+p for p in publications[:2]])
        self.assertIsNone(bridge.rpc.deadline)


SSH=r'''#!/usr/bin/env python3
import os,subprocess,sys,time
mode=sys.argv[1]
if mode=='slow':time.sleep(5)
if mode=='oversize':sys.stdout.write('x'*(1024*1024+1));raise SystemExit
if mode=='stderr':sys.stderr.write('x'*65537);raise SystemExit
result=subprocess.run(['/bin/bash','-c',sys.argv[-1]],input=sys.stdin.buffer.read(),capture_output=True)
if mode=='drop':raise SystemExit(71)
sys.stdout.buffer.write(result.stdout);sys.stderr.buffer.write(result.stderr);raise SystemExit(result.returncode)
'''


class ActualCentralRPC(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name);self.tree=self.root/'pilot'
        shutil.copytree(SUP.parent,self.tree,ignore=shutil.ignore_patterns('.git','__pycache__','*.pyc'))
        self.state=self.tree/'baloot-state';self.state.mkdir(exist_ok=True)
        self.ssh=self.root/'private-ssh';self.ssh.write_text(SSH);self.ssh.chmod(0o700)
        self.env=dict(os.environ,BALOOT_STATE=str(self.state),BALOOT_HOST='khalidWorks',BALOOT2_SHADOW='0')
        self.env.pop('TASK_CUSTODY_CONTEXT',None)
        environment=patch.dict(os.environ,self.env);environment.start();self.addCleanup(environment.stop)

    def cli(self,op,*args,text=None,context=None):
        env=dict(self.env)
        if context is not None:env['TASK_CUSTODY_CONTEXT']=json.dumps(context)
        result=subprocess.run([sys.executable,str(self.tree/'sup/task_custody.py'),op,str(self.state),*map(str,args)],
                              input=text,env=env,capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr);return json.loads(result.stdout)

    def bound(self):
        task=self.cli('reserve-task-v1','khalidWorks',os.getpid(),text='TASK_CODE: WIRE\n')
        context={k:task[k] for k in ('task_code','generation','host','identity')}
        task=self.cli('update','WIRE',task['generation'],json.dumps(dict(pr=7,phase='bound')),context=context)
        claim=subprocess.run(['bash',str(self.tree/'sup/claim.sh'),'claim-task-repair-v2','7','sknana',str(os.getpid()),
                              Path('/proc/sys/kernel/random/boot_id').read_text().strip(),str(psutil.Process().create_time())],
                             env=self.env,capture_output=True,text=True,timeout=15)
        self.assertEqual(claim.returncode,0,claim.stderr)
        return task,claim.stdout.strip()

    def rpc(self,mode='pass',timeout=5):return transport.RPC(self.state,[str(self.ssh),mode],timeout)

    def worker_start(self,spec):
        task,claim=self.bound();context={k:task[k] for k in ('task_code','generation','host','identity')}
        with patch.dict(os.environ,SSH_CONNECTION='192.0.2.10 42000 192.0.2.20 22'):
            with records.locked(self.state):
                challenge=publishers.worker_remote_begin(self.state,context,'projection',7,
                    dict(host='sknana',pid=os.getpid(),generation=claim),1,spec)
        return task,claim,challenge,context

    def worker_ready(self,challenge):
        publisher=dict(pid=os.getpid(),boot='a'*36,created=123.5)
        with patch.dict(os.environ,SSH_CONNECTION='192.0.2.10 42000 192.0.2.20 22'):
            with records.locked(self.state):
                go=publishers.worker_remote_ready(self.state,challenge['task_code'],challenge['generation'],
                    challenge['publication_id'],challenge['token'],challenge['source_profile_sha256'],
                    '4'*64,publisher,os.getpid())
        return publisher,go

    def test_authenticated_worker_ready_done_and_projection_settlement_replay(self):
        task,claim,challenge,_=self.worker_start(dict(mode='capture',paths=['claims/slot1']))
        publisher,go=self.worker_ready(challenge)
        self.assertEqual(go['scope'],'authenticated-worker-session/v1')
        self.assertEqual(go['worker_peer'],'192.0.2.10')
        self.assertEqual(go['publisheridentity'],publisher)
        expected_actor=(challenge['holder']['claim']['identity'] if challenge['holder']['claim']
                        else challenge['holder']['identity'])
        self.assertEqual(go['actoridentity'],{key:expected_actor[key] for key in ('pid','boot','created')})
        with patch.dict(os.environ,SSH_CONNECTION='192.0.2.10 42000 192.0.2.20 22'):
            with records.locked(self.state):
                self.assertEqual(publishers.worker_remote_ready(self.state,challenge['task_code'],
                    challenge['generation'],challenge['publication_id'],challenge['token'],
                    challenge['source_profile_sha256'],'4'*64,publisher,os.getpid()),go)
        projected=dict(host='sknana',path='claims/slot1',sha256='b'*64,
                       task_code=task['task_code'],generation=task['generation'])
        result=dict(holder=projections.normalized(challenge['holder']),projections=[projected],handoff=None)
        payload=dict(schema='worker-projection-publication/v1',publication_id=challenge['publication_id'],
            run_custody_id='4'*64,task_code=task['task_code'],generation=task['generation'],
            packet_sha256=challenge['packet_sha256'],mode='capture',holder=challenge['holder'],
            source_profile_sha256=challenge['source_profile_sha256'],settlement_token=challenge['token'],
            result=result,result_sha256=records.digest(result))
        with patch.dict(os.environ,SSH_CONNECTION='192.0.2.10 42000 192.0.2.20 22'):
            with records.locked(self.state):
                settled=projections.settle_remote(self.state,task['task_code'],task['generation'],
                    challenge['holder'],payload)
                replay=projections.settle_remote(self.state,task['task_code'],task['generation'],
                    challenge['holder'],payload)
                completion=publishers.worker_remote_finish(self.state,task['task_code'],task['generation'],
                    challenge['publication_id'],challenge['token'],'4'*64,0,True)
                repeated=publishers.worker_remote_finish(self.state,task['task_code'],task['generation'],
                    challenge['publication_id'],challenge['token'],'4'*64,0,True)
        self.assertEqual(settled,replay)
        self.assertEqual(completion,repeated)
        self.assertEqual(completion['status'],'completed')
        publication=records.load(records.member(self.state,
            'task-publications/'+task['generation']+'/'+challenge['publication_id']+'.json'))
        self.assertEqual(publication['projection_settlement'],settled)
        self.assertEqual(publication['phase'],'completed')

    def test_worker_context_requires_same_peer_and_code_owned_go(self):
        task,claim,challenge,_=self.worker_start(dict(mode='working',paths=['working-7']))
        self.worker_ready(challenge)
        with patch.dict(os.environ,SSH_CONNECTION='192.0.2.10 42000 192.0.2.20 22'):
            holder=self.rpc().call('projection-context',
                [7,'sknana',os.getpid(),claim,1,challenge['publication_id']])
        self.assertEqual(holder['task_code'],task['task_code'])
        with patch.dict(os.environ,SSH_CONNECTION='192.0.2.11 42000 192.0.2.20 22'):
            with self.assertRaisesRegex(transport.Held,'refused or unconfirmed'):
                self.rpc().call('projection-context',
                    [7,'sknana',os.getpid(),claim,1,challenge['publication_id']])

    def test_pre_go_worker_refusal_is_idempotent_and_rejects_wrong_token(self):
        task,_,challenge,_=self.worker_start(dict(mode='capture',paths=['claims/slot1']))
        with patch.dict(os.environ,SSH_CONNECTION='192.0.2.10 42000 192.0.2.20 22'):
            with records.locked(self.state),self.assertRaisesRegex(ValueError,'another session'):
                publishers.worker_remote_abort(self.state,task['task_code'],task['generation'],
                    challenge['publication_id'],'f'*64,'source mismatch')
            with records.locked(self.state):
                refusal=publishers.worker_remote_abort(self.state,task['task_code'],task['generation'],
                    challenge['publication_id'],challenge['token'],'source mismatch')
                replay=publishers.worker_remote_abort(self.state,task['task_code'],task['generation'],
                    challenge['publication_id'],challenge['token'],'source mismatch')
        self.assertEqual(refusal,replay)
        self.assertEqual(refusal['schema'],'worker-task-refusal/v1')

    def test_private_executable_routes_context_to_actual_central_cli(self):
        task,claim=self.bound();holder=self.rpc().call('projection-context',[7,'sknana',os.getpid(),claim,1])
        self.assertEqual(holder['task_code'],'WIRE');self.assertEqual(holder['generation'],task['generation'])
        self.assertEqual(holder['host'],'khalidWorks');self.assertEqual(holder['identity']['pid'],os.getpid())
        self.assertEqual(holder['claim']['host'],'sknana');self.assertEqual(holder['claim']['generation'],claim)
        self.assertEqual(holder['claim']['identity']['created'],psutil.Process().create_time())
        self.assertEqual(holder['slot'],1)

    def test_actual_central_cli_rejects_forged_claim(self):
        self.bound()
        with self.assertRaisesRegex(transport.Held,'refused or unconfirmed'):
            self.rpc().call('projection-context',[7,'sknana',os.getpid(),'f'*32,1])

    def test_worker_claim_fence_uses_authenticated_worker_authorization(self):
        task,claim=self.bound();context={k:task[k] for k in ('task_code','generation','host','identity')}
        with patch.dict(os.environ,SSH_CONNECTION='192.0.2.10 42000 192.0.2.20 22'):
            row=publishers.worker_check(self.state,context,7,
                dict(host='sknana',pid=os.getpid(),generation=claim))
        self.assertEqual(row['task_code'],'WIRE')
        with patch.dict(os.environ,SSH_CONNECTION='192.0.2.10 42000 192.0.2.20 22'),\
             self.assertRaisesRegex(ValueError,'claim'):
            publishers.worker_check(self.state,context,7,
                dict(host='khalidWorks',pid=os.getpid(),generation=claim))

    def test_unbound_worker_task_can_pass_pre_claim_fence(self):
        task=self.cli('reserve-task-v1','sknana',os.getpid(),text='TASK_CODE: UNBOUND\n')
        context={key:task[key] for key in ('task_code','generation','host','identity')}
        with patch.dict(os.environ,SSH_CONNECTION='192.0.2.10 42000 192.0.2.20 22'):
            row=publishers.worker_check(self.state,context,None,None)
        self.assertEqual(row['task_code'],'UNBOUND')
        self.assertEqual(row['host'],'sknana')

    def test_nested_worker_lease_reuses_exact_enclosing_go(self):
        task,claim=self.bound();context={k:task[k] for k in ('task_code','generation','host','identity')}
        lease=dict(host='sknana',pid=os.getpid(),generation=claim)
        with patch.dict(os.environ,SSH_CONNECTION='192.0.2.10 42000 192.0.2.20 22'):
            with records.locked(self.state):
                challenge=publishers.worker_remote_begin(self.state,context,'publish',7,lease,1,None)
                publisher=dict(pid=os.getpid(),boot='a'*36,created=123.5)
                go=publishers.worker_remote_ready(self.state,task['task_code'],task['generation'],
                    challenge['publication_id'],challenge['token'],challenge['source_profile_sha256'],
                    '4'*64,publisher,os.getpid())
                reference=dict(publication_id=challenge['publication_id'],run_custody_id='4'*64,
                    settlement_token=challenge['token'],worker_peer='192.0.2.10')
                record=publishers.worker_enclosing_go(self.state,7,lease,reference)
        self.assertEqual(go['scope'],'authenticated-worker-session/v1')
        self.assertEqual(record['run_custody_id'],'4'*64)
        with patch.dict(os.environ,SSH_CONNECTION='192.0.2.10 42000 192.0.2.20 22'),\
             self.assertRaisesRegex(ValueError,'exact enclosing worker GO'):
            publishers.worker_enclosing_go(self.state,7,lease,dict(reference,settlement_token='f'*64))

    def test_lost_actual_response_is_unknown_and_does_not_mint_success(self):
        task,claim=self.bound()
        with self.assertRaisesRegex(transport.Held,'unconfirmed'):
            self.rpc('drop').call('projection-context',[7,'sknana',os.getpid(),claim,1])
        holder=self.rpc().call('projection-context',[7,'sknana',os.getpid(),claim,1])
        self.assertEqual(holder['generation'],task['generation'])

    def test_deadline_and_each_output_bound_are_typed_held(self):
        for mode in ('slow','oversize','stderr'):
            with self.subTest(mode=mode),self.assertRaisesRegex(transport.Held,'deadline|exceeds bound'):
                self.rpc(mode,.15).call('projection-context',[])

    def test_oversize_request_is_refused_before_any_transport(self):
        with self.assertRaisesRegex(transport.Held,'request exceeds'):
            self.rpc().call('projection-context',[],payload='x'*(1024*1024+1))


if __name__=='__main__':unittest.main()
