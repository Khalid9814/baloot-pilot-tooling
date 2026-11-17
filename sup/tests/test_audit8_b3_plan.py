"""Chooser regressions for batch 3, using the pilot's existing offline fixtures."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import subprocess
import time
import unittest
from unittest.mock import patch
from sup.tests.test_audit8_b3_p1 import PN
from sup.tests.test_plan_enforcement import Base, sl, BASE
from plan_locks import Locks


class ParsingAndFreshness(unittest.TestCase):
    def test_f162_canonical_json_exact_paths(self):
        self.assertEqual(PN.parse_expected(['EXPECTED_FILES: ["apps/api/a.ts", "apps/api/b.ts"]']),
                         (['apps/api/a.ts', 'apps/api/b.ts'], []))
        for value in ('["../a.ts"]', '[1]', '{"a":"b"}', '["a.ts", null]', '["apps/*.ts"]'):
            with self.subTest(value=value):
                self.assertTrue(PN.parse_expected(['EXPECTED_FILES: '+value])[1])

    def test_f187_zero_distance_does_not_spawn_per_historical_pr(self):
        rows = [dict(number=n+1, merge_commit_sha=f'{n+1:040x}') for n in range(1500)]
        def git(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 0, '', '')
        with patch.object(PN.subprocess, 'run', side_effect=git) as run:
            self.assertEqual(PN.git_merges_since('fixture', BASE, rows), 0)
            self.assertLessEqual(run.call_count, 2)

    def test_f187_unmapped_commit_still_refuses_and_duplicates_are_invalid(self):
        def git(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 0, 'b'*40+'\n' if 'rev-list' in cmd else '', '')
        with patch.object(PN.subprocess, 'run', side_effect=git):
            with self.assertRaises(PN.Fatal): PN.git_merges_since('fixture', BASE, [])
            with self.assertRaises(PN.Fatal): PN.git_merges_since('fixture', BASE,
                [dict(number=1, merge_commit_sha='b'*40), dict(number=1, merge_commit_sha='b'*40)])
            self.assertEqual(PN.git_merges_since('fixture', BASE, [dict(number=1, merge_commit_sha='b'*40)]), 1)


class Publication(Base):
    def fixture(self):
        self.s = sl('S', 1, lock_files=['src/s.ts'])
        self.path = self.packet(self.s)
        self.plan = dict(generated='2026-11-10', slices=[self.s])
        self.environment = self.env()
        self.environment.locks = Locks(self.root/'locks', int(time.time()), [], lambda n: None, lambda sid: False)
        self.directory = self.root/'handoff'; self.directory.mkdir()
        self.args = ['--plan', str(self.root/'plan.json'), '--state', str(self.state),
                     '--completions', str(self.root/'completions.tsv')]
        (self.root/'plan.json').write_text(json.dumps(self.plan))

    def call(self, *args):
        with patch.object(PN, 'executable_problems', return_value=[]), \
             patch.object(PN, 'real_env', return_value=self.environment), contextlib.redirect_stdout(io.StringIO()):
            return PN.main([*self.args, *args])

    def test_f183_diagnostic_selection_never_acquires_locks(self):
        self.fixture()
        self.assertEqual(self.call(), 0)
        self.assertEqual(self.environment.locks.records(), [])

    def test_f183_failed_final_handoff_releases_only_attempt_locks(self):
        self.fixture()
        with patch.object(PN, 'write_handoff', side_effect=PN.Fatal('injected publication failure')):
            self.assertEqual(self.call('--slice-id', '--handoff-dir', str(self.directory)), 2)
        self.assertEqual(self.environment.locks.records(), [])
        self.assertEqual(self.call('--slice-id', '--handoff-dir', str(self.directory)), 0)

    def test_f183_second_file_failure_restores_both_prior_files(self):
        self.fixture()
        for name in ('task-packet.md', 'chosen-item.txt'):
            (self.directory/name).write_bytes(b'previous '+name.encode())
        admitted = PN.evaluate(self.plan, [], self.environment)['slice']
        replace = PN.os.replace
        def fail_second(src, dst):
            if Path(dst).name == 'chosen-item.txt': raise OSError('injected second rename failure')
            return replace(src, dst)
        with patch.object(PN.os, 'replace', side_effect=fail_second):
            with self.assertRaises(OSError): PN.write_handoff(self.directory, admitted, self.environment)
        for name in ('task-packet.md', 'chosen-item.txt'):
            self.assertEqual((self.directory/name).read_bytes(), b'previous '+name.encode())

    def test_f175_revalidation_runs_after_agreement_before_publication(self):
        self.fixture()
        def moved(): raise PN.Fatal('main or open PR snapshot moved')
        self.environment.revalidate = moved
        self.assertEqual(self.call('--slice-id', '--handoff-dir', str(self.directory)), 2)
        self.assertFalse((self.directory/'chosen-item.txt').exists())
        self.assertEqual(self.environment.locks.records(), [])

    def test_f190_slice_id_refusal_keeps_exact_durable_remedy(self):
        self.fixture(); self.path.unlink()
        self.assertEqual(self.call('--slice-id'), 1)
        path = self.state/'plan-next-action.json'
        action = json.loads(path.read_text())
        raw=(self.state/action['result_path']).read_bytes()
        self.assertEqual(len(raw),action['result_bytes'])
        self.assertEqual(hashlib.sha256(raw).hexdigest(),action['result_sha256'])
        report=json.loads(raw)
        self.assertEqual(report['packet_requests'][0]['slice_id'], 'S')
        self.assertEqual(report['packet_requests'][0]['request'], 'WRITE')
        before = path.stat().st_mtime_ns
        self.assertEqual(self.call('--slice-id'), 1)
        self.assertEqual(path.stat().st_mtime_ns, before)
        self.packet(self.s)
        self.assertEqual(self.call('--slice-id', '--handoff-dir', str(self.directory)), 0)
        self.assertFalse(path.exists())

    def test_f183_history_failure_restores_handoff_and_releases_locks(self):
        self.fixture()
        for name in ('task-packet.md', 'chosen-item.txt'):
            (self.directory/name).write_bytes(b'old '+name.encode())
        original_open = Path.open
        def fail_log(path, *args, **kw):
            if path == self.state/'plan-admissions.jsonl' and args and args[0] == 'a':
                raise OSError('injected admission history failure')
            return original_open(path, *args, **kw)
        with patch.object(Path, 'open', new=fail_log):
            self.assertEqual(self.call('--slice-id', '--handoff-dir', str(self.directory)), 2)
        for name in ('task-packet.md', 'chosen-item.txt'):
            self.assertEqual((self.directory/name).read_bytes(), b'old '+name.encode())
        self.assertEqual(self.environment.locks.records(), [])

    def test_f183_cleanup_preserves_a_bound_or_foreign_holder(self):
        self.fixture()
        self.environment.reserve = True
        PN.evaluate(self.plan, [], self.environment)
        self.environment.locks.bind('S', 11)
        PN.release_attempt(self.environment)
        rows = self.environment.locks.records()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1]['pr'], 11)


class LiveFreshness(Base):
    def test_f175_real_adapter_rejects_changed_main_open_prs_and_queue(self):
        import argparse
        self.plan = dict(generated='2026-11-10', slices=[sl('S', 1)])
        path = self.root/'plan.json'; path.write_text(json.dumps(self.plan))
        a = argparse.Namespace(state=str(self.state), repo=str(self.root), plan=str(path),
            completions=str(self.root/'completions'), receipt=str(self.root/'receipt'),
            agreements=str(self.root/'agreements'), prs_json=None, merged_json=None,
            merged_since=None, plan_obj=self.plan)
        main = [BASE]; prs = []
        def process(args, **kw):
            out = BASE+'\n' if 'rev-parse' in args else main[0]+' refs/heads/main\n' if 'ls-remote' in args else ''
            return subprocess.CompletedProcess(args, 0, out, '')
        with patch.object(PN, 'TASKS', self.root), patch.object(PN, 'gh', side_effect=lambda *_: json.dumps(prs)), \
             patch.object(PN, 'fetch_all_merged', return_value=[]), patch.object(PN.subprocess, 'run', side_effect=process):
            env = PN.real_env(a)
            env.revalidate()
            with env.publication(): pass
            import fcntl
            with (self.state.parent/'.baloot.lock').open('a') as held:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(PN.Fatal):
                    with env.publication(): pass
            main[0] = 'b'*40
            with self.assertRaises(PN.Fatal): env.revalidate()
            main[0] = BASE
            prs.append(dict(number=9, title='other', headRefName='topic', headRefOid='b'*40, files=[dict(path='src/s.ts')]))
            with self.assertRaises(PN.Fatal): env.revalidate()
            prs.clear()
            (self.state/'priority-queue/new.md').write_text('TASK_CODE: OTHER\nEXPECTED_FILES: ["src/s.ts"]\n')
            with self.assertRaises(PN.Fatal): env.revalidate()
            with self.assertRaises(PN.Fatal):
                with env.publication(): pass

    def test_f161_real_agreement_never_promotes_agent_comment_to_owner(self):
        import argparse
        plan = dict(slices=[sl('S', 1)])
        path = self.root/'plan.json'; path.write_text(json.dumps(plan))
        a = argparse.Namespace(state=str(self.state), repo=str(self.root), plan=str(path),
            completions=str(self.root/'completions'), receipt=str(self.root/'receipt'),
            agreements=str(self.root/'agreements'), prs_json=None, merged_json=None,
            merged_since=None, plan_obj=plan)
        def process(args, **kw):
            out = BASE+'\n' if 'rev-parse' in args else BASE+' refs/heads/main\n' if 'ls-remote' in args else ''
            return subprocess.CompletedProcess(args, 0, out, '')
        def gh(state, args):
            if args[0] == 'pr': return '[]'
            return json.dumps(dict(user=dict(login='Khalid9814'),
                issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527', body='agent-proposed owner instructions'))
        # The adapter now pins the selected artifact before invoking the
        # authority callback; this test still isolates callback authority only.
        (self.root/'agreements/S').mkdir(parents=True)
        (self.root/'agreements/S/inputs.md').write_text('retained fixture input')
        ref = ['https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-123']
        def check(*args, **kw): return args[5](ref[0])
        with patch.object(PN, 'TASKS', self.root), patch.object(PN, 'gh', side_effect=gh), \
             patch.object(PN, 'fetch_all_merged', return_value=[]), patch.object(PN.subprocess, 'run', side_effect=process), \
             patch('packet_agreement.check', side_effect=check), patch('plan_owner.Owner.block', return_value='verified chat'):
            env = PN.real_env(a)
            with self.assertRaises((PN.Fatal, ValueError)):
                env.agreement(plan['slices'][0], self.root/'packet.md', BASE)
            ref[0] = 'ledger:2026-11-11T20:54:52Z'
            self.assertEqual(env.agreement(plan['slices'][0], self.root/'packet.md', BASE), 'verified chat')

    def test_f187_age_is_memoized_once_per_base_in_real_adapter(self):
        import argparse
        path = self.root/'plan.json'; plan = dict(slices=[sl('S', 1)]); path.write_text(json.dumps(plan))
        a = argparse.Namespace(state=str(self.state), repo=str(self.root), plan=str(path),
            completions=str(self.root/'completions'), receipt=str(self.root/'receipt'),
            agreements=str(self.root/'agreements'), prs_json=None, merged_json=None,
            merged_since=None, plan_obj=plan)
        def process(args, **kw):
            out = BASE+'\n' if 'rev-parse' in args else BASE+' refs/heads/main\n' if 'ls-remote' in args else ''
            return subprocess.CompletedProcess(args, 0, out, '')
        with patch.object(PN, 'TASKS', self.root), patch.object(PN, 'gh', return_value='[]'), \
             patch.object(PN, 'fetch_all_merged', return_value=[]), patch.object(PN.subprocess, 'run', side_effect=process), \
             patch.object(PN, 'git_merges_since', return_value=0) as age:
            env = PN.real_env(a)
            self.assertEqual(env.merges_since(BASE), 0)
            self.assertEqual(env.merges_since(BASE), 0)
            age.assert_called_once()




if __name__ == '__main__': unittest.main()
