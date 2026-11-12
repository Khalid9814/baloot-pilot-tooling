"""Case-a agreement positive/negative matrix; raw trace evidence is synthetic
fixture data, never represented as a live qualification run."""
import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
import packet_agreement as pa
from agreement_sources import issue_constraint
from isolation_policy import surface,POSITION_HOSTS
from isolation_audit import access_events,seal
from sup.tests.test_plan_enforcement import Base,sl,BASE,PN
from sup.tests.test_isolation import fixture_config


def doc(path,data,body=''):
    path.write_text('```json\n'+json.dumps(data,indent=2)+'\n```\n'+body)


class AgreementTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.d=self.root/'S1';self.d.mkdir()
        self.ihash=''
        self.inputs=dict(base=BASE,owner_instructions=[dict(source='owner:1',verbatim='do this exact task')],
            roadmap_row='S1 roadmap intent',objective_intent='objective of S1',primary_evidence=[dict(source='owner:1',verbatim='do this exact task')],
            scope_constraints=[dict(source='owner:1',verbatim='do this exact task'), issue_constraint()],open_questions=[],
            provenance='owner/roadmap/primary evidence only; no packet-derived scope or approach')
        doc(self.d/'inputs.md',self.inputs);self.ihash=pa.sha(self.d/'inputs.md')
        self.final='\n'.join(key+': '+('1527' if key=='ISSUE_NUMBER' else 'S1' if key=='TASK_CODE' else self.inputs['objective_intent'] if key=='OBJECTIVE' else '["docs/x.md"]' if key=='EXPECTED_FILES' else 'fixture') for key in pa.COMPLETE)+'\n'
        (self.d/'packet.md').write_text(self.final);self.installed=self.root/'installed.md';self.installed.write_text(self.final)
        for agent in ('Claude','Codex'):
            meta=dict(author=agent,fresh=True,role='independent-position',attestation=pa.ATTESTATION,
                      instance_id=agent+'-fresh',run_id=agent+'-run',inputs_sha256=self.ihash,time='2026-11-11T12:00:00Z')
            body=''.join(line+'\n' for line in self.final.splitlines() if line.partition(':')[0] in pa.POSITION_KEYS)
            body+='APPROACH: fixture\nRISKS: fixture\nUNRESOLVED_QUESTIONS: fixture\n'
            doc(self.d/(agent.lower()+'-position.md'),meta,body)
            ev=self.d/(agent.lower()+'-isolation');ev.mkdir()
            cfg=fixture_config(self.root);cfg.update(profile='position',hosts=sorted(POSITION_HOSTS),
                 position=dict(base=BASE,inputs_sha256=self.ihash),position_agent=agent,instance_id=meta['instance_id'],position_time=meta['time'])
            cfg.update(surface(cfg));(ev/'config.json').write_text(json.dumps(cfg))
            (ev/'trace.123').write_text('1.000 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n2.000 +++ exited with 0 +++\n')
            (ev/'commands.json').write_text(json.dumps(dict(version=1,agent_failed=False,commands=[dict(exit_code=0,status='completed')])))
            self.reseal(agent)
        self.reconcile()

    def tearDown(self):self.tmp.cleanup()

    def reseal(self,agent):
        ev=self.d/(agent.lower()+'-isolation');cfg=json.loads((ev/'config.json').read_text())
        rows,complete=access_events(ev,cfg,'prove');(ev/'access.json').write_text(json.dumps(rows))
        (ev/'answer.sha256').write_text(pa.sha(self.d/(agent.lower()+'-position.md'))+'\n')
        proxy=[dict(seq=i,event=e,run_id=agent+'-run',config_hash=pa.digest(cfg) if hasattr(pa,'digest') else __import__('isolation_policy').digest(cfg),**(dict(ok=True) if i==2 else {})) for i,e in [(1,'start'),(2,'complete')]]
        (ev/'proxy.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in proxy))
        seal(ev,cfg,agent+'-run','prove',0,complete)

    def reconcile(self,**kw):
        compared={f:pa.sha(self.d/f) for f in ('claude-position.md','codex-position.md','candidate-packet.md') if (self.d/f).exists()}
        data=dict(inputs_sha256=self.ihash,packet_sha256=pa.sha(self.d/'packet.md'),resolution='consensus',
                  positions={k:v for k,v in compared.items() if k!='candidate-packet.md'},compared=compared)
        data.update(kw);doc(self.d/'comparison.md',data,'All differences reconciled; final packet recorded above.\n');self.agree()

    def agree(self,**kw):
        data=dict(slice_id='S1',inputs_sha256=self.ihash,packet_sha256=pa.sha(self.d/'packet.md'),
                  comparison_sha256=pa.sha(self.d/'comparison.md'),assents=['Claude: agree','Codex: agree'],
                  posted_comment_url='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-1')
        data.update(kw);doc(self.d/'agreement.md',data)
        self.posted=dict(issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527',body=(self.d/'agreement.md').read_text())

    def check(self,**kw):
        return pa.check(self.d,'S1',self.installed,BASE,lambda n:self.posted,lambda s:'S1: do this exact task',**kw)

    def alter_doc(self,name,fn,body=None):
        meta,text=pa.document(self.d/name);fn(meta);doc(self.d/name,meta,text if body is None else body)

    def test_fresh_positions_admit_in_either_creation_order(self):self.check()

    def test_rehashed_final_objective_must_equal_owner_intent(self):
        for objective in ('paraphrased owner intent',' objective of S1','objective of S1 '):
            with self.subTest(objective=objective):
                bad=self.final.replace('OBJECTIVE: objective of S1','OBJECTIVE: '+objective)
                (self.d/'packet.md').write_text(bad);self.installed.write_text(bad);self.reconcile()
                with self.assertRaisesRegex(ValueError,'final objective differs'):
                    self.check()

    def test_rehashed_final_task_title_must_equal_plan_title(self):
        intent=dict(slice_id='S1',row='R1',title='Owner title',objective=self.inputs['objective_intent'])
        self.inputs['roadmap_row']={k:intent[k] for k in ('slice_id','row','title')}
        doc(self.d/'inputs.md',self.inputs);self.ihash=pa.sha(self.d/'inputs.md')
        for agent in ('Codex','Claude'):
            self.alter_doc(agent.lower()+'-position.md',lambda m:m.update(inputs_sha256=self.ihash))
            ev=self.d/(agent.lower()+'-isolation');cfg=json.loads((ev/'config.json').read_text())
            cfg['position']['inputs_sha256']=self.ihash;(ev/'config.json').write_text(json.dumps(cfg));self.reseal(agent)
        self.reconcile()
        with self.assertRaisesRegex(ValueError,'final task title differs'):
            self.check(slice_intent=intent)

    def test_rehashed_final_task_code_must_equal_plan_slice(self):
        bad=self.final.replace('TASK_CODE: S1','TASK_CODE: invented')
        (self.d/'packet.md').write_text(bad);self.installed.write_text(bad);self.reconcile()
        with self.assertRaisesRegex(ValueError,'packet task code differs'):
            self.check()
    def test_existing_three_way_unchanged_candidate_admits(self):
        (self.d/'candidate-packet.md').write_text(self.final);self.reconcile();self.check(require_candidate=True)
    def test_queue_agreed_installed_bytes_admit(self):
        (self.d/'candidate-packet.md').write_text('supervisor amended SIDECAR module path');self.reconcile();self.check(require_candidate=True)
    def test_existing_candidate_source_must_match_plan_comment(self):
        (self.d/'candidate-packet.md').write_text(self.final);self.reconcile()
        self.check(require_candidate=True,candidate_source=lambda:'original comment containing '+self.final)
        with self.assertRaisesRegex(ValueError,'plan-referenced packet'):
            self.check(require_candidate=True,candidate_source=lambda:'a different original packet')

    def test_supervisor_amended_candidate_preserves_bound_original(self):
        (self.d/'candidate-packet.md').write_text('supervisor amended candidate with SIDECAR module')
        (self.d/'original-packet.md').write_text('original #1527 packet')
        self.reconcile(original_packet_sha256=pa.sha(self.d/'original-packet.md'))
        self.check(require_candidate=True,candidate_source=lambda:'original #1527 packet')
        (self.d/'original-packet.md').write_text('changed original')
        with self.assertRaisesRegex(ValueError,'plan-referenced packet'):
            self.check(require_candidate=True,candidate_source=lambda:'original #1527 packet')

    def test_model_written_time_is_not_accepted_even_after_rehashing(self):
        self.alter_doc('codex-position.md',lambda m:m.update(time='2026-11-11T00:00:00Z'))
        self.reseal('Codex');self.reconcile()
        with self.assertRaisesRegex(ValueError,'pilot clock'):self.check()

    def test_model_dry_run_self_assertion_is_refused(self):
        self.alter_doc('codex-position.md',lambda m:m.update(dry_run='SCOPE_OK'))
        self.reseal('Codex');self.reconcile()
        with self.assertRaisesRegex(ValueError,'model dry_run assertions'):self.check()

    def test_missing_agreement(self):
        (self.d/'agreement.md').unlink()
        with self.assertRaises(ValueError):self.check()
    def test_both_assents_accept_either_order(self):
        self.agree(assents=['Codex: agree','Claude: agree']);self.check()

    def test_one_assent(self):
        self.agree(assents=['Claude: agree'])
        with self.assertRaisesRegex(ValueError,'both explicit'):self.check()
    def test_packet_changed_after_agreement(self):
        self.installed.write_text(self.final+'extra\n')
        with self.assertRaisesRegex(ValueError,'sha256 differs'):self.check()
    def test_final_packet_changed_after_agreement(self):
        (self.d/'packet.md').write_text(self.final+'extra\n')
        with self.assertRaisesRegex(ValueError,'sha256 differs'):self.check()
    def test_missing_reconciliation(self):
        data,_=pa.document(self.d/'comparison.md');doc(self.d/'comparison.md',data);self.agree()
        with self.assertRaisesRegex(ValueError,'reconciliation'):self.check()
    def test_unresolved_disagreement(self):
        self.reconcile(resolution='unresolved')
        with self.assertRaisesRegex(ValueError,'unresolved disagreement'):self.check()
    def test_owner_resolves_disagreement(self):
        self.reconcile(resolution='owner',owner_resolution=dict(source='owner:1',verbatim='do this exact task'));self.check()
    def test_unrelated_owner_resolution_is_refused(self):
        self.reconcile(resolution='owner',owner_resolution=dict(source='owner:1',verbatim='do this exact task'))
        with self.assertRaisesRegex(ValueError,'for this slice'):
            pa.check(self.d,'S1',self.installed,BASE,lambda n:self.posted,lambda s:'S2: do this exact task')

    def test_owner_resolution_must_be_verbatim(self):
        self.reconcile(resolution='owner',owner_resolution=dict(source='owner:1',verbatim='invented'))
        with self.assertRaisesRegex(ValueError,'owner resolution'):self.check()
    def test_local_only_posting_refused(self):
        self.posted['body']='only a local file exists'
        with self.assertRaisesRegex(ValueError,'posted agreement differs'):self.check()
    def test_post_on_another_issue_refused(self):
        self.posted['issue_url']='https://api.github.com/repos/Khalid9814/baloot-platform/issues/929'
        with self.assertRaisesRegex(ValueError,'another issue'):self.check()
    def test_missing_verbatim_owner_instructions(self):
        self.alter_doc('inputs.md',lambda d:d.update(owner_instructions=[]))
        with self.assertRaises(ValueError):self.check()
    def test_paraphrased_owner_instruction_refused(self):
        self.alter_doc('inputs.md',lambda d:d['owner_instructions'][0].update(verbatim='invented'))
        with self.assertRaisesRegex(ValueError,'not verbatim'):self.check()
    def test_packet_derived_scope_in_inputs_refused(self):
        self.alter_doc('inputs.md',lambda d:d.update(expected_files=['candidate.ts'],approach='copied'))
        with self.assertRaisesRegex(ValueError,'exclude packet'):self.check()
    def test_input_free_text_cannot_smuggle_packet(self):
        self.alter_doc('inputs.md',lambda d:None,body='EXPECTED_FILES: copied.ts\nAPPROACH: copied')
        with self.assertRaisesRegex(ValueError,'typed provenance'):self.check()
    def test_supervisor_position_refused(self):
        self.alter_doc('claude-position.md',lambda d:d.update(role='supervisor'))
        self.reseal('Claude');self.reconcile()
        with self.assertRaisesRegex(ValueError,'supervisor/candidate'):self.check()
    def test_existing_codex_packet_is_not_fresh_position(self):
        self.alter_doc('codex-position.md',lambda d:d.update(fresh=False))
        self.reseal('Codex');self.reconcile()
        with self.assertRaisesRegex(ValueError,'fresh'):self.check()
    def test_missing_codex_position(self):
        (self.d/'codex-position.md').unlink()
        with self.assertRaises(ValueError):self.check()
    def test_position_input_hash_mismatch(self):
        self.alter_doc('codex-position.md',lambda d:d.update(inputs_sha256='0'*64));self.reseal('Codex');self.reconcile()
        with self.assertRaisesRegex(ValueError,'position inputs sha256'):self.check()
    def test_missing_isolation_evidence(self):
        (self.d/'claude-isolation/receipt.json').unlink()
        with self.assertRaises(OSError):self.check()
    def test_truncated_access_log(self):
        (self.d/'claude-isolation/access.json').write_text('[')
        with self.assertRaisesRegex(ValueError,'truncated or modified'):self.check()
    def test_no_candidate_when_existing_refused(self):
        with self.assertRaisesRegex(ValueError,'needs a candidate'):self.check(require_candidate=True)
    def test_comparison_omits_candidate_refused(self):
        (self.d/'candidate-packet.md').write_text('candidate')
        with self.assertRaisesRegex(ValueError,'cover both positions and candidate'):self.check()
    def test_comparison_omits_position_refused(self):
        self.reconcile(positions={})
        with self.assertRaisesRegex(ValueError,'omits/changes'):self.check()
    def test_position_not_bound_to_creating_run(self):
        self.alter_doc('claude-position.md',lambda d:d.update(run_id='other'));self.reseal('Claude');self.reconcile()
        with self.assertRaisesRegex(ValueError,'creating run id'):self.check()
    def test_changed_position_after_run_is_refused(self):
        self.alter_doc('claude-position.md',lambda d:None,body='changed position')
        self.reconcile()
        with self.assertRaisesRegex(ValueError,'output not bound'):self.check()
    def test_shadow_evidence_refused(self):
        ev=self.d/'claude-isolation';cfg=json.loads((ev/'config.json').read_text());seal(ev,cfg,'Claude-run','shadow',0,True)
        with self.assertRaisesRegex(ValueError,'shadow evidence'):self.check()
    def test_position_github_hosts_refused(self):
        ev=self.d/'codex-isolation';cfg=json.loads((ev/'config.json').read_text());cfg['hosts'].append('api.github.com');(ev/'config.json').write_text(json.dumps(cfg));self.reseal('Codex')
        with self.assertRaisesRegex(ValueError,'GitHub/undeclared'):self.check()
    def test_actual_candidate_open_refused(self):
        ev=self.d/'codex-isolation';trace=ev/'trace.123';trace.write_text(trace.read_text().replace('2.000 +++','1.500 openat(AT_FDCWD, "/outside/candidate-packet.md", O_RDONLY) = 4</outside/candidate-packet.md>\n2.000 +++'));self.reseal('Codex')
        with self.assertRaisesRegex(ValueError,'escaped'):self.check()
    def test_identical_independent_content_and_mentions_accepted(self):
        # The content can coincide; neither order nor textual references imply access.
        a,_=pa.document(self.d/'claude-position.md');a['dry_run']='SCOPE_OK'
        body=self.final+'APPROACH: same symbol\nRISKS: fixture\nUNRESOLVED_QUESTIONS: none\n\nMention codex-tasks/packet-agreements/S1/codex-position.md and candidate-packet.md\n'
        for agent in ('Claude','Codex'):
            meta,_=pa.document(self.d/(agent.lower()+'-position.md'));doc(self.d/(agent.lower()+'-position.md'),meta,body);self.reseal(agent)
        self.reconcile();self.check()
    def test_final_required_fields(self):
        for field in ('WORK_BRANCH','MERGE_POLICY','README_IMPACT_REASON'):
            with self.subTest(field=field):
                bad='\n'.join(line for line in self.final.splitlines() if not line.startswith(field+':'))+'\n'
                (self.d/'packet.md').write_text(bad);self.installed.write_text(bad);self.reconcile()
                with self.assertRaisesRegex(ValueError,field):self.check()
    def test_blank_final_field_cannot_borrow_next_header(self):
        bad=self.final.replace('WORK_BRANCH: fixture','WORK_BRANCH:')
        (self.d/'packet.md').write_text(bad);self.installed.write_text(bad);self.reconcile()
        with self.assertRaisesRegex(ValueError,'empty WORK_BRANCH'):self.check()

    def test_duplicate_json_metadata_refused(self):
        p=self.d/'agreement.md'
        p.write_text(p.read_text().replace('"slice_id": "S1"','"slice_id": "S1", "slice_id": "S1"'))
        with self.assertRaisesRegex(ValueError,'duplicate metadata'):self.check()

    def test_documentation_and_registry_lookups_are_allowed(self):
        for agent in ('Claude','Codex'):
            ev=self.d/(agent.lower()+'-isolation');cfg=json.loads((ev/'config.json').read_text());cfg['hosts'].append('mcp.context7.com');(ev/'config.json').write_text(json.dumps(cfg));self.reseal(agent)
        self.check()


class PlanAgreementTests(Base):
    def test_plan_refuses_non_derived_branches_before_agreement(self):
        s=sl('OWNER-INDEX-DOC',1,packet_state='EXISTING')
        packet=self.packet(s)
        text=packet.read_text()
        env=self.env();calls=[]
        env.agreement=lambda *args:calls.append(args) or dict(packet_sha256=pa.sha(packet))
        plan=dict(slices=[s],execution_policy=dict(packet_agreement='required'))
        for key,value in (('WORK_BRANCH','codex/owner-index-doc'),('BASE_BRANCH','main')):
            for replacement in (key+': codex/impl-owner-index-doc', '', key+': '+value+'\n'+key+': '+value):
                with self.subTest(key=key,replacement=replacement):
                    packet.write_text(text.replace(key+': '+value,replacement))
                    (self.state/'packet-ok'/self.phash(packet)).write_text('dry run SCOPE_OK\n')
                    out=PN.evaluate(plan,[],env)
                    self.assertEqual(out['result'],'PACKET_REQUEST',out)
                    self.assertEqual(out['packet_requests'][0]['request'],'REWRITE')
                    self.assertIn(key+' must be exactly one line equal to '+value,out['packet_requests'][0]['why'])
        self.assertEqual(calls,[])
        packet.write_text(text)
        (self.state/'packet-ok'/self.phash(packet)).write_text('dry run SCOPE_OK\n')
        self.assertEqual(PN.evaluate(plan,[],env)['result'],'ADMIT')

    def test_agreement_required_before_plan_admission(self):
        s=sl('S1',1);self.packet(s);env=self.env()
        plan=dict(slices=[s],execution_policy=dict(packet_agreement='required'))
        out=PN.evaluate(plan,[],env)
        self.assertEqual(out['packet_requests'][0]['request'],'AGREEMENT')
        calls=[]
        env.agreement=lambda row,p,b:calls.append((row['slice_id'],b)) or dict(packet_sha256=pa.sha(p))
        self.assertEqual(PN.evaluate(plan,[],env)['result'],'ADMIT');self.assertEqual(calls,[('S1',BASE)])
    def test_position_or_agreement_claim_cannot_replace_pilot_dryrun_receipt(self):
        s=sl('S1',1);pk=self.packet(s,receipt=False,extra='dry_run: SCOPE_OK\n')
        env=self.env();calls=[]
        env.agreement=lambda *a:calls.append(a) or dict(dry_run='SCOPE_OK')
        plan=dict(slices=[s],execution_policy=dict(packet_agreement='required'))
        out=PN.evaluate(plan,[],env)
        self.assertEqual(out['result'],'PACKET_REQUEST')
        self.assertEqual(out['packet_requests'][0]['request'],'DRY_RUN');self.assertEqual(calls,[])
        (self.state/'packet-ok'/self.phash(pk)).write_text('pilot dry run SCOPE_OK')
        self.assertEqual(PN.evaluate(plan,[],env)['result'],'ADMIT')

    def test_malformed_agreement_fails_closed_only_for_its_slice(self):
        bad,good=sl('S1',1),sl('S2',2)
        self.packet(bad);self.packet(good);env=self.env()
        def agreement(row,path,base):
            if row['slice_id']=='S1':raise PN.Fatal('malformed exact packet_ref')
            return dict(packet_sha256=pa.sha(path))
        env.agreement=agreement
        out=PN.evaluate(dict(slices=[bad,good],execution_policy=dict(packet_agreement='required')),[],env)
        self.assertEqual(out['result'],'ADMIT');self.assertEqual(out['slice']['slice_id'],'S2')
        self.assertIn('malformed exact packet_ref',str(out['packet_requests']))
        self.assertNotIn('S1',env.agreement_context)

    def test_pre_plan_open_pr_stays_in_repair_flow(self):
        s=sl('S1',1);self.open_prs=[dict(number=1710,title='fix(S1): ongoing',headRefName='codex/impl-s1',files=[])]
        out=PN.evaluate(dict(slices=[s],execution_policy=dict(packet_agreement='required')),[],self.env())
        self.assertEqual(out['result'],'NONE');self.assertIn('open as PR #1710',self.reason(out,'S1'))
    def test_missing_packet_without_dryrun_refused(self):
        s=sl('S1',1);out=PN.evaluate(dict(slices=[s]),[],self.env());self.assertEqual(out['packet_requests'][0]['request'],'WRITE')

if __name__=='__main__':unittest.main()
