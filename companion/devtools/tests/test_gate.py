import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from common import PackageManifest, WorkflowStep, governance_steps, parse_workflow_steps
from gate import (
    CommandSpec,
    add_test_specs,
    discover_package_checks,
    first_failing_lines,
    is_database_environment_name,
    render_report,
    run_spec,
    workflow_test_coverage,
    workflow_specs,
)


class GateDiscoveryTests(unittest.TestCase):
    def test_workflow_run_steps_support_inline_folded_and_literal_commands(self):
        text = """jobs:
  governance-validators:
    steps:
      - name: Inline check
        run: node scripts/verify-a.mjs
      - name: Folded test
        run: >-
          node --test
          scripts/a.test.mjs
      - name: Literal script
        run: |
          printf 'one\\n'
          printf 'two\\n'
  api-tests:
    steps:
      - name: ignored by the selected gate
        run: npm test
"""
        steps = parse_workflow_steps(text)
        self.assertEqual(
            [(step.job, step.name) for step in steps],
            [
                ("governance-validators", "Inline check"),
                ("governance-validators", "Folded test"),
                ("governance-validators", "Literal script"),
                ("api-tests", "ignored by the selected gate"),
            ],
        )
        self.assertEqual(steps[1].command, "node --test scripts/a.test.mjs")
        self.assertIn("printf 'one", steps[2].command)
        self.assertIn("printf 'two", steps[2].command)

    def test_package_checks_are_discovered_from_scripts(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            root = repo / "package.json"
            root.write_text("{}", encoding="utf-8")
            manifest = PackageManifest(
                path=root,
                scripts={
                    "lint": "node lint.mjs",
                    "verify:file-size-budget": "node verify-size.mjs",
                    "test:file-size-budget": "node --test verify-size.test.mjs",
                    "verify:ts-import-boundaries": "node verify-imports.mjs",
                    "test:ts-import-boundaries": "node --test verify-imports.test.mjs",
                    "verify:game-protocol-contract-index": "node index.mjs",
                    "test:game-protocol-contract-index": "node --test index.test.mjs",
                },
            )
            specs, _ = discover_package_checks(repo, [manifest])
            commands = [spec.display for spec in specs]
            self.assertTrue(any(command.endswith("run lint") for command in commands))
            self.assertTrue(any("verify:file-size-budget" in command for command in commands))
            self.assertTrue(any("verify:ts-import-boundaries" in command for command in commands))
            self.assertTrue(any("verify:game-protocol-contract-index" in command for command in commands))

    def test_full_suites_use_heavy_limiter_and_api_uses_two_workers(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            root = PackageManifest(repo / "package.json", {"test:example": "node --test test.mjs"})
            api = PackageManifest(repo / "apps/api/package.json", {"test": "vitest run"})
            specs = add_test_specs(repo, [root, api], [], True, Path("/tools/heavy.sh"))
            commands = [spec.display for spec in specs]
            self.assertTrue(any(command.startswith("/tools/heavy.sh npm run test:example") for command in commands))
            self.assertTrue(
                any("/tools/heavy.sh npm --prefix apps/api run test -- --maxWorkers=2" in command for command in commands)
            )

    def test_node_test_files_use_node_runner_and_never_vitest(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            (repo / "package.json").write_text("{}", encoding="utf-8")
            api = repo / "apps/api"
            api.mkdir(parents=True)
            (api / "package.json").write_text("{}", encoding="utf-8")
            test_file = repo / "scripts/verify-example.test.mjs"
            test_file.parent.mkdir(parents=True)
            test_file.write_text("import { test } from 'node:test';\ntest('example', () => {});\n", encoding="utf-8")
            manifests = [PackageManifest(repo / "package.json", {}), PackageManifest(api / "package.json", {})]

            specs = add_test_specs(repo, manifests, ["scripts/verify-example.test.mjs"], False, Path("/tools/heavy.sh"))

            self.assertEqual(len(specs), 1)
            self.assertEqual(specs[0].argv, ["node", "--test", "scripts/verify-example.test.mjs"])
            self.assertNotIn("vitest", specs[0].display)

    def test_workflow_imported_regression_module_is_not_selected_twice(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            (repo / "package.json").write_text("{}", encoding="utf-8")
            api = repo / "apps/api"
            api.mkdir(parents=True)
            (api / "package.json").write_text("{}", encoding="utf-8")
            tests = repo / "scripts"
            tests.mkdir()
            (tests / "regression.test.mjs").write_text(
                "import { execFileSync } from 'node:child_process';\n"
                "import path from 'node:path';\n"
                "import { test } from 'node:test';\n"
                "const verifier = path.join(process.cwd(), 'scripts', 'regression-module.mjs');\n"
                "test('regression', () => execFileSync(process.execPath, [verifier]));\n",
                encoding="utf-8",
            )
            (tests / "regression-module.mjs").write_text("export const value = 1;\n", encoding="utf-8")
            workflow = [WorkflowStep("governance-validators", "Regression tests", "node --test scripts/regression.test.mjs")]
            manifests = [PackageManifest(repo / "package.json", {}), PackageManifest(api / "package.json", {})]
            covered = workflow_test_coverage(repo, manifests, workflow)

            specs = add_test_specs(repo, manifests, ["scripts/regression-module.mjs"], False, Path("/tools/heavy.sh"), covered)

            self.assertEqual(specs, [])

    def test_affected_tests_run_from_each_owning_package_with_relative_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            (repo / "package.json").write_text("{}", encoding="utf-8")
            for package in ("apps/api", "packages/rule-engine", "packages/shared-types"):
                package_dir = repo / package
                package_dir.mkdir(parents=True)
                (package_dir / "package.json").write_text("{}", encoding="utf-8")

            manifests = [
                PackageManifest(repo / "package.json", {}),
                PackageManifest(repo / "apps/api/package.json", {}),
                PackageManifest(repo / "packages/rule-engine/package.json", {}),
                PackageManifest(repo / "packages/shared-types/package.json", {}),
            ]
            changed = [
                "apps/api/src/auth/first.spec.ts",
                "apps/api/test/documentation-fixture.mjs",
                "packages/rule-engine/src/index.ts",
                "packages/shared-types/src/contracts.ts",
                "scripts/verify-gate.mjs",
            ]

            specs = add_test_specs(repo, manifests, changed, False, Path("/tools/heavy.sh"))
            vitest_cli = str(repo / "apps/api/node_modules/vitest/vitest.mjs")
            specs_by_package = {
                (spec.cwd.relative_to(repo).as_posix() or "."): spec
                for spec in specs
            }

            self.assertEqual(
                set(specs_by_package),
                {".", "apps/api", "packages/rule-engine", "packages/shared-types"},
            )
            self.assertEqual(specs_by_package["apps/api"].cwd, repo / "apps/api")
            self.assertEqual(
                specs_by_package["apps/api"].argv,
                [
                    "node",
                    vitest_cli,
                    "related",
                    "src/auth/first.spec.ts",
                    "test/documentation-fixture.mjs",
                    "--run",
                    "--maxWorkers=2",
                ],
            )
            self.assertEqual(
                specs_by_package["packages/rule-engine"].argv,
                ["node", vitest_cli, "related", "src/index.ts", "--run", "--maxWorkers=2"],
            )
            self.assertEqual(
                specs_by_package["packages/shared-types"].argv,
                ["node", vitest_cli, "related", "src/contracts.ts", "--run", "--maxWorkers=2"],
            )
            self.assertEqual(
                specs_by_package["."].argv,
                ["node", vitest_cli, "related", "scripts/verify-gate.mjs", "--run", "--maxWorkers=2"],
            )
            self.assertTrue(
                all(
                    not Path(source_file).is_absolute()
                    for spec in specs
                    for source_file in spec.argv[3:-1]
                )
            )

    def test_workflow_mutation_tests_use_heavy_limiter(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            workflow_path = repo / ".github/workflows/baloot-governance-ci.yml"
            workflow_path.parent.mkdir(parents=True)
            workflow_path.write_text("jobs:\n", encoding="utf-8")
            step = WorkflowStep(
                "governance-validators",
                "SEC-04a private-delivery boundary mutation tests",
                "node --test scripts/verify-sec04-private-delivery-boundary.test.mjs",
            )
            specs = workflow_specs(repo, workflow_path, [step], "a" * 40, "b" * 40, Path("/tools/heavy.sh"))
            self.assertEqual(
                specs[0].argv,
                [
                    "/tools/heavy.sh",
                    "bash",
                    "-lc",
                    "node --test scripts/verify-sec04-private-delivery-boundary.test.mjs",
                ],
            )

    def test_failed_lines_prefer_error_signatures(self):
        self.assertEqual(
            first_failing_lines("starting\nERR_GATE: lane failed\nmore detail", 1),
            ["ERR_GATE: lane failed"],
        )

    def test_failing_lines_ignore_passing_test_names_that_mention_failures(self):
        self.assertEqual(
            first_failing_lines("✔ worker failures still clean up (1ms)\n✖ injected case broke", 1),
            ["✖ injected case broke"],
        )

    def test_child_commands_do_not_inherit_database_connection_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            with patch.dict(
                os.environ,
                {
                    "DATABASE_URL": "postgresql://unexpected",
                    "END_HAND_REAL_DATABASE_NAME": "unexpected",
                    "END_HAND_REAL_DATABASE_PORT": "5432",
                    "DIRECT_DATABASE_URL": "postgresql://unexpected",
                    "CI_PARITY_DB_PASSWORD": "unexpected",
                    "CUSTOM_PG16_URL": "postgresql://unexpected",
                    "PGHOST": "127.0.0.1",
                },
            ), contextlib.redirect_stdout(io.StringIO()):
                result = run_spec(
                    CommandSpec(
                        label="environment isolation",
                        display="python child",
                        argv=[
                            "python3",
                            "-c",
                            "import os; names = ['DATABASE_URL', 'END_HAND_REAL_DATABASE_NAME', 'END_HAND_REAL_DATABASE_PORT', 'DIRECT_DATABASE_URL', 'CI_PARITY_DB_PASSWORD', 'CUSTOM_PG16_URL', 'PGHOST']; print([name for name in names if name in os.environ])",
                        ],
                        cwd=repo,
                    ),
                    repo,
                )
            self.assertEqual(result.exit_code, 0)
            self.assertEqual(result.output.strip(), "[]")

    def test_database_environment_scrubber_preserves_only_nonconnection_helpers(self):
        self.assertTrue(is_database_environment_name("END_HAND_REAL_DATABASE_PORT"))
        self.assertTrue(is_database_environment_name("CUSTOM_PG16_URL"))
        self.assertTrue(is_database_environment_name("CI_PARITY_DB_PASSWORD"))
        self.assertFalse(is_database_environment_name("PG_BIN_DIR"))
        self.assertFalse(is_database_environment_name("END_HAND_EVIDENCE_PATH"))

    def test_unparsed_workflow_run_step_becomes_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            workflow = repo / ".github" / "workflows" / "baloot-governance-ci.yml"
            workflow.parent.mkdir(parents=True)
            workflow.write_text(
                "jobs:\n  governance-validators:\n    steps:\n      - run: node scripts/check.mjs\n",
                encoding="utf-8",
            )
            _, steps = governance_steps(repo)
            self.assertTrue(any(step.command.startswith("__UNAVAILABLE__:") for step in steps))

    def test_report_contains_pasteable_table_and_limitations(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            report = render_report(
                repo=repo,
                base="origin/main",
                head_sha="a" * 40,
                full=False,
                manifests=[],
                verifiers=[],
                workflow_path=repo / ".github/workflows/baloot-governance-ci.yml",
                workflow=[],
                results=[],
                changed=[],
                selection_error=None,
            )
            self.assertIn("| Command | Exit code | Duration | First failing lines |", report)
            self.assertIn("does not replace the `heavy.sh` full API run", report)
            self.assertIn("Inherited database, PostgreSQL", report)

    def test_007g_smoke_is_excluded_and_reported_not_run_with_reason(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            (repo / "package.json").write_text("{}", encoding="utf-8")
            api = repo / "apps/api"
            api.mkdir(parents=True)
            (api / "package.json").write_text("{}", encoding="utf-8")
            game = api / "src/game"
            game.mkdir(parents=True)
            smoke = game / "runtime-recovery-007g-multi-instance.smoke.spec.ts"
            smoke.write_text(
                "import { describe } from 'vitest';\nimport './runtime-recovery-007g-smoke-orchestrator-source.smoke.spec';\n",
                encoding="utf-8",
            )
            support = game / "runtime-recovery-007g-smoke-orchestrator-source.smoke.spec.ts"
            support.write_text("export const source = 'synthetic';\n", encoding="utf-8")
            manifests = [PackageManifest(repo / "package.json", {}), PackageManifest(api / "package.json", {})]

            specs = add_test_specs(
                repo,
                manifests,
                ["apps/api/src/game/runtime-recovery-007g-smoke-orchestrator-source.smoke.spec.ts"],
                False,
                Path("/tools/heavy.sh"),
            )

            vitest = next(spec for spec in specs if spec.label.startswith("affected Vitest"))
            self.assertIn("--exclude", vitest.argv)
            self.assertIn("src/game/runtime-recovery-007g-multi-instance.smoke.spec.ts", vitest.argv)
            not_run = next(spec for spec in specs if spec.label == "007G multi-instance smoke")
            self.assertIn("isolated synthetic PostgreSQL", not_run.not_run)
            result = run_spec(not_run, repo)
            report = render_report(
                repo,
                "origin/main",
                "a" * 40,
                False,
                manifests,
                [],
                repo / ".github/workflows/baloot-governance-ci.yml",
                [],
                [result],
                ["apps/api/src/game/runtime-recovery-007g-smoke-orchestrator-source.smoke.spec.ts"],
                None,
            )
            self.assertIn("| NOT_RUN |", report)
            self.assertIn("requires an isolated synthetic PostgreSQL database", report)

    def test_affected_selection_fails_closed_when_no_test_inputs_exist(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            (repo / "package.json").write_text("{}", encoding="utf-8")
            api = repo / "apps/api"
            api.mkdir(parents=True)
            (api / "package.json").write_text("{}", encoding="utf-8")
            manifests = [PackageManifest(repo / "package.json", {}), PackageManifest(api / "package.json", {})]

            specs = add_test_specs(repo, manifests, [], False, Path("/tools/heavy.sh"))

            self.assertEqual(len(specs), 1)
            self.assertEqual(specs[0].unavailable, "no affected test inputs were selected; refusing to pass without tests")


if __name__ == "__main__":
    unittest.main()
