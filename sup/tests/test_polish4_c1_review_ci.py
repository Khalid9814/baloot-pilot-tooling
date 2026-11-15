"""Cross-row review provenance and early owner request regressions."""
import hashlib
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
import merge_slot as slot
H='a'*40
STAMP='2026-11-12T00:00:00Z'

class ReviewCI(unittest.TestCase):
    def test_G017_publication_requires_eligible_publisher_and_owned_deployment(self):
        import review_contract as contract
        with tempfile.TemporaryDirectory() as d:
            s=Path(d); c=self.comment(); deployment=self.deployment(); self.setup(s,c,deployment)
            with patch.object(contract,'snapshot',return_value='c'*64), patch.object(contract,'required_contexts',return_value={'heavy'}):
                c['user']['login']='outsider'
                with self.assertRaises(ValueError):contract.publish(s,7,H,c,deployment)
                c['user']['login']='Khalid9814'
                bad=dict(deployment,head='b'*40)
                with self.assertRaises(ValueError):contract.publish(s,7,H,c,bad)
                contract.publish(s,7,H,c,deployment)
                self.assertTrue(contract.accepted(s,7,H,c))
                c['updated_at']='2026-11-12T00:01:00Z'
                self.assertFalse(contract.accepted(s,7,H,c))

    def record(self):
        return dict(version=1,base='b'*40,head=H,surface='Claude Code cloud session',
                    coverage=['complete diff','scope','size','required checks','CI consumer coverage','freshness','safety','governance','threads'],
                    commands=[dict(command='git diff --check',exit_code=0,result='clean')],limitations=[],findings=[],ci_execution=[dict(context='Quality / heavy',steps=['Run heavy tests'])],ci_applicability=[],task_required_contexts=[])
    def comment(self):
        return dict(id=8,html_url=f'https://github.com/{slot.REPO}/pull/7#issuecomment-8',
                    issue_url=f'https://api.github.com/repos/{slot.REPO}/issues/7',created_at=STAMP,updated_at=STAMP,
                    user=dict(login='Khalid9814'),body='REVIEW-ATTEMPT: '+'d'*32+'\nREVIEW-INPUT: '+'c'*64+'\nREVIEW-RECORD: '+json.dumps(self.record())+'\nClaude review PASS at head '+H)
    def deployment(self):
        return dict(attempt='d'*32,pr=7,head=H,base='b'*40,input_sha256='c'*64,session='session',policy_sha256='e'*64,lessons_sha256='f'*64,dispatched_at=1794441000)
    def setup(self,s,c,deployment):
        p=s.parent/('unused')
        (s/'review-deployments').mkdir()
        (s/'review-deployments'/('d'*32+'.json')).write_text(json.dumps(deployment))

    def test_G018_bare_or_incomplete_PASS_is_not_a_review(self):
        import review_contract as contract
        c=self.comment(); self.assertEqual(contract.record(c,H)['head'],H)
        for key in self.record():
            bad=self.record();del bad[key]
            body='REVIEW-RECORD: '+json.dumps(bad)+'\nClaude review PASS at head '+H
            with self.subTest(key=key),self.assertRaises(ValueError):contract.record(dict(c,body=body),H)
        with self.assertRaises(ValueError):contract.record(dict(c,body='Claude review PASS at head '+H),H)

    def test_G019_dependency_change_invalidates_mark_and_every_PASS_reuse(self):
        import review_contract as contract
        with tempfile.TemporaryDirectory() as d:
            s=Path(d);c=self.comment();dep=self.deployment();self.setup(s,c,dep)
            with patch.object(contract,'snapshot',return_value='c'*64), patch.object(contract,'required_contexts',return_value={'heavy'}):
                contract.publish(s,7,H,c,dep)
                text=f'7 {H} pid '+ ' '.join(str(x) for x in slot.review_reference(c,7))
                self.assertTrue(slot.review_pass(s,7,H,[c],text))
            with patch.object(contract,'snapshot',return_value='9'*64):
                self.assertFalse(slot.review_pass(s,7,H,[c],text))

    def test_G019_snapshot_excludes_derived_records_but_retains_task_and_policy_inputs(self):
        import review_contract as contract
        with tempfile.TemporaryDirectory() as d:
            s=Path(d);p=dict(title='fix (S)',body='TASK_CODE: S\nEXPECTED_FILES: ["src/a.py"]',head=dict(sha=H),base=dict(sha='b'*40))
            comments=[]
            def api(endpoint,pages=False):
                if endpoint=='pulls/7':return p
                if '/comments' in endpoint:return comments if endpoint.startswith('issues/7/') else []
                raise AssertionError(endpoint)
            first=contract.snapshot(s,7,api=api)
            p['body']+='\nMERGE_RECORD: https://github.com/'+slot.REPO+'/issues/7#issuecomment-9 '+'d'*64+'\n'
            comments.append(dict(id=9,body=json.dumps(dict(source_decisions=[],source_independent_review={},author_assessment={},agreement={})),updated_at=STAMP))
            self.assertEqual(contract.snapshot(s,7,api=api),first)
            p['body']+='OWNER: task must also verify src/b.py\n'
            self.assertNotEqual(contract.snapshot(s,7,api=api),first)

    def test_G019_derived_assessment_review_references_do_not_create_a_hash_loop(self):
        import review_contract as contract
        with tempfile.TemporaryDirectory() as d:
            s=Path(d);a=dict(head=H,slice_id='S',objective='S',author_assessment=dict(scope=['src/a.py'],assessment_text='Author verified server boundary'),agreement={'url':'pinned-agreement'},freeze_exception_item='OWN-EXCEPTION',decisions=[{'published_sha256':'a'*64}],independent_review={'published_sha256':'b'*64},finding_sha256='c'*64)
            p=dict(title='fix (S)',body='MERGE_ASSESSMENT: '+json.dumps(a),head=dict(sha=H),base=dict(sha='b'*40))
            def api(endpoint,pages=False):return p if endpoint=='pulls/7' else []
            first=contract.snapshot(s,7,api=api)
            a.update(decisions=[{'published_sha256':'d'*64}],independent_review={'published_sha256':'e'*64},finding_sha256='f'*64)
            p['body']='MERGE_ASSESSMENT: '+json.dumps(a)
            self.assertEqual(contract.snapshot(s,7,api=api),first)
            for field,value in [('author_assessment',dict(scope=['src/b.py'],assessment_text='Changed author validation')),('agreement',{'url':'new-agreement'}),('freeze_exception_item','OTHER-EXCEPTION')]:
                changed=copy.deepcopy(a);changed[field]=value;p['body']='MERGE_ASSESSMENT: '+json.dumps(changed)
                with self.subTest(field=field):self.assertNotEqual(contract.snapshot(s,7,api=api),first)

    def test_G019_collector_blocks_never_hide_later_supervisor_rulings(self):
        import review_contract as contract
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);comment=self.comment();dep=self.deployment();self.setup(state,comment,dep)
            with patch.object(contract,'snapshot',return_value='c'*64),patch.object(contract,'required_contexts',return_value={'heavy'}):
                contract.publish(state,7,H,comment,dep)
            p=dict(title='fix (S)',body='task packet',head=dict(sha=H),base=dict(sha='b'*40))
            def api(endpoint,pages=False):return p if endpoint=='pulls/7' else []
            for kind,block in [('guidance','## AUTOREVIEW head '+H+' job 1 cursor 0\nCollected output\n'),('evidence','# Why PR left queue\nREVIEW-PENDING: owned\nCloud reviewer, head '+H+':\nCollected output\n')]:
                path=state/f'{kind}-7.md';base=contract.snapshot(state,7,api=api)
                publication=json.loads((state/'review-publications/8.json').read_text())
                registry=state/'review-output-blocks';registry.mkdir(exist_ok=True)
                output=dict(version=1,pr=7,head=H,attempt='d'*32,kind=kind,block=block,block_sha256=hashlib.sha256(block.encode()).hexdigest(),source_id=8,source_sha256=publication['comment_sha256'])
                (registry/(kind+'.json')).write_text(json.dumps(output))
                path.write_text(block)
                self.assertEqual(contract.snapshot(state,7,api=api),base)
                path.write_text(block+'\n## SUPERVISOR RULING\nRequire server-side rejection A\n')
                with_ruling=contract.snapshot(state,7,api=api)
                self.assertNotEqual(with_ruling,base)
                path.write_text(block+'\n## SUPERVISOR RULING\nRequire server-side rejection B\n')
                self.assertNotEqual(contract.snapshot(state,7,api=api),with_ruling)
                contract.record_output(state,7,H,'d'*32,kind,block)
                path.unlink()

    def test_G023_draft_current_head_review_allows_exact_diff_question_before_CI(self):
        row=dict(github=True,owner_merge=False,state='OPEN',draft=True,up_to_date=True,review_pass=True,green=False,no_red=False)
        self.assertTrue(slot.askable(row))
        self.assertFalse(slot.ready(row))
        self.assertFalse(slot.askable(dict(row,review_pass=False)))

class CIContracts(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.state=Path(self.tmp.name)
        self.meta=dict(provider='github-actions',head=H,run_id=11,workflow_id=9,job_id=51,attempt=1,
                       started_at='2026-11-12T00:01:00Z',steps=[dict(name='Run heavy tests',status='completed',conclusion='success',started_at='2026-11-12T00:01:01Z')],failures=[],workflow_history=[])
        ref=['https://github.com/'+slot.REPO+'/pull/7#issuecomment-8',8,STAMP]
        self.contract=dict(version=1,pr=7,head=H,review_reference=ref,input_sha256='c'*64,
                           execution=[dict(context='Quality / heavy',steps=['Run heavy tests'])],applicability=[],task_required_contexts=[])
        self.publication=dict(pr=7,head=H,reference=ref,deployment=dict(input_sha256='c'*64),record=dict(ci_execution=self.contract['execution'],ci_applicability=[],task_required_contexts=[]))
        (self.state/'review-publications').mkdir()
        self.save()
    def save(self):
        (self.state/f'ci-contract-7-{H}.json').write_text(json.dumps(self.contract))
        (self.state/f'ready-head-7-{H}.json').write_text(json.dumps(dict(pr=7,head=H,ready_at=STAMP,event_id='fixture-ready-event')))
        (self.state/'review-publications/8.json').write_text(json.dumps(self.publication))
    def row(self,key='Quality / heavy',conclusion='success',meta=None):
        return key+'\tcompleted\t'+conclusion+'\turl\t'+json.dumps(meta or self.meta)+'\n'
    def green(self,text):return slot.required_green(text,['heavy'],state=self.state,head=H,pr=7)
    def test_G005_ready_producer_retains_server_transition_on_exact_head(self):
        import ci_contract as contract
        current=dict(state='open',draft=False,head=dict(sha=H))
        event=dict(headRefOid=H,isDraft=False,timelineItems=dict(nodes=[dict(id='ready-event-8',createdAt='2026-11-12T00:00:05Z')]))
        def run(argv):
            return json.dumps(dict(data=dict(repository=dict(pullRequest=event)))) if 'graphql' in argv else json.dumps(current)
        with patch.object(slot,'run',side_effect=run):
            receipt=contract.ready_transition(self.state,7,H,STAMP)
        self.assertEqual(receipt['ready_at'],'2026-11-12T00:00:05Z')
        self.assertEqual(receipt['event_id'],'ready-event-8')
        event['headRefOid']='b'*40
        with patch.object(slot,'run',side_effect=run),self.assertRaises(ValueError):
            contract.ready_transition(self.state,7,H,STAMP)

    def test_G005_existing_ready_runs_get_one_slot_owned_transition_and_still_wait_real_CI(self):
        import ci_contract as contract
        (self.state/f'ready-head-7-{H}.json').unlink()
        (self.state/'current').write_text('7 /tmp/merge-slot\n')
        target=dict(number=7,state='open',draft=False,head=dict(sha=H))
        calls=[]
        def run(argv):
            calls.append(argv)
            if argv[:3]==['gh','pr','ready']:
                target['draft']='--undo' in argv
                return ''
            if 'graphql' in argv:
                return json.dumps(dict(data=dict(repository=dict(pullRequest=dict(headRefOid=H,isDraft=False,timelineItems=dict(nodes=[dict(id='ready-new',createdAt='2026-11-12T00:00:05Z')]))))))
            if argv[0]=='bash':return self.row()
            if '/actions/runs?' in str(argv):return json.dumps(dict(total_count=20,workflow_runs=[]))
            return json.dumps(target)
        self.meta['started_at']=STAMP;self.meta['steps'][0]['started_at']=STAMP
        with patch.dict('os.environ',BALOOT2_SHADOW='0'),patch.object(slot,'run',side_effect=run),patch.object(slot,'candidate',return_value=target),\
             patch.object(slot,'pages',return_value=[]),patch.object(slot,'review_pass',return_value=True),\
             patch.object(slot,'threads_resolved',return_value=True),patch.object(slot,'git',return_value=''),\
             patch.object(contract,'timestamp',return_value=STAMP):
            with patch.object(sys,'argv',['ci_contract.py','recover-ready','--state',str(self.state),'--pr','7','--head',H,'--repo','/tmp/repo']), patch('sys.stdout',new=__import__('io').StringIO()):
                self.assertEqual(contract.main(),11)
            self.assertEqual(contract.recover_ready(self.state,7,H,'/tmp/repo'),'present')
        self.assertEqual(sum(argv[:3]==['gh','pr','ready'] for argv in calls),2)
        self.assertFalse(any('/actions/runs?' in str(argv) for argv in calls))
        self.assertFalse(self.green(self.row()))
        self.meta['started_at']='2026-11-12T00:01:00Z';self.meta['steps'][0]['started_at']='2026-11-12T00:01:01Z'
        self.assertTrue(self.green(self.row()))

    def test_G005_required_execution_must_be_post_Ready_even_partial_rerun(self):
        self.assertTrue(self.green(self.row()))
        (self.state/'required-7.txt').write_text('src/a.py\tretain owner-required assertion\n')
        self.assertTrue(self.green(self.row()))
        old=copy.deepcopy(self.meta);old['steps'][0]['started_at']='2026-11-11T00:00:00Z'
        self.assertFalse(self.green(self.row(meta=old)))
        wrapper=copy.deepcopy(self.meta);wrapper['steps'][0]['conclusion']='skipped'
        self.assertFalse(self.green(self.row(meta=wrapper)))
        partial=copy.deepcopy(self.meta);partial['observed_attempt']=2
        self.assertTrue(self.green(self.row(meta=partial)))
    def test_G006_success_supersedes_only_exact_diagnosed_authorized_failure(self):
        failure=dict(run_id=11,workflow_id=9,job_id=50,attempt=1,context='heavy',conclusion='failure')
        self.meta.update(attempt=2,job_id=51,failures=[failure])
        self.assertFalse(self.green(self.row()))
        authorization=dict(pr=7,head=H,diagnosis='Only time-budget failure; no assertions',diagnosis_sha256=hashlib.sha256(b'Only time-budget failure; no assertions').hexdigest(),
                           runs=[dict(id=11,attempt=1,confirmed_attempt=2,requested=True,failures=[failure])])
        path=self.state/f'timeout-rerun-{H}';path.write_text(json.dumps(authorization))
        self.assertTrue(self.green(self.row()))
        authorization['runs'][0]['failures'][0]=dict(failure,job_id=49);path.write_text(json.dumps(authorization))
        self.assertFalse(self.green(self.row()))
    def test_G007_skips_need_reviewed_exact_context_applicability_and_never_required(self):
        extra=self.row('Optional / mobile','skipped')
        self.assertFalse(self.green(self.row()+extra))
        disposition=dict(context='Optional / mobile',disposition='not-applicable',reason='Task targets server',evidence='Reviewed task EXPECTED_FILES and platform matrix')
        self.contract['applicability']=[disposition];self.publication['record']['ci_applicability']=[disposition];self.save()
        self.assertTrue(self.green(self.row()+extra))
        self.contract['task_required_contexts']=['mobile'];self.publication['record']['task_required_contexts']=['mobile'];self.save()
        self.assertFalse(self.green(self.row()+extra))

class EarlyOwnerIntegration(unittest.TestCase):
    def test_G023_real_draft_ask_does_not_query_CI_or_required_contexts(self):
        from sup.tests.test_github_ask import GithubAsk
        fixture=GithubAsk('test_ready_pr_asks_once_with_exact_diff_sha');fixture.setUp()
        self.addCleanup(fixture.tearDown)
        gh=Path(fixture.d)/'bin/gh';source=gh.read_text()
        source=source.replace("*rules/branches/main*) echo '[\"test\"]' ;;", "*rules/branches/main*) exit 99 ;;")
        gh.write_text(source)
        cj=Path(fixture.d)/'cj.sh';cj.write_text('touch "'+fixture.d+'/ci-was-queried"\nexit 99\n')
        result=fixture.run_ask()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('.github exact-diff',fixture.req())
        self.assertFalse((Path(fixture.d)/'ci-was-queried').exists())

if __name__=='__main__':unittest.main()
