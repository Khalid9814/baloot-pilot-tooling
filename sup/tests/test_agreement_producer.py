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


from sup.tests.support.agreement_producer.rounds import RoundsMethods
from sup.tests.support.agreement_producer.owner import OwnerMethods
from sup.tests.support.agreement_producer.inputs import InputsMethods
from sup.tests.support.agreement_producer.failures import FailuresMethods
from sup.tests.support.agreement_producer.cli import CliMethods
from sup.tests.support.agreement_producer.evidence import EvidenceMethods


class ProducerTests(RoundsMethods, OwnerMethods, InputsMethods, FailuresMethods, CliMethods, EvidenceMethods, unittest.TestCase):
    _test_api = sys.modules[__name__]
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
        self.p.ask_owner = lambda key, question, *, context: self.owner_questions.append((key, question, context))
        self.owner_questions = []
        return snapshots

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


if __name__ == '__main__': unittest.main()
