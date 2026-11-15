"""Hosted report submission/read/ack journey over private files only."""
from contextlib import contextmanager,redirect_stdout,redirect_stderr
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from health_parts import submitted_reports as reports
import health_invariants as health


class SubmittedReports(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name);self.state=self.root/'state';self.state.mkdir()
        self.tasks=self.root/'tasks';self.tasks.mkdir();reports.initialize(self.state,self.tasks)

    def source(self,path,text='complete report\n'):
        target=self.tasks/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(text)
        return target

    def submit(self,path='gaps/M/result.md',task='M',generation='attempt-1'):
        return reports.submit(self.state,self.tasks,task,path,generation)

    def read(self,row):
        received=[];ticket=reports.read_report(self.state,self.tasks,row['id'],received.append)
        self.assertEqual(reports.digest(b''.join(received)),row['sha256'])
        return ticket

    def ack(self,row):
        ticket=self.read(row);reports.acknowledge(self.state,self.tasks,row['id'],ticket['read_token'])

    def test_nested_m_st_and_result_txt_are_explicit_and_individually_acknowledged(self):
        for path in ('gaps/M/result.md','gaps/ST/result.md','fix4/ST/RESULT.txt'):self.source(path)
        first=self.submit();second=self.submit('gaps/ST/result.md','ST');third=self.submit('fix4/ST/RESULT.txt','FIX4-ST')
        self.assertEqual(len(reports.inventory(self.state,self.tasks)),3)
        self.ack(first)
        alert=health.results_alerts(self.tasks,self.state/'sup-results-seen')['unread-results']
        self.assertEqual(alert[0],'WARN');self.assertIn('2 agent result',alert[1]);self.assertNotIn('gaps/M/result.md',alert[1])
        self.ack(second);self.ack(third)
        self.assertEqual(health.results_alerts(self.tasks,self.state/'sup-results-seen'),{})

    def test_global_marker_touch_never_acknowledges_registered_reports(self):
        self.source('gaps/M/result.md');row=self.submit();marker=self.state/'sup-results-seen'
        marker.touch();os.utime(marker,(9999999999,9999999999))
        self.assertIn('unread-results',health.results_alerts(self.tasks,marker))
        self.assertFalse(reports.inventory(self.state,self.tasks)[0]['acked'])
        self.ack(row);self.assertEqual(health.results_alerts(self.tasks,marker),{})

    def test_rereading_the_same_acknowledged_revision_does_not_create_an_unread_incident(self):
        self.source('gaps/M/result.md');row=self.submit();self.ack(row)
        self.read(row)
        self.assertTrue(reports.inventory(self.state,self.tasks)[0]['acked'])
        self.assertEqual(reports.alerts(self.state,self.tasks),{})

    def test_changed_after_ack_requires_new_unread_revision_and_rejects_old_id(self):
        path=self.source('gaps/M/result.md');old=self.submit();self.ack(old)
        path.write_text('new findings\n')
        self.assertEqual(reports.alerts(self.state,self.tasks)['unread-results'][0],'CRIT')
        new=self.submit();self.assertNotEqual(old['id'],new['id']);self.assertFalse(new['acked'])
        with self.assertRaisesRegex(ValueError,'superseded'):reports.acknowledge(self.state,self.tasks,old['id'],'0'*64)
        self.assertEqual(reports.alerts(self.state,self.tasks)['unread-results'][0],'WARN')
        history=reports.load(self.state,self.tasks)['reports'];self.assertEqual(len(history),2)
        self.assertTrue(history[0]['acked']);self.assertFalse(history[1]['acked'])

    def test_update_after_read_and_generation_change_cannot_reuse_ack_token(self):
        path=self.source('gaps/M/result.md');old=self.submit();ticket=self.read(old)
        path.write_text('changed after read\n')
        with self.assertRaisesRegex(ValueError,'bytes changed'):reports.acknowledge(self.state,self.tasks,old['id'],ticket['read_token'])
        new=self.submit(generation='attempt-2')
        with self.assertRaisesRegex(ValueError,'exact successful read token'):reports.acknowledge(self.state,self.tasks,new['id'],ticket['read_token'])
        self.assertFalse(reports.inventory(self.state,self.tasks)[0]['acked'])

    def test_same_bytes_in_new_generation_still_need_an_individual_read(self):
        self.source('gaps/M/result.md');old=self.submit();ticket=self.read(old)
        new=self.submit(generation='attempt-2')
        self.assertEqual(old['sha256'],new['sha256']);self.assertNotEqual(old['id'],new['id'])
        with self.assertRaises(ValueError):reports.acknowledge(self.state,self.tasks,new['id'],ticket['read_token'])
        self.ack(new);self.assertEqual(reports.alerts(self.state,self.tasks),{})

    def test_partial_output_and_report_mutation_during_delivery_mint_no_ticket(self):
        path=self.source('gaps/M/result.md');row=self.submit()
        def broken(raw):raise BrokenPipeError('private fixture consumer stopped')
        with self.assertRaises(BrokenPipeError):reports.read_report(self.state,self.tasks,row['id'],broken)
        self.assertIsNone(reports.load(self.state,self.tasks)['reports'][0]['read_token'])
        def mutated(raw):path.write_text('changed during delivery\n')
        with self.assertRaisesRegex(ValueError,'bytes changed'):reports.read_report(self.state,self.tasks,row['id'],mutated)
        self.assertIsNone(reports.load(self.state,self.tasks)['reports'][0]['read_token'])

    def test_missing_registry_warns_for_adoption_but_initialized_empty_does_not_scan(self):
        (self.state/reports.NAME).unlink();(self.state/reports.MARKER).unlink();self.source('worktree/arbitrary-result.md')
        self.assertIn('uninitialized',reports.alerts(self.state,self.tasks)['unread-results'][1])
        with patch.object(Path,'glob',side_effect=AssertionError('no report discovery glob')),patch.object(Path,'rglob',side_effect=AssertionError('no recursive worktree discovery')):
            reports.initialize(self.state,self.tasks)
            self.assertEqual(reports.alerts(self.state,self.tasks),{})
        self.assertEqual(reports.inventory(self.state,self.tasks),[])

    def test_missing_registered_report_or_tasks_root_is_not_healthy(self):
        path=self.source('gaps/M/result.md');self.submit();path.unlink()
        self.assertEqual(reports.alerts(self.state,self.tasks)['unread-results'][0],'CRIT')
        empty=self.root/'empty-state';reports.initialize(empty,self.tasks)
        self.tasks.rename(self.root/'moved-tasks')
        self.assertEqual(reports.alerts(empty,self.tasks)['unread-results'][0],'CRIT')

    def test_symlink_leaf_parent_root_escape_and_fifo_are_refused(self):
        external=self.root/'external';external.write_text('outside private fixture')
        (self.tasks/'leaf.md').symlink_to(external)
        (self.tasks/'linked').symlink_to(self.root,target_is_directory=True)
        os.mkfifo(self.tasks/'pipe.md')
        for path in ('leaf.md','linked/external','../external','/etc/passwd','a//b.md','pipe.md'):
            with self.subTest(path=path),self.assertRaises((OSError,ValueError)):self.submit(path)
        alias=self.root/'alias';alias.symlink_to(self.tasks,target_is_directory=True)
        with self.assertRaises(OSError):reports.submit(self.state,alias,'M','leaf.md','attempt-1')
        self.assertEqual(reports.inventory(self.state,self.tasks),[])

    def test_oversized_sparse_report_is_refused_before_hashing(self):
        path=self.source('huge.md')
        with path.open('r+b') as out:out.truncate(reports.LIMIT+1)
        with patch.object(reports,'digest',side_effect=AssertionError('oversized content must not be hashed')):
            with self.assertRaisesRegex(ValueError,'oversized'):self.submit('huge.md')

    def test_corrupt_duplicate_registry_and_wrong_tasks_root_fail_closed(self):
        registry=self.state/reports.NAME;original=registry.read_bytes()
        for raw in (b'{',b'{"version":1,"version":1,"tasks_root":"x","reports":[]}',
                    json.dumps(dict(version=1,tasks_root=str(self.root),reports=[])).encode()):
            with self.subTest(raw=raw):
                registry.write_bytes(raw)
                self.assertEqual(reports.alerts(self.state,self.tasks)['unread-results'][0],'CRIT')
        registry.write_bytes(original);self.assertEqual(reports.alerts(self.state,self.tasks),{})

    def test_failed_atomic_publication_keeps_prior_registry_and_is_restartable(self):
        self.source('gaps/M/result.md');path=self.state/reports.NAME;before=path.read_bytes()
        with patch.object(reports.os,'replace',side_effect=OSError('injected disk full')),self.assertRaises(OSError):self.submit()
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual(list(self.state.glob('.submitted-reports-*')),[])
        row=self.submit();again=self.submit()
        self.assertEqual(row,again);self.assertEqual(len(reports.load(self.state,self.tasks)['reports']),1)
        self.ack(row);self.assertEqual(reports.alerts(self.state,self.tasks),{})

    def test_lost_registry_cannot_be_reinitialized_empty_and_incomplete_init_preserves_rows(self):
        self.source('gaps/M/result.md');row=self.submit()
        (self.state/reports.MARKER).unlink()
        self.assertIn('initialization incomplete',reports.alerts(self.state,self.tasks)['unread-results'][1])
        reports.initialize(self.state,self.tasks)
        self.assertEqual(reports.inventory(self.state,self.tasks)[0]['id'],row['id'])
        (self.state/reports.NAME).unlink()
        self.assertIn('registry lost',reports.alerts(self.state,self.tasks)['unread-results'][1])
        with self.assertRaisesRegex(ValueError,'no empty reset'):reports.initialize(self.state,self.tasks)
        self.assertFalse((self.state/reports.NAME).exists())

    def test_missing_state_ancestors_are_parent_synced_before_descent_and_initialization(self):
        import stat
        state=self.root/'new-parent'/'nested'/'state';events=[]
        mkdir,fsync=reports.os.mkdir,reports.os.fsync
        def creating(name,mode=0o777,*,dir_fd=None):
            parent=Path(os.readlink(f'/proc/self/fd/{dir_fd}'))
            events.append(('mkdir',parent/name));return mkdir(name,mode,dir_fd=dir_fd)
        def syncing(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):events.append(('fsync',Path(os.readlink(f'/proc/self/fd/{fd}'))))
            return fsync(fd)
        with patch.object(reports.os,'mkdir',side_effect=creating),patch.object(reports.os,'fsync',side_effect=syncing):
            reports.initialize(state,self.tasks)
        steps=[]
        for child in reversed([state,*list(state.parents)[:-1]]):steps.extend([('mkdir',child),('fsync',child.parent)])
        self.assertEqual(events[:len(steps)],steps)
        self.source('gaps/M/result.md');row=reports.submit(state,self.tasks,'M','gaps/M/result.md','attempt-1')
        received=[];ticket=reports.read_report(state,self.tasks,row['id'],received.append)
        self.assertEqual(b''.join(received),b'complete report\n')
        reports.acknowledge(state,self.tasks,row['id'],ticket['read_token'])
        self.assertEqual(reports.alerts(state,self.tasks),{})
        (state/reports.NAME).unlink()
        with self.assertRaisesRegex(ValueError,'no empty reset'):reports.initialize(state,self.tasks)

    def test_failed_ancestor_parent_fsync_retries_existing_entries_before_success(self):
        state=self.root/'retry-parent'/'nested'/'state';failed_parent=state.parent.parent
        fsync=reports.os.fsync
        def failing(fd):
            if Path(os.readlink(f'/proc/self/fd/{fd}'))==failed_parent:raise OSError('injected ancestor parent fsync failure')
            return fsync(fd)
        with patch.object(reports.os,'fsync',side_effect=failing),self.assertRaisesRegex(OSError,'ancestor parent fsync'):
            reports.initialize(state,self.tasks)
        self.assertTrue(state.parent.is_dir());self.assertFalse(state.exists())
        self.assertFalse((state/reports.NAME).exists());self.assertFalse((state/reports.MARKER).exists())
        # Both entries now exist, but a retry must still refuse the same failed
        # parent barrier rather than treating EEXIST as durable initialization.
        with patch.object(reports.os,'fsync',side_effect=failing),self.assertRaisesRegex(OSError,'ancestor parent fsync'):
            reports.initialize(state,self.tasks)
        self.assertFalse(state.exists())
        synced=[]
        def retry(fd):synced.append(Path(os.readlink(f'/proc/self/fd/{fd}')));return fsync(fd)
        with patch.object(reports.os,'fsync',side_effect=retry):reports.initialize(state,self.tasks)
        expected=list(reversed(list(state.parents)))
        self.assertEqual(synced[:len(expected)],expected)
        self.assertEqual(reports.inventory(state,self.tasks),[])
        self.assertEqual(reports.alerts(state,self.tasks),{})
        alias=self.root/'state-alias';alias.symlink_to(state.parent,target_is_directory=True)
        with self.assertRaises(OSError):reports.initialize(alias/'other-state',self.tasks)
        self.assertFalse((state.parent/'other-state').exists())

    def test_parent_fsync_failure_retries_durability_without_duplicate_submission(self):
        import stat
        self.source('gaps/M/result.md');fsync=reports.os.fsync
        def failed(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):raise OSError('injected parent fsync failure')
            return fsync(fd)
        with patch.object(reports.os,'fsync',side_effect=failed),self.assertRaises(OSError):self.submit()
        self.assertEqual(len(reports.inventory(self.state,self.tasks)),1)
        synced=[]
        def retry(fd):synced.append(os.fstat(fd).st_mode);return fsync(fd)
        with patch.object(reports.os,'fsync',side_effect=retry):self.submit()
        self.assertTrue(any(stat.S_ISDIR(mode) for mode in synced))
        self.assertEqual(len(reports.inventory(self.state,self.tasks)),1)

    def test_concurrent_explicit_submissions_preserve_every_report(self):
        from concurrent.futures import ThreadPoolExecutor
        paths=[f'gaps/{n}/result.md' for n in range(4)]
        for path in paths:self.source(path)
        with ThreadPoolExecutor(max_workers=4) as workers:
            rows=list(workers.map(lambda item:self.submit(item[1],str(item[0])),enumerate(paths)))
        self.assertEqual(len({r['id'] for r in rows}),4)
        self.assertEqual(sorted(r['revision'] for r in reports.inventory(self.state,self.tasks)),[1,2,3,4])

    def test_delayed_same_path_submit_cannot_replace_newer_acknowledged_bytes(self):
        import threading
        path=self.source('gaps/M/result.md','A: original report\n')
        waiting=threading.Event();release=threading.Event();finished=[];errors=[]
        actual=reports.transaction
        @contextmanager
        def gated(*args,**kwargs):
            if threading.current_thread().name=='delayed-old-report':
                waiting.set()
                if not release.wait(10):raise AssertionError('fixture did not release old submitter')
            with actual(*args,**kwargs) as value:yield value
        def delayed():
            try:finished.append(self.submit())
            except BaseException as error:errors.append(error)
        with patch.object(reports,'transaction',gated):
            worker=threading.Thread(target=delayed,name='delayed-old-report');worker.start()
            try:
                self.assertTrue(waiting.wait(10),'old submitter must reach the pre-lock boundary')
                path.write_text('B: newest report\n')
                newer=self.submit();ticket=self.read(newer)
                reports.acknowledge(self.state,self.tasks,newer['id'],ticket['read_token'])
                before=(self.state/reports.NAME).read_bytes()
            finally:release.set();worker.join(10)
        self.assertFalse(worker.is_alive());self.assertEqual(errors,[])
        self.assertEqual(len(finished),1);self.assertEqual(finished[0]['id'],newer['id'])
        self.assertEqual((self.state/reports.NAME).read_bytes(),before)
        current=reports.inventory(self.state,self.tasks)[0]
        self.assertEqual(current['sha256'],reports.digest(b'B: newest report\n'))
        self.assertTrue(current['acked'])
        retained=reports.load(self.state,self.tasks)['reports'][0]
        self.assertEqual(retained['read_token'],ticket['read_token'])
        self.assertEqual(reports.alerts(self.state,self.tasks),{})

    def invoke(self,*args):
        stdout,stderr=io.StringIO(),io.StringIO()
        argv=['health_invariants.py','--state',str(self.state),'--report-tasks',str(self.tasks),*args]
        with patch.object(sys,'argv',argv),redirect_stdout(stdout),redirect_stderr(stderr):rc=health.main()
        return rc,stdout.getvalue(),stderr.getvalue()

    def test_actual_health_cli_submit_read_ack_reaches_the_actual_health_consumer(self):
        self.source('fix4/ST/RESULT.txt','private complete report\n')
        rc,out,_=self.invoke('--reports','submit','--report-task','ST','--report-path','fix4/ST/RESULT.txt','--report-generation','run-2')
        self.assertEqual(rc,0);row=json.loads(out)
        self.assertIn('unread-results',health.results_alerts(self.tasks,self.state/'legacy-seen'))
        rc,out,err=self.invoke('--reports','read','--report-id',row['id'])
        self.assertEqual(rc,0);self.assertEqual(out,'private complete report\n');ticket=json.loads(err)
        rc,_,_=self.invoke('--reports','ack','--report-id',row['id'],'--report-token',ticket['read_token'])
        self.assertEqual(rc,0);self.assertEqual(health.results_alerts(self.tasks,self.state/'legacy-seen'),{})

    def test_cli_missing_fields_or_ack_latest_without_read_is_refused(self):
        self.source('gaps/M/result.md');row=self.submit()
        self.assertEqual(self.invoke('--reports','ack','--report-id',row['id'])[0],2)
        self.assertEqual(self.invoke('--reports','submit','--report-task','M')[0],2)
        self.assertFalse(reports.inventory(self.state,self.tasks)[0]['acked'])
        self.assertNotIn('read_token',reports.inventory(self.state,self.tasks)[0])
        self.assertNotIn('read_token',self.submit())

    def test_report_arguments_never_fall_through_to_other_health_actions(self):
        with patch.object(health,'check',side_effect=AssertionError('report flags must not run health')):
            with self.assertRaises(SystemExit) as caught:self.invoke('--report-task','M')
            self.assertEqual(caught.exception.code,2)
        self.assertEqual(self.invoke('--reports','list','--report-id','0'*64)[0],2)


if __name__=='__main__':unittest.main()
