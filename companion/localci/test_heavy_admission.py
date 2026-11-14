"""Exercise real heavy admission with isolated locks and cheap lane fixtures."""
import fcntl
import json
import os
import pickle
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lane_workflow import Job, Lane, LaneError, Workflow

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'devtools'))
from tests import test_heavy


def fixture_lane():
    job = Job('fixture', 'fixture', 1, {}, None, [], required_pg_major=16)
    return Lane('fixture', Workflow(Path('fixture.yml'), {}, {}, {'fixture': job}), job, [], {})


class HeavyAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='localci-heavy-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.heavy = test_heavy.HeavyAsyncTests().isolated_script(self.temp.name)
        for path in (ROOT / 'devtools').glob('*.py'):
            target = self.root / 'devtools' / path.name
            if not target.exists():
                shutil.copy2(path, target)
        (self.root / 'localci').mkdir()
        for path in (ROOT / 'localci').glob('*.py'):
            shutil.copy2(path, self.root / 'localci' / path.name)
        admission = self.root / 'localci/lane_admission.py'
        if admission.exists():
            admission.write_text(admission.read_text().replace(
                'LOCK_PREFIX = "/tmp/baloot-heavy-"', f'LOCK_PREFIX = {str(self.root / "lock-")!r}'))
        execute = self.root / 'localci/lane_execute.py'
        with execute.open('a') as stream:
            stream.write('''\n# Fixture-only replacements keep the real lane lifecycle cheap.\nimport wt as _fixture_wt\npgcluster.missing_pg_tools = lambda major: []\n_fixture_wt.lockfiles = lambda root: []\n_fixture_wt.node_toolchain = lambda: ('v24.fixture', '11.fixture')\n_fixture_wt.platform_key = lambda: 'fixture'\n_fixture_wt.prisma_cache_key = lambda *args: 'fixture'\ndef _fixture_install(root):\n    Path(os.environ['FIXTURE_INSTALL_MARKER']).write_text('installed')\n    if os.environ.get('FIXTURE_INSTALL_FAIL'): raise RuntimeError('fixture install failure')\n_fixture_wt.install_worktree = _fixture_install\ndef _run_prepared_lane(lane, worktree, head, heavy, forced, temp):\n    from lane_admission import require_admission\n    require_admission()\n    Path(os.environ['FIXTURE_RUN_MARKER']).write_text('ran')\n    code = int(os.environ.get('FIXTURE_LANE_EXIT', '0'))\n    return dict(status='FAIL' if code else 'PASS', exit_code=code, classification='CANDIDATE' if code else None, steps=[])\n''')
        namespace = self.root / 'localci/lane_netns.py'
        content = namespace.read_text().replace("if __name__=='__main__':", """if os.environ.get('FIXTURE_SIMULATE_NETNS'):
    def namespace_command(command, uid=None, gid=None): return ['bash', '-c', ': && exec "$@"', 'fixture', *command]
if __name__=='__main__':""")
        namespace.write_text(content)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), '-c', 'user.name=Fixture', '-c',
                        'user.email=fixture@example.invalid', 'commit', '-q', '--allow-empty', '-m', 'fixture'], check=True)
        self.head = subprocess.check_output(['git', '-C', str(self.repo), 'rev-parse', 'HEAD'], text=True).strip()
        self.install_marker = self.root / 'installed'
        self.run_marker = self.root / 'ran'
        self.out = self.root / 'lane-result.json'
        self.env = dict(os.environ)
        self.env.update(PYTHONPATH=os.pathsep.join([str(self.root / 'localci'), str(self.root / 'devtools')]),
                        BALOOT_HEAVY_JOB_DIR=str(self.root / 'jobs'),
                        BALOOT_LOADGOV_LOG=str(self.root / 'loadgov.log'), BALOOT_QUALIFY='0',
                        FIXTURE_INSTALL_MARKER=str(self.install_marker), FIXTURE_RUN_MARKER=str(self.run_marker))
        for key in ('HEAVY_SLOT_TOKEN', 'BALOOT_HEAVY_RECEIPT'):
            self.env.pop(key, None)
        self.driver = self.root / 'driver.py'
        self.driver.write_text('''import json,sys\nfrom pathlib import Path\nfrom lane_workflow import Job,Lane,Workflow\nfrom lane_admission import run_admitted_lane\njob=Job('fixture','fixture',1,{},None,[],required_pg_major=16)\nlane=Lane('fixture',Workflow(Path('fixture.yml'),{},{},{'fixture':job}),job,[],{})\nresult=run_admitted_lane(lane,Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3]),False)\nPath(sys.argv[4]).write_text(json.dumps(result))\nsys.exit(0 if result.get('exit_code') in (0,None) else 1)\n''')

    def start_lane(self, nested=False):
        args = [sys.executable, str(self.driver), str(self.repo), self.head, str(self.heavy), str(self.out)]
        if nested:
            args = [str(self.heavy), *args]
        log = (self.root / 'driver.log').open('w+')
        self.addCleanup(log.close)
        process = subprocess.Popen(args, env=self.env, stdout=log, stderr=log, start_new_session=True)
        self.addCleanup(lambda: process.kill() if process.poll() is None else None)
        return process, log

    def wait_for(self, predicate, message):
        deadline = time.monotonic() + 12
        while not predicate() and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertTrue(predicate(), message)

    def completed(self, process, log):
        try:
            code = process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.fail('lane did not finish; possible admission deadlock')
        log.seek(0)
        self.assertEqual(code, 0, log.read())
        return json.loads(self.out.read_text())

    def lock(self, slot):
        stream = (self.root / f'lock-{slot}.lock').open('a+')
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.addCleanup(stream.close)
        return stream

    def test_full_slots_block_install_and_lane_until_release(self):
        first, second = self.lock(1), self.lock(2)
        process, log = self.start_lane()
        self.wait_for(lambda: any((self.root / 'jobs').glob('job-*/slot-waiting')),
                      'lane never queued behind the two held slots')
        self.assertFalse(self.install_marker.exists())
        self.assertFalse(self.run_marker.exists())
        first.close()
        result = self.completed(process, log)
        self.assertTrue(self.install_marker.exists())
        self.assertTrue(self.run_marker.exists())
        receipt = json.loads(Path(result['heavy_admission']['receipt']).read_text())
        self.assertEqual((receipt['validity'], receipt['slot_ownership']['mode']), ('VALID', 'acquired'))
        self.assertEqual(result['heavy_admission']['slot'], receipt['slot'])
        second.close()

    def test_free_slot_records_receipt(self):
        process, log = self.start_lane()
        result = self.completed(process, log)
        self.assertTrue(self.install_marker.exists() and self.run_marker.exists())
        self.assertEqual(result['heavy_admission']['validity'], 'VALID')
        self.assertTrue(Path(result['heavy_admission']['receipt']).is_file())

    def test_nested_lane_reuses_parent_when_other_slot_is_held(self):
        self.lock(2)
        process, log = self.start_lane(nested=True)
        result = self.completed(process, log)
        admission = result['heavy_admission']
        self.assertEqual(admission['slot_ownership']['mode'], 'inherited')
        self.assertTrue(Path(admission['slot_ownership']['parent_receipt']).is_file())
        parent = json.loads(Path(admission['slot_ownership']['parent_receipt']).read_text())
        self.assertEqual(parent['slot'], admission['slot'])

    def test_install_failure_stops_lane_and_keeps_receipt(self):
        self.env['FIXTURE_INSTALL_FAIL'] = '1'
        process, log = self.start_lane()
        self.assertEqual(process.wait(timeout=20), 1)
        result = json.loads(self.out.read_text())
        self.assertEqual((result['status'], result['classification']), ('FAIL', 'RUNNER'))
        self.assertEqual(result['heavy_admission']['validity'], 'VALID')
        self.assertFalse(self.run_marker.exists())

    def test_lane_failure_remains_candidate_failure(self):
        self.env['FIXTURE_LANE_EXIT'] = '7'
        process, log = self.start_lane()
        self.assertEqual(process.wait(timeout=20), 1)
        result = json.loads(self.out.read_text())
        self.assertEqual((result['exit_code'], result['classification']), (7, 'CANDIDATE'))
        self.assertEqual(result['heavy_admission']['raw_exit_code'], 7)

    def test_namespace_launcher_retains_own_verified_lease_across_exec(self):
        # Simulate only the unshare exec; no host namespaces or services are touched.
        args, output = self.root / 'namespace.pickle', self.root / 'namespace.json'
        args.write_bytes(pickle.dumps((fixture_lane(), self.repo, self.head, self.heavy, False)))
        env = {**self.env, 'FIXTURE_SIMULATE_NETNS': '1'}
        result = subprocess.run([str(self.heavy), sys.executable, str(self.root / 'localci/lane_netns.py'),
                                 '_enter', str(args), str(output)], env=env,
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.run_marker.exists())
        self.assertIn('namespace_runner_pid', json.loads(output.read_text())['namespace_proof'])

    def test_internal_entrypoints_reject_unadmitted_invocation(self):
        for arguments in (['_exec', 'missing-plan', 'missing-result'],
                          ['_lane', 'missing-input', 'missing-result']):
            result = subprocess.run([sys.executable, str(self.root / 'localci/lanes.py'), *arguments],
                                    env=self.env, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn('heavy.sh admission', result.stderr)

    def test_namespace_inner_requires_its_own_inherited_descriptor(self):
        result = subprocess.run([str(self.heavy), sys.executable, str(self.root / 'localci/lane_netns.py'),
                                 '_inside', str(self.root / 'missing'), str(self.root / 'output')],
                                env=self.env, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('own heavy.sh admission reference', result.stderr)
        self.assertFalse(self.run_marker.exists())

    def test_invalid_heavy_receipt_cannot_be_reported_as_pass(self):
        from lane_admission import run_admitted_lane
        directory = self.root / 'jobs/job-fixture'
        directory.mkdir(parents=True)
        (directory / 'receipt.json').write_text(json.dumps(dict(job_id='fixture',
            validity='INVALID_UNKNOWN', slot_ownership={'mode': 'acquired'})))
        submitted = subprocess.CompletedProcess([], 0, 'job_id=fixture\n', '')
        waited = subprocess.CompletedProcess([], 76)
        with mock.patch.dict(os.environ, {'BALOOT_HEAVY_JOB_DIR': str(self.root / 'jobs')}), \
             mock.patch('lane_admission.subprocess.run', side_effect=[submitted, waited]):
            result = run_admitted_lane(fixture_lane(), self.repo, self.head, self.heavy, False)
        self.assertEqual((result['status'], result['exit_code'], result['classification']),
                         ('FAIL', 76, 'RUNNER'))

    def test_direct_run_plan_and_install_fail_closed(self):
        import lane_execute
        import lane_install_policy
        import lane_runtime
        with mock.patch.dict(os.environ, {}, clear=True):
            for operation in (
                lambda: lane_execute._run_lane(fixture_lane(), self.repo, self.head, self.heavy, False),
                lambda: lane_execute._run_prepared_lane(fixture_lane(), self.repo, self.head, self.heavy, False, self.root),
                lambda: lane_runtime._exec_plan(self.root / 'unused', self.root / 'result'),
                lambda: lane_install_policy.install(self.repo, self.root / 'install.log'),
            ):
                with self.subTest(operation=operation), self.assertRaisesRegex(LaneError, 'heavy.sh admission'):
                    operation()
        self.assertFalse(self.install_marker.exists())
        self.assertFalse(self.run_marker.exists())

    def test_forged_token_is_rejected(self):
        from lane_admission import require_admission
        with mock.patch.dict(os.environ, {'HEAVY_SLOT_TOKEN': 'forged',
                                          'BALOOT_HEAVY_RECEIPT': str(self.root / 'receipt.json')}, clear=True):
            with self.assertRaisesRegex(LaneError, 'heavy.sh admission'):
                require_admission()

    def test_unrelated_process_cannot_borrow_live_token(self):
        info, release = self.root / 'owner.json', self.root / 'release-owner'
        code = ("import json,os,time\nfrom pathlib import Path\n"
                f"Path({str(info)!r}).write_text(json.dumps({{'token':os.environ['HEAVY_SLOT_TOKEN'],"
                "'receipt':os.environ['BALOOT_HEAVY_RECEIPT']}))\n"
                f"while not Path({str(release)!r}).exists(): time.sleep(.02)\n")
        holder = subprocess.Popen([str(self.heavy), sys.executable, '-c', code], env=self.env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self.wait_for(info.exists, 'live slot owner did not start')
            owner = json.loads(info.read_text())
            env = {**self.env, 'HEAVY_SLOT_TOKEN': owner['token'],
                   'BALOOT_HEAVY_RECEIPT': owner['receipt']}
            check = subprocess.run([sys.executable, '-c',
                'from lane_admission import require_admission; require_admission()'],
                env=env, capture_output=True, text=True, timeout=10)
            self.assertNotEqual(check.returncode, 0)
            self.assertIn('heavy.sh admission', check.stderr)
        finally:
            release.touch()
            holder.wait(timeout=10)

    def test_unadmitted_plan_cannot_execute_command(self):
        import lane_runtime
        plan = self.root / 'plan.json'
        plan.write_text(json.dumps(dict(temp_dir=str(self.root), worktree=str(self.repo),
            head=self.head, port=5432, timeout_minutes=1, workflow_env={}, job_env={},
            steps=[dict(name='forbidden', run='echo forbidden', cwd=str(self.repo))])))
        with mock.patch.dict(os.environ, {}, clear=True), \
             mock.patch.object(lane_runtime, '_exec_command', return_value=(0, 0, False, '', 99999999)) as command, \
             mock.patch.object(lane_runtime, '_cleanup_lane_process_groups'):
            with self.assertRaisesRegex(LaneError, 'heavy.sh admission'):
                lane_runtime._exec_plan(plan, self.root / 'metadata.json')
            command.assert_not_called()

    def test_dry_run_does_not_submit(self):
        import lane_cli
        lane = fixture_lane()
        captured = {}
        def report(root, head, data):
            captured.update(data)
            return Path('dry.md'), Path('dry.json')
        with mock.patch.object(lane_cli, 'discover_lanes', return_value=[lane]), \
             mock.patch.object(lane_cli, '_diff_base', return_value=(self.head, self.head, [])), \
             mock.patch.object(lane_cli, 'select_lanes', return_value=([lane], 'fixture')), \
             mock.patch('lane_context.event_ref', return_value='refs/heads/fixture'), \
             mock.patch.object(lane_cli, '_write_reports', side_effect=report), \
             mock.patch('lane_admission.run_admitted_lane', side_effect=AssertionError('dry-run submitted')):
            self.assertEqual(lane_cli.main([str(self.repo), '--dry-run']), 0)
        self.assertEqual(captured['selected_lane_ids'], ['fixture'])
        self.assertIsNone(captured['lanes'][0]['exit_code'])

    def test_cli_admits_each_selected_lane(self):
        import lane_cli
        first, second = fixture_lane(), fixture_lane()
        second.lane_id = 'second'
        result = dict(status='PASS', exit_code=0, heavy_admission={'receipt': 'fixture'})
        with mock.patch.object(lane_cli, 'discover_lanes', return_value=[first, second]), \
             mock.patch.object(lane_cli, '_diff_base', return_value=(self.head, self.head, [])), \
             mock.patch.object(lane_cli, 'select_lanes', return_value=([first, second], 'fixture')), \
             mock.patch('lane_context.event_ref', return_value='refs/heads/fixture'), \
             mock.patch.object(lane_cli, '_write_reports', return_value=(Path('dry.json'), Path('dry.md'))), \
             mock.patch('lane_admission.run_admitted_lane', return_value=result) as admit:
            self.assertEqual(lane_cli.main([str(self.repo), '--heavy-sh', str(self.heavy)]), 0)
        self.assertEqual([call.args[0].lane_id for call in admit.call_args_list], ['fixture', 'second'])
