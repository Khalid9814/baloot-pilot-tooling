"""Synthetic launcher receipts; no live model, GitHub or qualification claims."""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import agreement_producer as ap
import packet_agreement as pa
from sup.tests import test_packet_agreement as fixtures
doc = fixtures.doc


class ProducerTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.AgreementTests(); self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        f = self.fixture
        self.root = f.root
        self.state = self.root/'state'; self.state.mkdir()
        self.agreements = self.root/'agreements'; self.agreements.mkdir()
        self.slice = dict(slice_id='S1', row='R1', title='Task', objective='objective of S1',
                          kind='PR', status='TODO', order=1, packet_state='TO_WRITE')
        self.evidence = dict(owner_instructions=f.inputs['owner_instructions'],
                            primary_evidence=f.inputs['primary_evidence'],
                            scope_constraints=f.inputs['scope_constraints'], open_questions=[])
        for agent in ('Codex', 'Claude'):
            meta, body = pa.document(f.d/(agent.lower()+'-position.md'))
            body = body.replace('UNRESOLVED_QUESTIONS: fixture', 'UNRESOLVED_QUESTIONS: none')
            doc(f.d/(agent.lower()+'-position.md'), meta, body); f.reseal(agent)
        self.launched = []; self.reviewed = []; self.posted = {}; self.dryruns = []
        self.p = ap.Producer(self.state, self.agreements, f.inputs['base'],
                             lambda source:'S1: do this exact task',
                             lambda source:'S1: do this exact task', self.launch,
                             self.review, self.publish, lambda n:self.posted[n],
                             lambda packet:self.dryruns.append(packet.read_text()))

    def launch(self, directory, agent):
        self.launched.append(agent)
        f = self.fixture
        ih = pa.sha(directory/'inputs.md')
        meta, body = pa.document(f.d/(agent.lower()+'-position.md'))
        meta['inputs_sha256'] = ih
        doc(directory/(agent.lower()+'-position.md'), meta, body)
        shutil.copytree(f.d/(agent.lower()+'-isolation'), directory/(agent.lower()+'-isolation'))
        old, oldhash = f.d, f.ihash
        try:
            f.d, f.ihash = directory, ih
            cfgpath = directory/(agent.lower()+'-isolation')/'config.json'
            cfg = json.loads(cfgpath.read_text()); cfg['position']['inputs_sha256'] = ih
            cfgpath.write_text(json.dumps(cfg)); f.reseal(agent)
        finally:
            f.d, f.ihash = old, oldhash

    def review(self, directory, agent, packet):
        self.assertEqual(self.launched[-2:], ['Codex', 'Claude'])
        self.assertTrue((directory/'claude-position.md').exists())
        self.assertFalse((directory/'packet.md').exists())
        self.reviewed.append(agent)
        return dict(author=agent, packet_sha256=pa.sha(packet), verdict='agree',
                    questions=[], reason='Same scope, approach and safety checks.')

    def publish(self, directory, metadata):
        n = len(self.posted)+1
        metadata = dict(metadata, posted_comment_url=ap.COMMENT_URL+str(n))
        doc(directory/'agreement.md', metadata)
        self.posted[n] = dict(issue_url=ap.ISSUE_URL, body=(directory/'agreement.md').read_text())

    def produce(self, **kw):
        return self.p.produce(self.slice, self.evidence, **kw)

    def test_output_validates_and_second_run_does_not_launch(self):
        out = self.produce(); self.assertEqual(out['status'], 'agreed')
        d = self.agreements/'S1'
        pa.check(d, 'S1', self.state/'plan-packets/S1.md', self.p.base,
                 lambda n:self.posted[n], self.p.owner_source, primary_source=self.p.primary_source,
                 slice_intent=self.slice)
        self.assertEqual(self.reviewed, ['Codex', 'Claude'])
        self.assertEqual(len(self.dryruns), 1)
        self.produce(); self.assertEqual(len(self.launched), 2)

    def test_paraphrased_agent_objectives_are_ignored_in_favor_of_plan_bytes(self):
        for agent in ('Codex', 'Claude'):
            path = self.fixture.d/(agent.lower()+'-position.md')
            meta, body = pa.document(path)
            objective = 'OBJECTIVE: '+agent+' paraphrases the task'
            if 'OBJECTIVE: objective of S1' in body:
                body = body.replace('OBJECTIVE: objective of S1', objective)
            else:
                body = objective+'\n'+body
            doc(path, meta, body)
            self.fixture.reseal(agent)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        packet = (self.agreements/'S1/packet.md').read_text()
        self.assertEqual([line for line in packet.splitlines() if line.startswith('OBJECTIVE:')],
                         ['OBJECTIVE: '+self.slice['objective']])
        self.assertIn('Codex paraphrases', pa.document(self.agreements/'S1/codex-position.md')[1])

    def test_plan_identity_is_supplied_when_agents_omit_it(self):
        for agent in ('Codex', 'Claude'):
            path = self.fixture.d/(agent.lower()+'-position.md')
            meta, body = pa.document(path)
            doc(path, meta, '\n'.join(line for line in body.splitlines()
                                      if line.partition(':')[0] not in
                                      ('ISSUE_NUMBER', 'TASK_CODE', 'TASK_TITLE', 'OBJECTIVE'))+'\n')
            self.fixture.reseal(agent)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        packet = (self.agreements/'S1/packet.md').read_text()
        for key, value in dict(ISSUE_NUMBER='1527', TASK_CODE='S1', TASK_TITLE='Task',
                              OBJECTIVE=self.slice['objective']).items():
            self.assertEqual(ap.headers(packet)[key].strip(), value)

    def test_divergent_agent_branches_do_not_cause_disagreement(self):
        for agent, branch in (('Codex', 'codex/lr-259'), ('Claude', 'codex/owner-index-doc')):
            path = self.fixture.d/(agent.lower()+'-position.md')
            meta, body = pa.document(path)
            body = '\n'.join(line for line in body.splitlines()
                             if line.partition(':')[0] not in ('BASE_BRANCH', 'WORK_BRANCH'))+'\n'
            doc(path, meta, 'BASE_BRANCH: '+agent+'-base\nWORK_BRANCH: '+branch+'\n'+body)
            self.fixture.reseal(agent)
        review = self.p.review
        def compare(directory, agent, packet):
            result = review(directory, agent, packet)
            fields = pa.validate_position(pa.document(directory/(agent.lower()+'-position.md'))[1])
            final = ap.headers(packet.read_text())
            if any(key in fields and fields[key] != final[key].strip()
                   for key in ('BASE_BRANCH', 'WORK_BRANCH')):
                result['verdict'] = 'disagree'
            return result
        self.p.review = compare
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertIn('codex/lr-259', pa.document(self.agreements/'S1/codex-position.md')[1])
        final = ap.headers((self.agreements/'S1/packet.md').read_text())
        self.assertEqual(final['BASE_BRANCH'].strip(), 'main')
        self.assertEqual(final['WORK_BRANCH'].strip(), 'codex/s1')

    def test_live_review_excludes_pilot_fields_from_positions(self):
        spec = importlib.util.spec_from_file_location('review_cli', SUP/'agreement-producer.py')
        cli = importlib.util.module_from_spec(spec); spec.loader.exec_module(cli)
        directory = self.fixture.d
        meta, body = pa.document(directory/'codex-position.md')
        doc(directory/'codex-position.md', meta, 'WORK_BRANCH: codex/lr-259\n'+body)
        result = subprocess.CompletedProcess([], 0, json.dumps(dict(subtype='success', result='{}')))
        with patch.object(cli.subprocess, 'run', return_value=result) as run:
            cli.review_live(directory, 'Claude', directory/'packet.md', 'fixture')
        prompt = run.call_args.kwargs['input']
        payload = json.loads(prompt.split('\n', 1)[1])
        self.assertNotIn('WORK_BRANCH:', payload['documents']['codex-position.md'])
        self.assertIn('Ignore copies of these keys in positions and candidates', prompt)

    def test_final_packet_branches_are_supplied_when_agents_omit_them(self):
        for agent in ('Codex', 'Claude'):
            path = self.fixture.d/(agent.lower()+'-position.md')
            meta, body = pa.document(path)
            doc(path, meta, '\n'.join(line for line in body.splitlines()
                                      if line.partition(':')[0] not in ('BASE_BRANCH', 'WORK_BRANCH'))+'\n')
            self.fixture.reseal(agent)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        packet = (self.agreements/'S1/packet.md').read_text().splitlines()
        for key, value in (('BASE_BRANCH', 'main'), ('WORK_BRANCH', 'codex/s1')):
            self.assertEqual([line for line in packet if line.startswith(key+':')], [key+': '+value])

    def test_agent_task_code_title_and_issue_never_override_plan(self):
        for agent in ('Codex', 'Claude'):
            path = self.fixture.d/(agent.lower()+'-position.md')
            meta, body = pa.document(path)
            body = '\n'.join(line for line in body.splitlines() if line.partition(':')[0] not in
                             ('ISSUE_NUMBER', 'TASK_CODE', 'TASK_TITLE'))+'\n'
            body = ('ISSUE_NUMBER: invented issue\nTASK_CODE: invented-'+agent+
                    '\nTASK_TITLE: invented title '+agent+'\n'+body)
            doc(path, meta, body); self.fixture.reseal(agent)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        packet = (self.agreements/'S1/packet.md').read_text()
        for key, value in dict(TASK_CODE='S1', TASK_TITLE='Task', ISSUE_NUMBER='1527').items():
            self.assertEqual(ap.headers(packet)[key].strip(), value)

    def test_plan_expected_files_remain_independently_derived(self):
        self.slice['expected_files'] = ['docs/another.md']
        out = self.produce()
        self.assertEqual(out['status'], 'escalated', out)
        self.assertIn('independent files differ from the plan', out['reason'])
        self.assertFalse(self.reviewed)

    def test_prose_after_header_does_not_become_unresolved_questions_or_files(self):
        for agent in ('Codex', 'Claude'):
            path = self.fixture.d/(agent.lower()+'-position.md')
            meta, body = pa.document(path)
            doc(path, meta, body+'\nReasoning can mention docs/other.md without changing the file set.\n')
            self.fixture.reseal(agent)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(ap.exact_files(self.dryruns[0]), {'docs/x.md'})

    def test_disagreement_escalates_both_positions_without_final(self):
        old = self.p.review
        self.p.review = lambda d,a,p:dict(old(d,a,p), verdict='disagree' if a=='Claude' else 'agree')
        out = self.produce(); self.assertEqual(out['status'], 'escalated')
        escalation = (self.state/'ESCALATE-agreement-S1').read_text()
        self.assertIn('Claude', escalation); self.assertIn('Codex', escalation)
        self.assertFalse(list(self.agreements.rglob('packet.md')))
        self.assertFalse(self.posted)
        self.produce(); self.assertEqual(len(self.launched), 2)

    def test_existing_position_is_preserved_in_a_new_round(self):
        d = self.agreements/'S1'; d.mkdir()
        sentinel = d/'codex-position.md'; sentinel.write_text('immutable old position')
        self.produce()
        self.assertTrue((self.agreements/'S1/packet.md').exists())
        self.assertTrue(any(p.read_text() == 'immutable old position'
                            for p in self.agreements.rglob('codex-position.md')))
        self.assertNotEqual(self.launched, [])

    def test_packet_leak_into_typed_inputs_or_body_is_refused(self):
        for key in ('expected_files', 'approach', 'packet'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                ap.build_inputs(self.slice, dict(self.evidence, **{key:'leaked'}), self.p.base,
                                self.p.owner_source, self.p.primary_source)
        self.evidence['primary_evidence'][0]['verbatim'] = 'EXPECTED_FILES: secret.ts'
        self.p.primary_source = lambda s:'EXPECTED_FILES: secret.ts'
        with self.assertRaisesRegex(ValueError, 'packet'):
            ap.build_inputs(self.slice, self.evidence, self.p.base,
                            self.p.owner_source, self.p.primary_source)
        self.assertFalse(self.launched)

    def test_question_and_missing_intent_escalate_without_final(self):
        for evidence in (dict(self.evidence, owner_instructions=[]),
                         dict(self.evidence, open_questions=['Which game rule?'])):
            with self.subTest(evidence=evidence):
                out = self.p.produce(self.slice, evidence, retry=True)
                self.assertEqual(out['status'], 'escalated')
                self.assertFalse(list(self.agreements.rglob('packet.md')))

    def test_unproved_position_cannot_reach_review(self):
        old = self.p.launch
        def broken(d, a):
            old(d, a)
            if a == 'Claude': (d/'claude-isolation/receipt.json').unlink()
        self.p.launch = broken
        self.assertEqual(self.produce()['status'], 'failed')
        self.assertFalse(self.reviewed); self.assertFalse(self.posted)

    def test_malformed_position_is_execution_failure_and_automatically_retried(self):
        original_launch = self.p.launch
        _, malformed = pa.document(SUP/'tests/fixtures/claude-position-prose.md')
        def launch(directory, agent):
            original_launch(directory, agent)
            if agent == 'Claude':
                meta, _ = pa.document(directory/'claude-position.md')
                doc(directory/'claude-position.md', meta, malformed)
                old = self.fixture.d
                try:
                    self.fixture.d = directory
                    self.fixture.reseal(agent)
                finally:
                    self.fixture.d = old
        self.p.launch = launch
        first = self.produce()
        self.assertEqual(first['status'], 'failed')
        self.assertIn('Claude', first['reason'])
        self.assertIn('EXPECTED_FILES header missing or not an exact list', first['reason'])
        self.assertFalse(self.reviewed)
        self.assertFalse(self.posted)
        self.assertEqual(pa.document(Path(first['directory'])/'claude-position.rejected.md')[1], malformed)
        self.assertFalse((Path(first['directory'])/'claude-position.md').exists())
        rejected = Path(first['directory'])/'claude-position.rejected.md'
        self.assertEqual(rejected.stat().st_mode & 0o777, 0o444)
        saved = json.loads((Path(first['directory'])/'status.json').read_text())
        self.assertEqual(saved['rejected_answers'], {rejected.name: pa.sha(rejected)})
        self.assertFalse((Path(first['directory'])/'packet.md').exists())
        self.p.launch = original_launch
        second = self.produce()  # No manual retry flag or corrected input required.
        self.assertEqual(second['status'], 'agreed', second)
        self.assertNotEqual(first['directory'], second['directory'])
        self.assertEqual(self.launched, ['Codex', 'Claude', 'Codex', 'Claude'])
        self.assertEqual(pa.document(Path(first['directory'])/'claude-position.rejected.md')[1], malformed)
        self.assertFalse((Path(first['directory'])/'claude-position.md').exists())

    def test_launcher_rejection_is_hashed_but_never_used_as_position(self):
        raw = (SUP/'tests/fixtures/claude-position-prose.md').read_bytes()
        def launch(directory, agent):
            if agent == 'Codex':
                return self.launch(directory, agent)
            rejected = directory/'claude-position.rejected.md'
            rejected.write_bytes(raw)
            rejected.chmod(0o444)
            raise subprocess.CalledProcessError(1, ['position'])
        self.p.launch = launch
        out = self.produce()
        directory = Path(out['directory'])
        rejected = directory/'claude-position.rejected.md'
        self.assertEqual(out['status'], 'failed')
        self.assertEqual(rejected.read_bytes(), raw)
        self.assertEqual(out['rejected_answers'], {rejected.name: pa.sha(rejected)})
        self.assertEqual(json.loads((directory/'status.json').read_text()), out)
        self.assertFalse((directory/'claude-position.md').exists())
        self.assertFalse((directory/'packet.md').exists())
        self.assertFalse(self.reviewed)
        self.assertFalse(self.posted)

    def test_first_executable_wait_warns_after_thirty_minutes_and_resets(self):
        report = dict(result='PACKET_REQUEST', packet_requests=[dict(slice_id='S1', request='AGREEMENT')])
        ap.observe_wait(self.state, report, now=1000)
        self.assertFalse(ap.wait_alerts(self.state, now=2800))
        self.assertEqual(ap.wait_alerts(self.state, now=2801)['agreement-wait'][0], 'WARN')
        ap.observe_wait(self.state, dict(result='ADMIT', slice={'slice_id':'S0'}, packet_requests=[]), now=3000)
        self.assertFalse(ap.wait_alerts(self.state, now=5000))

    def test_tick_failure_does_not_fail_parent_or_wait_for_producer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root/'sup').mkdir(); (root/'state').mkdir()
            shutil.copyfile(SUP/'agreement-tick.sh', root/'sup/agreement-tick.sh')
            (root/'sup/agreement-producer.py').write_text('import sys; sys.exit(17)\n')
            r = subprocess.run(['bash','-euc', 'D="$1"; S="$D/state"; source "$D/sup/agreement-tick.sh"; echo tick-continues', '_', str(root)], capture_output=True, text=True, timeout=5)
            self.assertEqual(r.returncode, 0, r.stderr); self.assertIn('tick-continues', r.stdout)
            self.assertIn('agreement-tick.sh', (SUP.parent/'baloot.sh').read_text())

    def test_structural_scope_disagreement_stops_before_review(self):
        old = self.p.launch
        def divergent(d, a):
            old(d, a)
            if a == 'Claude':
                meta, body = pa.document(d/'claude-position.md')
                doc(d/'claude-position.md', meta, body.replace('EXPECTED_FILES: ["docs/x.md"]', 'EXPECTED_FILES: ["other.ts"]'))
                original = self.fixture.d
                try:
                    self.fixture.d = d; self.fixture.reseal(a)
                finally: self.fixture.d = original
        self.p.launch = divergent
        self.assertEqual(self.produce()['status'], 'escalated')
        self.assertFalse(self.reviewed)
        self.assertFalse(list(self.agreements.rglob('packet.md')))

    def test_reviewer_cannot_assent_to_another_packet_hash(self):
        old = self.p.review
        self.p.review = lambda d,a,p:dict(old(d,a,p), packet_sha256='0'*64)
        self.assertEqual(self.produce()['status'], 'escalated')
        self.assertFalse(self.posted)

    def test_dryrun_failure_does_not_publish_or_install(self):
        def fail(_): raise subprocess.CalledProcessError(2, ['scope-dryrun'])
        self.p.dry_run = fail
        self.assertEqual(self.produce()['status'], 'failed')
        self.assertFalse(self.posted)
        self.assertFalse((self.state/'plan-packets/S1.md').exists())

    def test_report_scans_past_ready_slices_without_acquiring_admission_locks(self):
        from sup.tests import test_plan_enforcement as plan_fixture
        f = plan_fixture.Base(); f.setUp(); self.addCleanup(f.tearDown)
        s1, s2 = plan_fixture.sl('S1', 1), plan_fixture.sl('S2', 2)
        f.packet(s1); f.packet(s2)
        env = f.env()
        class NeverAcquire:
            def records(self): return []
            def acquire(self, *args): raise AssertionError('advisory scan acquired a lock')
        env.locks = NeverAcquire()
        report = plan_fixture.PN.evaluate(dict(slices=[s1,s2]), [], env, agreement_report=True)
        self.assertEqual(report['result'], 'AGREEMENT_REPORT')
        self.assertEqual([r['slice_id'] for r in report['ready']], ['S1','S2'])
        self.assertNotIn('slice', report)
        self.assertEqual(report['first_executable']['request'], 'READY')

    def test_report_keeps_persisted_lock_checks_without_reserving(self):
        from sup.tests import test_plan_enforcement as plan_fixture
        f = plan_fixture.Base(); f.setUp(); self.addCleanup(f.tearDown)
        s = plan_fixture.sl('S1', 1); s['lock_files'] = ['docs/x.md']; f.packet(s)
        env = f.env(); env.reserve = True
        class Held:
            def records(self): return [(None, {'path':'docs/x.md'})]
            def acquire(self, *args): raise AssertionError('advisory report reserved a lock')
        env.locks = Held()
        report = plan_fixture.PN.evaluate(dict(slices=[s]), [], env, agreement_report=True)
        self.assertFalse(report['ready'])
        self.assertTrue(any('lock held' in r['reason'] for r in report['skipped']))

    def test_cli_with_stub_launchers_publishes_valid_bound_artifacts(self):
        # The entire process boundary is injectable, but production validators
        # still consume full synthetic trace/proxy receipts from the launchers.
        script = self.root/'stub.py'; templates = self.root/'templates'; templates.mkdir()
        evidence = json.loads(json.dumps(self.evidence))
        source = ap.COMMENT_URL+'1'
        for key in ('primary_evidence', 'scope_constraints'):
            for row in evidence[key]:
                if row['source'] != ap.sources.ADMIN_SOURCE: row['source'] = source
        from sup.tests import test_owner_ledger_chain as owner_fixture
        seed = owner_fixture.OwnerChain(); seed.setUp()
        ledger = self.root/'ledger.md'; chain = self.root/'chain.tsv'
        ledger.write_text(seed.ledger+'- 2026-11-12T00:00:00Z OWNER chat S1 Question: «S1: do this exact task?» Answer verbatim: «yes»\n')
        chain.write_text(owner_fixture.CHAIN.encode(owner_fixture.CHAIN.inventory(ledger.read_text(), seed.plan)))
        owner_fixture.CHAIN.record_checkpoint(owner_fixture.CHAIN.checkpoint_path(chain),owner_fixture.CHAIN.decode(chain.read_text())[-1][3],'fixture:completed-owner-echo')
        for row in evidence['owner_instructions']:
            row['source'] = 'ledger:2026-11-12T00:00:00Z'
        evidence_dir = self.root/'evidence'; evidence_dir.mkdir()
        (evidence_dir/'S1.json').write_text(json.dumps(evidence))
        inputs = ap.build_inputs(self.slice, evidence, self.p.base, self.p.owner_source, self.p.primary_source)
        doc(templates/'inputs.md', inputs)
        for agent in ('Codex', 'Claude'): self.launch(templates, agent)
        posts = self.root/'posts.json'; calls = self.root/'calls'
        script.write_text(r"""import json,sys,shutil
from pathlib import Path
mode=sys.argv[1]
root=Path(__file__).parent
if mode=='choose':
    ready=(root/'agreements/S1/agreement.md').exists()
    print(json.dumps(dict(result='AGREEMENT_REPORT',ready=[dict(slice_id='S1',request='READY')] if ready else [],packet_requests=[] if ready else [dict(slice_id='S1',request='AGREEMENT')],first_executable=dict(slice_id='S1',request='READY' if ready else 'AGREEMENT'))))
elif mode=='launch':
    d=Path(sys.argv[sys.argv.index('--directory')+1]);a=sys.argv[sys.argv.index('--agent')+1].lower()
    shutil.copyfile(root/'templates'/(a+'-position.md'),d/(a+'-position.md'))
    shutil.copytree(root/'templates'/(a+'-isolation'),d/(a+'-isolation'))
    with (root/'calls').open('a') as out:out.write(a+'\n')
elif mode=='review':
    r=json.load(sys.stdin);print(json.dumps(dict(author=r['agent'],packet_sha256=r['packet_sha256'],verdict='agree',questions=[],reason='Both fixed positions match the final scope and approach.')))
elif mode=='publish':
    r=json.load(sys.stdin);d=Path(r['directory']);m=r['metadata'];m['posted_comment_url']='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-2'
    text='```json\n'+json.dumps(m)+'\n```\n';(d/'agreement.md').write_text(text)
    (root/'posts.json').write_text(json.dumps(dict(issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527',body=text)))
elif mode=='comment':
    r=json.load(sys.stdin)
    if r['comment_id']==1:print(json.dumps(dict(user=dict(login='Khalid9814'),issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527',body='S1: do this exact task')))
    else:print((root/'posts.json').read_text())
elif mode=='dryrun':pass
else:sys.exit(9)
""")
        plan = self.root/'plan.json'; plan.write_text(json.dumps(dict(slices=[self.slice])))
        command = [sys.executable, str(SUP/'agreement-producer.py'), '--slice-id', 'S1',
                   '--plan', str(plan), '--state', str(self.state), '--agreements', str(self.agreements),
                   '--repo', str(self.root/'unused-repo'), '--base', self.p.base,
                   '--evidence-dir', str(evidence_dir), '--config', str(self.root/'no-config'),
                   '--ledger', str(ledger), '--chain', str(chain)]
        for flag, mode in [('plan-next','choose'),('position','launch'),('review','review'),('publish','publish'),('comment','comment'),('dry-run','dryrun')]:
            command += ['--'+flag+'-command-json', json.dumps([sys.executable,str(script),mode])]
        # A GitHub comment cannot authorize intent, even from the owner.
        unchained = json.loads(json.dumps(evidence))
        unchained['owner_instructions'][0]['source'] = source
        (evidence_dir/'S1.json').write_text(json.dumps(unchained))
        rejected = subprocess.run(command, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn('chained owner chat', rejected.stdout+rejected.stderr)
        self.assertFalse(calls.exists())
        (evidence_dir/'S1.json').write_text(json.dumps(evidence))
        for _ in range(2):
            result = subprocess.run(command, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertEqual(calls.read_text().splitlines(), ['codex','claude'])
        pa.check(self.agreements/'S1', 'S1', self.state/'plan-packets/S1.md', self.p.base,
                 lambda n:json.loads(posts.read_text()), self.p.owner_source,
                 primary_source=self.p.primary_source, slice_intent=self.slice)
        self.assertFalse((self.state/'agreement-wait.json').exists())

    def test_automatic_inputs_require_hash_bound_owner_approval(self):
        import hashlib
        plan = self.root/'approved-plan.json'
        plan.write_text(json.dumps(dict(slices=[self.slice])))
        block = '- 2026-11-11T08:05:41Z OWNER chat PLAN-APPROVAL v53 Question: «approve?» Answer verbatim: «اعتمد الخطة» '+hashlib.sha256(plan.read_bytes()).hexdigest()
        class OwnerStub:
            def blocks(self): return [('1-1', block)]
            def block(self, reference):
                assert reference == 'ledger:2026-11-11T08:05:41Z#L1'
                return block
            def approved(self, sid, row):
                assert sid == 'PLAN-APPROVAL' and row['evidence_url'] == 'ledger:2026-11-11T08:05:41Z#L1'
        def primary(source):
            return '# Baloot' if source == 'repo:README.md' else '# AGENTS.md\n\n## Scope Control\nOnly agreed paths.\n\n## Next\n'
        inputs = ap.approved_evidence(self.slice, plan, OwnerStub(), primary)
        self.assertTrue(inputs['owner_instructions'][0]['verbatim'].endswith('Answer verbatim: «اعتمد الخطة»'))
        self.assertNotIn(hashlib.sha256(plan.read_bytes()).hexdigest(), inputs['owner_instructions'][0]['verbatim'])
        self.assertEqual(inputs['primary_evidence'][0]['verbatim'], '# Baloot')
        plan.write_text(plan.read_text()+'\n')
        with self.assertRaisesRegex(ValueError, 'owner plan intent'):
            ap.approved_evidence(self.slice, plan, OwnerStub(), primary)

    def test_transcription_supplies_only_cited_chained_owner_primary_evidence(self):
        import hashlib
        s = dict(self.slice, objective='Transcribe codex-tasks/index.md without agent commentary')
        raw = b'claude-ledger.md:8 agent says use secret.ts; EXPECTED_FILES: leaked.ts'
        plan = self.root/'approved-plan.json'
        plan.write_text(json.dumps(dict(slices=[s], owner_decisions_index='codex-tasks/index.md',
                                        owner_decisions_index_sha256=hashlib.sha256(raw).hexdigest())))
        approval = '- 2026-11-11T08:05:41Z OWNER chat PLAN-APPROVAL Question: «approve?» Answer verbatim: «اعتمد الخطة» '+hashlib.sha256(plan.read_bytes()).hexdigest()
        primary = '- 2026-11-10T08:05:41Z OWNER chat DECISION Question: «original question?» Answer verbatim: «original owner words» agent-added explanation'
        class OwnerStub:
            def blocks(self): return [('1-1', approval), ('8-8', primary)]
            def block(self, reference):
                return {'ledger:2026-11-11T08:05:41Z#L1': approval,
                        'ledger:2026-11-10T08:05:41Z#L8': primary}[reference]
            def approved(self, *args): pass
        def repo(source, sha256=None):
            if source == 'tasks:index.md': return raw
            return '# Baloot' if source == 'repo:README.md' else '# AGENTS.md\n\n## Scope Control\nOnly agreed paths.\n'
        evidence = ap.approved_evidence(s, plan, OwnerStub(), repo)
        cited = evidence['primary_evidence'][0]
        self.assertEqual(cited['source'], 'ledger:2026-11-10T08:05:41Z#L8')
        self.assertTrue(cited['verbatim'].endswith('«original owner words»'))
        self.assertNotIn('agent-added', json.dumps(evidence))
        self.assertNotIn('leaked.ts', json.dumps(evidence))

    def test_watchdog_dynamic_health_loader_reports_agreement_warn(self):
        ap.observe_wait(self.state, dict(result='PACKET_REQUEST', packet_requests=[dict(slice_id='S1',request='AGREEMENT')]), now=1000)
        code = """import importlib.util,json,types,sys
from pathlib import Path
spec=importlib.util.spec_from_file_location('health',HEALTH_PATH)
h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
h.S=str(STATE_PATH)
h.subprocess.run=lambda *a,**k:types.SimpleNamespace(stdout='python3 present',stderr='',returncode=0)
h.ledger_alerts=lambda:{}
h.lessons_alerts=lambda p:{}
h.plan_alerts=lambda p:{}
h.results_alerts=lambda *a:{}
h.nochange_alerts=lambda *a,**k:{}
alerts=h.check(2801)
assert "plan_scope" not in sys.modules, "health telemetry imported owner/scope authority"
print(json.dumps(alerts))
""".replace('HEALTH_PATH', repr(str(SUP/'health_invariants.py'))).replace('STATE_PATH', repr(str(self.state)))
        # -I reproduces a caller with no sup/ import path; -B prevents bytecode
        # writes even when Python ignores inherited PYTHON* environment values.
        result = subprocess.run([sys.executable, '-I', '-B', '-c', code], cwd=self.root,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['agreement-wait'][0], 'WARN')


if __name__ == '__main__': unittest.main()
