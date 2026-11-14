"""Synthetic launcher receipts; no live model, GitHub or qualification claims."""
import importlib.util; from sup.checks.baloot_source import read_baloot
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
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
                          kind='PR', status='TODO', order=1, packet_state='TO_WRITE', expected_files=['docs/x.md'])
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
                             lambda packet:self.dryruns.append(packet.read_text()),
                             owner=SimpleNamespace(blocks=lambda: []))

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

    def debate_launcher(self, converge=2, malformed=False, mutate=False, adopt=False):
        old = self.p.launch
        snapshots = {}
        def launch(directory, agent):
            round_dir = directory.parent if directory.name in ('codex', 'claude') else directory
            number = int(round_dir.name.split('-')[-1]) if round_dir.name in [f'round-{n}' for n in range(1, 6)] else 1
            if number > 1:
                context = json.loads((directory/'revision.json').read_text())
                self.assertEqual(context['round'], number)
                self.assertEqual(set(context['positions']), {'Codex', 'Claude'})
                self.assertIn('APPROACH:', context['positions'][agent])
                for path, raw in snapshots.items():
                    self.assertEqual(path.read_bytes(), raw)
            old(directory, agent)
            path = directory/(agent.lower()+'-position.md')
            meta, body = pa.document(path)
            value = 'shared' if number >= converge else agent+' proposal'
            if number > 1 and adopt:
                peer = 'Claude' if agent == 'Codex' else 'Codex'
                value = pa.validate_position(context['positions'][peer])['APPROACH']
            body = body.replace('APPROACH: fixture', 'APPROACH: '+value)
            if malformed and number == 2 and agent == 'Claude':
                body = body.replace('RISKS:', 'BROKEN:')
            if number > 1:
                from agreement_debate import REVISION_ATTESTATION
                meta.update(role='revised-position', attestation=REVISION_ATTESTATION,
                            run_id=agent+'-run-'+str(number), instance_id=agent+'-instance-'+str(number))
                from agreement_debate import PROSE_KEYS
                peer = 'Claude' if agent == 'Codex' else 'Codex'
                before = {name: pa.validate_position(text) for name, text in context['positions'].items()}
                current = pa.validate_position(body) if not malformed or agent != 'Claude' or number != 2 else None
                meta['field_decisions'] = {
                    key: (dict(action='ADOPT', **{'from': peer}) if current and current[key] == before[peer][key]
                          else dict(action='OBJECTION', reason='The proposed '+key+' does not satisfy the task; retain this alternative.'))
                    for key in PROSE_KEYS if before[agent][key] != before[peer][key] or (adopt and key == 'APPROACH')}
                cfgpath = directory/(agent.lower()+'-isolation/config.json')
                cfg = json.loads(cfgpath.read_text())
                cfg['instance_id'] = meta['instance_id']
                cfg['position'].update(round=number, revision_sha256=pa.sha(directory/'revision.json'))
                cfgpath.write_text(json.dumps(cfg))
            doc(path, meta, body)
            original = self.fixture.d
            try:
                self.fixture.d = directory; self.fixture.reseal(agent)
            finally:
                self.fixture.d = original
            if number > 1:
                from isolation_audit import access_events, seal
                ev = directory/(agent.lower()+'-isolation')
                cfg = json.loads((ev/'config.json').read_text())
                rows = [json.loads(line) for line in (ev/'proxy.jsonl').read_text().splitlines()]
                for row in rows: row['run_id'] = meta['run_id']
                (ev/'proxy.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rows))
                _, complete = access_events(ev, cfg, 'prove')
                seal(ev, cfg, meta['run_id'], 'prove', 0, complete)
            if number == 1: snapshots[path] = path.read_bytes()
            if mutate and number == 2 and agent == 'Claude':
                next(iter(snapshots)).write_text('tampered')
        self.p.launch = launch
        self.p.ask_owner = lambda key, question: self.owner_questions.append((key, question))
        self.owner_questions = []
        return snapshots

    def test_debate_converges_after_revisions_and_preserves_first_round(self):
        saved = self.debate_launcher(converge=3)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(len(self.launched), 6)
        self.assertEqual([r['differences'] for r in out['rounds']], [['APPROACH'], ['APPROACH'], []])
        for path, raw in saved.items(): self.assertEqual(path.read_bytes(), raw)
        root = Path(out['directory'])
        self.assertEqual((root/'codex-position.md').read_bytes(), (root/'round-1/codex-position.md').read_bytes())
        self.assertIn('APPROACH: shared', (root/'packet.md').read_text())
        self.assertEqual(self.reviewed, ['Codex', 'Claude'])
        self.p.validate(self.agreements/'S1', self.slice, self.p.packet_path(self.slice))

    def test_debate_round_two_agrees(self):
        self.debate_launcher(converge=2)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(len(self.launched), 4)

    def test_nested_round_two_finalizes_through_live_review_reader(self):
        spec = importlib.util.spec_from_file_location('review_cli_nested', SUP/'agreement-producer.py')
        cli = importlib.util.module_from_spec(spec); spec.loader.exec_module(cli)
        self.debate_launcher(converge=2)
        def review(directory, agent, packet):
            assent = self.review(directory, agent, packet)
            if agent == 'Codex':
                return assent
            result = subprocess.CompletedProcess([], 0, json.dumps(dict(subtype='success', result=json.dumps(assent))))
            with patch.object(cli.subprocess, 'run', return_value=result) as run:
                answer = cli.review_live(directory, agent, packet, 'fixture')
            payload = json.loads(run.call_args.kwargs['input'].split('\n', 1)[1])
            for author in ('codex', 'claude'):
                self.assertIn('APPROACH: shared', payload['documents'][author+'-position.md'])
                self.assertFalse((directory/'round-2'/(author+'-position.md')).exists())
            return answer
        self.p.review = review
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(len(self.launched), 4)
        self.p.validate(self.agreements/'S1', self.slice, self.p.packet_path(self.slice))

    def failed_consensus(self):
        self.debate_launcher(converge=2)
        def fail(directory, agent, packet):
            raise FileNotFoundError(str(directory/'round-2/codex-position.md'))
        self.p.review = fail
        out = self.produce()
        self.assertEqual(out['status'], 'failed', out)
        self.assertEqual(out['rounds'][-1]['status'], 'agreed')
        self.assertFalse(self.reviewed)
        self.p.review = self.review
        return out

    def test_retry_resumes_retained_consensus_without_position_model_runs(self):
        first = self.failed_consensus()
        root = Path(first['directory'])
        saved = ap.debate.inventory(root/'round-2')
        with patch.object(self.p, 'launch', side_effect=AssertionError('must reuse retained positions')):
            out = self.produce(retry=True)
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(out['directory'], first['directory'])
        self.assertEqual(len(self.launched), 4)
        self.assertEqual(self.reviewed, ['Codex', 'Claude'])
        self.assertEqual(saved, ap.debate.inventory(root/'round-2'))
        self.p.validate(self.agreements/'S1', self.slice, self.p.packet_path(self.slice))

    def test_consensus_resume_rechecks_nested_round_before_any_model_call(self):
        first = self.failed_consensus()
        root = Path(first['directory'])
        (root/'round-2/codex/codex-position.md').write_text('tampered')
        with patch.object(self.p, 'launch', side_effect=AssertionError('no new positions')):
            out = self.produce(retry=True)
        self.assertEqual(out['status'], 'failed', out)
        self.assertIn('debate round changed files', out['reason'])
        self.assertEqual(out['directory'], first['directory'])
        self.assertFalse(self.reviewed)
        self.assertFalse(self.posted)

    def test_nested_positions_verify_after_sealed_replay_and_detect_tampering(self):
        from plan_agreement import sealed_directory
        self.debate_launcher(converge=2)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        class Provider:
            inputs = {}
            def file(self, path): return Path(path).read_bytes()
        provider = Provider()
        with sealed_directory(provider, self.agreements/'S1') as replay:
            self.p.validate(replay, self.slice, replay/'packet.md')
            answer = replay/'round-2/claude/claude-position.md'
            self.assertTrue(answer.is_file())
            self.assertIn('round-2/claude/claude-position.md', json.loads(next(
                raw for key, raw in provider.inputs.items() if key.startswith('agreement-inventory:'))))
            answer.write_text('tampered')
            with self.assertRaisesRegex(ValueError, 'debate round changed files'):
                self.p.validate(replay, self.slice, replay/'packet.md')

    def test_legacy_flat_revision_rounds_still_verify_and_review(self):
        from isolation_audit import access_events, seal
        self.debate_launcher(converge=2)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        root = Path(out['directory']); d = root/'round-2'
        # Reconstruct the old simultaneous flat revision protocol, with its
        # original shared revision context and freshly sealed fixture receipts.
        works = {agent: ap.debate.position_directory(d, agent, 2) for agent in ('Codex', 'Claude')}
        for agent in ('Codex', 'Claude'):
            name = agent.lower()
            work = works[agent]
            shutil.copyfile(work/(name+'-position.md'), d/(name+'-position.md'))
            ev = d/(name+'-isolation')
            shutil.copytree(work/(name+'-isolation'), ev)
            cfg = json.loads((ev/'config.json').read_text())
            cfg['position']['revision_sha256'] = pa.sha(d/'revision.json')
            (ev/'config.json').write_text(json.dumps(cfg))
            old = self.fixture.d
            try:
                self.fixture.d = d; self.fixture.reseal(agent)
            finally:
                self.fixture.d = old
            meta, _ = pa.document(d/(name+'-position.md'))
            rows = [json.loads(line) for line in (ev/'proxy.jsonl').read_text().splitlines()]
            for row in rows: row['run_id'] = meta['run_id']
            (ev/'proxy.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rows))
            _, complete = access_events(ev, cfg, 'prove')
            seal(ev, cfg, meta['run_id'], 'prove', 0, complete)
            shutil.rmtree(work)
        audit = json.loads((root/'debate.json').read_text()); audit.pop('protocol')
        # Legacy layout is an explicit historical contract, not a fallback for
        # a v2 round whose declared artifacts went missing.
        (root/'position-layout.json').unlink()
        for row in audit['rounds']:
            r = root/('round-'+str(row['round']))
            (r/'position-layout.json').unlink()
            row['files'] = ap.debate.inventory(r)
            ap.atomic_json(r/'status.json', row)
        ap.atomic_json(root/'debate.json', audit)
        comparison, body = pa.document(root/'comparison.md')
        comparison['debate_sha256'] = pa.sha(root/'debate.json')
        doc(root/'comparison.md', comparison, body)
        metadata, _ = pa.document(root/'agreement.md')
        metadata['comparison_sha256'] = pa.sha(root/'comparison.md')
        self.publish(root, metadata)
        self.p.validate(root, self.slice, root/'packet.md')
        spec = importlib.util.spec_from_file_location('review_cli_flat', SUP/'agreement-producer.py')
        cli = importlib.util.module_from_spec(spec); spec.loader.exec_module(cli)
        result = subprocess.CompletedProcess([], 0, json.dumps(dict(subtype='success', result='{}')))
        with patch.object(cli.subprocess, 'run', return_value=result) as run:
            cli.review_live(root, 'Claude', root/'packet.md', 'fixture')
        payload = json.loads(run.call_args.kwargs['input'].split('\n', 1)[1])
        self.assertIn('APPROACH: shared', payload['documents']['codex-position.md'])

    def test_explicit_reciprocal_adoption_converges_without_swapping(self):
        self.debate_launcher(converge=99, adopt=True)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual([r['differences'] for r in out['rounds']], [['APPROACH'], []])
        root = Path(out['directory'])
        for agent, peer in (('Codex', 'Claude'), ('Claude', 'Codex')):
            work = root/'round-2'/agent.lower()
            meta, body = pa.document(work/(agent.lower()+'-position.md'))
            self.assertEqual(meta['field_decisions']['APPROACH'], dict(action='ADOPT', **{'from': peer}))
            self.assertEqual(pa.validate_position(body)['APPROACH'], 'Claude proposal')
        self.assertIn('APPROACH: Claude proposal', (root/'packet.md').read_text())
        self.p.validate(self.agreements/'S1', self.slice, self.p.packet_path(self.slice))

    def test_prose_adoption_leaves_binding_disagreement_for_owner(self):
        path = self.fixture.d/'claude-position.md'
        meta, body = pa.document(path)
        doc(path, meta, body.replace('README_IMPACT: fixture', 'README_IMPACT: REQUIRED'))
        self.fixture.reseal('Claude')
        self.debate_launcher(converge=99, adopt=True)
        out = self.produce()
        self.assertEqual(out['status'], 'owner-decision', out)
        self.assertEqual(len(out['rounds']), 5)
        self.assertEqual(out['rounds'][-1]['differences'], ['README_IMPACT'])
        root = Path(out['directory'])
        self.assertIn('README_IMPACT: fixture', (root/'owner-A.md').read_text())
        self.assertIn('README_IMPACT: REQUIRED', (root/'owner-B.md').read_text())
        self.assertFalse(self.posted)

    def test_debate_five_rounds_queue_owner_question_once(self):
        self.debate_launcher(converge=99)
        out = self.produce()
        self.assertEqual(out['status'], 'owner-decision', out)
        self.assertEqual(len(self.launched), 10)
        self.assertEqual(len(out['rounds']), 5)
        self.assertEqual(self.owner_questions[0][1], 'Choose packet for S1: A (Codex) or B (Claude)?')
        root = Path(out['directory'])
        manifest = json.loads((root/'owner-candidates.json').read_text())
        for choice in ('A', 'B'):
            self.assertEqual(manifest['packets'][choice], pa.sha(root/('owner-'+choice+'.md')))
        for agent, choice in (('Codex', 'A'), ('Claude', 'B')):
            meta, body = pa.document(root/'round-5'/agent.lower()/(agent.lower()+'-position.md'))
            self.assertEqual(meta['field_decisions']['APPROACH']['action'], 'OBJECTION')
            self.assertIn('APPROACH: '+agent+' proposal', body)
            self.assertIn('APPROACH: '+agent+' proposal', (root/('owner-'+choice+'.md')).read_text())
        escalation = (self.state/'ESCALATE-agreement-S1').read_text()
        self.assertIn('النهج', escalation)
        self.assertIn('| Codex (A) | Claude (B) |', escalation)
        self.assertFalse(self.posted)
        self.produce()
        self.produce(retry=True)
        self.assertEqual(len(self.launched), 10)
        self.assertEqual(len(self.owner_questions), 1)

    def test_malformed_revision_and_changed_earlier_round_fail_closed(self):
        for kwargs in (dict(malformed=True), dict(mutate=True)):
            with self.subTest(kwargs=kwargs):
                self.debate_launcher(converge=3, **kwargs)
                out = self.produce(retry=True)
                self.assertEqual(out['status'], 'failed', out)
                self.assertEqual(out['rounds'][-1]['status'], 'failed')
                self.assertFalse(self.posted)
                self.assertFalse(self.reviewed)
                self.p.launch = self.launch

    def selection_owner(self, directory, answer='B', forged=False):
        from sup.tests.owner_fixture import write
        from plan_owner import Owner
        from agreement_debate import selection_key, selection_question
        key = selection_key('S1', pa.sha(directory/'owner-candidates.json'))
        block = ('- 2026-11-12T19:00:00Z OWNER chat '+key+' Question: «'+selection_question('S1')+
                 '» Answer verbatim: «'+answer+'»')
        write(self.root, block, chained=not forged)
        # Retain the chain path so Owner reads the fixture's independent echoed
        # checkpoint on every check, including publication and admission replay.
        return Owner(json.loads((self.root/'plan.json').read_text()),
                     (self.root/'ledger').read_text, (self.root/'chain.tsv').read_text, state=self.state)

    def test_owner_selected_packet_completes_publication(self):
        self.debate_launcher(converge=99)
        first = self.produce()
        self.assertEqual(first['status'], 'owner-decision', first)
        root = Path(first['directory'])
        self.p.owner = self.selection_owner(root)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(len(self.launched), 10)
        self.assertEqual((self.agreements/'S1/packet.md').read_bytes(), (root/'owner-B.md').read_bytes())
        comparison = pa.document(self.agreements/'S1/comparison.md')[0]
        self.assertEqual(comparison['resolution'], 'owner')
        self.p.validate(self.agreements/'S1', self.slice, self.p.packet_path(self.slice))
        # Admission rechecks the chain instead of trusting the saved selection.
        (self.root/'chain.tsv').write_text('forged')
        with self.assertRaises(ValueError):
            self.p.validate(self.agreements/'S1', self.slice, self.p.packet_path(self.slice))

    def test_owner_can_choose_codex_packet_too(self):
        self.debate_launcher(converge=99)
        first = self.produce(); root = Path(first['directory'])
        self.p.owner = self.selection_owner(root, answer='A')
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual((self.agreements/'S1/packet.md').read_bytes(), (root/'owner-A.md').read_bytes())

    def test_owner_selected_packet_requires_checkpoint_on_admission_replay(self):
        self.debate_launcher(converge=99)
        first = self.produce(); root = Path(first['directory'])
        self.p.owner = self.selection_owner(root)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        (self.root/'chain.tsv.checkpoint.json').unlink()
        with self.assertRaisesRegex(ValueError, 'echoed checkpoint'):
            self.p.validate(self.agreements/'S1', self.slice, self.p.packet_path(self.slice))

    def test_owner_choice_cannot_bypass_either_agents_unresolved_question(self):
        path = self.fixture.d/'claude-position.md'
        meta, body = pa.document(path)
        doc(path, meta, body.replace('UNRESOLVED_QUESTIONS: none', 'UNRESOLVED_QUESTIONS: Which game rule?'))
        self.fixture.reseal('Claude')
        self.debate_launcher(converge=99)
        first = self.produce(); root = Path(first['directory'])
        self.assertEqual(first['status'], 'owner-decision', first)
        self.p.owner = self.selection_owner(root, answer='A')
        out = self.produce()
        self.assertNotEqual(out['status'], 'agreed', out)
        self.assertIn('unresolved', out['reason'])
        self.assertFalse(self.posted)

    def test_tampered_candidate_is_a_failure(self):
        self.debate_launcher(converge=99)
        first = self.produce(); root = Path(first['directory'])
        self.p.owner = self.selection_owner(root)
        (root/'owner-B.md').write_text('forged packet')
        out = self.produce()
        self.assertEqual(out['status'], 'failed', out)
        self.assertFalse(self.posted)

    def test_wrong_manifest_hash_cannot_inherit_chained_selection(self):
        self.debate_launcher(converge=99)
        first = self.produce(); root = Path(first['directory'])
        self.p.owner = self.selection_owner(root)
        manifest = json.loads((root/'owner-candidates.json').read_text())
        (root/'owner-candidates.json').write_text(json.dumps(manifest))
        out = self.produce()
        self.assertEqual(out['status'], 'owner-decision', out)
        self.assertIn('candidate hashes', out['reason'])
        self.assertFalse(self.posted)

    def test_replay_refuses_tampered_round_without_rewriting_its_files(self):
        self.debate_launcher(converge=2)
        self.assertEqual(self.produce()['status'], 'agreed')
        d = self.agreements/'S1'
        answer = d/'round-2/claude/claude-position.md'
        answer.write_text('malformed tampering')
        with self.assertRaises(ValueError):
            self.p.validate(d, self.slice, self.p.packet_path(self.slice))
        self.assertEqual(answer.read_text(), 'malformed tampering')
        self.assertFalse((d/'round-2/claude/claude-position.rejected.md').exists())

    def test_forged_or_unverified_owner_selection_refuses(self):
        self.debate_launcher(converge=99)
        first = self.produce()
        self.assertEqual(first['status'], 'owner-decision', first)
        root = Path(first['directory'])
        self.p.owner = self.selection_owner(root, forged=True)
        out = self.produce()
        self.assertNotEqual(out['status'], 'agreed', out)
        self.assertFalse(self.posted)

    def test_output_validates_and_second_run_does_not_launch(self):
        out = self.produce(); self.assertEqual(out['status'], 'agreed')
        d = self.agreements/'S1'
        pa.check(d, 'S1', self.state/'plan-packets/S1.md', self.p.base,
                 lambda n:self.posted[n], self.p.owner_source, primary_source=self.p.primary_source,
                 slice_intent=self.slice, owner=self.p.owner)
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

    def test_effective_plan_expected_files_are_pilot_supplied(self):
        self.slice['expected_files'] = ['docs/another.md']
        for agent in ('Codex', 'Claude'):
            path = self.fixture.d/(agent.lower()+'-position.md')
            meta, body = pa.document(path)
            doc(path, meta, body.replace('["docs/x.md"]', '["docs/another.md"]'))
            self.fixture.reseal(agent)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(ap.exact_files(self.dryruns[0]), {'docs/another.md'})
        self.assertEqual(len(self.launched), 2)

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

    def test_launcher_stderr_reaches_failed_round_and_escalation(self):
        spec = importlib.util.spec_from_file_location('refusal_cli', SUP/'agreement-producer.py')
        cli = importlib.util.module_from_spec(spec); spec.loader.exec_module(cli)
        reason = 'ISOLATION REFUSED: actual access escaped the declared sandbox surface'
        for number in (1, 2):
            with self.subTest(round=number):
                self.p.launch = self.launch
                self.debate_launcher(converge=99)
                launch = self.p.launch
                def refuse(directory, agent):
                    round_dir = directory.parent if directory.name in ('codex', 'claude') else directory
                    current = 2 if round_dir.name == 'round-2' else 1
                    if current == number:
                        # Use the CLI's real subprocess adapter; no model/network.
                        cli.run([sys.executable, '-c', 'import sys;print('+repr(reason)+',file=sys.stderr);sys.exit(125)'])
                    return launch(directory, agent)
                self.p.launch = refuse
                out = self.produce()
                directory = Path(out['directory'])
                self.assertEqual(out['status'], 'failed')
                self.assertIn(reason, out['reason'])
                row = out['rounds'][-1]
                self.assertEqual(row['round'], number)
                self.assertEqual(row['reason'], out['reason'])
                self.assertEqual(json.loads((directory/'status.json').read_text())['reason'],out['reason'])
                self.assertEqual(json.loads((directory/f'round-{number}/status.json').read_text())['reason'],out['reason'])
                self.assertIn(reason,(self.state/'ESCALATE-agreement-S1').read_text())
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
            self.assertIn('agreement-tick.sh', read_baloot(SUP.parent/'baloot.sh'))

    def test_agent_scope_mismatch_cannot_be_hidden_by_pilot_scope(self):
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
        out = self.produce()
        self.assertEqual(out['status'], 'failed', out)
        self.assertEqual(out['rounds'][0]['differences'], ['EXPECTED_FILES'])
        self.assertFalse(self.dryruns)
        self.assertFalse(self.posted)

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
    print(json.dumps(dict(result='AGREEMENT_REPORT',ready=[dict(slice_id='S1',request='READY')] if ready else [],packet_requests=[] if ready else [dict(slice_id='S1',request='WRITE')],first_executable=dict(slice_id='S1',request='READY' if ready else 'WRITE'))))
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
        first = list(command)
        first[first.index('--slice-id'):first.index('--slice-id')+2] = ['--next', '1']
        for invocation in (first, command):
            result = subprocess.run(invocation, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertEqual(calls.read_text().splitlines(), ['codex','claude'])
        pa.check(self.agreements/'S1', 'S1', self.state/'plan-packets/S1.md', self.p.base,
                 lambda n:json.loads(posts.read_text()), self.p.owner_source,
                 primary_source=self.p.primary_source, slice_intent=self.slice, owner=self.p.owner)
        self.assertFalse((self.state/'agreement-wait.json').exists())

        # The real CLI launch/reporting boundary must retain stderr too. Every
        # path and command remains in this test's temporary state/fixture tree.
        failed_state = self.root/'refused-state'
        failed_agreements = self.root/'refused-agreements'
        failed_command = list(command)
        failed_command[failed_command.index('--state')+1] = str(failed_state)
        failed_command[failed_command.index('--agreements')+1] = str(failed_agreements)
        refusal = 'ISOLATION REFUSED: actual access escaped the declared sandbox surface'
        failed_command[failed_command.index('--position-command-json')+1] = json.dumps([
            sys.executable, '-c', 'import sys;print('+repr(refusal)+',file=sys.stderr);sys.exit(125)'])
        result = subprocess.run(failed_command,capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,1,result.stdout+result.stderr)
        failed = json.loads(result.stdout)[0]
        directory = Path(failed['directory'])
        self.assertIn(refusal,failed['reason'])
        self.assertIn(refusal,failed['rounds'][0]['reason'])
        self.assertIn(refusal,(directory/'codex-launcher.log').read_text())
        self.assertIn(refusal,(failed_state/'ESCALATE-agreement-S1').read_text())
        self.assertIn(refusal,json.loads((failed_state/'agreement-producer-alert.json').read_text())['reason'])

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
