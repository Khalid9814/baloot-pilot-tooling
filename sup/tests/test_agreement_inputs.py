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
            self.assertIn(row['verbatim'], self.files[row['source'][5:]])
        inputs = producer.build_inputs(self.row, evidence, self.base, self.owner.block, self.primary)
        with tempfile.TemporaryDirectory() as temp:
            sources.snapshot_evidence(Path(temp), inputs, self.primary)
            self.assertEqual((Path(temp)/sources.evidence_name(evidence['primary_evidence'][0])).read_bytes(), self.raw)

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

    def test_missing_acceptance_owner_gate_and_missing_source_are_precise(self):
        del self.row['acceptance']
        self.row['owner_gate'] = 'OWN-TRACE'
        self.save_plan()
        self.generate()
        text = ' '.join(self.manifest()['open_questions'])
        self.assertIn('S1: what measurable acceptance', text)
        self.assertIn(self.row['objective'], text)
        self.assertIn('OWN-TRACE', text)
        self.row['source_refs'] = ['tasks:missing.md']
        self.save_plan()
        self.generate(output_dir=self.root/'missing')
        self.assertIn('tasks:missing.md', ' '.join(self.manifest(self.root/'missing')['open_questions']))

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
        with self.assertRaisesRegex(ValueError, 'unknown/ambiguous'):
            ai.generate('UNKNOWN', tasks=self.root, owner=self.owner)


if __name__ == '__main__':
    unittest.main()
