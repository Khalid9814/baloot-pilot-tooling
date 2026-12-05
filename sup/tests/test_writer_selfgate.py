"""Contract tests for the frozen-tree writer self-gate."""

import contextlib
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from sup.ci import writer_selfgate as gate
from sup.checks import size_guard


ROOT = Path(__file__).resolve().parents[2]
FIXTURE_FILES = (
    "sup/checks/size-debt.json",
    "sup/engine/rule_cards/catalog.json",
)


class FixtureMixin:
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.repo = Path(self.temporary.name) / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", str(self.repo)],
                       capture_output=True, check=True, timeout=60)
        self.git("config", "user.name", "Selfgate Test")
        self.git("config", "user.email", "selfgate@example.invalid")
        for name in FIXTURE_FILES:
            target = self.repo / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / name).read_bytes())
        self.git("add", "--", *FIXTURE_FILES)
        self.git("commit", "-m", "selfgate fixture baseline")
        self.base = subprocess.run(
            ["git", "-C", str(self.repo), "rev-parse", "HEAD"], capture_output=True, check=True, timeout=60
        ).stdout.decode().strip()

    def candidate(self, files):
        with tempfile.TemporaryDirectory() as temporary:
            index = Path(temporary) / "index"
            env = os.environ.copy()
            env["GIT_INDEX_FILE"] = str(index)
            self.git("read-tree", self.base, env=env)
            for name, content in files.items():
                if content is None:
                    self.git("update-index", "--force-remove", name, env=env)
                    continue
                blob = subprocess.run(
                    ["git", "-C", str(self.repo), "hash-object", "-w", "--stdin"],
                    input=content, capture_output=True, check=True, timeout=60,
                ).stdout.decode().strip()
                self.git("update-index", "--add", "--cacheinfo", "100644", blob, name, env=env)
            tree = self.git("write-tree", env=env).decode().strip()
            commit = subprocess.run(
                ["git", "-C", str(self.repo), "commit-tree", tree, "-p", self.base],
                input=b"selfgate test\n", capture_output=True, check=True, timeout=60,
                env={**os.environ, "GIT_AUTHOR_NAME": "Selfgate Test", "GIT_AUTHOR_EMAIL": "selfgate@example.invalid",
                     "GIT_COMMITTER_NAME": "Selfgate Test", "GIT_COMMITTER_EMAIL": "selfgate@example.invalid"},
            ).stdout.decode().strip()
            return commit, tree

    def git(self, *args, env=None, input=None):
        return subprocess.run(
            ["git", "-C", str(self.repo), *args], capture_output=True, check=True,
            timeout=60, env=env, input=input,
        ).stdout

    def blob(self, content):
        return subprocess.run(
            ["git", "-C", str(self.repo), "hash-object", "-w", "--stdin"],
            input=content,
            capture_output=True,
            check=True,
            timeout=60,
        ).stdout.decode().strip()

    def raw_tree(self, entries):
        payload = b"".join(
            mode + b" " + name + b"\0" + bytes.fromhex(object_id)
            for mode, name, object_id in entries
        )
        return subprocess.run(
            ["git", "-C", str(self.repo), "hash-object", "--literally", "-t", "tree", "-w", "--stdin"],
            input=payload, capture_output=True, check=True, timeout=60,
        ).stdout.decode().strip()

    def commit_tree(self, tree, parents):
        args = ["git", "-C", str(self.repo), "commit-tree", tree]
        for parent in parents:
            args.extend(("-p", parent))
        return subprocess.run(
            args, input=b"crafted tree\n", capture_output=True, check=True, timeout=60,
            env=self.commit_env(),
        ).stdout.decode().strip()

    def commit_env(self):
        return {**os.environ, "GIT_AUTHOR_NAME": "Selfgate Test",
                "GIT_AUTHOR_EMAIL": "selfgate@example.invalid",
                "GIT_COMMITTER_NAME": "Selfgate Test",
                "GIT_COMMITTER_EMAIL": "selfgate@example.invalid"}

    def replace_tree(self, tree, replacement):
        self.git("replace", tree, replacement)

    def rows(self, files):
        commit, tree = self.candidate(files)
        return gate.run_gate(self.repo, commit, self.base, tree)

    def assert_export_error(self, tree, expected):
        with tempfile.TemporaryDirectory() as temporary:
            export = Path(temporary) / "tree"
            export.mkdir()
            try:
                gate._export(self.repo, tree, export)
            except RuntimeError as error:
                self.assertEqual(str(error), expected)
            else:
                self.fail("export unexpectedly accepted the candidate tree")


class WriterSelfGateReplay(FixtureMixin, unittest.TestCase):
    def test_fixture_repository_contains_only_plain_seed_files(self):
        names = self.git("ls-tree", "-r", "--name-only", self.base).decode().splitlines()
        parents = self.git("rev-list", "--parents", "-n", "1", self.base).decode().split()
        self.assertEqual(names, list(FIXTURE_FILES))
        self.assertEqual(len(parents), 1)

    def test_f1_trailing_whitespace(self):
        with mock.patch.object(gate.static_format, "check", return_value=(0, "")), \
                mock.patch.object(gate.size_guard, "check", return_value=([], [])), \
                mock.patch.object(gate.diff_size, "measure_diff", return_value={"failures": []}):
            rows = self.rows({"sup/fixtures/f1-trailing-space.py": b"VALUE = 1 \n"})
        self.assertEqual(rows[1].diagnostic,
                         "git diff --check: sup/fixtures/f1-trailing-space.py:1: trailing whitespace.")

    def test_f5_line_over_120(self):
        line = "VALUE = '" + "x" * 112 + "'"
        with mock.patch.object(gate.size_guard, "check", return_value=([], [])), \
                mock.patch.object(gate.diff_size, "measure_diff", return_value={"failures": []}):
            rows = self.rows({"sup/fixtures/f5-wide.py": (line + "\n").encode()})
        self.assertEqual(rows[2].diagnostic,
                         "python format: added lines break the format rules (one statement per line, at most 120 "
                         "characters, no semicolon-joined statements, no one-line compound statements). Fix: "
                         "sup/fixtures/f5-wide.py:1: " + line)

    def test_f7_file_over_600_lines(self):
        with mock.patch.object(gate.static_format, "check", return_value=(0, "")), \
                mock.patch.object(gate.size_guard, "check",
                                  return_value=(["sup/fixtures/f7-size.py: 601 > 600"], [])):
            rows = self.rows({"sup/fixtures/f7-size.py": b"pass\n" * 601})
        self.assertEqual(rows[3].diagnostic,
                         "S12: sup/fixtures/f7-size.py: 601 > 600; caps: production: 601 (limit 400) | "
                         "touched file: sup/fixtures/f7-size.py has 601 lines (limit 600)")

    def test_f8_catalog_fingerprint_mismatch(self):
        with mock.patch.object(gate.static_format, "check", return_value=(0, "")), \
                mock.patch.object(gate.size_guard, "check", return_value=([], [])), \
                mock.patch.object(gate.diff_size, "measure_diff", return_value={"failures": []}):
            rows = self.rows({"sup/engine/rule_cards/catalog.json": b" " +
                              (ROOT / "sup/engine/rule_cards/catalog.json").read_bytes()})
        diagnostic = rows[4].diagnostic
        self.assertEqual(
            diagnostic,
            "catalog byte/fingerprint mismatch: "
            "'561e66c1aee6043ee11ec7d694e7c7ad733660d445819b645857ddedadf99cf0' != "
            "'fc13862af3d5c9cd1ae3ef43c0cd9707c0655f2f48581c4df243bfbaef69e7e4' | - "
            "561e66c1aee6043ee11ec7d694e7c7ad733660d445819b645857ddedadf99cf0 | + "
            "fc13862af3d5c9cd1ae3ef43c0cd9707c0655f2f48581c4df243bfbaef69e7e4",
        )

    def test_whitespace_drops_payload_and_joins_multiple_headers(self):
        output = (b"path:1: trailing whitespace.\n+bad \n"
                  b"other:2: trailing whitespace.\n+bad\n")
        process = subprocess.CompletedProcess([], 2, output, b"")
        original_git = gate._git
        def fake_git(root, *args, **kwargs):
            if args[:2] == ("diff", "--check"):
                return process
            return original_git(root, *args, **kwargs)
        with mock.patch.object(gate, "_git", side_effect=fake_git), \
                mock.patch.object(gate.static_format, "check", return_value=(0, "")), \
                mock.patch.object(gate.size_guard, "check", return_value=([], [])), \
                mock.patch.object(gate.diff_size, "measure_diff", return_value={"failures": []}), \
                mock.patch.object(gate, "_pins", return_value=(True, "")):
                rows = gate.run_gate(self.repo, "a" * 40, "b" * 40, "c" * 40)
        self.assertEqual(
            rows[1].diagnostic,
            "git diff --check: path:1: trailing whitespace. | other:2: trailing whitespace.",
        )

    def test_candidate_python_is_never_imported(self):
        marker_path = Path(self.temporary.name) / "candidate-executed"
        marker = f"from pathlib import Path\nPath({str(marker_path)!r}).write_text('yes')\n".encode()
        with mock.patch.object(gate.static_format, "check", return_value=(0, "")), \
                mock.patch.object(gate.size_guard, "check", return_value=([], [])), \
                mock.patch.object(gate.diff_size, "measure_diff", return_value={"failures": []}):
            rows = self.rows({"sup/fixtures/sentinel.py": marker})
        self.assertEqual(rows[0].passed, True)
        self.assertEqual(marker_path.exists(), False)

    def test_export_rejects_symlink_ancestor_before_writing_trusted_file(self):
        trusted = ROOT / "sup/tests/test_rule_cards_catalog.py"
        before = trusted.read_bytes()
        payload = self.blob(b"raise RuntimeError('candidate executed')\n")
        subtree = self.raw_tree([(b"100644", b"test_rule_cards_catalog.py", payload)])
        link = self.blob(str(ROOT / "sup/tests").encode())
        tree = self.raw_tree([(b"120000", b"zz", link), (b"040000", b"zz", subtree)])
        commit = self.commit_tree(tree, [self.base])
        rows = gate.run_gate(self.repo, commit, self.base, tree)
        self.assertEqual(rows[3].passed, False)
        self.assertEqual(rows[3].diagnostic,
                         "S12: helper failed: candidate tree contains a duplicate path")
        self.assertEqual(trusted.read_bytes(), before)

    def test_export_rejects_slash_in_tree_entry_name(self):
        payload = self.blob(b"pass\n")
        tree = self.raw_tree([(b"100644", b"unsafe/name", payload)])
        self.assert_export_error(tree, "candidate tree path is unsafe")

    def test_export_rejects_duplicate_tree_entries(self):
        payload = self.blob(b"pass\n")
        tree = self.raw_tree([(b"100644", b"same.py", payload), (b"100644", b"same.py", payload)])
        self.assert_export_error(tree, "candidate tree contains a duplicate path")

    def test_catalog_helper_comes_from_trusted_engine_worktree(self):
        with tempfile.TemporaryDirectory() as temporary:
            export = Path(temporary)
            (export / "sup/engine/rule_cards").mkdir(parents=True)
            (export / "sup/engine/rule_cards/catalog.json").write_bytes(
                (ROOT / "sup/engine/rule_cards/catalog.json").read_bytes())
            candidate_helper = export / "sup/tests/test_rule_cards_catalog.py"
            candidate_helper.parent.mkdir(parents=True)
            candidate_helper.write_text("raise RuntimeError('candidate helper executed')\n")
            self.assertEqual(gate._catalog_check(export), (True, ""))

    def test_symlinked_catalog_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            export = Path(temporary)
            catalog = export / "sup/engine/rule_cards/catalog.json"
            catalog.parent.mkdir(parents=True)
            catalog.symlink_to(ROOT / "sup/engine/rule_cards/catalog.json")
            passed, reason = gate._catalog_check(export)
        self.assertFalse(passed)
        self.assertIn("not a regular file", reason)

    def test_catalog_with_symlinked_parent_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            export = Path(temporary)
            (export / "sup/engine").mkdir(parents=True)
            (export / "sup/engine/rule_cards").symlink_to(
                ROOT / "sup/engine/rule_cards", target_is_directory=True)
            passed, reason = gate._catalog_check(export)
        self.assertEqual((passed, reason),
                         (False, "catalog byte/fingerprint mismatch: catalog path has a non-directory ancestor"))


class WriterSelfGateContracts(FixtureMixin, unittest.TestCase):
    def assert_pin_failure(self, commit, base, tree, diagnostic):
        self.assertEqual(gate._pins(self.repo, commit, base, tree), (False, diagnostic))

    def test_commit_pin_must_bind_base_and_tree(self):
        commit, tree = self.candidate({"sup/fixtures/a.py": b"pass\n"})
        rows = gate.run_gate(self.repo, commit, self.base, "0" * 40)
        self.assertEqual([(r.check, r.passed) for r in rows], [("pins", False)])

    def test_blob_commit_is_rejected_with_exact_pin_diagnostic(self):
        commit = self.blob(b" \n")
        self.assert_pin_failure(commit, self.base, self.base_tree(), "candidate is not a commit")

    def test_tree_commit_is_rejected_with_exact_pin_diagnostic(self):
        self.assert_pin_failure(self.base_tree(), self.base, self.base_tree(), "candidate is not a commit")

    def test_blob_base_is_rejected_with_exact_pin_diagnostic(self):
        commit, tree = self.candidate({})
        self.assert_pin_failure(commit, self.blob(b"base\n"), tree, "base is not a commit")

    def test_blob_tree_pin_is_rejected_with_exact_pin_diagnostic(self):
        commit, _tree = self.candidate({})
        self.assert_pin_failure(commit, self.base, self.blob(b"tree\n"), "tree pin is not a tree")

    def test_wrong_parent_is_rejected_before_other_checks(self):
        commit, tree = self.candidate({})
        other = self.git("commit-tree", self.base_tree(), input=b"other\n",
                         env=self.commit_env()).decode().strip()
        wrong = self.git("commit-tree", tree, "-p", other, input=b"wrong parent\n",
                         env=self.commit_env()).decode().strip()
        self.assertEqual(gate._pins(self.repo, wrong, self.base, tree),
                         (False, "candidate parent does not match base"))
        self.assertEqual(gate.run_gate(self.repo, wrong, self.base, tree)[0].passed, False)

    def test_merge_commit_is_rejected_before_other_checks(self):
        commit, tree = self.candidate({})
        other = self.git("commit-tree", tree, "-p", self.base, input=b"other\n",
                         env=self.commit_env()).decode().strip()
        merge = self.git("commit-tree", tree, "-p", self.base, "-p", other,
                         input=b"merge\n", env=self.commit_env()).decode().strip()
        self.assertEqual(gate._pins(self.repo, merge, self.base, tree),
                         (False, "candidate is not a single-parent commit"))

    def test_tree_pin_mismatch_uses_a_real_tree(self):
        commit, tree = self.candidate({"sup/fixtures/other.py": b"pass\n"})
        other_tree = self.base_tree()
        self.assertNotEqual(tree, other_tree)
        self.assertEqual(gate._pins(self.repo, commit, self.base, other_tree),
                         (False, "candidate tree does not match tree pin"))

    def test_results_include_commit_base_tree_and_gate_version(self):
        commit, tree = self.candidate({})
        with mock.patch.object(gate.static_format, "check", return_value=(0, "")), \
                mock.patch.object(gate.size_guard, "check", return_value=([], [])), \
                mock.patch.object(gate.diff_size, "measure_diff", return_value={"failures": []}):
            rows = gate.run_gate(self.repo, commit, self.base, tree)
        self.assertEqual(len(rows), 5)
        self.assertTrue(all((r.commit, r.base, r.tree, r.gate_version) ==
                            (commit, self.base, tree, "writer-selfgate-1") for r in rows))

    def test_per_pr_production_cap_over_400(self):
        commit, tree = self.candidate({"sup/fixtures/large.py": b"pass\n" * 401})
        with mock.patch.object(gate.static_format, "check", return_value=(0, "")), \
                mock.patch.object(gate.size_guard, "check", return_value=([], [])), \
                mock.patch.object(
                    gate.diff_size,
                    "measure_diff",
                    return_value={"failures": ["production: 401 (limit 400)"]},
                ):
            rows = gate.run_gate(self.repo, commit, self.base, tree)
        self.assertEqual(rows[3].diagnostic, "caps: production: 401 (limit 400)")

    def test_replace_ref_does_not_hide_caps_from_selfgate(self):
        commit, tree = self.candidate({"sup/fixtures/large.py": b"pass\n" * 401})
        self.replace_tree(tree, self.base_tree())
        with mock.patch.dict(os.environ):
            os.environ.pop("GIT_NO_REPLACE_OBJECTS", None)
            with mock.patch.object(gate.static_format, "check", return_value=(0, "")), \
                    mock.patch.object(gate.size_guard, "check", return_value=([], [])):
                rows = gate.run_gate(self.repo, commit, self.base, tree)
        self.assertEqual(rows[3].diagnostic, "caps: production: 401 (limit 400)")

    def test_export_ignores_smudge_filter_for_over_s12_blob(self):
        path = "sup/fixtures/oversized.txt"
        content = b"x" * (size_guard.BYTE_LIMIT + 1)
        files = {
            ".gitattributes": f"{path} filter=shrink\n".encode(),
            path: content,
        }
        commit, tree = self.candidate(files)
        self.git("config", "filter.shrink.smudge", "printf x")
        with tempfile.TemporaryDirectory() as temporary:
            export = Path(temporary) / "tree"
            export.mkdir()
            gate._export(self.repo, tree, export)
            raw = size_guard.candidate_bytes(export, path)
        self.assertEqual(
            size_guard.text_bounds(path, raw, {}, {}, size_guard.count),
            [f"{path}: {size_guard.BYTE_LIMIT + 1} bytes > {size_guard.BYTE_LIMIT}"],
        )

    def test_export_keeps_pinned_catalog_bytes_with_autocrlf(self):
        commit, tree = self.candidate({})
        self.git("config", "core.autocrlf", "true")
        with mock.patch.object(gate.static_format, "check", return_value=(0, "")), \
                mock.patch.object(gate.size_guard, "check", return_value=([], [])), \
                mock.patch.object(gate.diff_size, "measure_diff", return_value={"failures": []}):
            rows = gate.run_gate(self.repo, commit, self.base, tree)
        self.assertEqual((rows[4].passed, rows[4].diagnostic), (True, ""))

    def base_tree(self):
        return self.git("rev-parse", f"{self.base}^{{tree}}").decode().strip()

    def test_export_exception_is_a_one_line_size_failure(self):
        commit, tree = self.candidate({})
        with mock.patch.object(gate.static_format, "check", return_value=(0, "")), \
                mock.patch.object(gate.diff_size, "measure_diff", return_value={"failures": []}), \
                mock.patch.object(gate, "_export", side_effect=RuntimeError("export\nbroke")):
            rows = gate.run_gate(self.repo, commit, self.base, tree)
        self.assertEqual(rows[3].passed, False)
        self.assertEqual(rows[3].diagnostic, "S12: helper failed: export broke")

    def test_whitespace_exception_is_a_one_line_failure(self):
        commit, tree = self.candidate({})
        original_git = gate._git
        def fail_diff(root, *args, **kwargs):
            if args[:2] == ("diff", "--check"):
                raise RuntimeError("git\nbroke")
            return original_git(root, *args, **kwargs)
        with mock.patch.object(gate, "_git", side_effect=fail_diff):
            rows = gate.run_gate(self.repo, commit, self.base, tree)
        self.assertEqual(rows[1].passed, False)
        self.assertEqual(rows[1].diagnostic, "git diff --check: could not inspect diff: git broke")

    def test_whitespace_timeout_is_a_one_line_failure(self):
        commit, tree = self.candidate({})
        original_git = gate._git
        def timeout_diff(root, *args, **kwargs):
            if args[:2] == ("diff", "--check"):
                raise subprocess.TimeoutExpired("git diff", 1)
            return original_git(root, *args, **kwargs)
        with mock.patch.object(gate, "_git", side_effect=timeout_diff):
            rows = gate.run_gate(self.repo, commit, self.base, tree)
        self.assertEqual(rows[1].passed, False)
        self.assertEqual(
            rows[1].diagnostic,
            "git diff --check: could not inspect diff: Command 'git diff' timed out after 1 seconds",
        )

    def test_size_helper_unpacks_errors_and_ignores_report(self):
        commit, tree = self.candidate({})
        with mock.patch.object(gate.static_format, "check", return_value=(0, "")), \
                mock.patch.object(gate.size_guard, "check", return_value=([], ["ignored"])), \
                mock.patch.object(gate.diff_size, "measure_diff", return_value={"failures": []}):
            rows = gate.run_gate(self.repo, commit, self.base, tree)
        self.assertTrue(rows[3].passed)

    def test_size_helper_exception_is_a_failed_one_line_result(self):
        commit, tree = self.candidate({})
        with mock.patch.object(gate.static_format, "check", return_value=(0, "")), \
                mock.patch.object(gate.size_guard, "check", side_effect=RuntimeError("broken\nhelper")), \
                mock.patch.object(gate.diff_size, "measure_diff", return_value={"failures": []}):
            rows = gate.run_gate(self.repo, commit, self.base, tree)
        self.assertEqual(rows[3].diagnostic, "S12: helper failed: broken helper")

    def test_caps_helper_timeout_is_a_failed_one_line_result(self):
        commit, tree = self.candidate({})
        with mock.patch.object(gate.static_format, "check", return_value=(0, "")), \
                mock.patch.object(gate.size_guard, "check", return_value=([], [])), \
                mock.patch.object(gate.diff_size, "measure_diff", side_effect=subprocess.TimeoutExpired("caps", 1)):
            rows = gate.run_gate(self.repo, commit, self.base, tree)
        self.assertTrue(rows[3].diagnostic.startswith("caps: helper failed:"))
        self.assertNotIn("\n", rows[3].diagnostic)

    def test_format_guard_rc_2_is_a_failed_result(self):
        commit, tree = self.candidate({})
        with mock.patch.object(gate.static_format, "check", return_value=(2, "ignored")), \
                mock.patch.object(gate.size_guard, "check", return_value=([], [])), \
                mock.patch.object(gate.diff_size, "measure_diff", return_value={"failures": []}):
            rows = gate.run_gate(self.repo, commit, self.base, tree)
        self.assertEqual(rows[2].diagnostic, "python format guard could not inspect the diff")

    def test_format_helper_exception_is_a_one_line_failure(self):
        commit, tree = self.candidate({})
        with mock.patch.object(gate.static_format, "check", side_effect=RuntimeError("bad\nformat")), \
                mock.patch.object(gate.size_guard, "check", return_value=([], [])), \
                mock.patch.object(gate.diff_size, "measure_diff", return_value={"failures": []}):
            rows = gate.run_gate(self.repo, commit, self.base, tree)
        self.assertEqual(rows[2].diagnostic, "python format helper failed: bad format")

    def test_candidate_removing_size_debt_is_a_failed_result(self):
        commit, tree = self.candidate({"sup/checks/size-debt.json": None})
        with mock.patch.object(gate.static_format, "check", return_value=(0, "")), \
                mock.patch.object(gate.size_guard, "check", side_effect=FileNotFoundError("size-debt.json")), \
                mock.patch.object(gate.diff_size, "measure_diff", return_value={"failures": []}):
            rows = gate.run_gate(self.repo, commit, self.base, tree)
        self.assertFalse(rows[3].passed)
        self.assertIn("size-debt.json", rows[3].diagnostic)


class WriterSelfGateCLI(unittest.TestCase):
    def test_failure_exit_has_one_line_per_failed_check(self):
        failures = [gate.CheckResult(name, False, "bad", "a", "b", "c", gate.GATE_VERSION)
                    for name in ("pins", "format")]
        output = io.StringIO()
        with mock.patch.object(gate, "run_gate", return_value=failures), contextlib.redirect_stdout(output):
            code = gate.main(["--git-root", ".", "--commit", "a", "--base", "b", "--tree", "c"])
        self.assertEqual((code, output.getvalue()), (1, "pins: bad\nformat: bad\n"))

    def test_invalid_git_root_exits_2(self):
        output = io.StringIO()
        with contextlib.redirect_stderr(output):
            code = gate.main(["--git-root", "/not/a/repository", "--commit", "a", "--base", "b", "--tree", "c"])
        self.assertEqual(code, 2)
        self.assertEqual(len(output.getvalue().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
