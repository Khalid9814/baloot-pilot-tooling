"""Round 3 regressions at actual writer, checker, collector and delivery boundaries."""
import copy; from sup.checks.baloot_source import read_baloot
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
from plan_evidence import Provider
from plan_records import sha
from merge_slot import review_reference, review_pass
from owner_requests import Requests,publish_question,deliver_questions
from health_invariants import plan_alerts
from sup.tests.test_enforce_0d import row
from sup.tests.owner_delivery_fixture import success_receipt
from sup.tests.test_enforce_fix1_evidence import comment,H,STAMP
from sup.tests import test_enforce_fix1_runtime as runtime


def module(name):
    spec=importlib.util.spec_from_file_location(name.replace('-','_'),SUP/(name+'.py'))
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m


class CommentURLs(unittest.TestCase):
    def test_real_pr_comment_coordinates_and_both_link_forms(self):
        # Real #1725 comment coordinates recorded in Claude's 39de1d6 review.
        # Body, clock and account are synthetic; PR-comment shape preserves pull/issue distinction.
        payload=dict(comment(),id=6800963408,
            url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/comments/6800963408',
            html_url='https://github.com/Khalid9814/baloot-platform/pull/1725#issuecomment-6800963408',
            issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1725',
            node_id='synthetic-node',author_association='OWNER',reactions={'total_count':0})
        for kind in ('pull','issues'):
            with self.subTest(kind=kind):
                c=dict(payload,html_url=payload['html_url'].replace('/pull/',f'/{kind}/'))
                url,cid,stamp=review_reference(c,1725)
                from sup.tests import review_fixture
                tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);state=Path(tmp.name)
                api=review_fixture.install(state,c,1725,H)
                self.assertTrue(review_pass(state,1725,H,[c],f'1725 {H} pid {url} {cid} {stamp}',api=api))
                p=Provider.__new__(Provider);p.api=lambda _:c
                self.assertEqual(p.read(url),c['body'].encode())
                c['body']=json.dumps(dict(head=H,model='Claude',verdict='PASS'))
                ref=dict(published_url=url,published_sha256=sha(c['body'].encode()),comment_id=cid,updated_at=stamp)
                self.assertEqual(p.published(ref)['head'],H)
                for field,value in [('issue_url',payload['issue_url'].replace('1725','1726')),
                                    ('html_url',url.replace('1725','1726'))]:
                    good=c[field];c[field]=value
                    with self.assertRaises(ValueError):p.published(ref)
                    c[field]=good
                with self.assertRaises(ValueError):review_reference(c,1726)


class DurableDelivery(unittest.TestCase):
    def setUp(self):
        # F148: each retry validates fresh readiness before dispatch.
        collect=patch('merge_slot.collect',return_value=[row(7,owner_merge=True)])
        collect.start();self.addCleanup(collect.stop)

    def test_failure_timeout_backoff_alert_and_independent_recovery(self):
        for error in (subprocess.CalledProcessError(1,['wake']),subprocess.TimeoutExpired(['wake'],30)):
            with self.subTest(error=type(error).__name__),tempfile.TemporaryDirectory() as d:
                state=Path(d)/'state';q=Requests(state,1000);r=row(7,owner_merge=True)
                outbox=Path(d)/'outbox';marker=Path(d)/'asked'
                with patch('owner_requests.time.time',return_value=1000),patch('owner_requests.subprocess.run',side_effect=error) as wake:
                    q.reserve(r,'MERGE-APPROVAL',[r],publish=lambda _:publish_question(
                        outbox,'exact head question','key',['wake'],marker,state=state))
                    self.assertEqual(wake.call_count,1)
                    self.assertEqual(deliver_questions(state,1059),0)
                    self.assertEqual(wake.call_count,1)
                    self.assertEqual(deliver_questions(state,1060),1)
                    self.assertEqual(deliver_questions(state,1180),1)
                self.assertEqual(plan_alerts(state,Path(d)/'missing')['enforcement-question-delivery'][0],'CRIT')
                self.assertEqual(q.load()['active']['delivery']['attempts'],3)
                with patch('owner_requests.subprocess.run',side_effect=success_receipt) as wake:
                    if isinstance(error,subprocess.TimeoutExpired):
                        # A timed-out enqueue can still complete. Reconcile its
                        # missing terminal receipt before the next bounded retry.
                        self.assertEqual(deliver_questions(state,1420),1)
                        wake.assert_not_called()
                        retry=q.load()['active']['delivery']['next_retry']
                        self.assertEqual(deliver_questions(state,retry),0)
                    else:self.assertEqual(deliver_questions(state,1420),0)
                    self.assertEqual(wake.call_count,1)
                self.assertTrue(q.load()['active']['delivery']['woken'])
                self.assertTrue(marker.exists());self.assertEqual(outbox.read_text().count('exact head question'),1)
                self.assertFalse((state/'enforcement-question-alert.json').exists())
                self.assertEqual(q.decision([r])['pause'],'MERGE-APPROVAL')

    def test_crash_before_outbox_and_retired_request_never_woken(self):
        with tempfile.TemporaryDirectory() as d:
            q=Requests(Path(d)/'state',1000);r=row(7,owner_merge=True)
            with patch('owner_requests._deliver',side_effect=SystemExit),patch('owner_requests.time.time',return_value=1000):
                with self.assertRaises(SystemExit):
                    q.reserve(r,'MERGE-APPROVAL',[r],publish=lambda _:publish_question(
                        Path(d)/'outbox','question','key',['wake'],state=q.root))
            self.assertIn('delivery',q.load()['active'])
            with patch('owner_requests.subprocess.run') as wake:
                self.assertEqual(deliver_questions(q.root,1001),0);wake.assert_called_once()
                q.decision([dict(r,head='b'*40)])
                self.assertEqual(deliver_questions(q.root,1002),0);self.assertEqual(wake.call_count,1)

    def test_unpublished_outbox_failure_is_retried_and_expiry_cancels_delivery(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d)/'state';q=Requests(state,1000);r=row(7,owner_merge=True)
            outbox=Path(d)/'missing/outbox'
            with patch('owner_requests.time.time',return_value=1000):
                q.reserve(r,'MERGE-APPROVAL',[r],publish=lambda _:publish_question(
                    outbox,'question','key',['wake'],state=state))
            self.assertFalse(outbox.exists());self.assertIn('delivery',q.load()['active'])
            outbox.parent.mkdir()
            with patch('owner_requests.subprocess.run') as wake:
                self.assertEqual(deliver_questions(state,1060),0);wake.assert_called_once()
            self.assertEqual(outbox.read_text().count('question'),1)
            data=q.load();data['active']['delivery']['woken']=False;q.save(data)
            with patch('owner_requests.subprocess.run') as wake:
                self.assertEqual(deliver_questions(state,1000+12*3600),0);wake.assert_not_called()
            # F159 validates receipt timestamps against the reader's clock.
            self.assertIsNone(Requests(state,1000+12*3600).load()['active'])

    def test_watchdog_retry_is_independent_and_precedes_collectors(self):
        text=(SUP.parent/'watchdog.sh').read_text()
        self.assertLess(text.index('request-delivery.py'),text.index('owner-ask.py'))
        # F226: submit bounds and isolates every independent service.
        submit=text[text.index('submit() {'):text.index('submit delivery')]
        self.assertIn('TimeoutStartSec=$budget',submit)
        # A failed collector must not prevent subsequent independent submissions;
        # selftest failure is now retained rather than discarded with || true.
        calls=text[text.index('submit delivery'):text.rindex('exit 0')]
        with tempfile.TemporaryDirectory() as d:
            import subprocess
            script='''A="$1"
timeout() { shift 3; "$@"; }
systemd-run() { printf '%s\\n' "$*" >> "$A/calls"; case "$*" in *owner-ask.py*) return 9;; esac; }
'''+submit+calls+'\nexit 0\n'
            result=subprocess.run(['bash','-c',script,'_',d],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            observed=(Path(d)/'calls').read_text()
            self.assertLess(observed.index('request-delivery.py'),observed.index('owner-ask.py'))
            self.assertLess(observed.index('owner-ask.py'),observed.index('github-ask.sh'))
            self.assertIn('watchdog.sh --selftest',observed)


class CollectorMigration(unittest.TestCase):
    def test_actual_collector_remarks_legacy_including_slot_before_done_shortcuts(self):
        text=(SUP/'cloud_review/dispatch.sh').read_text()
        # G111: migration also requires current bot/thread readiness.
        # F110/F116: current input/done guard and serialized application seams.
        start=text.index('  # Re-fetch and re-mark');end=text.index('  if [ -e "$AR/done/',start)
        block=text[start:end]
        for slot in ('7','8'):
            with self.subTest(slot=slot),tempfile.TemporaryDirectory() as d:
                root=Path(d);(root/'sup').mkdir()
                (root/'sup/review.sh').write_text('echo "$*" >> "$REMARK_CALLS"\n[ "$2" = --mark ]\n')
                (root/'sup-reviewed').write_text(f'7 {H} pid\n')
                script='A="$1"; S="$1"; n=7; h='+H+'; slot='+slot+'; log() { :; }; review_pass_ready() { return 0; }; review_claim() { return 0; }; review_release() { :; }; for once in 1; do\n'+block+'\necho BAD; done'
                p=subprocess.run(['bash','-c',script,'_',d],env=dict(os.environ,REMARK_CALLS=d+'/calls'),capture_output=True,text=True)
                self.assertEqual(p.returncode,0,p.stderr);self.assertNotIn('BAD',p.stdout)
                self.assertEqual((root/'calls').read_text().splitlines(),['7 --check','7 --mark'])

    def test_one_shot_marks_only_open_current_pass_and_reports_failures(self):
        m=module('review-migrate');prs=[dict(number=n,head=dict(sha=H)) for n in (7,8,9)]
        def pages(path):
            if path.startswith('pulls?'):return prs
            if '/7/' in path:return [comment()]
            if '/8/' in path:return [dict(comment(),body='Claude review PASS at head '+'b'*40)]
            return [dict(comment(),body='Claude review CHANGES REQUESTED at head '+H,
                html_url=comment()['html_url'].replace('/7#','/9#'),issue_url=comment()['issue_url'].replace('/7','/9'))]
        with patch.object(m,'pages',side_effect=pages),patch.object(m,'threads_resolved',return_value=True),patch.object(m.subprocess,'run') as run:
            run.return_value.returncode=0
            self.assertEqual(m.migrate('/fixture/state','/fixture/repo'),0)
            self.assertEqual(run.call_count,1);self.assertEqual(run.call_args.args[0][-2:],['7','--mark'])
            self.assertEqual(run.call_args.kwargs['env']['REVIEW_STATE'],'/fixture/state')
            run.return_value.returncode=1;self.assertEqual(m.migrate('/fixture/state','/fixture/repo'),1)


class WriterE2E(unittest.TestCase):
    def setUp(self):
        class Flow(runtime.RuntimeMerge):
            def publish(f):
                person=lambda agent,instance:dict(agent=agent,model=agent+'-fixture',instance=instance)
                base='https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-'
                value=dict(pr=7,head=f.head,slice_id='S',objective='S',finding_sha256='c'*64,
                    author=person('Codex','author'),author_assessment=dict(complete=True),decisions=[])
                for cid,agent in [(1,'Claude'),(2,'Codex')]:
                    raw=f.publish_comment(dict(head=f.head,verdict='PASS',model=agent),base+str(cid))
                    value['decisions'].append(f.reference(base+str(cid),raw,model=agent))
                raw=f.publish_comment(dict(head=f.head,slice_id='S',objective='S',sha256='c'*64,outcome='PASS',
                    reviewer=person('Claude','reviewer')),base+'3')
                value['independent_review']=f.reference(base+'3',raw)
                raw=f.publish_comment(dict(scope=['a.txt'],assents=['Claude: agree','Codex: agree']),base+'5')
                value['agreement']=dict(url=base+'5',sha256=sha(raw))
                for c in f.comments.values():
                    c['issue_url']='https://api.github.com/repos/Khalid9814/baloot-platform/issues/7'
                    c['created_at']=STAMP
                f.pr['body']='(S)\nMERGE_ASSESSMENT: '+json.dumps(value)+'\n'
                f.data['comments']=f.comments
                from sup.tests import ci_fixture
                ci=ci_fixture.install(f.state,f.head,context='CI (pull_request) / quality')
                f.data['ci_meta']=json.loads(ci.strip().split('\t')[4])
                (f.root/'data.json').write_text(json.dumps(f.data))
                log=f.root/'gate.log';log.write_text('actual fixture local gate pass\n')
                from sup.tests.gate_manifest_fixture import write as gate_manifest
                gate_manifest(log,f.head)
                subprocess.run([sys.executable,str(SUP/'record-gate-pass.py'),'--state',str(f.state),
                    '--head',f.head,'--branch','topic','--log',str(log),'--mode','heavy'],check=True,capture_output=True)
        self.flow=Flow();self.flow.setUp();self.addCleanup(self.flow.doCleanups)

    def writer(self):
        f=self.flow
        return subprocess.run([sys.executable,str(SUP/'merge_record.py'),'--state',str(f.state),
            '--repo',str(f.repo),'--pr','7','--head',f.head],env=f.env,capture_output=True,text=True)

    def test_real_writer_to_real_completion_checker_no_fixture_merge_record(self):
        f=self.flow;self.assertNotIn('MERGE_RECORD:',f.pr['body'])
        failed=f.gate_then_fake_put();self.assertNotEqual(failed.returncode,0)
        result=self.writer();self.assertEqual(result.returncode,0,result.stderr)
        stored=json.loads((f.root/'data.json').read_text())
        self.assertIn('MERGE_RECORD:',stored['pr']['body'])
        local=f.state/'merge-records'/f'7-{f.head}.json'
        self.assertTrue(local.exists())
        receipt=json.loads((local.with_suffix('.published.json')).read_text())
        self.assertEqual(sha(local.read_bytes()),receipt['published_sha256'])
        checked=f.gate_then_fake_put();self.assertEqual(checked.returncode,0,checked.stderr)
        before=len(stored['comments']);again=self.writer();self.assertEqual(again.returncode,0,again.stderr)
        self.assertEqual(len(json.loads((f.root/'data.json').read_text())['comments']),before)
        # Editing a published decision invalidates the real checker.
        record=json.loads((f.state/'merge-records'/f'7-{f.head}.json').read_text())
        stored=json.loads((f.root/'data.json').read_text())
        stored['comments'][record['decisions'][0]['published_url']]['updated_at']='2026-11-11T00:02:00Z'
        (f.root/'data.json').write_text(json.dumps(stored));(f.root/'put').unlink()
        self.assertNotEqual(f.gate_then_fake_put().returncode,0);self.assertFalse((f.root/'put').exists())

    def test_missing_or_stale_source_refuses_before_publication(self):
        f=self.flow;stored=json.loads((f.root/'data.json').read_text());before=copy.deepcopy(stored)
        stored['comments'][next(iter(stored['comments']))]['body']=json.dumps(dict(head='b'*40,model='Claude',verdict='PASS'))
        (f.root/'data.json').write_text(json.dumps(stored))
        self.assertNotEqual(self.writer().returncode,0)
        after=json.loads((f.root/'data.json').read_text())
        self.assertEqual(after['pr']['body'],before['pr']['body']);self.assertEqual(len(after['comments']),len(before['comments']))

    def test_live_slot_order_writer_checker_guard_put_and_staging_switch(self):
        text=read_baloot(SUP.parent/'baloot.sh');gate=(SUP.parent/'mergegate.sh').read_text()
        # G005: completion is now refreshed inside the last guard, before PUT.
        guard=text.index('  python3 "$D/sup/merge_slot.py" guard')
        put=text.index('    gh api -X PUT',guard)
        self.assertLess(text.index('  merge_gate "$pr" "$hbr"'),guard)
        # audit11 b3-ledger G056: guard requests global yield on changed priority.
        self.assertIn('12|13) merge_slot_yield; exit 0',text[guard:put])
        self.assertLess(guard,put)
        import inspect,merge_slot
        final=inspect.getsource(merge_slot.final_authorization)
        self.assertIn('run(completion_command(state, pr, repo))',final)
        self.assertIn('merge_enforcement.py',inspect.getsource(merge_slot.completion_command))
        self.assertLess(gate.index('merge_record.py'),gate.index('  # 1b. Supervisor'))
        # A bare marker cannot authorize bypass of failed record publication.
        f=self.flow;start=gate.index('  # Publish both collected decisions');end=gate.index('  # A successful body edit is an asynchronous workflow trigger.',start)
        block=gate[start:end]
        for mode in (None,'staged','invalid'):
            with self.subTest(mode=mode):
                marker=f.state/'enforce-merge-record'
                if mode:marker.write_text(mode+'\n')
                else:marker.unlink(missing_ok=True)
                script='D="$1"; S="$2/state"; pr=7; GATE_SHA="$3"; log() { echo "$*"; }; gate() {\n'+block+'\necho REACHED_CHECK_WAIT; }; gate'
                result=subprocess.run(['bash','-c',script,'_',str(SUP.parent),str(f.root),f.head],env=f.env,capture_output=True,text=True)
                self.assertFalse('REACHED_CHECK_WAIT' in result.stdout,result.stderr)
                self.assertNotEqual(result.returncode,0,result.stderr)

    def test_actual_review_mark_check_and_landing_migration(self):
        f=self.flow;c=comment(f.head);f.data['head_comments']=[c]
        from sup.tests import review_fixture
        review_fixture.install(f.state,c,7,f.head,comments=[c,*f.comments.values()],metadata=f.pr,context='CI (pull_request) / quality')
        (f.root/'data.json').write_text(json.dumps(f.data))
        (f.state/'sup-reviewed').write_text(f'7 {f.head} pid\n')
        env=dict(f.env,REVIEW_STATE=str(f.state),REVIEW_REPO=str(f.repo))
        def review(mode):return subprocess.run(['bash',str(SUP/'review.sh'),'7',mode],env=env,capture_output=True,text=True)
        self.assertNotEqual(review('--check').returncode,0)
        marked=review('--mark');self.assertEqual(marked.returncode,0,marked.stderr)
        self.assertEqual(review('--check').returncode,0)
        (f.state/'sup-reviewed').write_text(f'7 {f.head} pid\n')
        migrated=subprocess.run([sys.executable,str(SUP/'review-migrate.py'),'--state',str(f.state),
            '--repo',str(f.repo)],env=f.env,capture_output=True,text=True)
        self.assertEqual(migrated.returncode,0,migrated.stderr)
        self.assertEqual(len((f.state/'sup-reviewed').read_text().split()),6)
        self.assertEqual(review('--check').returncode,0)
