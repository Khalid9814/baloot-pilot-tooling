"""Batch 8: authored evidence, complete queue scope and owner question polarity."""
from sup.tests.packet_receipt_fixture import write_receipt, install_helpers
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import merge_producer
import merge_record
from sup.tests.owner_fixture import write

H, D = 'a' * 40, 'b' * 64
TS = '2026-11-11T23:00:00Z'


class AuthoredEvidence(unittest.TestCase):
    def exercise(self, authored):
        pr = dict(number=7, state='open', head={'sha': H}, user={'login': 'author'}, body='(EXT)', title='fix (EXT)')
        c = {'html_url': 'claude', 'body': 'pass', 'id': 1}
        with tempfile.TemporaryDirectory() as td, \
             patch.object(merge_producer, 'pages', return_value=[c]), \
             patch.object(merge_producer, 'review_verdict', return_value=('PASS', 'claude')), \
             patch.object(merge_producer, 'latest_source', return_value=c), \
             patch.object(merge_producer, 'source_pass', return_value=True), \
             patch.object(merge_producer, 'source_ref', return_value={'published_sha256': D}), \
             patch('merge_independent.identity', return_value='EXT'), \
             patch.object(merge_record, 'assessment', side_effect=authored if isinstance(authored, Exception) else None, return_value=authored), \
             patch.object(merge_record, 'publish') as publish:
            value = merge_producer.produce(td, 7, H, pr=pr, plan_path=Path(td) / 'absent')
            publish.assert_not_called()
            return value

    def test_F007_reviews_cannot_create_missing_author_assessment(self):
        with self.assertRaisesRegex(ValueError, 'author assessment'):
            self.exercise(ValueError('missing author assessment'))

    def test_F007_queue_author_references_are_preserved(self):
        value = dict(slice_id='EXT', objective='Actual objective', author_assessment=dict(
            complete=True, head=H, assessment_text='Author checked this change', authored_by='author'),
            agreement={'url': 'authored agreement'}, decisions=['authored Claude', 'authored Codex'])
        self.assertEqual(self.exercise(value), value)


class QueueAdmission(unittest.TestCase):
    def run_gate(self, files, output='RESULT: CLEAR (open PRs + recent packets checked)', rc=0):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name); pilot = root / 'pilot'; (pilot / 'sup').mkdir(parents=True); install_helpers(pilot/'sup')
        (pilot / 'baloot-state/packet-ok').mkdir(parents=True)
        # G015: overlap tests begin with a valid hash-bound dry-run receipt.
        digest = 'a' * 64

        (root / 'product').mkdir()
        (pilot / 'sup/packet-hash.sh').write_text('echo '+digest+'\n')
        (pilot / 'sup/verifier-slice-check.py').write_text('print("not a verifier slice")\n')
        # Use real shared scope helpers when the gate imports them.
        shutil.copy2(SUP / 'nochange_preflight.py', pilot / 'sup/nochange_preflight.py')
        checker = root / 'overlap.py'
        checker.write_text('import sys\nfrom pathlib import Path\nPath('+repr(str(root / 'args'))+').write_text("\\n".join(sys.argv[1:]))\nprint('+repr(output)+')\nsys.exit('+str(rc)+')\n')
        source = (SUP / 'queue-gate.sh').read_text().replace('/home/khalid/work/baloot-autopilot3', str(pilot)).replace('/home/khalid/work/baloot-platform', str(root / 'product')).replace('/home/khalid/work/codex-tasks/devtools/overlapcheck.py', str(checker))
        script = root / 'gate.sh'; script.write_text(source)
        pk = root / 'packet'; pk.write_text('TASK_CODE: EXT\nEXPECTED_FILES: '+json.dumps(files)+'\nSAFETY_CHECK: checked\n')
        write_receipt(pilot/'baloot-state',pk,digest)
        result = subprocess.run(['bash', str(script), str(pk)], capture_output=True, text=True)
        return result, (root / 'args').read_text().splitlines() if (root / 'args').exists() else []

    def test_F048_only_explicit_clear_with_zero_exit_admits(self):
        for text, rc in [('RESULT: UNAVAILABLE', 2), ('RESULT: CLEAR', 124), ('', 0), ('RESULT: CONFLICT', 0), ('RESULT: CLEAR\nRESULT: UNAVAILABLE', 0)]:
            with self.subTest(text=text, rc=rc):
                result, _ = self.run_gate(['apps/a.ts'], text, rc)
                self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.run_gate(['apps/a.ts'])[0].returncode, 0)

    def test_F049_root_tsx_sql_and_extensionless_paths_are_checked_exactly(self):
        paths = ['package.json', 'AGENTS.md', 'apps/view.tsx', 'db/change.sql', 'Dockerfile']
        result, argv = self.run_gate(paths, 'RESULT: CONFLICT', 3)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(set(argv[2:]), set(paths))

    def test_F049_ambiguous_or_empty_scope_cannot_skip_overlap(self):
        for paths in [[], ['apps/*.ts'], ['../outside.ts'], ['--option'], ['apps/a.ts', 'apps/a.ts']]:
            with self.subTest(paths=paths):
                self.assertNotEqual(self.run_gate(paths)[0].returncode, 0)


class OwnerQuestion(unittest.TestCase):
    def check(self, question, kind='GITHUB-APPROVAL', extra=''):
        fields = f'pr=#4242 head={H}'+(f' diff={D}' if kind == 'GITHUB-APPROVAL' else '')
        line = f'- {TS} OWNER chat {kind} {fields} Question: «{question}» Answer verbatim: «yes»\n'
        with tempfile.TemporaryDirectory() as td:
            env = dict(os.environ, **write(td, line + extra))
            args = ['4242', H, D, TS] if kind == 'GITHUB-APPROVAL' else ['--merge', '4242', H, TS]
            return subprocess.run(['bash', str(SUP / 'ledger-approval-check.sh'), *args], env=env, capture_output=True, text=True)

    def test_F140_stop_question_is_not_permission(self):
        for kind in ['GITHUB-APPROVAL', 'MERGE-APPROVAL']:
            result = self.check(f'Stop .github change #4242 head={H[:12]} diff={D[:12]}?', kind)
            self.assertNotEqual(result.returncode, 0, result.stdout)

    def test_F140_positive_action_contracts_work(self):
        self.assertEqual(self.check(f'توافق على تعديل .github في #4242 head={H[:12]} diff={D[:12]}؟').returncode, 0)
        self.assertEqual(self.check(f'تدمج #4242 head={H[:12]}؟', 'MERGE-APPROVAL').returncode, 0)

    def test_F140_pilot_generated_numstat_question_is_accepted(self):
        q = f'توافق على تعديل .github في #4242؟ الرأس {H[:12]}، بصمة الفرق {D[:12]}، الملفات: .github/workflows/ci.yml (+3/-2), .github/CODEOWNERS (+1/-0) (+4/-2)'
        self.assertEqual(self.check(q).returncode, 0)
        self.assertNotEqual(self.check(q + ' but stop the change').returncode, 0)

    def test_F140_preexisting_positive_owner_decision_keeps_its_authority(self):
        captured = '- 2026-11-11T22:55:47Z OWNER chat GITHUB-APPROVAL pr=#1727 head=11521a465c3e54bd3f7c7e22d24a226e139b30e3 diff=e815c3412619ff02e7bc7155c481458419e4e2958748b1ca5280a8620db3c35d Question: «#1727: الرأس الجديد 11521a465c3e54bd3f7c7e22d24a226e139b30e3، بصمة فرق .github e815c3412619ff02e7bc7155c481458419e4e2958748b1ca5280a8620db3c35d. سؤال: توافق على فرق .github في #1727 على هذا الرأس؟ ردّك بـ اعتمد أو لا.» Answer verbatim: «اعتمد»'
        with tempfile.TemporaryDirectory() as td:
            env = dict(os.environ, **write(td, captured))
            result = subprocess.run(['bash', str(SUP / 'ledger-approval-check.sh'), '1727', '11521a465c3e54bd3f7c7e22d24a226e139b30e3', 'e815c3412619ff02e7bc7155c481458419e4e2958748b1ca5280a8620db3c35d', '2026-11-11T22:55:47Z'], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            # The compatibility admission is bound to every byte, including tuple.
            env = dict(os.environ, **write(td, captured.replace('Answer verbatim: «اعتمد»', 'Answer verbatim: «لا»')))
            result = subprocess.run(['bash', str(SUP / 'ledger-approval-check.sh'), '1727', '11521a465c3e54bd3f7c7e22d24a226e139b30e3', 'e815c3412619ff02e7bc7155c481458419e4e2958748b1ca5280a8620db3c35d', '2026-11-11T22:55:47Z'], env=env, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)

    def test_F141_later_same_tuple_refusal_invalidates_old_shell_approval(self):
        q = f'توافق على تعديل .github في #4242 head={H[:12]} diff={D[:12]}؟'
        extra = f'- 2026-11-11T23:01:00Z OWNER chat GITHUB-APPROVAL pr=#4242 head={H} diff={D} Question: «{q}» Answer verbatim: «لا»\n'
        self.assertNotEqual(self.check(q, extra=extra).returncode, 0)


class ReviewContract(unittest.TestCase):
    def test_F107_owner_approval_is_a_merge_prerequisite(self):
        text = (SUP.parent / 'autoreview/cloud/system.md').read_text()
        self.assertNotIn('any `.github` change whose bytes are not the owner-approved diff', text)
        self.assertIn('Owner .github approval is a separate merge prerequisite', text)

    def test_F127_reviewer_prepares_derived_dependencies(self):
        text = (SUP.parent / 'autoreview/cloud/system.md').read_text()
        for command in ['db:generate', 'build:rule-engine', 'build:game-protocol', 'flutter pub get --enforce-lockfile', 'VERDICT STALE']:
            self.assertIn(command, text)
        self.assertIn('reviewer infrastructure', text)


# Exercise the actual producer/writer/completion CLI with real temp Git history
# and authored references. Extend only this test's gh fixture for commit statuses.
from sup.tests import test_enforce_fix1_runtime as runtime


class AuthoredRuntime(unittest.TestCase):
    setUp = runtime.RuntimeMerge.setUp
    git = runtime.RuntimeMerge.git
    publish_comment = runtime.RuntimeMerge.publish_comment
    reference = runtime.RuntimeMerge.reference

    def publish(self):
        runtime.RuntimeMerge.publish(self)
        self.pr['user'] = {'login': 'fixture'}
        self.authored = json.loads(self.comments[runtime.BASE + '4']['body'])
        self.authored['pr'] = 7
        self.authored['author_assessment'].update(head=self.head, authored_by='fixture',
            assessment_text='Actual author validation, not a slot translation', scope=['a.txt'])
        self.pr['body'] = '(S)\nMERGE_ASSESSMENT: ' + json.dumps(self.authored) + '\n'
        stamp = '2026-11-11T00:00:00Z'
        self.data['head_comments'] = [dict(id=cid, html_url=f'https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-{cid}',
            issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/7', created_at=stamp, updated_at=stamp,
            user={'login': agent}, body=body) for cid, agent, body in [
                (18, 'fixture', 'Claude review PASS at head '+self.head),
                (19, 'fixture', f'Codex autopilot review on head `{self.head}`:\nVERDICT: APPROVE\n')]]
        (self.root / 'data.json').write_text(json.dumps(self.data))
        gh = self.bin / 'gh'
        gh.write_text(gh.read_text().replace('elif "/check-runs?" in path:pass', 'elif "/statuses?" in path:pass\nelif "/check-runs?" in path:pass'))
        AuthoredRuntime.qualify_review(self)

    def qualify_review(self):
        from sup.tests import review_fixture
        def api(endpoint,pages=False):
            if endpoint=='pulls/7':return self.pr
            if endpoint.startswith('pulls/7/comments'):return []
            if endpoint.startswith('issues/7/comments'):return self.data['head_comments']
            if endpoint.startswith('issues/comments/'):
                cid=endpoint.split('/')[-1]
                return next(c for c in self.comments.values() if str(c['id'])==cid)
            raise ValueError(endpoint)
        review_fixture.install(self.state,self.data['head_comments'][0],7,self.head,
                               comments=self.data['head_comments'],metadata=self.pr,api=api,context='CI (pull_request) / quality')
        (self.root/'data.json').write_text(json.dumps(self.data))
        gh=self.bin/'gh';text=gh.read_text()
        if 'elif "/pulls/7/comments"' not in text:
            text=text.replace('elif "/pulls/7" in path:', 'elif "/pulls/7/comments" in path:print("[]")\nelif "/pulls/7" in path:')
            gh.write_text(text)

    def producer_cli(self):
        return subprocess.run([sys.executable, str(SUP / 'merge_record.py'), '--produce', '--state', str(self.state),
            '--repo', str(self.repo), '--pr', '7', '--head', self.head], env=self.env, capture_output=True, text=True)

    def test_F007_real_cli_preserves_actual_author_assessment_and_agreement(self):
        result = self.producer_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads((self.state / 'merge-records' / f'7-{self.head}.json').read_text())
        self.assertEqual(record['author_assessment'], self.authored['author_assessment'])
        self.assertEqual(record['agreement'], self.authored['agreement'])
        self.assertEqual(record['source_decisions'], self.authored['decisions'])

    def test_F007_real_cli_missing_assessment_refuses_without_github_mutation(self):
        self.pr['body'] = '(S)\n'
        (self.root / 'data.json').write_text(json.dumps(self.data))
        before = (self.root / 'data.json').read_bytes()
        result = self.producer_cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('MERGE_ASSESSMENT required', result.stderr)
        self.assertEqual((self.root / 'data.json').read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
