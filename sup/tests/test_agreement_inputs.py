"""Generator provenance, missing facts, and absent-only publication."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import agreement_inputs as ai
import agreement_producer as producer
import agreement_sources as sources
from plan_owner import Owner


class AgreementInputs(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.row = dict(slice_id='S1', objective='Remove the workload cause.',
                        acceptance='The complete-trace test finishes within its existing deadline.',
                        expected_files=['apps/api/trace.spec.ts'], depends_on=['PRE'])
        self.plan = dict(version='v53', slices=[self.row])
        self.base = 'b'*40
        self.files = {
            'AGENTS.md': '# AGENTS.md\n- Change only EXPECTED_FILES.\n\n'
                         '## Root-Cause Fixes\nRemove the cause; never widen the timeout.\n\n'
                         '## Library-First Implementation\nUse installed libraries; record admission before coding.\n',
            'docs/agents/TASK_WORKFLOW.md': '## Scope Control\nOnly listed files may change.\n\n## Other\nOther policy.\n',
        }
        self.owner = Mock(spec=Owner)
        self.blocks = []
        self.owner.blocks.side_effect = lambda: self.blocks
        self.owner.block.side_effect = self.owner_block
        self.git_calls = []
        git_patch = patch.object(ai, 'git', self.git)
        git_patch.start(); self.addCleanup(git_patch.stop)
        root_patch = patch.object(sources, 'TASKS', self.root)
        root_patch.start(); self.addCleanup(root_patch.stop)
        self.pin_patch = None
        self.save_plan()

    def save_plan(self):
        self.raw = json.dumps(self.plan, ensure_ascii=False, indent=2).encode()
        self.digest = hashlib.sha256(self.raw).hexdigest()
        (self.root/sources.V53_FILE).write_bytes(self.raw)
        if self.pin_patch:
            self.pin_patch.stop()
        self.pin_patch = patch.object(sources, 'V53_SHA256', self.digest)
        self.pin_patch.start()
        self.addCleanup(self.pin_patch.stop)
        self.approval = ('- 2026-11-11T08:05:41Z OWNER chat PLAN-APPROVAL v53 '
                         'Question: «Approve v53?» Answer verbatim: «اعتمد الخطة» '
                         '(master-plan-v53.json sha256 '+self.digest+'). Agent commentary.')
        self.blocks = [('2328-2328', self.approval)]

    def owner_block(self, ref):
        for span, block in self.blocks:
            source = 'ledger:'+ai.CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
            if source == ref:
                return block
        raise ValueError('missing chained owner source')

    def git(self, repo, *args):
        self.git_calls.append(args)
        if args[0] == 'rev-parse':
            return (self.base+'\n').encode()
        if args[0] == 'ls-tree':
            self.assertEqual(args[3], self.base)
            return ('\n'.join(p for p in self.files if p.startswith('docs/agents/'))+'\n').encode()
        self.assertEqual(args[0], 'show')
        commit, path = args[1].split(':', 1)
        self.assertEqual(commit, self.base)
        if path not in self.files:
            raise subprocess.CalledProcessError(128, args)
        return self.files[path].encode()

    def generate(self, **kwargs):
        return ai.generate('S1', tasks=self.root, owner=self.owner, **kwargs)

    def manifest(self, directory=None):
        return json.loads(((directory or self.root/'agreement-inputs')/'S1.json').read_text())

    def primary(self, source, digest=None):
        if source.startswith('tasks:'):
            return sources.read_tasks(source, digest)
        if source.startswith('repo:'):
            return self.files[source[5:]]
        return self.owner.block(source)

    def test_exact_plan_fields_scope_and_producer_validation(self):
        result = self.generate()
        self.assertEqual(result['status'], 'created')
        evidence = self.manifest()
        self.assertEqual(set(evidence), producer.EVIDENCE_KEYS)
        self.assertEqual(evidence['open_questions'], [])
        self.assertEqual(evidence['primary_evidence'], [dict(source='tasks:'+sources.V53_FILE, sha256=self.digest)])
        raw = sources.validate_row('primary_evidence', evidence['primary_evidence'][0], self.row['objective'], self.primary)
        self.assertEqual(json.loads(raw)['slices'][0], self.row)
        self.assertEqual(evidence['owner_instructions'][0]['verbatim'], self.approval.split(' (master-plan')[0])
        self.assertNotIn('Agent commentary', json.dumps(evidence))
        scope = evidence['scope_constraints']
        for title in ('Root-Cause Fixes', 'Library-First Implementation', 'Scope Control'):
            self.assertTrue(any('## '+title+'\n' in r['verbatim'] for r in scope))
        for row in scope:
            if row['source'] == sources.ACCEPTANCE_SOURCE:
                self.assertEqual(row, sources.acceptance_constraint())
            else:
                self.assertIn(row['verbatim'], self.files[row['source'][5:]])
        inputs = producer.build_inputs(self.row, evidence, self.base, self.owner.block, self.primary)
        with tempfile.TemporaryDirectory() as temp:
            producer.write_doc(Path(temp)/'inputs.md', inputs)
            text = (Path(temp)/'inputs.md').read_text()
            for required in ('measurable VERIFICATION', 'SAFETY_CHECK', 'sealed rules_version',
                             'referenced PRs/issues', 'Missing primary sources remain blocking'):
                self.assertIn(required, text)
            sources.snapshot_evidence(Path(temp), inputs, self.primary)
            self.assertEqual((Path(temp)/sources.evidence_name(evidence['primary_evidence'][0])).read_bytes(), self.raw)

    def test_missing_provider_outbox_keeps_question_open(self):
        owner = Mock(state=self.root, blocks=Mock(return_value=[]),
                     read_file=Mock(side_effect=lambda p, missing=None: p.read_bytes() if p.exists() else missing))
        manifest = dict(open_questions=['S1: provide another source.'], owner_instructions=[])
        self.assertEqual(ai._clarification_state(owner), {})
        self.assertEqual(ai.answered_inputs('S1', manifest, owner), manifest)
        question = 'Need the measured source?'
        rows = [dict(question=question, key=ai.question_key('S1', question)),
                dict(question=question, key=ai.question_key('S2', question), clarification={})]
        for row in rows:
            (self.root/'owner-telegram-state.json').write_text(json.dumps({'questions': {'row': row}}))
            self.assertEqual(ai.answered_inputs(
                'S1', dict(open_questions=[], owner_instructions=[]), owner)['open_questions'], [])

    def test_deterministic_bytes_and_measured_base(self):
        a, b = self.root/'a', self.root/'b'
        self.generate(output_dir=a, base=self.base)
        self.generate(output_dir=b, base=self.base)
        self.assertEqual((a/'S1.json').read_bytes(), (b/'S1.json').read_bytes())
        self.assertIn(('rev-parse', self.base+'^{commit}'), self.git_calls)

    def test_all_named_owner_and_plan_queue_scope_blocks_are_verified(self):
        for line, subject in [(2330, 'S1'), (2331, 'PLAN-SCOPE S1'), (2332, 'QUEUE-SCOPE for S1'), (2333, 'S10')]:
            self.blocks.append((f'{line}-{line}', f'- 2026-11-12T01:02:03Z OWNER chat {subject} Question: «Do it?» Answer verbatim: «نعم»'))
        self.generate()
        rows = self.manifest()['owner_instructions']
        self.assertEqual(len(rows), 4)
        calls = [c.args[0] for c in self.owner.block.call_args_list]
        self.assertTrue(all(r['source'] in calls for r in rows))
        self.assertFalse(any('#L2333' in r['source'] for r in rows))

    def test_owner_chain_and_individual_block_failure_become_questions(self):
        self.owner.blocks.side_effect = ValueError('chain checkpoint mismatch')
        self.generate()
        evidence = self.manifest()
        self.assertEqual(evidence['owner_instructions'], [])
        self.assertIn('chain checkpoint mismatch', ' '.join(evidence['open_questions']))
        self.owner.blocks.side_effect = lambda: self.blocks
        self.owner.block.side_effect = ValueError('TELEGRAM receipt mismatch')
        self.generate(output_dir=self.root/'other')
        self.assertIn('L2328', ' '.join(self.manifest(self.root/'other')['open_questions']))

    def test_missing_acceptance_is_derived_but_owner_gate_and_missing_source_block(self):
        del self.row['acceptance']
        self.row['owner_gate'] = 'OWN-TRACE'
        self.save_plan()
        self.generate()
        text = ' '.join(self.manifest()['open_questions'])
        self.assertNotIn('what measurable acceptance', text)
        self.assertEqual(len(self.manifest()['open_questions']), 1)
        self.assertIn('[owner-reserved:missing-owner-authority]', text)
        self.assertIn('OWN-TRACE', text)
        self.row['source_refs'] = ['tasks:missing.md']
        self.save_plan()
        self.generate(output_dir=self.root/'missing')
        questions = self.manifest(self.root/'missing')['open_questions']
        self.assertTrue(any('[missing-primary-source]' in q and 'tasks:missing.md' in q for q in questions))
        missing = next(q for q in questions if 'tasks:missing.md' in q)
        self.answer(missing, 'Use my answer instead of the missing source.')
        self.generate(output_dir=self.root/'answered-missing')
        self.assertIn(missing, self.manifest(self.root/'answered-missing')['open_questions'])

    def test_reported_slices_no_longer_need_owner_acceptance(self):
        del self.row['acceptance']
        for sid in ('LR119-F0', 'LR123-DIAG-1', 'V14-API04-LIVE', 'V14-API13-RT'):
            with self.subTest(sid=sid):
                self.row['slice_id'] = sid
                self.save_plan()
                manifest = ai.build(sid, self.raw, self.owner, Path('/repo'), self.base, self.root)
                self.assertEqual(manifest['open_questions'], [])
                self.assertIn(sources.acceptance_constraint(), manifest['scope_constraints'])

    def test_owner_reserved_rule_ambiguity_remains_an_explicit_plan_decision(self):
        question = 'S1: Missing game rule: which scoring rule governs the sealed rules_version?'
        self.row['open_questions'] = [question]
        self.save_plan()
        self.generate()
        pending = self.manifest()['open_questions']
        self.assertEqual(pending, ['S1: [owner-reserved:plan-decision] '+question])
        self.assertIn('Owner-Reserved Game-Rule Decisions', sources.ACCEPTANCE_DERIVATION)
        block = self.answer(pending[0], 'Use the explicitly approved scoring rule.')
        self.generate(output_dir=self.root/'rule-answer')
        answered = self.manifest(self.root/'rule-answer')
        self.assertEqual(answered['open_questions'], [])
        self.assertIn(dict(source='ledger:2026-11-12T01:02:03Z#L2330', verbatim=block), answered['owner_instructions'])

    def test_recorded_legacy_acceptance_answer_remains_an_owner_instruction(self):
        del self.row['acceptance']
        self.save_plan()
        question = ('S1: what measurable acceptance or cited primary source establishes completion of objective '+
                    json.dumps(self.row['objective'], ensure_ascii=False)+'?')
        block = self.answer(question, 'Keep the original deadline and use the full trace.')
        self.generate()
        manifest = self.manifest()
        self.assertEqual(manifest['open_questions'], [])
        self.assertIn(dict(source='ledger:2026-11-12T01:02:03Z#L2330', verbatim=block), manifest['owner_instructions'])
        producer.build_inputs(self.row, manifest, self.base, self.owner.block, self.primary)

    def test_row_citations_are_pinned_and_outputs_and_packets_are_excluded(self):
        data = b'primary evidence\r\n'
        (self.root/'trace.md').write_bytes(data)
        self.row['source_refs'] = ['tasks:trace.md', 'repo:docs/trace.md']
        self.row['objective'] += ' Create apps/api/trace.spec.ts.'
        self.row['packet_source'] = 'codex-tasks/packet.md'
        self.files['docs/trace.md'] = 'Measured trace.\n'
        self.save_plan()
        self.generate()
        evidence = self.manifest()
        self.assertEqual(evidence['open_questions'], [])
        self.assertEqual(len(evidence['primary_evidence']), 3)
        producer.build_inputs(self.row, evidence, self.base, self.owner.block, self.primary)
        (self.root/'packet.md').write_bytes(b'candidate packet')
        candidate = dict(source='tasks:packet.md', sha256=hashlib.sha256(b'candidate packet').hexdigest())
        with self.assertRaisesRegex(ValueError, 'not declared'):
            sources.validate_row('primary_evidence', candidate, self.row['objective'], self.primary)
        (self.root/'trace.md').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'sha256'):
            producer.build_inputs(self.row, evidence, self.base, self.owner.block, self.primary)

    def test_plan_pin_and_unrelated_objective_cannot_authorize_tasks(self):
        self.generate()
        row = self.manifest()['primary_evidence'][0]
        with self.assertRaisesRegex(ValueError, 'not declared'):
            sources.validate_row('primary_evidence', row, 'unrelated intent', self.primary)
        (self.root/sources.V53_FILE).write_bytes(self.raw+b' ')
        with self.assertRaisesRegex(ValueError, 'sha256'):
            self.generate(output_dir=self.root/'changed')
        self.assertFalse((self.root/'changed/S1.json').exists())

    def test_cited_task_pin_is_preserved_including_inline_pin_and_drift(self):
        raw = b'original cited trace'
        digest = hashlib.sha256(raw).hexdigest()
        (self.root/'trace.md').write_bytes(raw)
        self.row['source_refs'] = [dict(source='tasks:trace.md', sha256=digest),
                                   'tasks:trace.md@'+digest]
        self.save_plan()
        self.generate()
        evidence = self.manifest()
        self.assertEqual(evidence['open_questions'], [])
        self.assertIn(dict(source='tasks:trace.md', sha256=digest), evidence['primary_evidence'])
        (self.root/'trace.md').write_bytes(b'changed source')
        self.generate(output_dir=self.root/'drift')
        drift = self.manifest(self.root/'drift')
        self.assertEqual(len(drift['primary_evidence']), 1)
        self.assertIn('sha256 mismatch', ' '.join(drift['open_questions']))

    def test_cited_ledger_block_is_verified_as_primary_evidence(self):
        ref = 'ledger:2026-11-12T01:02:03Z#L2330'
        block = '- 2026-11-12T01:02:03Z OWNER chat TRACE-FACT Question: «Trace fact?» Answer verbatim: «نعم»'
        self.blocks.append(('2330-2330', block))
        self.row['evidence_refs'] = [ref]
        del self.row['acceptance']
        # Save the fixture plan without losing its additional owner record.
        self.save_plan()
        self.blocks.append(('2330-2330', block))
        self.generate()
        evidence = self.manifest()
        self.assertEqual(evidence['open_questions'], [])
        self.assertIn(dict(source=ref, verbatim=block), evidence['primary_evidence'])
        self.assertNotIn(ref, [r['source'] for r in evidence['owner_instructions']])
        self.owner.block.assert_any_call(ref)
        producer.build_inputs(self.row, evidence, self.base, self.owner.block, self.primary)

    def test_missing_policy_and_symlink_cited_file_are_questions(self):
        self.files['AGENTS.md'] = '# AGENTS.md\n'
        self.row['objective'] += ' See codex-tasks/link.md.'
        (self.root/'target.md').write_text('do not follow')
        (self.root/'link.md').symlink_to(self.root/'target.md')
        self.save_plan()
        self.generate()
        evidence = self.manifest()
        self.assertIn('tasks:link.md', ' '.join(evidence['open_questions']))
        self.assertIn('Library-First Implementation', ' '.join(evidence['open_questions']))
        self.assertEqual(len(evidence['primary_evidence']), 1)

    def test_existing_handwritten_file_and_dangling_link_are_untouched(self):
        directory = self.root/'agreement-inputs'; directory.mkdir()
        target = directory/'S1.json'
        original = b'hand-written bytes, not even JSON\r\n'
        target.write_bytes(original)
        self.assertEqual(self.generate()['status'], 'existing')
        self.assertEqual(target.read_bytes(), original)
        self.assertEqual(self.git_calls, [])
        self.owner.blocks.assert_not_called()
        target.unlink(); target.symlink_to(directory/'missing')
        self.assertEqual(self.generate()['status'], 'existing')
        self.assertTrue(target.is_symlink())

    def answer(self, question, answer, line=2330, key=None):
        key = ai.question_key('S1', question) if key is None else key
        block = ('- 2026-11-12T01:02:03Z OWNER chat '+key+
                 ' Question: «'+question+'» Answer verbatim: «'+answer+'»')
        self.blocks.append((f'{line}-{line}', block))
        return block

    def test_regeneration_consumes_exact_verified_free_text_answers(self):
        question = 'S1: Which trace should establish acceptance?'
        self.row['open_questions'] = [question]
        self.save_plan()
        self.generate()
        self.assertEqual(self.manifest()['open_questions'], ['S1: [owner-reserved:plan-decision] '+question])
        answer = 'Use docs/trace.md; احتفظ بالنص كما هو.'
        block = self.answer(question, answer)
        self.generate(output_dir=self.root/'regenerated')
        evidence = self.manifest(self.root/'regenerated')
        self.assertEqual(evidence['open_questions'], [])
        self.assertIn(dict(source='ledger:2026-11-12T01:02:03Z#L2330', verbatim=block), evidence['owner_instructions'])
        producer.build_inputs(self.row, evidence, self.base, self.owner.block, self.primary)

    def test_unverified_wrong_question_and_wrong_key_never_close_question(self):
        question = 'S1: exact question?'
        manifest = dict(owner_instructions=[], open_questions=[question])
        self.answer(question, 'Free text', key=ai.question_key('S10', question))
        self.answer(question+' changed', 'Free text', key=ai.question_key('S1', question))
        self.assertEqual(ai.answered_inputs('S1', manifest, self.owner), manifest)
        self.answer(question, 'Free text', line=2331)
        self.owner.block.side_effect = ValueError('TELEGRAM channel mismatch')
        self.assertEqual(ai.answered_inputs('S1', manifest, self.owner), manifest)
        self.owner.blocks.side_effect = ValueError('latest echoed checkpoint required')
        self.assertEqual(ai.answered_inputs('S1', manifest, self.owner), manifest)

    def test_latest_malformed_answer_does_not_revive_earlier_answer(self):
        question = 'S1: exact question?'
        manifest = dict(owner_instructions=[], open_questions=[question])
        self.answer(question, 'Earlier answer')
        self.answer(question, '   ', line=2331)
        self.assertEqual(ai.answered_inputs('S1', manifest, self.owner), manifest)
        self.blocks.pop()
        later = self.answer(question, 'Replacement answer', line=2332)
        result = ai.answered_inputs('S1', manifest, self.owner)
        self.assertEqual(result['open_questions'], [])
        self.assertEqual(result['owner_instructions'], [dict(source='ledger:2026-11-12T01:02:03Z#L2332', verbatim=later)])

    def test_real_owner_record_requires_chain_checkpoint_and_untampered_ledger(self):
        from sup.tests.test_owner_ledger_chain import OwnerChain
        from owner_record import record
        fixture = OwnerChain(); fixture.setUp()
        ledger, chain, plan = (self.root/name for name in ('ledger', 'chain', 'plan'))
        ledger.write_text(fixture.ledger); chain.write_text(fixture.text)
        plan.write_text(json.dumps(fixture.plan))
        state = self.root/'state'; state.mkdir()
        (state/'owner-approval-mode').write_text('both\n')
        question = 'S1: Which primary trace?'
        receipt = record(ledger, chain, plan, ai.question_key('S1', question), question,
                         'Use the complete measured trace.', timestamp='2026-11-12T01:02:03Z')
        owner = Owner(fixture.plan, ledger.read_text, chain.read_text, state=state)
        manifest = dict(owner_instructions=[], open_questions=[question])
        self.assertEqual(ai.answered_inputs('S1', manifest, owner), manifest)
        head = ai.CHAIN.decode(chain.read_text())[-1][3]
        ai.CHAIN.record_checkpoint(ai.CHAIN.checkpoint_path(chain), head, 'fixture:completed-owner-echo')
        resolved = ai.answered_inputs('S1', manifest, owner)
        self.assertEqual(resolved['open_questions'], [])
        self.assertEqual(resolved['owner_instructions'][0]['source'], receipt['reference'])
        ledger.write_text(ledger.read_text().replace('complete measured trace', 'tampered trace'))
        self.assertEqual(ai.answered_inputs('S1', manifest, owner), manifest)

    def test_racing_publication_never_overwrites_and_cleans_temporary_file(self):
        link = os.link
        def race(src, dst):
            Path(dst).write_bytes(b'other writer')
            link(src, dst)
        with patch.object(ai.os, 'link', race):
            self.assertEqual(self.generate()['status'], 'existing')
        directory = self.root/'agreement-inputs'
        self.assertEqual((directory/'S1.json').read_bytes(), b'other writer')
        self.assertEqual(sorted(p.name for p in directory.iterdir()), ['S1.json'])

    def test_cli_existing_file_and_bad_slice(self):
        directory = self.root/'agreement-inputs'; directory.mkdir()
        (directory/'S1.json').write_bytes(b'handwritten')
        result = subprocess.run([sys.executable, '-B', str(SUP/'agreement_inputs.py'), '--slice-id', 'S1',
                                 '--tasks', str(self.root)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['status'], 'existing')
        with self.assertRaisesRegex(ValueError, 'safe filename'):
            ai.generate('../escape', tasks=self.root)
        from sup.tests import test_owner_ledger_chain as chain_fixture
        seed=chain_fixture.OwnerChain();seed.setUp()
        self.plan.update(seed.plan);self.save_plan()
        ledger=self.root/'claude-ledger.md';chain=self.root/'owner-answers.chain.tsv'
        ledger.write_text(seed.ledger+'\n'*16+self.approval+'\n')
        rows=ai.CHAIN.inventory(ledger.read_text(),self.plan)
        chain.write_text(ai.CHAIN.encode(rows))
        checkpoint=self.root/'owner-answers.chain.tsv.checkpoint.json'
        ai.CHAIN.record_checkpoint(checkpoint,rows[-1][3],'fixture:unknown-slice')
        with patch.dict(os.environ,{'OWNER_CHAIN_CHECKPOINT':str(checkpoint)}):
            owner=Owner(self.plan,ledger.read_text,chain.read_text,state=self.root/'state')
            with self.assertRaisesRegex(ValueError, 'unknown/ambiguous'):
                ai.generate('UNKNOWN', tasks=self.root, owner=owner, state=self.root/'state')


if __name__ == '__main__':
    unittest.main()
