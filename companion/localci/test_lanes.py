"""Tests for workflow extraction and conservative lane selection."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import lanes
import lane_execute
import lane_runtime
import lane_netns
import pg_provenance
from lane_workflow import Job, Lane, Step, Workflow

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'devtools/tests'))
from test_gate_composites import ACTION, WORKFLOW, fixture_repository


POSTGRES_PACKAGE_VERSIONS = {"18": "18.6-1.pgdg24.04+2"}


class CompositeLaneTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name)
        with mock.patch("test_gate_composites.WORKTREE", REAL_WORKTREE):
            self.write = fixture_repository(self.repo)

    def test_composite_preserves_leaf_metadata_order_and_execution_plan(self):
        workflow = lanes.parse_workflow(self.repo / WORKFLOW)
        job = workflow.jobs['governance-validators']
        self.assertEqual([s.name for s in job.steps], ['Before', 'Moved test', 'After'])
        moved = job.steps[1]
        self.assertEqual(moved.run, 'node --test ../../scripts/moved.test.mjs')
        self.assertEqual(moved.shell, 'bash')
        self.assertEqual(moved.working_directory, 'apps/api')
        self.assertEqual(moved.env, {'FIXTURE': 'preserved'})
        self.assertEqual(moved.condition, 'always()')
        lane = Lane('fixture', workflow, job, [moved], [], False, [])
        plan = lane_execute._workflow_steps(lane, self.repo)
        self.assertEqual([s['name'] for s in plan], ['Before', 'Moved test', 'After'])

    def test_nested_composites_expand_before_planning(self):
        self.write('.github/actions/nested/action.yml', (self.repo / ACTION).read_text())
        self.write(ACTION, 'runs:\n  using: composite\n  steps:\n'
                   '    - name: Nested\n      uses: ./.github/actions/nested\n')
        steps = lanes.parse_workflow(self.repo / WORKFLOW).jobs['governance-validators'].steps
        self.assertEqual([s.name for s in steps], ['Before', 'Moved test', 'After'])
        self.assertTrue(all(not s.uses for s in steps))

    def test_invalid_or_missing_composite_is_lane_error(self):
        original = (self.repo / ACTION).read_text()
        for content in [None, original.replace('composite', 'node24'),
                        'runs:\n  using: composite\n  steps:\n    - uses: ./.github/actions/preflight\n',
                        'runs:\n  using: composite\n  steps:\n    - uses: ./../escape\n']:
            with self.subTest(content=content):
                if content is None:
                    (self.repo / ACTION).unlink()
                else:
                    self.write(ACTION, content)
                with self.assertRaisesRegex(lanes.LaneError, 'UNAVAILABLE'):
                    lanes.parse_workflow(self.repo / WORKFLOW)

    def test_remote_unsupported_action_still_rejected_by_execution_planner(self):
        self.write(WORKFLOW, (self.repo / WORKFLOW).read_text().replace('./.github/actions/preflight', 'example/unsupported@123'))
        workflow = lanes.parse_workflow(self.repo / WORKFLOW)
        job = workflow.jobs['governance-validators']
        lane = Lane('fixture', workflow, job, [], [], False, [])
        with self.assertRaisesRegex(lanes.LaneError, 'unsupported workflow action'):
            lane_execute._workflow_steps(lane, self.repo)

    def test_non_neutral_wrapper_fails_closed_before_execution(self):
        for setting in ['if: false', 'env:\n          FIXTURE: override', 'with:\n          input: value']:
            with self.subTest(setting=setting):
                source = (self.repo / WORKFLOW).read_text().split('        uses:')[0]
                source += '        uses: ./.github/actions/preflight\n        ' + setting + '\n'
                self.write(WORKFLOW, source)
                with self.assertRaisesRegex(lanes.LaneError, 'UNAVAILABLE'):
                    lanes.parse_workflow(self.repo / WORKFLOW)


class ReusableWorkflowTriggerTests(unittest.TestCase):
    """A workflow_call lane runs whenever its caller runs (CI-READY-2, #1693)."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name)

    def write(self, name, on_block, jobs="jobs:\n  noop:\n    runs-on: x\n"):
        (self.dir / name).write_text("name: n\non:\n" + on_block + jobs, encoding="utf-8")

    def effective(self, name):
        from lane_workflow import _workflow_triggers, effective_triggers
        return effective_triggers(self.dir, self.dir / name, _workflow_triggers(self.dir / name))

    def caller_jobs(self, *callees):
        return "jobs:\n" + "".join(
            f"  j{i}:\n    if: ${{{{ needs.c.outputs.x != 'unaffected' }}}}\n    uses: ./.github/workflows/{c}\n"
            for i, c in enumerate(callees))

    def test_callee_inherits_unfiltered_caller_pull_request(self):
        self.write("lane.yml", "  workflow_dispatch:\n  workflow_call:\n")
        self.write("ready.yml", "  pull_request:\n    branches: [main]\n", self.caller_jobs("lane.yml"))
        triggers = self.effective("lane.yml")
        self.assertIsNone(triggers["pull_request"].paths)
        self.assertIn("workflow_dispatch", triggers)

    def test_callee_inherits_filtered_and_transitive_callers(self):
        self.write("lane.yml", "  workflow_call:\n")
        self.write("middle.yml", "  workflow_call:\n", self.caller_jobs("lane.yml"))
        self.write("top.yml", "  push:\n    paths:\n      - 'apps/**'\n", self.caller_jobs("middle.yml"))
        self.assertEqual(self.effective("lane.yml")["push"].paths, ["apps/**"])

    def test_different_caller_filters_widen_fail_closed(self):
        self.write("lane.yml", "  workflow_call:\n  pull_request:\n    paths:\n      - 'a/**'\n")
        self.write("other.yml", "  pull_request:\n    paths:\n      - 'b/**'\n", self.caller_jobs("lane.yml"))
        self.assertIsNone(self.effective("lane.yml")["pull_request"].paths)

    def test_no_inheritance_without_workflow_call_or_path_event_caller(self):
        self.write("plain.yml", "  workflow_dispatch:\n")
        self.write("lane.yml", "  workflow_call:\n")
        self.write("nightly.yml", "  schedule:\n    - cron: '0 0 * * *'\n", self.caller_jobs("plain.yml", "lane.yml"))
        self.assertEqual(set(self.effective("plain.yml")), {"workflow_dispatch"})
        self.assertEqual(set(self.effective("lane.yml")), {"workflow_call"})

    def test_call_cycles_terminate(self):
        self.write("a.yml", "  workflow_call:\n", self.caller_jobs("b.yml"))
        self.write("b.yml", "  workflow_call:\n  pull_request:\n", self.caller_jobs("a.yml"))
        self.assertIn("pull_request", self.effective("a.yml"))


def _find_worktree() -> Path | None:
    configured = os.environ.get("LOCALCI_TEST_WORKTREE")
    candidates = [Path(configured)] if configured else []
    candidates.extend([
        Path("/home/khalid/work/wt-localci-build"),
        Path("/home/khalid/work/baloot-platform"),
        Path(__file__).resolve().parents[2] / "baloot-platform",
    ])
    for candidate in candidates:
        if candidate.is_dir() and (candidate / ".github" / "workflows").is_dir():
            return candidate.resolve()
    return None


REAL_WORKTREE = _find_worktree()


@unittest.skipUnless(REAL_WORKTREE, "a Baloot worktree with real GitHub workflows is required")
class WorkflowLaneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        assert REAL_WORKTREE is not None
        cls.lanes = lanes.discover_lanes(REAL_WORKTREE)
        cls.by_id = {lane.lane_id: lane for lane in cls.lanes}

    def test_real_workflows_expose_expected_heavy_jobs_and_commands(self) -> None:
        expected = {
            "api-idempotency-chaos", "otp-attempt-budget", "p0-gameplay-recovery-e2e",
            "prisma-bot-runtime-recovery", "rec-01a", "s17a", "stab-001a-qualification",
            "stab-001a-storage", "runtime-recovery-007g-smoke",
            "sec04-private-delivery-real-postgres", "sec04-r-lane", "sec04-h-lane", "sec04-s-lane",
        }
        self.assertEqual(set(self.by_id), expected)

        stab = self.by_id["stab-001a-storage"]
        self.assertEqual(stab.timeout_minutes, 25)
        self.assertEqual(stab.job.env["STAB001A_REAL_DATABASE_URL"].split("@")[1].split(":")[0], "127.0.0.1")
        self.assertTrue(any("gameplay-control.real-postgres.spec.ts" in step.run for step in stab.test_steps))

        sec04 = self.by_id["sec04-r-lane"]
        self.assertEqual(sec04.job.required_pg_major, 16)
        self.assertEqual(sec04.timeout_minutes, 30)
        self.assertEqual(sec04.job.env["TZ"], "UTC")
        self.assertTrue(any("private-delivery-barrier.real-postgres.spec.ts" in step.run for step in sec04.test_steps))

        p0 = self.by_id["p0-gameplay-recovery-e2e"]
        self.assertEqual(p0.job.required_pg_major, 18)
        self.assertEqual(p0.timeout_minutes, 30)
        self.assertTrue(all(lane.job.required_pg_major in (16, 18) for lane in self.lanes))

    def test_postgres_major_is_read_from_service_image_and_setup_step(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workflow = Path(temp_dir) / "major.yml"
            workflow.write_text("name: local\non:\n  push:\njobs:\n  image-lane:\n    name: image lane\n    timeout-minutes: 10\n    services:\n      postgres:\n        image: postgres:18-alpine\n    steps:\n      - name: Run tests\n        run: npm test\n  setup-lane:\n    name: setup lane\n    timeout-minutes: 10\n    steps:\n      - name: Setup database\n        run: |\n          PG_MAJOR=17 setup-postgres\n      - name: Run tests\n        run: npm test\n", encoding="utf-8")
            parsed = lanes.parse_workflow(workflow)
            self.assertEqual(parsed.jobs["image-lane"].required_pg_major, 18)
            self.assertEqual(parsed.jobs["setup-lane"].required_pg_major, 17)

    def test_missing_major_is_reported_as_not_run(self) -> None:
        lane = self.by_id["p0-gameplay-recovery-e2e"]
        with mock.patch('lane_admission.require_admission'), \
             mock.patch.object(lanes.pgcluster, "missing_pg_tools", return_value=["initdb", "pg_ctl", "psql"]), \
             mock.patch.object(lane_execute.pgcluster, "PgManager", side_effect=AssertionError("must not create a cluster")):
            result = lanes._execute_lane(lane, REAL_WORKTREE, "a" * 40, Path("pgcluster.py"), Path("heavy.sh"), False)
        self.assertEqual(result["status"], "NOT_RUN")
        self.assertIsNone(result["exit_code"])
        self.assertIn("major missing: PostgreSQL 18", result["reason"])

    def test_real_workflow_path_triggers_select_the_expected_lanes(self) -> None:
        selected, reason = lanes.select_lanes(self.lanes, ["apps/api/src/game/gameplay-control.service.ts"])
        selected_ids = {lane.lane_id for lane in selected}
        self.assertIn("stab-001a-storage", selected_ids)
        self.assertIn("p0-gameplay-recovery-e2e", selected_ids)
        self.assertIn("sec04-r-lane", selected_ids)
        self.assertNotIn("sec04-private-delivery-real-postgres", selected_ids)  # schedule/dispatch only
        self.assertEqual(reason, "matched workflow triggering paths")

    def test_shared_package_path_selects_all_real_workflow_lanes(self) -> None:
        selected, reason = lanes.select_lanes(self.lanes, ["packages/game-protocol/src/index.ts"])
        self.assertEqual({lane.lane_id for lane in selected}, set(self.by_id))
        self.assertIn("shared", reason)

    def test_unmatched_path_selects_all_lanes(self) -> None:
        self.assertGreaterEqual(len(self.lanes), 2)
        first = self.lanes[0]
        second = self.lanes[1]
        first_workflow = replace(first.workflow, triggers={"pull_request": lanes.Trigger("pull_request", paths=["apps/api/src/**"])})
        second_workflow = replace(second.workflow, triggers={"pull_request": lanes.Trigger("pull_request", paths=["packages/shared-types/**"])})
        scoped = [replace(first, workflow=first_workflow), replace(second, workflow=second_workflow)]
        selected, reason = lanes.select_lanes(scoped, ["docs/unknown-localci-scope.md"])
        self.assertEqual(selected, scoped)
        self.assertIn("unknown changed path", reason)

    def test_yaml_line_reader_retains_workflow_timeout_and_trigger_paths(self) -> None:
        api_lane = self.by_id["api-idempotency-chaos"]
        self.assertEqual(api_lane.path_filters["pull_request"]["paths"], ["**", ".github/workflows/runtime-recovery-007g-multi-instance-smoke-ci.yml"])
        self.assertEqual(api_lane.timeout_minutes, 120)

    def test_only_specs_with_a_port_guard_require_5432(self) -> None:
        required = {lane.lane_id for lane in self.lanes if lane.requires_5432}
        self.assertEqual(required, {"api-idempotency-chaos", "s17a", "sec04-private-delivery-real-postgres"})
        self.assertTrue(all(lane.port_evidence for lane in self.lanes if lane.requires_5432))
        api_chaos = self.by_id["api-idempotency-chaos"]
        self.assertTrue(any("purchase-ledger.real-postgres.spec.ts" in row for row in api_chaos.port_evidence))

    def test_workflow_steps_keep_helpers_and_exact_postgres_service_identity(self) -> None:
        p0 = self.by_id["p0-gameplay-recovery-e2e"]
        p0_names = [step.name for step in p0.job.steps]
        self.assertLess(p0_names.index("Write the isolated-database assertion"),
                        p0_names.index("Assert the target database is isolated and loopback"))
        self.assertEqual(p0.job.postgres_service_env["POSTGRES_USER"], "balootp0")
        self.assertEqual(p0.job.postgres_service_env["POSTGRES_DB"], "baloot_p0_e2e")

    def test_lane_execution_plan_preserves_every_step_in_workflow_order(self) -> None:
        # This test checks the plan's structure; package availability is tested below.
        with mock.patch.object(lane_execute, "_installed_postgres_package_version",
                               side_effect=POSTGRES_PACKAGE_VERSIONS.__getitem__) as package_version:
            for lane in self.lanes:
                from lane_install_policy import planned_install
                plan = lane_execute._workflow_steps(lane, REAL_WORKTREE, planned_install(REAL_WORKTREE))
                self.assertEqual([item["name"] for i, item in enumerate(plan) if i == 0 or item["original_step"] != plan[i-1]["original_step"]], [step.name for step in lane.job.steps], lane.lane_id)
                setup_node = next((item for item in plan if (item.get("uses") or "").startswith("actions/setup-node@")), None)
                self.assertIsNotNone(setup_node, lane.lane_id)
                self.assertIn("matches the workflow version", setup_node["local_adapter"])
        package_version.assert_called_once_with("18")

    def test_setup_node_rejects_a_mismatched_local_runtime(self) -> None:
        with self.assertRaisesRegex(lane_execute.LaneError, "local runtime"):
            lane_execute._check_setup_node_version({"node-version": "0.0.0"}, REAL_WORKTREE, "test setup")

    def test_fixed_5432_lane_reports_owner_without_starting_a_cluster(self) -> None:
        lane = self.by_id["s17a"]
        with mock.patch.object(lane_netns, "probe", return_value="fixture uid_map denied"), \
             mock.patch('lane_admission.require_admission'), \
             mock.patch.object(lane_execute, "_port_is_free", return_value=False), \
             mock.patch.object(lane_execute, "_port_owner", return_value="postgres (pid 1471, user postgres)"), \
             mock.patch.object(lane_execute.pgcluster, "PgManager", side_effect=AssertionError("must not start")):
            result = lane_execute._execute_lane(lane, REAL_WORKTREE, "a" * 40, Path("pgcluster.py"), Path("heavy.sh"), False)
        self.assertEqual(result["status"], "NOT_RUN")
        self.assertEqual(result["port_owner"], "postgres (pid 1471, user postgres)")
        self.assertEqual(result["reason"], "host 5432 owned by postgres (pid 1471, user postgres); private netns unavailable: fixture uid_map denied")

    def test_client_port_remapping_keeps_workflow_database_identity(self) -> None:
        command = "PGPORT='5432' psql -p 5432; DATABASE_URL=\"postgresql://u:p@127.0.0.1:5432/fixed_name?schema=public\" npm run db:migrate"
        remapped = lane_runtime._remap_client_ports(command, 55432)
        self.assertIn("PGPORT=55432", remapped)
        self.assertIn("psql -p 55432", remapped)
        self.assertIn("@127.0.0.1:55432/fixed_name?schema=public", remapped)

    def test_otp_database_environment_is_scoped_to_each_workflow_step(self) -> None:
        otp = self.by_id["otp-attempt-budget"]
        retention = next(step for step in otp.job.steps if step.name == "Run auth-session retention suite on disposable PostgreSQL")
        characterization = next(step for step in otp.job.steps if step.name == "Run Prisma auth/session characterization against disposable PostgreSQL")
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            retention_env = lanes._step_env(otp, retention, REAL_WORKTREE, temp, "a" * 40)
            characterization_env = lanes._step_env(otp, characterization, REAL_WORKTREE, temp, "a" * 40, port=55432)
        self.assertTrue(retention_env["DATABASE_URL"].endswith("/auth_session_retention_disposable_ci?schema=public"))
        self.assertNotIn("SEC04_S12A_PG16_URL", retention_env)
        self.assertTrue(characterization_env["DATABASE_URL"].endswith("/sec04b_s12b_disposable_ci?schema=public"))
        self.assertTrue(characterization_env["SEC04_S12A_PG16_URL"].endswith("/sec04b_s12b_disposable_ci?schema=public"))
        self.assertNotIn("AUTH_SESSION_RETENTION_PG_URL", characterization_env)
        self.assertEqual(characterization_env["PGPORT"], "55432")
        parsed = lanes.pgcluster.validate_database_url(characterization_env["SEC04_S12A_PG16_URL"])
        self.assertEqual(parsed.username, "baloototp")
        self.assertEqual(parsed.password, "baloototp")
        self.assertEqual(parsed.path, "/sec04b_s12b_disposable_ci")
        self.assertEqual(parsed.port, 55432)

    def test_sec04_result_failures_are_reported_by_name(self) -> None:
        names = lanes._failure_names("SEC04_RESULTS_FAIL: Vitest exited with status 1\nSEC04_RESULTS_FAIL: test B01 failed", Path("/nonexistent"))
        self.assertEqual(names, ["Vitest exited with status 1", "test B01 failed"])


class PostgresProvisioningTests(unittest.TestCase):
    """Exercise the real package guard with controlled subprocess results."""

    def setUp(self) -> None:
        fallback = mock.patch.object(pg_provenance, "activate", side_effect=lanes.LaneError("fixture manifest absent"))
        fallback.start()
        self.addCleanup(fallback.stop)
        self.version = POSTGRES_PACKAGE_VERSIONS["18"]
        self.step = Step("Install pinned PostgreSQL 18 from PGDG",
                         run=f"apt-get install postgresql-18={self.version}")
        job = Job("postgres", "PostgreSQL", 10, {}, None, [self.step], required_pg_major=18)
        workflow = Workflow(Path("fixture.yml"), {}, {}, {job.job_id: job})
        self.lane = Lane("postgres", workflow, job, [], {})

    def test_real_plan_probes_the_pinned_major_and_accepts_an_exact_version(self) -> None:
        for major, version in (("16", "16.4-1.fixture"), *POSTGRES_PACKAGE_VERSIONS.items()):
            with self.subTest(major=major):
                self.step.run = f"apt-get install postgresql-{major}={version}"
                result = subprocess.CompletedProcess([], 0, version + "\n", "")
                with mock.patch.object(lane_execute.subprocess, "run", return_value=result) as query:
                    plan = lane_execute._workflow_steps(self.lane, Path.cwd())
                self.assertIn("PostgreSQL provisioning", plan[0]["local_adapter"])
                query.assert_called_once_with(["dpkg-query", "-W", "-f=${Version}", f"postgresql-{major}"],
                                              capture_output=True, text=True)

    def test_real_plan_rejects_missing_empty_and_mismatched_package_versions(self) -> None:
        for returncode, stdout, actual in (
            (1, "", "unavailable"),
            (1, self.version, "unavailable"),
            (0, "", ""),
            (0, "18.5-1.pgdg24.04+2", "18.5-1.pgdg24.04+2"),
            (0, "18.6-1.pgdg24.04+1", "18.6-1.pgdg24.04+1"),
        ):
            with self.subTest(returncode=returncode, stdout=stdout):
                result = subprocess.CompletedProcess([], returncode, stdout, "")
                with mock.patch.object(lane_execute.subprocess, "run", return_value=result), \
                     self.assertRaises(lane_execute.LaneError) as raised:
                    lane_execute._workflow_steps(self.lane, Path.cwd())
                self.assertEqual(str(raised.exception),
                                 f"{self.step.name} pins postgresql-18={self.version}; local package is {actual}")

    def test_real_plan_fails_closed_when_dpkg_query_cannot_start(self) -> None:
        with mock.patch.object(lane_execute.subprocess, "run", side_effect=FileNotFoundError("dpkg-query")), \
             self.assertRaises(FileNotFoundError):
            lane_execute._workflow_steps(self.lane, Path.cwd())

    def test_lane_runner_rejects_bad_packages_before_executing_heavy_tests(self):
        for actual in ['unavailable', '18.5-1.fixture', FileNotFoundError('dpkg-query')]:
            with self.subTest(actual=actual), \
                 mock.patch.object(lane_execute.pgcluster, "missing_pg_tools", return_value=[]), \
                 mock.patch.object(lane_execute, "_installed_postgres_package_version",
                                   **({'side_effect':actual} if isinstance(actual,Exception) else {'return_value':actual})), \
                 mock.patch('lane_admission.require_admission'), \
                 mock.patch.object(lane_execute.pgcluster, "PgManager") as manager, \
                 mock.patch.object(lane_execute, "_run_through_heavy") as heavy:
                result = lane_execute._execute_lane(self.lane, Path.cwd(), "a"*40, Path("pgcluster.py"), Path("heavy.sh"), False)
            self.assertEqual(result["status"], "NOT_RUN")
            self.assertEqual(result['classification'], 'RUNNER')
            self.assertIn('dpkg-query' if isinstance(actual,Exception) else f'local package is {actual}',result['reason'])
            manager.assert_not_called()
            heavy.assert_not_called()

    def test_unpinned_provisioning_does_not_require_package_metadata(self) -> None:
        self.step.run = "initdb -D disposable-cluster"
        with mock.patch.object(lane_execute.subprocess, "run", side_effect=AssertionError("unexpected probe")) as query:
            plan = lane_execute._workflow_steps(self.lane, Path.cwd())
        self.assertIn("PostgreSQL provisioning", plan[0]["local_adapter"])
        query.assert_not_called()


if __name__ == "__main__":
    unittest.main()

class ChainRuntimeTests(unittest.TestCase):
    def run_plan(self, commands, condition='always()', fail_first=False):
        import json
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            item=dict(name='chain fixture',run=commands,cwd=directory,original_step=1,
                      condition=condition,step_id='chain',step_env={'VALUE':'old'})
            rows=[{**item, 'run': part.strip(), 'chain_id': 1, 'chain_index': i, 'chain_last': i == 1} for i,part in enumerate(commands.split('&&'))]
            plan=dict(temp_dir=directory,worktree=directory,head='a'*40,port=55432,
                      timeout_minutes=1,workflow_env={},job_env={},event_ref='refs/heads/main',steps=rows)
            path=root/'plan.json'; metadata=root/'result.json'
            path.write_text(json.dumps(plan))
            calls=[]
            def command(cmd,cwd,env,deadline,shell):
                calls.append((cmd,dict(env)))
                Path(env['GITHUB_ENV']).write_text('VALUE=new\n')
                with Path(env['GITHUB_OUTPUT']).open('a') as stream: stream.write('part'+str(len(calls))+'=ok\n')
                return (7 if fail_first else 0),0,False,'',99999999
            with mock.patch('lane_admission.require_admission'), \
                 mock.patch.object(lane_runtime,'_exec_command',side_effect=command), \
                 mock.patch.object(lane_runtime,'_cleanup_lane_process_groups'):
                code=lane_runtime._exec_plan(path,metadata)
            return code,calls,json.loads(metadata.read_text())

    def test_chain_always_stops_on_first_failure(self):
        code,calls,receipt=self.run_plan('npx vitest run && echo forbidden',fail_first=True)
        self.assertEqual(code,7)
        self.assertEqual(len(calls),1)
        self.assertIn('chain',receipt['steps'][1]['status'])

    def test_chain_env_is_original_step_scoped(self):
        code,calls,receipt=self.run_plan('npx vitest run && echo second')
        self.assertEqual(code,0)
        self.assertEqual([env['VALUE'] for _,env in calls],['old','old'])
        self.assertEqual(calls[0][1]['GITHUB_OUTPUT'],calls[1][1]['GITHUB_OUTPUT'])

    def test_chain_unknown_condition_fails_closed(self):
        with self.assertRaisesRegex(lanes.LaneError,'condition'):
            self.run_plan('npx vitest run && echo second',condition='mystery()')

    def test_chain_unknown_shell_fails_closed(self):
        from lane_install_policy import adapt_step
        with self.assertRaisesRegex(lanes.LaneError,'shell'):
            adapt_step(dict(name='bad',run='npm ci && echo next',cwd='/tmp',original_step=1,shell='pwsh'),None)
