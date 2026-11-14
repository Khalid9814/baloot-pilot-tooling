import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from common import ClosedError, action, dedupe, lock
from conductor import (check_overlap, cycle, load_config, merge_metrics, overlap_command,
                       supervise_report, task_text)
from dispatcher import dispatch
from github_io import GitHub

NOW = '2026-10-31T11:00:00Z'
FIX = Path(__file__).parent/'fixtures'


class FakeGitHub:
    def __init__(self):
        self.writes, self.reads = [], 0
        self.pr = json.loads((FIX/'pr.json').read_text())
        self.pr['comments'].pop()  # Claude PASS, missing bot -> permitted request.
        self.error = None
        self.confirm_error = False
        self.post_error = False

    def collect(self):
        self.reads += 1
        if self.error:
            raise ClosedError(self.error)
        return {'open_prs':[copy.deepcopy(self.pr)], 'merged':[], 'all_prs':[self.pr], 'pins':{'gate':15368}, 'quota':{'remaining':1000}}

    def confirm_head(self, *args):
        if self.confirm_error:
            raise ClosedError('GitHub API/head read error')

    def request_review(self, number, head, retry):
        self.writes.append((number,head,retry))
        if self.post_error:
            raise ClosedError('GitHub API POST ambiguous failure')


class CycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.directory = Path(self.tmp.name)/'conductor'; self.directory.mkdir()
        self.tasks = Path(self.tmp.name)/'tasks'; self.tasks.mkdir()
        self.config = load_config(ROOT)
        self.config['paths']['tasks'] = str(self.tasks)
        self.config['safety']['queue_lock'] = str(self.tasks/'feeder.queue.lock')
        self.config['plans'] = [{'file':'plan.md','optional':False}]
        (self.directory/'playbook.yaml').write_text(yaml.safe_dump(self.config))
        (self.directory/'backlog.overrides.json').write_text(json.dumps({'version': 1, 'rows': {}}))
        (self.tasks/'plan.md').write_text('| ID | title | paths touched | machine | model tier | review risk | depends-on | owner-decision-needed |\n|---|---|---|---|---|---|---|---|\n| T-2 | Item | `apps/api/a.ts` | khalidWorks | sol | high | — | N |\n')
        (self.directory/'templates').mkdir()
        (self.directory/'templates/opener-or-impl.md').write_text((ROOT/'templates/opener-or-impl.md').read_text())
        (self.tasks/'feeder.queue').write_text('')
        self.api = FakeGitHub()
        self.inventory = {'running':{}, 'free':{'khalidWorks':6,'sknana':0},'active':{'khalidWorks':[],'sknana':[]},'queues':{'khalidWorks':[],'sknana':[]},'remote_fresh':False}

    def tearDown(self):
        self.tmp.cleanup()

    def run_cycle(self, **kwargs):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = cycle(self.directory, github=self.api, now=NOW, inventory_fn=lambda *_:copy.deepcopy(self.inventory),
                         checker=kwargs.pop('checker',lambda *_:''), signals_fn=lambda *a,**k:[], **kwargs)
        return code, output.getvalue()

    def assert_no_launch(self):
        self.assertEqual((self.tasks/'feeder.queue').read_text(), '')
        self.assertFalse((self.tasks/'conductor-t-2.md').exists())

    def test_legacy_overlap_command_includes_aliases_and_generated_task_name(self):
        command = overlap_command(self.config, dict(id='A-SS', aliases=['SEC04-SS'],
                                                    paths=['apps/api/src/a-ss.ts']))
        self_tasks = [command[index + 1] for index, value in enumerate(command[:-1])
                      if value == '--self-task']
        self.assertEqual(self_tasks, ['A-SS', 'SEC04-SS', 'conductor-a-ss'])

    def test_dry_run_no_side_effects(self):
        code, report = self.run_cycle(dry=True)
        self.assertEqual(code,0)
        self.assertIn('LATER:',report)
        self.assertIn('bot=1',report)
        self.assertNotIn('WOULD queue T-2',report)
        self.assertNotIn('WOULD request Codex',report)
        self.assert_no_launch()
        self.assertEqual(self.api.writes,[])
        self.assertFalse((self.directory/'state.json').exists())
        self.assertFalse((self.directory/'dispositions.json').exists())

    def test_pause_no_reads_or_actions(self):
        (self.directory/'PAUSE').touch()
        code, report = self.run_cycle()
        self.assertEqual(code,0)
        self.assertIn('PAUSE: actions stopped',report)
        self.assertEqual(self.api.reads,0)
        self.assertEqual(self.api.writes,[])
        self.assert_no_launch()

    def test_api_error_fail_closed(self):
        self.api.error = 'GitHub fixture API outage'
        code, report = self.run_cycle()
        self.assertEqual(code,2)
        self.assertIn('FAIL CLOSED',report)
        self.assertEqual(self.api.writes,[])
        self.assert_no_launch()

    def test_error_after_planning_before_writes_fail_closed(self):
        self.api.confirm_error = True
        code, _ = self.run_cycle()
        self.assertEqual(code,2)
        self.assertEqual(self.api.writes,[])
        self.assert_no_launch()

    def test_overlap_api_error_cancels_bot_request_too(self):
        def broken(*_):
            raise ClosedError('overlapcheck exit 2/API error')
        code, _ = self.run_cycle(checker=broken)
        self.assertEqual(code,2)
        self.assertEqual(self.api.writes,[])
        self.assert_no_launch()

    def test_post_error_persists_intent_but_never_launches(self):
        self.api.post_error = True
        code, _ = self.run_cycle()
        self.assertEqual(code,2)
        self.assert_no_launch()
        state = json.loads((self.directory/'state.json').read_text())
        self.assertEqual(state['bot_requests']['42:'+'a'*40]['outcome'],'intent')
        self.assertEqual(state['bot_requests']['42:'+'a'*40]['count'],1)

    def test_real_cycle_queue_template_model_and_no_duplicates(self):
        code, _ = self.run_cycle()
        self.assertEqual(code,0)
        path = self.tasks/'conductor-t-2.md'
        self.assertTrue(path.read_text().startswith('MODEL: sol\n'))
        self.assertIn('ALREADY_IMPLEMENTED_CHECK',path.read_text())
        self.assertIn('Do not request review',path.read_text())
        self.assertEqual((self.tasks/'feeder.queue').read_text(), 'conductor-t-2\n')
        self.assertEqual(len(self.api.writes),1)
        self.run_cycle()
        self.assertEqual((self.tasks/'feeder.queue').read_text(), 'conductor-t-2\n')
        self.assertEqual(len(self.api.writes),1)

    def test_capacity_changed_after_planning_no_actions(self):
        calls = []
        def checker(*_):
            self.inventory['free']['khalidWorks'] = 0
            return ''
        code, _ = self.run_cycle(checker=checker)
        self.assertEqual(code,2)
        self.assertEqual(self.api.writes,[])
        self.assert_no_launch()

    def test_lock_excludes_double_cycle(self):
        with lock(self.directory/'cycle.lock'):
            with self.assertRaises(ClosedError):
                self.run_cycle()
        self.assert_no_launch()

    def test_dispatch_pause_blocks_existing_queue(self):
        (self.directory/'PAUSE').touch()
        (self.tasks/'feeder.queue').write_text('existing\n')
        calls=[]
        self.assertEqual(dispatch(self.directory,runner=lambda *a,**k:calls.append(a)), 'PAUSED')
        self.assertEqual(calls,[])
        self.assertEqual((self.tasks/'feeder.queue').read_text(),'existing\n')

    def test_dispatch_holds_after_api_failure(self):
        (self.directory/'state.json').write_text(json.dumps({'last_mode':'FAIL CLOSED'}))
        calls=[]
        self.assertIn('HELD',dispatch(self.directory,runner=lambda *a,**k:calls.append(a)))
        self.assertEqual(calls,[])

    def test_supervise_keeps_delta_lines_and_action_block(self):
        self.run_cycle()
        for _ in range(2):
            output=io.StringIO()
            with contextlib.redirect_stdout(output):
                supervise_report(self.directory)
            self.assertRegex(output.getvalue(),r'CHANGES:|NO CHANGE')
            self.assertIn('ACTIONS:',output.getvalue())
            self.assertIn('OWNER:',output.getvalue())

    def test_roadmap_runs_only_after_successful_live_output_and_cannot_abort_cycle(self):
        calls = []
        def refresh(directory, **kwargs):
            self.assertTrue((directory/'ACTIONS.md').exists())
            self.assertEqual(json.loads((directory/'state.json').read_text())['last_mode'], 'LIVE')
            self.assertEqual(kwargs['statuses']['42']['head'], kwargs['snapshot']['open_prs'][0]['head']['sha'])
            calls.append(kwargs)
            raise ClosedError('fixture publication outage')
        code, report = self.run_cycle(roadmap_fn=refresh)
        self.assertEqual(code, 0)
        self.assertIn('ROADMAP-LIVE: FAIL CLOSED', report)
        self.assertEqual(len(calls), 1)
        self.run_cycle(dry=True, roadmap_fn=refresh)
        self.api.error = 'fixture observation unavailable'
        self.run_cycle(roadmap_fn=refresh)
        (self.directory/'PAUSE').touch()
        self.run_cycle(roadmap_fn=refresh)
        self.assertEqual(len(calls), 1)


class PrimitiveTests(unittest.TestCase):
    def test_riyadh_day_clock_hour_and_rolling_hour(self):
        merged = [{'merged_at':value} for value in ('2026-10-30T22:00:00Z','2026-10-30T20:59:00Z','2026-10-31T00:10:00Z','2026-10-30T23:45:00Z')]
        metrics = merge_metrics({'merged':merged},load_config(ROOT),'2026-10-31T00:30:00Z')
        self.assertEqual((metrics['today'],metrics['hour'],metrics['rolling_hour'],metrics['target']),(3,1,2,5))

    def test_dedupe_stable_age_and_changed_item_newest(self):
        first=action('a','what','why','next',at='2026-10-31T08:00:00Z')
        rows, history=dedupe([first,copy.deepcopy(first)])
        self.assertEqual(len(rows),1)
        repeat=action('a','what','why','next',at=NOW)
        rows,_=dedupe([repeat],{'action_history':history})
        self.assertEqual(rows[0]['at'],'2026-10-31T08:00:00Z')

    def test_graphql_partial_data_errors_fail_closed(self):
        config=load_config(ROOT)
        api=GitHub(config)
        class Response:
            returncode=0
            stdout=(FIX/'api-error.json').read_text()
        with patch('github_io.subprocess.run',return_value=Response()):
            with self.assertRaises(ClosedError):
                api._run(['graphql'],'fixture')

    def test_only_review_comment_write_shape_and_footer(self):
        api=GitHub(load_config(ROOT)); calls=[]
        api._run=lambda *args: calls.append(args)
        api.request_review(42,'a'*40,0)
        args,_,payload=calls[0]
        self.assertEqual(args[:3],['--method','POST','repos/Khalid9814/baloot-platform/issues/42/comments'])
        body=json.loads(payload)['body']
        self.assertTrue(body.startswith('@codex review — exact head ' + 'a'*40))
        self.assertIn('_Generated by [Claude Code](https://claude.ai/code)_',body)

    def test_overlap_exit_2_3_and_clear(self):
        config=load_config(ROOT)
        row=json.loads((FIX/'selection.json').read_text())['row']
        class Response:
            returncode=2; stdout=''; stderr='sensitive output never printed'
        with patch('conductor.subprocess.run',return_value=Response()):
            with self.assertRaises(ClosedError):check_overlap(config,row)
            Response.returncode=3
            self.assertIn('exit 3',check_overlap(config,row))
            Response.returncode=0; Response.stdout='RESULT: CLEAR (open PRs + recent packets checked)\n'
            self.assertEqual(check_overlap(config,row),'')


if __name__=='__main__':
    unittest.main()
