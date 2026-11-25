"""Real chooser entry coverage for selector-only Task close reconciliation."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sup.tests import test_plan_enforcement as fixtures
from task_close import close, identity, records, source_profiles


class TaskCloseConsumers(fixtures.Base):
    code = 'CLOSED-TASK'
    generation = 'a' * 32
    number = 123

    def setUp(self):
        super().setUp()
        self.home = self.root / 'home'
        self.tmpdir = self.root / 'tmp'
        self.bin = self.root / 'bin'
        self.tasks = self.root / 'tasks'
        self.repo = self.root / 'repo'
        for path in (self.home, self.tmpdir, self.bin, self.tasks, self.repo):
            path.mkdir()
        self.init_repo()
        self.provider = self.root / 'provider.json'
        self.providers = {str(self.number): self.pr_row('closed', False)}
        self.provider.write_text(json.dumps(self.providers))
        self.write_commands()
        self.overlap = self.root / 'overlapcheck.py'
        self.overlap.write_text('print("RESULT: CLEAR (fixture)")\n')

    def init_repo(self):
        bare = self.root / 'origin.git'
        subprocess.run(['/usr/bin/git', 'init', '--bare', str(bare)], check=True,
                       capture_output=True)
        subprocess.run(['/usr/bin/git', 'init', '-b', 'main', str(self.repo)], check=True,
                       capture_output=True)
        for key, value in (('user.name', 'Fixture'), ('user.email', 'fixture@example.test')):
            subprocess.run(['/usr/bin/git', '-C', str(self.repo), 'config', key, value], check=True)
        (self.repo / 'README').write_text('fixture\n')
        subprocess.run(['/usr/bin/git', '-C', str(self.repo), 'add', 'README'], check=True)
        subprocess.run(['/usr/bin/git', '-C', str(self.repo), 'commit', '-m', 'fixture'], check=True,
                       capture_output=True)
        subprocess.run(['/usr/bin/git', '-C', str(self.repo), 'remote', 'add', 'origin', str(bare)], check=True)
        subprocess.run(['/usr/bin/git', '-C', str(self.repo), 'push', '-u', 'origin', 'main'], check=True,
                       capture_output=True)
        subprocess.run(['/usr/bin/git', '-C', str(self.repo), 'fetch', 'origin', 'main'], check=True,
                       capture_output=True)
        self.main = subprocess.run(['/usr/bin/git', '-C', str(self.repo), 'rev-parse', 'HEAD'],
                                   check=True, capture_output=True, text=True).stdout.strip()

    def pr_row(self, state, merged):
        return dict(number=self.number, state=state, merged=merged,
                    merged_at='2026-11-20T00:00:00Z' if merged else None,
                    merge_commit_sha='d' * 40 if merged else None,
                    head=dict(sha='b' * 40, ref='pilot/task',
                              repo=dict(full_name=records.REPO)),
                    base=dict(ref='main', repo=dict(full_name=records.REPO)))

    def write_commands(self):
        gh = self.bin / 'gh'
        gh.write_text('#!/usr/bin/env python3\nimport json, os, sys\n'
            'args=sys.argv[1:]\n'
            'with open(os.environ["GH_LOG"],"a") as f:\n'
            ' f.write(" ".join(args)+"\\n")\n'
            'if args[:2]==["pr","list"]:\n'
            ' print(os.environ.get("OPEN_PRS", "[]"))\n'
            'elif args[:2]==["api","graphql"]:\n'
            ' print("{\\"data\\":{\\"repository\\":{}}}")\n'
            'elif "branches/main" in args[1]:\n'
            ' print("' + self.main + '")\n'
            'elif "pulls?" in args[1]:\n'
            ' print("[]")\n'
            'elif "/pulls/" in args[1]:\n'
            ' rows=json.load(open(os.environ["PROVIDER_ROW"]))\n'
            ' print(json.dumps(rows.get(args[1].rsplit("/",1)[-1], {})))\n'
            'else:\n'
            ' print("{}")\n')
        gh.chmod(0o755)
        git = self.bin / 'git'
        git.write_text('#!/usr/bin/env python3\nimport os, sys\n'
            'args=sys.argv[1:]\n'
            'with open(os.environ["GIT_LOG"],"a") as f:\n'
            ' f.write(" ".join(args)+"\\n")\n'
            'while args and args[0].startswith("-"):\n'
            ' if args[0]=="-C":\n'
            '  args=args[2:]\n'
            ' else:\n'
            '  args=args[1:]\n'
            'if args[:2]==["rev-parse","origin/main"]:\n'
            ' print("' + self.main + '")\n'
            'elif args[:1]==["ls-remote"]:\n'
            ' print("' + self.main + ' refs/heads/main")\n'
            'elif args[:1]==["rev-list"]:\n'
            ' pass\n'
            'else:\n'
            ' pass\n')
        git.chmod(0o755)

    def lease(self, code=None, pr=None, terminal=False):
        code = code or self.code
        body = dict(schema='task-source-profile/v2', files={}, modes={}, types={})
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        profile = dict(body, digest=digest)
        ref = source_profiles.retain(self.state, profile)
        row = dict(task_code=code, generation=self.generation, packet=f'# TASK\nTASK_CODE: {code}\n',
                   identity=dict(pid=1, boot='fixture', created=1), host='fixture', phase='bound',
                   branch='pilot/task', source_profile_ref=ref)
        if pr is not None:
            row['pr'] = pr
        if terminal:
            row.update(phase='terminal', terminal=True)
        records.save(self.state / 'task-leases' / f'{code}.json', row)
        (self.state / 'task-leases' / f'{code}.md').write_text(row['packet'])
        return row

    def plan(self, slices):
        plan = dict(generated='2026-11-10', slices=slices)
        path = self.root / 'plan.json'
        path.write_text(json.dumps(plan))
        self.path = path
        self.plan_obj = plan
        return plan

    def candidate(self, sid, order, **kw):
        row = fixtures.sl(sid, order, packet_state='TO_WRITE', **kw)
        self.packet(row, base=self.main)
        return row

    def completed_task_slice(self):
        path = self.root / 'completions'
        path.write_text(f'{self.code}\t2026-11-25\thttps://github.com/Khalid9814/baloot-platform/issues/1\t'
                        'supervisor\tCOMPLETION\tPASS\n')
        return fixtures.sl(self.code, 1, kind='CHECK')

    def run_choose(self, snapshot=False):
        args = ['choose', '--plan', str(self.path), '--state', str(self.state),
                '--repo', str(self.repo), '--completions', str(self.root / 'completions'),
                '--receipt', str(self.root / 'receipt'), '--agreements', str(self.root / 'agreements'),
                '--slice-id']
        if snapshot:
            prs = self.root / 'prs.json'
            merged = self.root / 'merged.json'
            prs.write_text('[]')
            merged.write_text('[]')
            args.extend(['--prs-json', str(prs), '--merged-json', str(merged)])
        output, errors = io.StringIO(), io.StringIO()
        self.evaluations = []
        evaluate = fixtures.PN.evaluate
        def observe(*values, **options):
            result = evaluate(*values, **options)
            self.evaluations.append(result)
            return result
        env = dict(HOME=str(self.home), TMPDIR=str(self.tmpdir), PATH=str(self.bin) + os.pathsep + os.environ['PATH'],
                   PILOT_EVIDENCE_TASKS=str(self.tasks), PILOT_PLAN=str(self.path),
                   PROVIDER_ROW=str(self.provider), GH_LOG=str(self.root / 'gh.log'),
                   GIT_LOG=str(self.root / 'git.log'),
                   OPEN_PRS=json.dumps(getattr(self, 'open_rows', [])))
        with patch.dict(os.environ, env), patch.object(fixtures.PN, 'TASKS', self.tasks), \
                patch.object(fixtures.PN, 'executable_problems', return_value=[]), \
                patch.object(fixtures.PN, 'DEF', dict(fixtures.PN.DEF,
                    packet_hash=fixtures.SUP / 'packet-hash.sh',
                    overlap=self.overlap)), \
                patch.object(fixtures.PN, 'evaluate', side_effect=observe), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            rc = fixtures.PN.main(args)
        return rc, output.getvalue(), errors.getvalue()

    def enable_close(self, stack):
        identity_value = dict(repo=records.REPO, task_code=self.code, generation=self.generation,
            packet_sha256=records.packet(self.lease_row), pr=self.number, branch='pilot/task', head='b' * 40,
            base_repo=records.REPO, base_ref='main', terminal='closed', merge_sha=None)
        stack.enter_context(patch.object(identity, 'binding', return_value=dict(
            kind='retained-task-creation-v1', pr=self.number)))
        stack.enter_context(patch.object(identity, 'identify', return_value=identity_value))

    def mutation_context(self, uncertain=False):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {'PILOT_EVIDENCE_TASKS': str(self.tasks)}))
        if uncertain:
            self.providers[str(self.number)] = {}
            self.provider.write_text(json.dumps(self.providers))
        else:
            self.enable_close(stack)
        return stack

    def test_retry_then_admit_dependent_after_terminal_close(self):
        self.lease_row = self.lease(pr=self.number)
        self.plan([self.completed_task_slice(), self.candidate('DEPENDENT', 2, depends_on=[self.code])])
        with self.mutation_context():
            first = self.run_choose()
            self.assertEqual(first[0], 2)
            self.assertIn('admission inputs changed during collection; retry selection', first[2])
            second = self.run_choose()
        self.assertEqual(second[:2], (0, 'DEPENDENT\n'))
        self.assertTrue(any('/pulls/123' in line for line in (self.root / 'gh.log').read_text().splitlines()))
        self.assertIn('fetch --no-tags origin main', (self.root / 'git.log').read_text())

    def test_replay_after_projection_step_converges(self):
        self.lease_row = self.lease(pr=self.number)
        self.plan([self.completed_task_slice(), self.candidate('DEPENDENT', 2, depends_on=[self.code])])
        from plan_locks import Locks
        locks = Locks(self.tasks / 'locks', int(time.time()) - 1, [], lambda _n: 'OPEN', lambda _sid: True)
        locks.acquire(self.code, ['shared/file.py'])
        locks.bind(self.code, self.number)
        with self.mutation_context():
            with patch.object(close, '_release_locks', side_effect=OSError('crash after projection')):
                first = self.run_choose()
            self.assertEqual(first[0], 1)
            journals = list((self.state / '.task-close/journals').glob('*.json'))
            self.assertEqual(json.loads(journals[0].read_text())['steps'], ['task', 'projection'])
            self.assertFalse((self.state / 'task-leases' / f'{self.code}.md').exists())
            second = self.run_choose()
        self.assertEqual(second[:2], (0, 'DEPENDENT\n'))
        self.assertEqual(set(json.loads(journals[0].read_text())['steps']),
                         {'task', 'projection', 'locks', 'completion', 'wake'})
        self.assertEqual(len(list((self.state / '.task-close/events').glob('*.json'))), 1)
        self.assertEqual(len(list((self.state / '.task-close/completions').glob('*.json'))), 1)
        self.assertEqual(locks.records(), [])
        self.assertTrue(records.task(self.state, self.code)['terminal'])

    def test_merge_enforcement_and_probe_environment_do_not_reconcile(self):
        self.lease(pr=self.number)
        self.plan([fixtures.sl(self.code, 1)])
        from merge_enforcement import plan_environment
        args = type('Args', (), dict(plan=str(self.path), receipt=str(self.root / 'receipt'),
            state=str(self.state), repo=str(self.repo)))()
        env = dict(HOME=str(self.home), TMPDIR=str(self.tmpdir),
                   PATH=str(self.bin) + os.pathsep + os.environ['PATH'],
                   PILOT_EVIDENCE_TASKS=str(self.tasks), PROVIDER_ROW=str(self.provider),
                   GH_LOG=str(self.root / 'gh.log'), GIT_LOG=str(self.root / 'git.log'))
        with patch.dict(os.environ, env), patch.object(fixtures.PN, 'TASKS', self.tasks), \
                patch.object(fixtures.PN, 'DEF', dict(fixtures.PN.DEF,
                    packet_hash=fixtures.SUP / 'packet-hash.sh',
                    overlap=self.overlap)), \
                patch.object(fixtures.PN, 'executable_problems', return_value=[]), \
                patch.object(close, 'reconcile', wraps=close.reconcile) as reconcile:
            plan_environment(args, self.plan_obj, pn=fixtures.PN)
            ns = type('Args', (), dict(state=str(self.state), repo=str(self.repo), plan=str(self.path),
                completions=str(self.root / 'completions'), agreements=str(self.root / 'agreements'),
                prs_json=None, merged_json=None, merged_since=None, plan_obj=self.plan_obj))()
            fixtures.PN.real_env(ns)
            from health_parts import merge_probe_capture
            workspace = self.root / 'probe-workspace'
            state, tasks, repo = (workspace / name for name in ('state', 'tasks', 'repo'))
            for path in (workspace, state, tasks):
                path.mkdir(parents=True, exist_ok=True)
            shutil.copytree(self.repo, repo)
            shutil.copytree(self.state / 'task-leases', state / 'task-leases')
            shutil.copy2(self.path, tasks / 'master-plan.json')
            (tasks / 'plan-completions.tsv').write_text('')
            (workspace / 'home').mkdir()
            (workspace / 'tmp').mkdir()
            probe_env = dict(HOME=str(workspace / 'home'), TMPDIR=str(workspace / 'tmp'),
                PATH=str(self.bin) + os.pathsep + os.environ['PATH'],
                PILOT_EVIDENCE_TASKS=str(tasks), PROVIDER_ROW=str(self.provider),
                GH_LOG=str(self.root / 'gh.log'), GIT_LOG=str(self.root / 'git.log'))
            previous = Path.cwd()
            def stop_after_environment(argv):
                probe_args = SimpleNamespace(plan=str(tasks / 'master-plan.json'), receipt=str(self.root / 'receipt'),
                    state=str(state), repo=str(repo))
                import merge_enforcement as checker
                checker.plan_environment(probe_args, self.plan_obj, pn=fixtures.PN)
                raise RuntimeError('stop after captured plan environment')
            try:
                with patch.dict(os.environ, probe_env), \
                        patch('merge_producer.produce', return_value=None), \
                        patch('merge_record.write_record', return_value=None), \
                        patch.object(fixtures.PN, 'TASKS', tasks), \
                        patch.object(fixtures.PN, 'DEF', dict(fixtures.PN.DEF,
                            packet_hash=fixtures.SUP / 'packet-hash.sh', overlap=self.overlap)), \
                        patch.object(fixtures.PN, 'executable_problems', return_value=[]), \
                        patch('merge_enforcement.main', side_effect=stop_after_environment):
                    result = merge_probe_capture.execute(workspace, fixtures.SUP,
                        dict(pr=self.number, head='b' * 40), dict(state=state, tasks=tasks))
            finally:
                os.chdir(previous)
            self.assertFalse(result)
        reconcile.assert_not_called()

    def test_snapshot_mode_does_not_reconcile(self):
        self.lease(pr=self.number)
        self.plan([self.completed_task_slice()])
        with self.mutation_context(uncertain=True), \
                patch.object(close, 'reconcile', wraps=close.reconcile) as reconcile:
            result = self.run_choose(snapshot=True)
        reconcile.assert_not_called()
        self.assertNotEqual(result[0], 2)
        self.assertNotIn('terminal remote observation uncertain', result[2])
        calls = (self.root / 'gh.log').read_text().splitlines() if (self.root / 'gh.log').exists() else []
        self.assertFalse(any('/pulls/' in line for line in calls))

    def test_unrelated_slice_admitted_while_uncertain_task_blocks_dependent(self):
        self.lease(pr=self.number)
        self.plan([self.completed_task_slice(), self.candidate('DEPENDENT', 2, depends_on=[self.code]),
                   self.candidate('UNRELATED', 3)])
        with self.mutation_context(uncertain=True):
            result = self.run_choose()
        self.assertEqual(result[:2], (0, 'UNRELATED\n'), result)
        skipped = {row['slice_id']: row['reason'] for row in self.evaluations[-1]['skipped']}
        self.assertEqual(skipped['DEPENDENT'], 'terminal Task close uncertain; custody retained')

    def assert_bad_terminal_journal_blocks_only_task(self, journal_body=None):
        self.lease(terminal=True, pr=self.number)
        self.plan([self.completed_task_slice(), self.candidate('DEPENDENT', 2, depends_on=[self.code]),
                   self.candidate('UNRELATED', 3)])
        event = 'e' * 64
        barrier = self.state / '.task-close/by-task' / (self.code + '-' + self.generation + '.json')
        records.save(barrier, dict(event_id=event))
        journal = records.journal_path(self.state, event)
        if journal_body is not None:
            journal.parent.mkdir(parents=True, exist_ok=True)
            journal.write_text(journal_body)
        result = self.run_choose()
        self.assertEqual(result[:2], (0, 'UNRELATED\n'), result)
        skipped = {row['slice_id']: row['reason'] for row in self.evaluations[-1]['skipped']}
        self.assertEqual(skipped['CLOSED-TASK'], 'terminal Task close uncertain; custody retained')
        self.assertEqual(skipped['DEPENDENT'], 'terminal Task close uncertain; custody retained')

    def test_missing_terminal_journal_blocks_only_task_and_dependents(self):
        self.assert_bad_terminal_journal_blocks_only_task()

    def test_non_object_terminal_journal_blocks_only_task_and_dependents(self):
        self.assert_bad_terminal_journal_blocks_only_task('[]')

    def test_uncertain_close_preserves_custody_bytes(self):
        self.lease(pr=self.number)
        self.plan([self.completed_task_slice(), self.candidate('UNRELATED', 2)])
        roots = (self.state / 'task-leases', self.state / '.task-close')
        before = {path: path.read_bytes() for root in roots if root.exists()
                  for path in root.rglob('*') if path.is_file()}
        with self.mutation_context(uncertain=True):
            self.run_choose()
        after = {path: path.read_bytes() for root in roots if root.exists()
                 for path in root.rglob('*') if path.is_file()}
        self.assertEqual(after, before)

    def test_no_pr_open_pr_and_journal_complete_leases_are_skipped(self):
        self.lease('NO-PR')
        self.lease('OPEN-PR', 124)
        self.lease('DONE-PR', 125, terminal=True)
        self.lease('MERGED-PR', 126)
        self.plan([self.candidate('UNRELATED', 1)])
        self.providers.update({'124': self.pr_row('open', False), '125': self.pr_row('closed', False),
                               '126': self.pr_row('closed', True)})
        self.open_rows = [dict(number=124, title='open fixture', headRefName='pilot/task',
                               headRefOid='b' * 40, files=[])]
        self.provider.write_text(json.dumps(self.providers))
        (self.state / '.task-close/by-task').mkdir(parents=True)
        event = 'c' * 64
        records.save(self.state / '.task-close/by-task' / ('DONE-PR-' + self.generation + '.json'),
                     dict(event_id=event))
        records.save(records.journal_path(self.state, event),
                     dict(event_id=event, steps=['task', 'projection', 'locks', 'completion', 'wake']))
        with self.mutation_context(uncertain=True), \
                patch.object(close, 'reconcile', wraps=close.reconcile) as reconcile:
            result = self.run_choose()
        self.assertEqual(result[:2], (0, 'UNRELATED\n'), result)
        reconcile.assert_not_called()
        calls = (self.root / 'gh.log').read_text().splitlines()
        pulls = [line for line in calls if '/pulls/' in line]
        self.assertEqual({line.rsplit('/', 1)[-1] for line in pulls}, {'126'})

    def test_provider_open_lease_absent_from_open_list_is_not_reconciled(self):
        self.lease_row = self.lease(pr=127)
        self.plan([self.candidate('UNRELATED', 1)])
        self.providers['127'] = self.pr_row('open', False)
        self.provider.write_text(json.dumps(self.providers))
        self.open_rows = []
        with self.mutation_context(), \
                patch.object(close, 'reconcile', wraps=close.reconcile) as reconcile:
            result = self.run_choose()
        self.assertEqual(result[:2], (0, 'UNRELATED\n'), result)
        reconcile.assert_not_called()
        calls = (self.root / 'gh.log').read_text().splitlines()
        self.assertTrue(any('/pulls/127' in line for line in calls))

    def test_dependency_closure_includes_resolved_overlay_and_serialized_edges(self):
        self.lease(pr=self.number)
        slices = [self.completed_task_slice(),
            self.candidate('RESOLVED', 2, depends_on_resolved=[self.code]),
            self.candidate('OVERLAY', 3),
            self.candidate('SERIAL', 4,
                           serialized_after=[self.code + ' (scripts/ci-parity*)']),
            fixtures.sl('UNRELATED', 5, kind='CHECK')]
        self.plan(slices)
        self.plan_obj['execution_policy'] = dict(completion_records=True)
        self.path.write_text(json.dumps(self.plan_obj))
        effective = json.loads(json.dumps(self.plan_obj))
        next(row for row in effective['slices'] if row['slice_id'] == 'OVERLAY')['depends_on'] = [self.code]
        provider = SimpleNamespace(plan=self.plan_obj, state=self.state, repo=self.repo,
            merged=[], open_prs=[], memo={}, inputs={}, problems=[], agreements=self.root / 'agreements',
            owner=object(), lock_decision=Mock(), check_agreement=Mock(),
            file=lambda path, missing=b'': Path(path).read_bytes() if Path(path).exists() else missing)
        completion = SimpleNamespace(plan=effective, provider=provider,
            problems={}, scope_receipts={}, deferral_effects=lambda: {},
            admission_problem=lambda *args, **kwargs: None,
            dependency=lambda sid: sid == self.code,
            done=lambda sid: sid == self.code,
            generated=lambda _slice: False,
            deciding=lambda _point: None,
            point_answer=lambda *_args: None,
            ready_for_owner=lambda _sid: False,
            freeze_exception=lambda _sid: False)
        import plan_evidence
        import plan_completion
        with self.mutation_context(uncertain=True), \
                patch.object(plan_evidence, 'Provider', return_value=provider), \
                patch.object(plan_completion, 'Completion', return_value=completion), \
                patch('plan_completion.identity_ids', return_value={row['slice_id'] for row in slices}), \
                patch('plan_records.read_records', return_value=[]), \
                patch('plan_overlays.apply', return_value=effective):
            result = self.run_choose()
        self.assertEqual(result[:2], (1, 'NO_TASK\n'))
        skipped = {row['slice_id']: row['reason'] for row in self.evaluations[-1]['skipped']}
        for sid in ('RESOLVED', 'OVERLAY', 'SERIAL'):
            self.assertEqual(skipped[sid], 'terminal Task close uncertain; custody retained')
