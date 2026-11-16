"""Terminal engine source cases: real Git/GH wire fixture, no qualified PASS.

These tests are authored for isolated qualification and are not run at delivery.
Typed retained files isolate replay/CAS boundaries; they are not provider or
Completion approval. Every physical-close success here has Completion false.
"""
import copy
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
from sup.tests.task_close_engine_fixture import EngineFixture
from task_close import completion,engine,identity,publishers,records
import task_custody


class TerminalEngine(unittest.TestCase):
    def fixture(self,**options):
        value=EngineFixture(**options);self.addCleanup(value.cleanup);return value

    def setUp(self):self.f=self.fixture()

    def assert_unprepared(self,f):
        self.assertEqual(f.read('task-leases/S1.json'),f.lease)
        self.assertEqual((f.state/'task-leases/S1.md').read_text(),f.packet)
        self.assertFalse(list((f.state/'.task-close/events').glob('*.json')))
        self.assertFalse((f.state/'merged').exists())

    def test_actual_nonancestor_called_process_error_becomes_held(self):
        self.f.terminal(merged=True,merge_sha='f'*40)
        out=self.f.close()
        self.assertEqual(out['status'],'held');self.assertIn('CalledProcessError',out['reason'])
        self.assert_unprepared(self.f)

    def test_git_timeout_is_held_without_cleanup(self):
        with patch.object(identity,'git',side_effect=subprocess.TimeoutExpired('git fetch',1)):
            out=self.f.close()
        self.assertEqual(out['status'],'held');self.assertIn('TimeoutExpired',out['reason'])
        self.assert_unprepared(self.f)

    def test_actual_bad_cohort_item_does_not_stop_sweep_independent_closed_task(self):
        self.f.second();self.f.terminal(merged=True,merge_sha='f'*40)
        out=engine.sweep(self.f.state,self.f.repo,plan=self.f.root/'missing-plan',
                         completions=self.f.root/'missing-completions',locks=self.f.root/'locks')
        self.assertEqual((out['held'],out['closed']),(1,1))
        self.assertIn('CalledProcessError',out['results'][0]['reason'])
        self.assertEqual(self.f.read('task-leases/S1.json'),self.f.lease)
        self.assertEqual(self.f.read('task-leases/S2.json')['terminal'],'closed')
        self.assertEqual((self.f.state/'merged').read_text(),'0\n')

    def test_unreadable_and_truncated_actual_gh_responses_keep_custody(self):
        for fault in ('unreadable','truncated'):
            with self.subTest(fault=fault):
                data=self.f.db();data['terminal_faults']['pulls/7']=fault;self.f.write_db(data)
                out=self.f.close();self.assertEqual(out['status'],'held')
                self.assert_unprepared(self.f)

    def test_closed_unmerged_is_distinct_does_not_count_or_grant_completion(self):
        creator=copy.deepcopy(self.f.lease['identity']);out=self.f.close()
        self.assertEqual((out['status'],out['terminal'],out['count']),('closed','closed',0))
        self.assertFalse(out['completion']['done']);self.assertTrue(out['completion']['reasons'])
        row=self.f.read('task-leases/S1.json')
        self.assertEqual(row['identity'],creator);self.assertEqual(row['generation'],self.f.lease['generation'])
        self.assertEqual(row['phase'],'released');self.assertFalse((self.f.state/'task-leases/S1.md').exists())

    def test_physical_merged_close_without_record_never_grants_completion_or_goal(self):
        self.f.terminal(merged=True);out=self.f.close()
        self.assertEqual((out['status'],out['terminal'],out['count']),('closed','merged',0))
        self.assertFalse(out['completion']['done'])
        self.assertFalse((self.f.state/'merge-records').exists())
        self.assertFalse((self.f.root/'missing-completions.tsv').exists())

    def test_newer_main_is_refreshed_and_accepts_exact_merge_ancestry(self):
        self.f.terminal(merged=True)
        (self.f.repo/'docs/later.md').write_text('later main commit\n')
        self.f.git('-C',str(self.f.repo),'add','docs/later.md')
        self.f.git('-C',str(self.f.repo),'commit','-qm','later main')
        newer=self.f.git('-C',str(self.f.repo),'rev-parse','HEAD').strip()
        self.f.git('-C',str(self.f.repo),'push','-q','origin','main')
        out=self.f.close();self.assertEqual(out['status'],'closed')
        event=self.f.read('.task-close/events/'+out['event_id']+'.json')
        self.assertEqual(event['observation']['main'],newer)
        self.assertEqual(event['identity']['merge_sha'],self.f.head)
        self.assertFalse(out['completion']['done'])

    def test_advanced_head_needs_retained_latest_observation_and_preserves_first_binding(self):
        original=(self.f.state/'plan-pr-agreements/7.json').read_bytes()
        self.f.git('-C',str(self.f.repo),'checkout','-q','codex/s1')
        (self.f.repo/'docs/x.md').write_text('base\nfixture\nfinal repair\n')
        self.f.git('-C',str(self.f.repo),'commit','-qam','final repair')
        final=self.f.git('-C',str(self.f.repo),'rev-parse','HEAD').strip()
        self.f.git('-C',str(self.f.repo),'checkout','-q','main')
        self.f.git('-C',str(self.f.repo),'merge','--ff-only','-q','codex/s1')
        self.f.git('-C',str(self.f.repo),'push','-q','origin','main','codex/s1')
        data=self.f.db();data['pr']['head']['sha']=final;self.f.write_db(data)
        self.f.terminal(merged=True,merge_sha=final)
        out=self.f.close();self.assertEqual(out['status'],'held')
        self.assertIn('no retained publication',out['reason']);self.assert_unprepared(self.f)
        data=self.f.db();data['pr'].update(state='open',merged=False,merged_at=None);self.f.write_db(data)
        self.f.bind('S1',7,self.f.packet,final,'codex/s1')
        self.f.terminal(merged=True,merge_sha=final);out=self.f.close()
        self.assertEqual(out['status'],'closed');self.assertFalse(out['completion']['done'])
        self.assertEqual((self.f.state/'plan-pr-agreements/7.json').read_bytes(),original)

    def test_duplicate_canonical_task_pr_binding_is_held(self):
        duplicate=dict(self.f.lease,task_code='S2',generation='f'*32)
        self.f.put('task-leases/S2.json',duplicate)
        out=self.f.close();self.assertEqual(out['status'],'held')
        self.assertIn('one exact canonical',out['reason']);self.assert_unprepared(self.f)

    def test_wrong_repository_and_base_are_not_terminal_proof(self):
        for field in ('head','base'):
            with self.subTest(field=field):
                data=self.f.db();original=copy.deepcopy(data)
                data['pr'][field]['repo']['full_name']='foreign/repository';self.f.write_db(data)
                out=self.f.close();self.assertEqual(out['status'],'held');self.assert_unprepared(self.f)
                self.f.write_db(original)

    def test_missing_binding_and_changed_packet_cannot_invent_terminal_origin(self):
        path=self.f.state/'plan-pr-agreements/7.json';raw=path.read_bytes();path.unlink()
        out=self.f.close();self.assertEqual(out['status'],'held');self.assert_unprepared(self.f)
        path.write_bytes(raw)
        changed=dict(self.f.lease,packet=self.f.packet+'foreign packet bytes\n')
        self.f.put('task-leases/S1.json',changed);out=self.f.close()
        self.assertEqual(out['status'],'held');self.assertEqual(self.f.read('task-leases/S1.json'),changed)
        self.assertFalse(list((self.f.state/'.task-close/events').glob('*.json')))

    def test_expired_observation_does_not_prepare_terminal_intent(self):
        observed=identity.observe(self.f.repo,7)
        with self.assertRaisesRegex(ValueError,'observation expired'):
            engine.prepare(self.f.state,self.f.lease,observed,engine.monotonic()-3)
        self.assert_unprepared(self.f)

    def test_unbound_actual_create_receipt_is_swept_without_second_create(self):
        f=self.fixture(unbound=True);created=f.create_unbound()
        self.assertEqual(created['number'],7)
        self.assertIsNone(f.read('task-leases/S1.json')['pr'])
        out=engine.sweep(f.state,f.repo,plan=f.root/'missing-plan',
                         completions=f.root/'missing-records',locks=f.root/'locks')
        self.assertEqual((out['closed'],out['held']),(1,0))
        self.assertEqual(f.read('task-leases/S1.json')['pr'],7)
        self.assertEqual(f.read('task-leases/S1.json')['terminal'],'closed')
        transcript=[json.loads(line) for line in (f.root/'gh.jsonl').read_text().splitlines()]
        self.assertEqual(sum(row[:2]==['pr','create'] for row in transcript),1)
        self.assertFalse(out['results'][0]['completion']['done'])

    def test_priority_task_uses_exact_retained_creation_when_no_plan_agreement_exists(self):
        f=self.fixture(unbound=True);created=f.create_unbound()
        self.assertEqual(created['number'],7)
        (f.state/'plan-pr-agreements/7.json').unlink()
        out=f.close()
        self.assertEqual((out['status'],out['terminal']),('closed','closed'))
        self.assertEqual(f.read('task-leases/S1.json')['terminal'],'closed')
        self.assertFalse(out['completion']['done'])

    def test_unbound_uncertain_create_is_reported_and_sweep_continues(self):
        f=self.fixture(unbound=True);f.second()
        f.put('pr-creations/S1-'+f.lease['generation']+'.json',
              dict(schema='repair-creation/v1',phase='sending',request={}))
        out=engine.sweep(f.state,f.repo,plan=f.root/'missing-plan',
                         completions=f.root/'missing-records',locks=f.root/'locks')
        self.assertEqual((out['held'],out['closed']),(1,1))
        self.assertEqual(f.read('task-leases/S1.json'),f.lease)
        self.assertEqual(f.read('task-leases/S2.json')['terminal'],'closed')

    def test_prepare_captures_full_initial_job_and_exact_target(self):
        path,before=self.f.initial();event=self.f.prepare()
        target=dict(before,status='terminal-closed',terminal_event=event['id'])
        self.assertEqual(event['initial_publication'],dict(before=before,after=target))
        self.assertEqual(json.loads(path.read_text()),before)
        self.assertEqual(self.f.read('task-leases/S1.json')['phase'],'closing')

    def test_foreign_initial_job_same_generation_is_not_owned_by_generation_alone(self):
        changes=[dict(task_code='FOREIGN'),dict(packet_sha256='f'*64),
                 dict(values=dict(W='/foreign/run'))]
        for change in changes:
            with self.subTest(change=change):
                f=self.fixture();path,job=f.initial();foreign=dict(job,**change)
                path.write_text(json.dumps(foreign));out=f.close()
                self.assertEqual(out['status'],'held');self.assertIn('initial publication preimage',out['reason'])
                self.assertEqual(json.loads(path.read_text()),foreign);self.assert_unprepared(f)

    def test_replay_preserves_concurrent_foreign_same_generation_full_job(self):
        path,before=self.f.initial();event=self.f.prepare()
        foreign=dict(before,attempt=1,last_error='concurrent same-generation owner bytes')
        path.write_text(json.dumps(foreign));out=self.f.close()
        self.assertEqual(out['status'],'held');self.assertIn('foreign initial publication',out['reason'])
        self.assertEqual(json.loads(path.read_text()),foreign)
        self.assertEqual(self.f.read('task-leases/S1.json')['phase'],'closing')
        self.assertNotEqual(self.f.read('.task-close/journals/'+event['id']+'.json')['phase'],'closed')

    def test_deleted_owned_initial_job_is_not_recreated_during_replay(self):
        path,_=self.f.initial();self.f.prepare();path.unlink()
        out=self.f.close();self.assertEqual(out['status'],'held')
        self.assertIn('foreign initial publication',out['reason']);self.assertFalse(path.exists())

    def test_new_initial_job_after_absent_snapshot_is_preserved(self):
        event=self.f.prepare();self.assertEqual(event['initial_publication'],dict(before=None,after=None))
        foreign=dict(task_code='S1',generation=self.f.lease['generation'],status='pending',
                     marker='arrived after absent snapshot')
        path=self.f.put('initial-publications/S1.json',foreign)
        out=self.f.close();self.assertEqual(out['status'],'held')
        self.assertEqual(json.loads(path.read_text()),foreign)

    def test_exact_already_written_initial_target_replays_without_rewriting_job(self):
        path,_=self.f.initial();event=self.f.prepare()
        path.write_text(json.dumps(event['initial_publication']['after']))
        original=records.save;writes=[]
        def recording(target,value):
            writes.append(Path(target));return original(target,value)
        with patch.object(records,'save',side_effect=recording):out=self.f.close()
        self.assertEqual(out['status'],'closed');self.assertNotIn(path,writes)
        self.assertEqual(json.loads(path.read_text()),event['initial_publication']['after'])

    def test_symlink_initial_job_cannot_establish_owned_preimage(self):
        path,_=self.f.initial();target=self.f.root/'foreign-job';target.write_bytes(path.read_bytes())
        path.unlink();path.symlink_to(target);original=target.read_bytes()
        out=self.f.close();self.assertEqual(out['status'],'held')
        self.assertEqual(target.read_bytes(),original);self.assert_unprepared(self.f)

    def test_durable_barrier_fences_updates_before_lease_phase_write(self):
        original=records.save
        def crash(path,value):
            original(path,value)
            if Path(path).parent.name=='by-task':raise OSError('crash after durable barrier')
        with patch.object(records,'save',side_effect=crash):out=self.f.close()
        self.assertEqual(out['status'],'held');self.assertEqual(self.f.read('task-leases/S1.json'),self.f.lease)
        with self.assertRaisesRegex(ValueError,'terminal task intent'):
            records.current(self.f.state,'S1',self.f.lease['generation'])
        with self.assertRaises(ValueError):
            task_custody.update(self.f.state,'S1',self.f.lease['generation'],phase='branching')
        with self.assertRaises(ValueError):
            publishers.authorize(self.f.state,records.context(self.f.lease))
        with patch.object(identity,'observe',side_effect=AssertionError('restart must use retained event')):
            replay=self.f.close()
        self.assertEqual(replay['status'],'closed')

    def test_all_terminal_write_crashes_resume_same_event_once(self):
        stages=('event','barrier','closing-journal','closing-task','accounted-journal',
                'initial-target','released-task','wake','closed-journal')
        for stage in stages:
            with self.subTest(stage=stage):
                f=self.fixture();f.initial();original=records.save;fired=[]
                def crash(path,value):
                    path=Path(path);original(path,value)
                    hit=(stage=='event' and path.parent.name=='events' or
                         stage=='barrier' and path.parent.name=='by-task' or
                         stage=='closing-journal' and path.parent.name=='journals' and value.get('phase')=='closing' or
                         stage=='closing-task' and path.name=='S1.json' and path.parent.name=='task-leases' and value.get('phase')=='closing' or
                         stage=='accounted-journal' and path.parent.name=='journals' and value.get('phase')=='accounted' or
                         stage=='initial-target' and path.parent.name=='initial-publications' or
                         stage=='released-task' and path.parent.name=='task-leases' and value.get('phase')=='released' or
                         stage=='wake' and path.name=='choose-task-terminal-needed' or
                         stage=='closed-journal' and path.parent.name=='journals' and value.get('phase')=='closed')
                    if hit and not fired:fired.append(str(path));raise OSError('injected '+stage)
                with patch.object(records,'save',side_effect=crash):first=f.close()
                self.assertEqual(first['status'],'held');self.assertEqual(len(fired),1)
                events=list((f.state/'.task-close/events').glob('*.json'));self.assertEqual(len(events),1)
                event_id=events[0].stem;second=f.close();third=f.close()
                self.assertEqual((second['status'],third['status']),('closed','closed'))
                self.assertEqual((second['event_id'],third['event_id']),(event_id,event_id))
                self.assertEqual((second['count'],third['count']),(0,0))
                self.assertEqual((f.state/'merged').read_text(),'0\n')
                self.assertFalse(second['completion']['done'])

    def test_old_event_cannot_mutate_new_generation_or_its_initial_job(self):
        path,before=self.f.initial();event=self.f.prepare()
        newer=dict(self.f.lease,generation='e'*32,phase='bound')
        self.f.put('task-leases/S1.json',newer);foreign=dict(before,generation='e'*32)
        path.write_text(json.dumps(foreign));raw=path.read_bytes()
        with self.assertRaisesRegex(ValueError,'new task generation'):
            self.f.replay(event)
        self.assertEqual(path.read_bytes(),raw);self.assertEqual(self.f.read('task-leases/S1.json'),newer)
        self.assertFalse((self.f.state/'merged').exists())

    def test_changed_owned_projection_is_preserved_and_close_is_held(self):
        event=self.f.prepare();path=self.f.state/'task-leases/S1.md'
        path.write_text('TASK_CODE: FOREIGN\nnew projection bytes\n');raw=path.read_bytes()
        out=self.f.close();self.assertEqual(out['status'],'held')
        self.assertIn('changed task projections',out['reason']);self.assertEqual(path.read_bytes(),raw)
        self.assertEqual(self.f.read('task-leases/S1.json')['terminal_event'],event['id'])
        self.assertFalse((self.f.state/'merged').exists())

    def test_unknown_creator_without_publishers_does_not_require_death_to_close(self):
        unknown=dict(self.f.lease,host='sknana',identity=dict(pid=987654321,boot='unknown',created=1,observed=1))
        self.f.put('task-leases/S1.json',unknown)
        out=self.f.close();self.assertEqual(out['status'],'closed')
        self.assertEqual(self.f.read('task-leases/S1.json')['identity'],unknown['identity'])

    def test_unknown_actual_publisher_retains_all_custody(self):
        row=dict(schema='task-publication/v1',id='a'*32,task_code='S1',
            generation=self.f.lease['generation'],packet_sha256=records.packet(self.f.lease),
            kind='publish',pr=7,host='sknana',identity=dict(pid=987654321,boot='unknown',created=1),
            phase='uncertain',group=987654321,claim=None)
        path=self.f.put('task-publications/'+self.f.lease['generation']+'/'+row['id']+'.json',row)
        raw=path.read_bytes();out=self.f.close()
        self.assertEqual(out['status'],'held');self.assertIn('live or unknown',out['reason'])
        self.assertEqual(path.read_bytes(),raw);self.assert_unprepared(self.f)

    def test_completion_factory_failure_is_observation_not_physical_close_authority(self):
        with patch('plan_completion.live_completion',side_effect=subprocess.CalledProcessError(1,['git'])):
            out=self.f.close()
        self.assertEqual(out['status'],'closed');self.assertFalse(out['completion']['done'])
        self.assertIn('CalledProcessError',str(out['completion']['reasons']))
        self.assertEqual(self.f.read('task-leases/S1.json')['phase'],'released')
        self.assertFalse((self.f.root/'missing-completions.tsv').exists())

    def test_closed_replay_observes_completion_again_and_never_recounts(self):
        first=self.f.close();before=(self.f.state/'merged').read_bytes()
        with patch('plan_completion.live_completion',side_effect=OSError('changed source unavailable')):
            second=self.f.close()
        self.assertEqual(second['event_id'],first['event_id']);self.assertEqual(second['status'],'closed')
        self.assertFalse(second['completion']['done']);self.assertIn('changed source unavailable',str(second['completion']['reasons']))
        self.assertEqual((self.f.state/'merged').read_bytes(),before)

    def test_completion_adapter_catches_unreadable_current_source_without_writing_pass(self):
        result=completion.observe(self.f.state,'S1',self.f.repo,self.f.root/'missing-plan',
                                  self.f.root/'missing-records')
        self.assertFalse(result['done']);self.assertTrue(result['reasons'])
        self.assertFalse((self.f.root/'missing-records').exists())


if __name__=='__main__':unittest.main()
