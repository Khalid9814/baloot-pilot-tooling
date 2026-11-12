"""Author regressions: captured pilot packets/gate records/owner chain, real CLI.

Network responses and Git are isolated; no test reads any live filesystem path.
"""
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
from merge_producer import source_pass,latest_source,produce
from merge_slot import no_red,ordered,collect_row
from merge_probe import copy_state
from plan_evidence import Provider
from plan_owner import Owner,CHAIN
from plan_records import sha
from sup.tests import test_enforce_fix4 as fix4
from sup.tests import test_enforce_fix1_runtime as runtime

CAPTURE=Path(__file__).parent/'fixtures/enforce5'
CODE='FIX-MAIN-CI-COST-TIMEOUTS'


class CapturedCompletion(unittest.TestCase):
    fixture_path='scripts/ci/ci-cost-timeouts.test.mjs'
    task_code=CODE
    publish_comment=runtime.RuntimeMerge.publish_comment
    reference=runtime.RuntimeMerge.reference
    setUp=runtime.RuntimeMerge.setUp
    git=runtime.RuntimeMerge.git
    refresh_authored_sources=fix4.ProducerFlow.refresh_authored_sources

    def publish(self):
        # Install byte-for-byte real taken packets, gate rows/logs, ledger and
        # complete chain. There is deliberately no plan and no supplied seed.
        shutil.rmtree(self.state)
        copy_state(CAPTURE,self.state)
        tasks=self.root/'tasks';tasks.mkdir()
        for name in ('claude-ledger.md','owner-answers.chain.tsv'):
            shutil.copy2(CAPTURE/name,tasks/name)
        CHAIN.record_checkpoint(tasks/'owner-answers.chain.tsv.checkpoint.json',
            CHAIN.decode((tasks/'owner-answers.chain.tsv').read_text())[-1][3],
            'chat:offline-captured-evidence-fixture')
        self.env['PILOT_EVIDENCE_TASKS']=str(tasks)
        (self.state/'enforce-merge-record').write_text('enforce\n')
        self.pr['title']='fix ('+CODE+')'
        self.pr['body']='('+CODE+')\nAuthor validation evidence.'
        fix4.ProducerFlow.publish(self)
        assessment_line=next(line for line in self.pr['body'].splitlines() if line.startswith('MERGE_ASSESSMENT:'))
        # publish() creates a synthetic heavy record; delete it and restore the
        # real captured rows. Only the chained standing CI decision can pass.
        copy_state(CAPTURE,self.state)
        self.pr['body']='('+CODE+')\nAuthor validation evidence.\n'+assessment_line+'\n'
        self.data['pr']=self.pr
        (self.root/'data.json').write_text(json.dumps(self.data))
        self.env['PILOT_PLAN']=str(self.root/'missing')
        # G047: retained prose cannot authorize unrestricted completion.
        # This fixture's supervisor admits the actual exact scope separately.
        (self.state/'plan-packets').mkdir(exist_ok=True)
        (self.state/'plan-packets'/f'{CODE}.md').write_text('TASK_CODE: '+CODE+'\nEXPECTED_FILES: '+json.dumps([self.fixture_path])+'\n')
        # Retire the historical prose-only admission, preserving its bytes.
        # It cannot remain an active conflicting scope beside the exact packet.
        legacy=self.state/'priority-task.taken-11110521.md'
        archive=self.state/'captured-legacy';archive.mkdir()
        legacy.rename(archive/legacy.name)
        # Explicit regular deployment policy; the captured chained LIGHT-GATE
        # answer still decides authority. Missing policy grants no light waiver.
        (self.state/'no-light-gate-codes').write_text('')
        self.refresh_authored_sources(self.data)
        (self.root/'data.json').write_text(json.dumps(self.data))

    def writer(self,*extra):
        return subprocess.run([sys.executable,str(SUP/'merge_record.py'),'--produce',
            '--state',str(self.state),'--repo',str(self.repo),'--pr','7',*extra],
            env=self.env,capture_output=True,text=True)

    def checker(self):
        return subprocess.run([sys.executable,str(SUP/'merge_enforcement.py'),'merge',
            '--require-completion','--repo',str(self.repo),'--state',str(self.state),
            '--plan',str(self.root/'missing'),'--pr','7'],env=self.env,capture_output=True,text=True)

    def test_captured_packets_gate_records_producer_writer_real_merge_ready(self):
        manifest=json.loads((CAPTURE/'capture.json').read_text())
        for name,digest in manifest['sha256'].items():
            self.assertEqual(sha((CAPTURE/name).read_bytes()),digest,name)
        self.assertEqual(len(list(self.state.glob('priority-task.taken-*')))+len(list((self.state/'captured-legacy').glob('priority-task.taken-*'))),97)
        self.assertEqual((self.state/'captured-legacy/priority-task.taken-11110521.md').read_bytes(),
                         (CAPTURE/'priority-task.taken-11110521.md').read_bytes())
        p=Provider.__new__(Provider);p.state=self.state;p.inputs={}
        self.assertEqual(p.packet_paths(CODE),[self.fixture_path])
        captured = Provider.__new__(Provider);captured.state=CAPTURE;captured.inputs={}
        with self.assertRaisesRegex(ValueError,'invalid retained packet scope'):
            captured.packet_paths(CODE)  # Byte-identical prose never authorizes empty scope.
        before=(self.root/'data.json').read_bytes()
        dry=self.writer('--dry-run');self.assertEqual(dry.returncode,0,dry.stderr)
        self.assertIn('Completion.merge_ready) PASS',dry.stdout)
        self.assertEqual((self.root/'data.json').read_bytes(),before)
        result=self.writer();self.assertEqual(result.returncode,0,result.stderr)
        checked=self.checker();self.assertEqual(checked.returncode,0,checked.stderr)
        record=json.loads((self.state/'merge-records'/f'7-{self.head}.json').read_text())
        self.assertEqual(record['author_assessment']['scope'],[self.fixture_path])
        # New machine-readable scope is cross-checked, never ignored.
        (self.state/'plan-packets').mkdir(exist_ok=True)
        (self.state/'plan-packets'/f'{CODE}.md').write_text('TASK_CODE: '+CODE+'\nEXPECTED_FILES: ["other.txt"]\n')
        self.assertNotEqual(self.checker().returncode,0)

    def test_full_supervisor_probe_command_with_write_blocked_gh(self):
        before=(self.root/'data.json').read_bytes()
        result=subprocess.run(['bash',str(SUP/'merge-live-probe.sh'),'7',str(self.repo),
            str(self.state),self.env['PILOT_EVIDENCE_TASKS']],env=dict(self.env,TMPDIR=str(self.root)),capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('Completion.merge_ready) PASS',result.stdout)
        self.assertEqual((self.root/'data.json').read_bytes(),before)
        probes=list(self.root.glob('sol-fix5-live-probe.*'));self.assertEqual(len(probes),1)
        self.assertFalse((probes[0]/'blocked.log').exists())

    def test_owner_chain_missing_or_altered_refuses_before_any_publication(self):
        path=Path(self.env['PILOT_EVIDENCE_TASKS'])/'owner-answers.chain.tsv'
        original=path.read_text()
        for value in (original.replace('اعتمد التخطي الدائم','لا'), '\n'.join(original.splitlines()[:-1])+'\n'):
            path.write_text(value);before=(self.root/'data.json').read_bytes()
            result=self.writer();self.assertNotEqual(result.returncode,0,result.stderr)
            self.assertEqual((self.root/'data.json').read_bytes(),before)
        path.write_text(original)

    def test_no_raw_mentions_and_newer_block_revokes_published_pass(self):
        d=json.loads((self.root/'data.json').read_text())
        source=list(d['comments'].values())[1]
        source['body']+='\nComment "@codex review" or "@codex address that feedback". @other'
        fix4.ProducerFlow.refresh_authored_sources(self,d)
        (self.root/'data.json').write_text(json.dumps(d))
        result=self.writer();self.assertEqual(result.returncode,0,result.stderr)
        after=json.loads((self.root/'data.json').read_text())
        added=[c for u,c in after['comments'].items() if u not in d['comments']]
        self.assertTrue(added)
        self.assertTrue(all('@' not in c['body'] for c in added))
        block=dict(source,id=source['id']+1000,created_at='2026-11-11T00:03:00Z',updated_at='2026-11-11T00:03:00Z',
            body=f'Codex autopilot review on head `{self.head}`:\nVERDICT: BLOCK\nQuoted prior:\nVERDICT: APPROVE\n')
        block['html_url']=source['html_url'].rsplit('-',1)[0]+'-'+str(block['id'])
        after['comments'][block['html_url']]=block
        (self.root/'data.json').write_text(json.dumps(after))
        self.assertNotEqual(self.checker().returncode,0,'existing record must reject superseding BLOCK')
        before=(self.root/'data.json').read_bytes()
        self.assertNotEqual(self.writer().returncode,0)
        self.assertEqual((self.root/'data.json').read_bytes(),before)

    def test_red_ci_refuses_before_comments_or_body_edit(self):
        d=json.loads((self.root/'data.json').read_text());d['ci_conclusion']='failure'
        (self.root/'data.json').write_text(json.dumps(d));before=(self.root/'data.json').read_bytes()
        result=self.writer();self.assertNotEqual(result.returncode,0)
        self.assertIn('real merge_ready preflight refused',result.stderr)
        self.assertEqual((self.root/'data.json').read_bytes(),before)

    def test_plan_admitted_missing_actual_author_artifacts_never_synthesized(self):
        plan=self.root/'plan.json';plan.write_text(json.dumps(dict(slices=[dict(slice_id=CODE,objective='Actual objective')],execution_policy={})))
        self.env['PILOT_PLAN']=str(plan)
        d=json.loads((self.root/'data.json').read_text());d['pr']['created_at']='2026-11-11T09:00:00Z'
        # F007: explicitly remove authored artifacts for this negative case.
        d['pr']['body']='('+CODE+')\nAuthor validation evidence without an assessment.\n'
        (self.root/'data.json').write_text(json.dumps(d));before=(self.root/'data.json').read_bytes()
        result=self.writer();self.assertNotEqual(result.returncode,0)
        self.assertIn('author MERGE_ASSESSMENT required',result.stderr)
        self.assertEqual((self.root/'data.json').read_bytes(),before)


class SlotAndSources(unittest.TestCase):
    def test_collect_draft_skipped_required_contexts_is_slot_eligible_red_is_not(self):
        h='a'*40
        pr=dict(number=1727,title='draft',headRefOid=h,headRefName='topic',state='OPEN',
            labels=[dict(name='autopilot:prepared')],files=[dict(path='.github/workflows/ci-ready.yml')])
        text='CI / classifier\tcompleted\tskipped\turl\nCI / quality\tcompleted\tsuccess\turl\n'
        with patch('merge_slot.git',side_effect=lambda repo,*args:h if args[0]=='rev-parse' else 'diff'), \
             patch('merge_slot.subprocess.run',return_value=subprocess.CompletedProcess([],0)), \
             patch('merge_slot.run',side_effect=lambda args:text),patch('merge_slot.pages',return_value=[]), \
             patch('merge_slot.review_pass',return_value=True),patch('merge_slot.github_approval',return_value=True):
            row=collect_row('/tmp/repo','/tmp/state',pr,['classifier'])
            self.assertFalse(row['green']);self.assertTrue(row['no_red'])
            self.assertEqual(ordered([row]),[row])
            text=text.replace('success','failure');red=collect_row('/tmp/repo','/tmp/state',pr,['classifier'])
            self.assertEqual(ordered([red]),[])
        self.assertFalse(no_red('malformed\n'))

    def test_published_explicit_merge_decision_is_revoked_by_later_block(self):
        h='a'*40
        body=json.dumps(dict(kind='pilot-merge-decision',pr=7,head=h,model='Codex',verdict='PASS'))
        c=dict(id=1,body=body,html_url='https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-1',
            issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/7',user=dict(login='writer'),
            created_at='2026-11-11T00:00:00Z',updated_at='2026-11-11T00:00:00Z')
        comments=[c]
        p=Provider.__new__(Provider);p.api=lambda path,pages=False:comments if pages else c
        ref=dict(published_url=c['html_url'],published_sha256=sha(body.encode()),comment_id=1,updated_at=c['updated_at'])
        self.assertEqual(p.published(ref)['verdict'],'PASS')
        newer=dict(c,id=2,created_at='2026-11-11T00:01:00Z',body=body.replace('PASS','BLOCK'))
        comments.append(newer)
        with self.assertRaisesRegex(ValueError,'latest same-head PASS'):p.published(ref)

    def test_first_verdict_block_and_latest_pending_win(self):
        h='a'*40
        c=dict(id=1,created_at='2026-11-11T00:00:00Z',body=f'Codex autopilot review on head `{h}`:\nVERDICT: BLOCK\nQuoted:\nVERDICT: APPROVE\n')
        self.assertFalse(source_pass(c,h,'Codex'))
        self.assertFalse(source_pass(dict(c,body=c['body'].replace('VERDICT: BLOCK','VERDICT: BLOCK (P1 finding)')),h,'Codex'))
        old=dict(c,body=c['body'].replace('VERDICT: BLOCK','VERDICT: APPROVE'))
        pending=dict(c,id=2,body=f'Codex autopilot review on head `{h}`:\nVERDICT: PENDING\n')
        self.assertEqual(latest_source([pending,old],h,'Codex'),pending)


class PlanArtifacts(unittest.TestCase):
    def test_actual_agreement_hash_authored_assessment_and_explicit_merge_decisions(self):
        # Metadata shape used by packet_agreement.document/check, with both assents.
        raw=('```json\n'+json.dumps(dict(slice_id='S',assents=['Claude: agree','Codex: agree'],
            packet_sha256='c'*64,inputs_sha256='d'*64,comparison_sha256='e'*64))+'\n```\n').encode()
        h='a'*40;url='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-1'
        agreement=dict(url=url,sha256=sha(raw))
        record=dict(head=h,slice_id='S',objective='objective',author=dict(instance='author'),
            author_assessment=dict(complete=True,head=h,authored_by='writer',assessment_text='Implemented and tested the packet.',scope=['a.txt']),
            agreement=agreement,decisions=[dict(model=a,published_url=a) for a in ('Claude','Codex')],
            independent_review=dict(published_url='review'))
        docs={a:dict(kind='pilot-merge-decision',pr=7,head=h,slice_id='S',objective='objective',model=a,verdict='PASS') for a in ('Claude','Codex')}
        docs['review']=dict(head=h)
        record_url=url.replace('-1','-2')
        with tempfile.TemporaryDirectory() as d:
            p=Provider.__new__(Provider);p.inputs={};p.state=Path(d)
            p.plan=dict(slices=[dict(slice_id='S',objective='objective')])
            (p.state/'plan-packets').mkdir();(p.state/'plan-packets/S.md').write_text('MEASURED_BASE: '+h+'\n')
            p.agreement_check=lambda *args:dict(agreement_sha256=sha(raw))
            p.changed_files=lambda n:['a.txt']
            p.published=lambda ref:docs[ref['published_url']]
            def pr():
                content=json.dumps(record).encode()
                p.read=lambda u:raw if u==url else content
                return dict(number=7,head=dict(sha=h),user=dict(login='writer'),body='MERGE_RECORD: '+record_url+' '+sha(content))
            self.assertTrue(p.verify_agreement(agreement,'S',pr()))
            docs['Codex']['kind']='pilot-review-decision'
            self.assertFalse(p.verify_agreement(agreement,'S',pr()),'review PASS is not a merge decision')
            docs['Codex']['kind']='pilot-merge-decision'
            p.agreement_check=lambda *args:dict(agreement_sha256='f'*64)
            self.assertFalse(p.verify_agreement(agreement,'S',pr()),'post-hoc agreement cannot replace actual packet agreement')
            p.agreement_check=lambda *args:dict(agreement_sha256=sha(raw))
            record['author_assessment']['authored_by']='merge-slot'
            with self.assertRaises(ValueError):p.verify_agreement(agreement,'S',pr())


if __name__=='__main__':unittest.main()
