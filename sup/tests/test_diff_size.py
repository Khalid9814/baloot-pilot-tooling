"""Owner decision 14 tooling-pilot diff measurement contracts."""

import shutil
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sup.engine import diff_size


class DiffSize(unittest.TestCase):
    def setUp(self):
        self.temp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp)
        self.repo = self.temp / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.invalid")
        self.base = self.commit()

    def git(self, *args):
        return subprocess.run(
            [shutil.which("git"), "-C", str(self.repo), *args],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ).stdout.decode().strip()

    def commit(self):
        self.git("add", "--all")
        self.git("-c", "core.hooksPath=/dev/null", "commit", "-qm", "snapshot", "--allow-empty")
        return self.git("rev-parse", "HEAD^{tree}")

    def candidate(self, files):
        for path, content in files.items():
            target = self.repo / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        return self.commit()

    def measure(self, files):
        candidate = self.candidate(files)
        return diff_size.measure_diff(self.repo, self.base, candidate)

    @staticmethod
    def lines(count, prefix="item"):
        return "".join(f"{prefix}_{index} = {index}\n" for index in range(count))

    @staticmethod
    def raw_lines(count):
        return "".join(f"test line {index}\n" for index in range(count))

    def test_production_cap_boundary(self):
        passing = self.measure({"sup/engine/sample.py": self.lines(400)})
        self.assertEqual(passing["production_added_logic"], 400)
        self.assertEqual(passing["failures"], [])
        failing = self.measure({"sup/engine/sample.py": self.lines(401)})
        self.assertIn("production: 401 (limit 400)", failing["failures"])

    def test_test_cap_boundary_and_issue_439_shape(self):
        passing = self.measure(
            {
                "sup/tests/a.dat": self.raw_lines(400),
                "sup/tests/b.dat": self.raw_lines(400),
            }
        )
        self.assertEqual(passing["test_added_lines"], 800)
        self.assertEqual(passing["failures"], [])
        issue_439 = self.measure(
            {
                "sup/engine/logic.py": self.lines(350),
                "sup/tests/a.dat": self.raw_lines(500),
                "sup/tests/b.dat": self.raw_lines(500),
            }
        )
        self.assertEqual(
            (issue_439["production_added_logic"], issue_439["test_added_lines"],
             issue_439["total_added_lines"]),
            (350, 1000, 1350),
        )
        self.assertIn("tests: 1000 (limit 800)", issue_439["failures"])
        self.assertEqual(len(issue_439["failures"]), 1)
        failing = self.measure(
            {
                "sup/tests/a.dat": self.raw_lines(401),
                "sup/tests/b.dat": self.raw_lines(400),
            }
        )
        self.assertIn("tests: 801 (limit 800)", failing["failures"])

    def test_total_cap_boundary(self):
        passing = self.measure(
            {
                "sup/engine/logic.py": self.lines(399),
                "sup/tests/a.dat": self.raw_lines(400),
                "sup/tests/b.dat": self.raw_lines(400),
                "docs/extra.txt": self.raw_lines(300),
            }
        )
        self.assertEqual(passing["total_added_lines"], 1499)
        self.assertEqual(passing["failures"], [])
        failing = self.measure(
            {
                "sup/engine/logic.py": self.lines(399),
                "sup/tests/a.dat": self.raw_lines(400),
                "sup/tests/b.dat": self.raw_lines(400),
                "docs/extra.txt": self.raw_lines(301),
            }
        )
        self.assertEqual(failing["total_added_lines"], 1500)
        self.assertIn("total: 1500 (limit 1499)", failing["failures"])

    def test_touched_file_cap_boundary(self):
        passing = self.measure({"docs/lines.txt": self.raw_lines(600)})
        self.assertEqual(passing["touched_file_lines"]["docs/lines.txt"], 600)
        self.assertEqual(passing["failures"], [])
        failing = self.measure({"docs/lines.txt": self.raw_lines(601)})
        self.assertTrue(
            any("docs/lines.txt has 601 lines (limit 600)" in item for item in failing["failures"])
        )

    def test_export_ignore_exempts_only_the_touched_file_cap(self):
        result = self.measure(
            {
                ".gitattributes": "docs/large.txt export-ignore\n",
                "docs/large.txt": self.raw_lines(601),
            }
        )
        self.assertEqual(result["touched_file_lines"]["docs/large.txt"], 601)
        self.assertEqual(result["total_added_lines"], 602)
        self.assertEqual(result["failures"], [])

    def test_oversized_touched_file_without_export_ignore_fails(self):
        result = self.measure({"docs/large.txt": self.raw_lines(601)})
        self.assertTrue(
            any("docs/large.txt has 601 lines (limit 600)" in item for item in result["failures"])
        )

    def test_check_attr_failure_refuses_measurement(self):
        self.candidate({"docs/large.txt": self.raw_lines(2)})
        original = diff_size.subprocess.run

        def fail_check_attr(command, **kwargs):
            if "check-attr" in command:
                return subprocess.CompletedProcess(command, 1, b"", b"check-attr failed")
            return original(command, **kwargs)

        with mock.patch.object(diff_size.subprocess, "run", side_effect=fail_check_attr):
            with self.assertRaisesRegex(diff_size.MeasurementError, "git measurement failed"):
                diff_size.measure_diff(self.repo, self.base, self.git("rev-parse", "HEAD^{tree}"))

    def test_test_classification_uses_path(self):
        result = self.measure({"sup/tests/ordinary_name.py": self.lines(3)})
        self.assertEqual(result["test_added_lines"], 3)
        self.assertEqual(result["production_added_logic"], 0)

    def test_tracked_checkout_paths_have_only_code_or_explicit_non_code_class(self):
        checkout = Path(__file__).resolve().parents[2]
        repository = Path(os.environ.get("PILOT_SIZE_GIT_ROOT", checkout))
        self.assertEqual(
            diff_size.NON_CODE_SUFFIXES,
            frozenset(
                {
                    ".before",
                    ".diff",
                    ".env",
                    ".in",
                    ".json",
                    ".log",
                    ".md",
                    ".patch",
                    ".restore",
                    ".service",
                    ".timer",
                    ".tsv",
                    ".txt",
                    ".yaml",
                    ".yml",
                }
            ),
        )
        listing = subprocess.run(
            [shutil.which("git"), "-C", str(repository), "ls-files", "--stage", "-z"],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ).stdout
        allowlist = {"sup/baloot/history/entry-before-pr83-split-claim.sh.txt"}
        non_code_paths = set()
        for record in listing.split(b"\0"):
            if not record:
                continue
            metadata, path_bytes = record.split(b"\t", 1)
            mode = metadata.split()[0].decode("ascii")
            path = path_bytes.decode("utf-8")
            if diff_size.classify_path(path) != "non-code":
                continue
            non_code_paths.add(path)
            with self.subTest(path=path):
                self.assertEqual(mode, "100644")
                if path not in allowlist:
                    self.assertFalse((repository / path).read_bytes().startswith(b"#!"))
        self.assertLessEqual(allowlist, non_code_paths)

    def test_repair_caps_measure_whole_pr_against_base(self):
        cases = (
            ("production", {"sup/engine/logic.py": self.lines(350)},
             {"sup/engine/repair.py": self.lines(100)}, "production: 450 (limit 400)"),
            ("tests", {"sup/tests/existing.txt": self.raw_lines(750)},
             {"sup/tests/repair.txt": self.raw_lines(100)}, "tests: 850 (limit 800)"),
            ("total", {"docs/existing.txt": self.raw_lines(1400)},
             {"docs/repair.txt": self.raw_lines(100)}, "total: 1500 (limit 1499)"),
            ("largest file", {"docs/large.txt": self.raw_lines(601)},
             {"docs/repair.txt": self.raw_lines(100)},
             "docs/large.txt has 601 lines (limit 600)"),
        )
        for name, existing, repair, expected in cases:
            with self.subTest(cap=name):
                repository = self.temp / name.replace(" ", "-")
                repository.mkdir()

                def git(*args):
                    return subprocess.run(
                        [shutil.which("git"), "-C", str(repository), *args],
                        check=True,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                    ).stdout.decode().strip()

                git("init", "-q", "-b", "main")
                git("config", "user.name", "test")
                git("config", "user.email", "test@example.invalid")
                git("-c", "core.hooksPath=/dev/null", "commit", "-qm", "base", "--allow-empty")
                pr_base = git("rev-parse", "HEAD")
                git("checkout", "-q", "-b", "pr")
                for path, content in existing.items():
                    target = repository / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content, encoding="utf-8")
                git("add", "--all")
                git("-c", "core.hooksPath=/dev/null", "commit", "-qm", "existing PR")
                repair_head = git("rev-parse", "HEAD")
                for path, content in repair.items():
                    target = repository / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.exists():
                        with target.open("a", encoding="utf-8") as output:
                            output.write(content)
                    else:
                        target.write_text(content, encoding="utf-8")
                git("add", "--all")
                git("-c", "core.hooksPath=/dev/null", "commit", "-qm", "repair")
                candidate = git("rev-parse", "HEAD")
                own_delta = diff_size.measure_diff(repository, repair_head, candidate)
                aggregate_base = diff_size.merge_base(repository, candidate, "refs/heads/main")
                self.assertEqual(aggregate_base, pr_base)
                aggregate = diff_size.measure_diff(repository, aggregate_base, candidate)
                self.assertEqual(own_delta["failures"], [])
                self.assertTrue(any(expected in failure for failure in aggregate["failures"]))

    def test_extensionless_executables_are_production(self):
        for path in (
            "hooks/commit-msg",
            "hooks/prepare-commit-msg",
            "sup/git-bin/git",
        ):
            with self.subTest(path=path):
                self.assertEqual(diff_size.classify_path(path), "production")

    def test_extensionless_commit_hook_additions_hit_production_cap(self):
        result = self.measure({"hooks/commit-msg": self.lines(401, "command")})
        self.assertEqual(result["production_added_logic"], 401)
        self.assertIn("production: 401 (limit 400)", result["failures"])

    def test_diff_command_forces_no_renames(self):
        self.candidate({"old.txt": "old\n"})
        rename_base = self.git("rev-parse", "HEAD^{tree}")
        self.git("rm", "old.txt")
        target = self.repo / "new.txt"
        target.write_text("old\n", encoding="utf-8")
        candidate = self.commit()
        original = diff_size.subprocess.run
        commands = []

        def record(command, **kwargs):
            commands.append(command)
            return original(command, **kwargs)

        with mock.patch.object(diff_size.subprocess, "run", side_effect=record):
            diff_size.measure_diff(self.repo, self.base, candidate)
        diffs = [command for command in commands if "diff" in command]
        self.assertTrue(diffs)
        for command in diffs:
            self.assertIn("--no-renames", command)
            self.assertIn("--no-ext-diff", command)
            self.assertIn("--no-textconv", command)
        result = diff_size.measure_diff(self.repo, rename_base, candidate)
        self.assertEqual((result["total_added_lines"], result["file_count"]), (1, 2))

    def test_deletions_do_not_count_as_additions(self):
        self.candidate({"gone.txt": self.raw_lines(25)})
        old_base = self.git("rev-parse", "HEAD^{tree}")
        self.git("rm", "gone.txt")
        candidate = self.commit()
        result = diff_size.measure_diff(self.repo, old_base, candidate)
        self.assertEqual((result["total_added_lines"], result["file_count"]), (0, 1))
        self.assertEqual(result["total_changed_lines"], 25)
        self.assertEqual(result["failures"], [])

    def test_new_and_deleted_files_have_candidate_size_semantics(self):
        result = self.measure({"new.txt": "one\ntwo\n"})
        self.assertEqual(result["touched_file_lines"]["new.txt"], 2)
        base = self.git("rev-parse", "HEAD^{tree}")
        self.git("rm", "new.txt")
        candidate = self.commit()
        deleted = diff_size.measure_diff(self.repo, base, candidate)
        self.assertEqual(deleted["touched_file_lines"], {})

    def test_comments_blank_lines_and_non_source_files(self):
        result = self.measure(
            {
                "sup/engine/sample.py": "#!/usr/bin/env python3\n\n# comment\nvalue = 1\n",
                "sup/engine/run.sh": "#!/bin/sh\n# comment\necho ok\n",
                "docs/readme.md": "# heading\n\nbody\n",
            }
        )
        self.assertEqual(result["production_added_logic"], 2)
        self.assertEqual(result["total_added_lines"], 10)

    def test_added_content_starting_with_plus_is_measured(self):
        result = self.measure({"docs/data.txt": "+++ added content\n"})
        self.assertEqual(result["total_added_lines"], 1)
        self.assertEqual(result["failures"], [])

    def test_literal_paths_match_numstat_for_new_task_and_repair(self):
        production_paths = (
            "docs/with space.txt",
            "docs/with\ttab.txt",
            "sup/engine/عربي.py",
            'sup/engine/quote"name.py',
            "sup/engine/back\\slash.py",
        )
        test_paths = (
            "sup/tests/with space.txt",
            "sup/tests/with\ttab.txt",
            "sup/tests/عربي.py",
            'sup/tests/quote"name.py',
            "sup/tests/back\\slash.py",
        )
        initial = {path: "value = 1\n" for path in production_paths}
        initial.update({path: "test case\n" for path in test_paths})
        new_task = self.candidate(initial)
        new_task_result = diff_size.measure_diff(self.repo, self.base, new_task)
        self.assertEqual(new_task_result["production_added_logic"], 3)
        self.assertEqual(new_task_result["test_added_lines"], 5)
        self.assertEqual(new_task_result["total_added_lines"], 10)

        repair_head = self.git("rev-parse", "HEAD")
        for path in (*production_paths, *test_paths):
            target = self.repo / path
            with target.open("a", encoding="utf-8") as output:
                output.write("value = 2\n" if path in production_paths else "test repair\n")
        repair = self.commit()
        repair_result = diff_size.measure_diff(self.repo, repair_head, repair)
        whole_pr_result = diff_size.measure_diff(self.repo, self.base, repair)
        self.assertEqual(repair_result["production_added_logic"], 3)
        self.assertEqual(repair_result["test_added_lines"], 5)
        self.assertEqual(repair_result["total_added_lines"], 10)
        self.assertEqual(whole_pr_result["production_added_logic"], 6)
        self.assertEqual(whole_pr_result["test_added_lines"], 10)
        self.assertEqual(whole_pr_result["total_added_lines"], 20)
        self.assertEqual(whole_pr_result["failures"], [])

    def test_zero_additions_and_binary_change(self):
        empty = self.measure({})
        self.assertEqual(empty["total_added_lines"], 0)
        self.assertEqual(empty["failures"], [])
        binary = self.repo / "binary.dat"
        binary.write_bytes(b"before\x00after\n")
        candidate = self.commit()
        with self.assertRaisesRegex(diff_size.MeasurementError, "binary file"):
            diff_size.measure_diff(self.repo, self.base, candidate)

    def test_malformed_git_output_fails_closed(self):
        with mock.patch.object(diff_size, "_git", return_value=b"broken\0"):
            with self.assertRaisesRegex(diff_size.MeasurementError, "numstat"):
                diff_size._numstat(self.repo, self.base, self.base)

    def test_module_reports_independent_test_cap_failure(self):
        result = self.measure({"sup/tests/a.dat": self.raw_lines(801)})
        self.assertIn("tests: 801 (limit 800)", result["failures"])


if __name__ == "__main__":
    unittest.main()
