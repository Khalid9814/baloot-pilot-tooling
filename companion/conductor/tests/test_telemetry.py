import contextlib
import io
import json
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from common import ClosedError, action, dedupe, safe, stamp
from conductor import load_config, owner_actions, render
from telemetry import legacy_signals, result_signals, slots
from plan_observe import running_scopes

NOW='2026-10-31T11:00:00Z'


class FakeProcess:
    def __init__(self, pid, argv, started, parent=None):
        self.pid=pid; self.argv=argv; self.started=started; self.parent_process=parent
    def cmdline(self):return self.argv
    def create_time(self):return self.started
    def parent(self):return self.parent_process


class FakePsutilError(Exception):pass
class FakeAccessDenied(FakePsutilError):pass
class FakeNoSuchProcess(FakePsutilError):pass


class FakePsutil:
    Error=FakePsutilError
    AccessDenied=FakeAccessDenied
    NoSuchProcess=FakeNoSuchProcess
    def __init__(self,processes,fresh_processes=None):
        self.processes=processes
        self.fresh_processes=fresh_processes or {}
    def process_iter(self):return iter(self.processes)
    def Process(self,pid):
        if pid in self.fresh_processes:return self.fresh_processes[pid]
        return next(process for process in self.processes if process.pid==pid)


class TelemetryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.config=load_config(ROOT); self.config['paths']['tasks']=str(self.root)

    def tearDown(self):self.tmp.cleanup()

    def test_capacity_running_and_pending_and_stale_heartbeat(self):
        (self.root/'feeder.queue').write_text('queued\n')
        (self.root/'sknana.queue').write_text('remote-pending\n')
        (self.root/'sknana.heartbeat').write_text('RUNNING: none\n')
        os.utime(self.root/'sknana.heartbeat',(stamp(NOW).timestamp(),)*2)
        root=FakeProcess(123,['node','/bin/codex','exec','-o','/home/khalid/work/codex-tasks/active-last.md'],stamp(NOW).timestamp()-600)
        child=FakeProcess(124,['/bin/codex','exec','review'],stamp(NOW).timestamp()-20,root)
        psutil=FakePsutil([root,child])
        with patch.dict('sys.modules',{'psutil':psutil}):
            inventory=slots(self.config,NOW)
            self.assertEqual(inventory['free'],{'khalidWorks':2,'sknana':3})
            self.assertEqual(inventory['running'],{'active':{'pid':123,'minutes':10}})
            os.utime(self.root/'sknana.heartbeat',(stamp(NOW).timestamp()-301,)*2)
            self.assertEqual(slots(self.config,NOW)['free']['sknana'],0)

    def test_orphan_codex_exec_stays_fail_closed_pid_name(self):
        orphan=FakeProcess(202,['/bin/codex','exec','review'],stamp(NOW).timestamp()-5)
        with patch.dict('sys.modules',{'psutil':FakePsutil([orphan])}):
            inventory=slots(self.config,NOW)
        self.assertIn('pid-202',inventory['running'])
        with self.assertRaisesRegex(ClosedError,'running task pid-202: scope unavailable'):
            running_scopes(self.config,inventory)

    def test_recycled_parent_pid_does_not_attribute_child(self):
        stale_task=FakeProcess(101,['/bin/codex','exec','-o','/home/khalid/work/codex-tasks/task-last.md'],100.0)
        recycled=FakeProcess(101,['/usr/bin/python3','unrelated'],200.0)
        child=FakeProcess(202,['/bin/codex','exec','review'],300.0,stale_task)
        with patch.dict('sys.modules',{'psutil':FakePsutil([recycled,child],{101:recycled})}):
            inventory=slots(self.config,NOW)
        self.assertIn('pid-202',inventory['running'])
        self.assertNotIn('task',inventory['running'])
        with self.assertRaisesRegex(ClosedError,'running task pid-202: scope unavailable'):
            running_scopes(self.config,inventory)

    def test_candidate_pid_recycled_after_enumeration_is_not_attributed(self):
        argv=['/bin/codex','exec','-o','/home/khalid/work/codex-tasks/task-last.md']
        process=FakeProcess(303,argv,100.0)
        recycled=FakeProcess(303,['/usr/bin/python3','unrelated'],200.0)
        with patch.dict('sys.modules',{'psutil':FakePsutil([process],{303:recycled})}):
            inventory=slots(self.config,NOW)
        self.assertIn('pid-303',inventory['running'])
        self.assertNotIn('task',inventory['running'])
        with self.assertRaisesRegex(ClosedError,'running task pid-303: scope unavailable'):
            running_scopes(self.config,inventory)

    def test_concurrent_inventory_calls_do_not_double_count_child(self):
        root=FakeProcess(123,['node','/bin/codex','exec','-o','/home/khalid/work/codex-tasks/active-last.md'],stamp(NOW).timestamp()-600)
        child=FakeProcess(124,['/bin/codex','exec','review'],stamp(NOW).timestamp()-20,root)
        with patch.dict('sys.modules',{'psutil':FakePsutil([root,child])}):
            with ThreadPoolExecutor(max_workers=2) as pool:
                inventories=list(pool.map(lambda _:slots(self.config,NOW),range(2)))
        self.assertEqual([row['running'] for row in inventories],[
            {'active':{'pid':123,'minutes':10}}, {'active':{'pid':123,'minutes':10}}])

    def test_unreadable_process_inventory_fails_closed(self):
        process=FakeProcess(303,['/bin/codex','exec','review'],stamp(NOW).timestamp()-5)
        process.cmdline=lambda: (_ for _ in ()).throw(FakeAccessDenied())
        with patch.dict('sys.modules',{'psutil':FakePsutil([process])}):
            with self.assertRaisesRegex(ClosedError,'local process inventory incomplete'):
                slots(self.config,NOW)

    def test_compact_scope_and_decision_and_merged_results(self):
        header='NEEDS-CLAUDE: question\nSTATE: SCOPE_REQUEST\nHEAD: -   PR: -   DRAFT: -\nFINDINGS: -\nGATE: not run\nDECISION_NEEDED: none\nSCOPE: requested: apps/api/a.ts\n'
        path=self.root/'scope-result.md'; path.write_text(header)
        os.utime(path,(stamp(NOW).timestamp(),)*2)
        result=result_signals(self.config,{'running':{}},{'open_prs':[]},NOW)
        self.assertEqual(result[0]['kind'],'claude')
        path.write_text(header.replace('DECISION_NEEDED: none','DECISION_NEEDED: choose the rule'))
        os.utime(path,(stamp(NOW).timestamp(),)*2)
        result=result_signals(self.config,{'running':{}},{'open_prs':[]},NOW)
        self.assertEqual(result[0]['kind'],'decision')
        path.write_text(header.replace('NEEDS-CLAUDE: question','NEEDS-CLAUDE: https://github.com/Khalid9814/baloot-platform/pull/9'))
        os.utime(path,(stamp(NOW).timestamp(),)*2)
        self.assertEqual(result_signals(self.config,{'running':{}},{'open_prs':[]},NOW),[])

    def test_silent_exit_accepts_fresh_nonempty_last_or_result(self):
        (self.root/'feeder.log').write_text('2026-10-31T10:00:00Z task started 123 (1/6)\n')
        (self.root/'task-last.md').write_text('exited')
        os.utime(self.root/'task-last.md',(stamp(NOW).timestamp()-7200,)*2)
        actions=result_signals(self.config,{'running':{}},{'open_prs':[]},NOW)
        self.assertEqual(actions[0]['id'],'silent-task')
        os.utime(self.root/'task-last.md',(stamp(NOW).timestamp(),)*2)
        self.assertEqual(result_signals(self.config,{'running':{}},{'open_prs':[]},NOW),[])
        (self.root/'task-last.md').write_text('')
        self.assertEqual(result_signals(self.config,{'running':{}},{'open_prs':[]},NOW)[0]['id'],'silent-task')
        path=self.root/'task-result.md'; path.write_text('completed')
        os.utime(path,(stamp(NOW).timestamp(),)*2)
        self.assertEqual(result_signals(self.config,{'running':{}},{'open_prs':[]},NOW),[])

    def test_watchdog_wrap_loop_long_tokens_and_dry_state(self):
        watchdog=SimpleNamespace(check=lambda:['ALERT LOOP task: repeating: token=do-not-print', 'ALERT LONG task: 160m running', 'ALERT TOKENS task: 3100k tokens used'])
        idle=SimpleNamespace()
        with patch('telemetry.importlib.import_module',side_effect=[watchdog,idle]):
            rows=legacy_signals(self.config,self.root,dry=True)
        self.assertEqual(len(rows),3)
        self.assertNotIn('do-not-print',json.dumps(rows))
        self.assertEqual(watchdog.TOKEN_LIMIT,self.config['detection']['token_limit'])
        self.assertFalse((self.root/'watchdog.state.json').exists())

    def test_secrets_redacted(self):
        self.assertNotIn('super-secret',safe('token=super-secret postgres://user:pass@host/db'))
        self.assertNotIn('user:pass',safe('postgres://user:pass@host/db'))

    def test_quota_requires_runtime_error_not_transcript_mention(self):
        log=self.root/'task-run.log'
        log.write_text('owner_only: quota_exhaustion\ncode: quota exhausted\n')
        inventory={'running':{'task':{'pid':123}}}
        self.assertEqual(result_signals(self.config,inventory,{'open_prs':[]},NOW),[])
        log.write_text("ERROR: You've hit your usage limit.\n")
        rows=result_signals(self.config,inventory,{'open_prs':[]},NOW)
        self.assertEqual(rows[0]['kind'],'quota_exhaustion')

    def test_packet_agreement_is_claude_not_owner_decision(self):
        path=self.root/'packet-result.md'
        path.write_text('NEEDS-CLAUDE: scope\nSTATE: BLOCKED\nHEAD: -   PR: -\nDECISION_NEEDED: Claude agreement on the packet\nSCOPE: unchanged\n')
        os.utime(path,(stamp(NOW).timestamp(),)*2)
        rows=result_signals(self.config,{'running':{}},{'open_prs':[]},NOW)
        self.assertEqual(rows[0]['kind'],'claude')

    def test_legacy_and_native_alerts_share_dedupe_ids(self):
        watchdog=SimpleNamespace(check=lambda:['ALERT SILENT-EXIT task: no result','ALERT SKNANA-LINK: stale'])
        with patch('telemetry.importlib.import_module',side_effect=[watchdog,SimpleNamespace()]):
            rows=legacy_signals(self.config,self.root,dry=True)
        rows += [action('silent-task','native','why','next'),action('sknana-heartbeat','native','why','next')]
        self.assertEqual(len(dedupe(rows)[0]),2)

    def test_arabic_owner_prompt_groups_same_decision(self):
        rows=[{'id':ident,'owner_decision':'','status':'OWNER-DECISION','scope':'Question: source?','title':'item'} for ident in ['LR-018','LR-215']]
        actions=owner_actions(rows,self.config)
        self.assertEqual(len(actions),1)
        self.assertIn('LR-018, LR-215',actions[0]['what'])
        self.assertIn('هل تعتمد',actions[0]['next'])


if __name__=='__main__':unittest.main()
