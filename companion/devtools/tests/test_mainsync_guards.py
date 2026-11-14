"""Error-path and normal-gate integration controls; all repositories are disposable."""

import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import gate
import mainsync
from common import PackageManifest
from test_mainsync import GitFixture, TRAILERS


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.f = GitFixture(self.tmp.name)

    def run_sync(self):
        output = io.StringIO()
        with patch.dict(os.environ, self.f.env, clear=True), contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = mainsync.main([str(self.f.repo)])
        return code, output.getvalue()

    def test_audit_git_errors_at_every_read_fail_closed(self):
        original = mainsync.git
        for command in ("rev-parse", "config", "rev-list", "show"):
            with self.subTest(command=command):
                def fail(repo, *args, **kwargs):
                    if args[0] == command:
                        raise mainsync.SyncError(f"git {command} exit 128: injected")
                    return original(repo, *args, **kwargs)
                output = io.StringIO()
                with patch.dict(os.environ, self.f.env, clear=True), patch.object(mainsync, "git", side_effect=fail), contextlib.redirect_stderr(output):
                    code = mainsync.trailer_cli([str(self.f.repo)])
                self.assertEqual(code, 1)
                self.assertIn(f"FAIL commit-trailers: git {command} exit 128", output.getvalue())

    def test_git_runner_rejects_nonzero_and_execution_errors(self):
        failed = subprocess.CompletedProcess([], 128, "", "broken")
        with patch.object(mainsync.subprocess, "run", return_value=failed):
            with self.assertRaisesRegex(mainsync.SyncError, "exit 128"):
                mainsync.git(self.f.repo, "rev-list", "HEAD")
        with patch.object(mainsync.subprocess, "run", side_effect=OSError("unavailable")):
            output = io.StringIO()
            with contextlib.redirect_stderr(output):
                self.assertEqual(mainsync.trailer_cli([str(self.f.repo)]), 1)
            self.assertIn("FAIL commit-trailers:", output.getvalue())

    def test_audit_traverses_side_branch_and_old_merges(self):
        f = self.f
        f.git("switch", "-c", "side", f.base)
        f.commit(f.repo, "side.txt", "side\n", "bad", message="bad side commit")
        bad = f.git("rev-parse", "HEAD").stdout.strip()
        f.git("switch", "codex/topic")
        f.git("merge", "--no-ff", "-m", f"merge side\n\n{TRAILERS}", "side")
        f.commit(f.repo, "last.txt", "last\n", "valid tip")
        result = f.audit()
        self.assertEqual(result.returncode, 1)
        self.assertIn(bad, result.stdout)
        f.git("fetch", "origin", "main")
        f.git("merge", "--no-edit", "origin/main")
        bad_merge = f.git("rev-parse", "HEAD").stdout.strip()
        f.commit(f.repo, "last.txt", "later\n", "another valid tip")
        self.assertIn(bad_merge, f.audit().stdout)

    def test_sync_git_errors_before_merge_leave_head_untouched(self):
        original = mainsync.git
        for command in ("merge-base", "merge-tree", "cat-file", "patch-id"):
            with self.subTest(command=command):
                def fail(repo, *args, **kwargs):
                    if args[0] == command:
                        raise mainsync.SyncError(f"git {command} exit 128: injected")
                    return original(repo, *args, **kwargs)
                with patch.object(mainsync, "git", side_effect=fail):
                    code, output = self.run_sync()
                self.assertEqual(code, 1)
                self.assertIn(f"git {command} exit 128", output)
                self.assertEqual(self.f.git("rev-parse", "HEAD").stdout.strip(), self.f.before)

    def test_second_dirty_check_prevents_merge(self):
        original = mainsync.clean_worktree
        calls = 0
        def dirty(repo):
            nonlocal calls
            calls += 1
            if calls == 2:
                (repo / "appeared.txt").write_text("changed during preflight")
            return original(repo)
        with patch.object(mainsync, "clean_worktree", side_effect=dirty):
            code, output = self.run_sync()
        self.assertEqual(code, 1)
        self.assertIn("dirty worktree", output)
        self.assertEqual(self.f.git("rev-parse", "HEAD").stdout.strip(), self.f.before)

    def test_changed_head_prevents_merge(self):
        original = mainsync.commit_id
        calls = 0
        def changed(repo, ref):
            nonlocal calls
            if ref == "HEAD":
                calls += 1
                if calls == 2:
                    return self.f.main
            return original(repo, ref)
        with patch.object(mainsync, "commit_id", side_effect=changed):
            code, output = self.run_sync()
        self.assertEqual(code, 1)
        self.assertIn("changed during preflight", output)
        self.assertEqual(self.f.git("rev-parse", "HEAD").stdout.strip(), self.f.before)

    def test_postmerge_tree_or_parents_mismatch_stops_without_undo(self):
        for kind in ("tree", "parents"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as root:
                f = GitFixture(root)
                self.f = f
                original = mainsync.git
                def mismatch(repo, *args, **kwargs):
                    result = original(repo, *args, **kwargs)
                    if kind == "tree" and args == ("rev-parse", "HEAD^{tree}"):
                        return subprocess.CompletedProcess([], 0, f.base + "\n", "")
                    if kind == "parents" and args[:3] == ("show", "-s", "--format=%P") and args[3] != f.before:
                        return subprocess.CompletedProcess([], 0, f.main + "\n", "")
                    return result
                with patch.object(mainsync, "git", side_effect=mismatch):
                    code, output = self.run_sync()
                self.assertEqual(code, 1)
                self.assertIn("retain state for inspection", output)
                self.assertNotEqual(f.git("rev-parse", "HEAD").stdout.strip(), f.before)

    def test_commit_hook_cannot_strip_trailers_silently(self):
        hook = self.f.repo / ".git/hooks/commit-msg"
        hook.write_text('#!/bin/sh\nprintf "hook stripped message\\n" > "$1"\n')
        hook.chmod(0o700)
        code, output = self.run_sync()
        self.assertEqual(code, 1)
        self.assertIn("created merge metadata invalid", output)
        self.assertNotEqual(self.f.git("rev-parse", "HEAD").stdout.strip(), self.f.before)

    def test_stale_fetch_mapping_refuses(self):
        self.f.git("config", "remote.origin.fetch", "+refs/heads/elsewhere:refs/remotes/origin/elsewhere")
        code, output = self.run_sync()
        self.assertEqual(code, 1)
        self.assertIn("origin/main does not match fetched main", output)
        self.assertEqual(self.f.git("rev-parse", "HEAD").stdout.strip(), self.f.before)

    def test_wrong_config_and_in_progress_operation_refuse(self):
        f = self.f
        f.git("config", "user.name", "Other")
        result = f.audit()
        self.assertEqual(result.returncode, 1)
        self.assertIn("configured identity must be", result.stderr)
        code, output = self.run_sync()
        self.assertEqual(code, 1)
        self.assertIn("configured identity must be", output)
        f.identity(f.repo)
        (f.repo / ".git/MERGE_HEAD").write_text(f.before + "\n")
        code, output = self.run_sync()
        self.assertEqual(code, 1)
        self.assertIn("operation already in progress", output)
        self.assertEqual(f.git("rev-parse", "HEAD").stdout.strip(), f.before)

    def test_malformed_metadata_fails_closed(self):
        original = mainsync.git
        def malformed(repo, *args, **kwargs):
            if args[0] == "show":
                return subprocess.CompletedProcess([], 0, "unreadable", "")
            return original(repo, *args, **kwargs)
        output = io.StringIO()
        with patch.dict(os.environ, self.f.env, clear=True), patch.object(mainsync, "git", side_effect=malformed), contextlib.redirect_stderr(output):
            self.assertEqual(mainsync.trailer_cli([str(self.f.repo)]), 1)
        self.assertIn("FAIL commit-trailers: unreadable commit metadata", output.getvalue())

    def test_ambiguous_base_and_invalid_tree_refuse(self):
        original = mainsync.git
        for kind in ("base", "tree"):
            with self.subTest(kind=kind):
                def malformed(repo, *args, **kwargs):
                    result = original(repo, *args, **kwargs)
                    if kind == "base" and args[:2] == ("merge-base", "--all"):
                        return subprocess.CompletedProcess([], 0, self.f.base + "\n" + self.f.main + "\n", "")
                    if kind == "tree" and args[:2] == ("cat-file", "-t"):
                        return subprocess.CompletedProcess([], 0, "blob\n", "")
                    return result
                with patch.object(mainsync, "git", side_effect=malformed):
                    code, output = self.run_sync()
                self.assertEqual(code, 1)
                self.assertIn("unambiguous old main" if kind == "base" else "one tree object", output)
                self.assertEqual(self.f.git("rev-parse", "HEAD").stdout.strip(), self.f.before)

    def test_shallow_and_nested_worktree_refuse(self):
        f = self.f
        shallow = f.root / "shallow"
        f.git("clone", "--depth=1", f.source.as_uri(), str(shallow))
        result = f.tool("gate.py", "commit-trailers", shallow)
        self.assertEqual(result.returncode, 1)
        self.assertIn("shallow history", result.stderr)
        nested = f.repo / "nested"
        nested.mkdir()
        result = f.tool("mainsync.py", nested)
        self.assertEqual(result.returncode, 1)
        self.assertIn("exact worktree root", result.stderr)

    def test_normal_gate_runs_audit_and_propagates_failure(self):
        f = self.f
        f.git("fetch", "origin", "main")
        f.git("merge", "--no-edit", "origin/main")
        actual_run = gate.run_spec
        seen = []
        def controlled_run(spec, *args):
            seen.append(spec)
            if spec.label == "commit trailers":
                return actual_run(spec, *args)
            return gate.CommandResult(spec, 0, 0, "unrelated command controlled in unit integration")
        output = io.StringIO()
        with patch.dict(os.environ, f.env, clear=True), contextlib.redirect_stdout(output), contextlib.redirect_stderr(output), \
                patch.object(gate, "package_manifests", return_value=[PackageManifest(f.repo / "package.json", {})]), \
                patch.object(gate, "governance_steps", return_value=(f.repo / "workflow.yml", [])), \
                patch.object(gate, "verifier_files", return_value=[]), \
                patch.object(gate, "run_spec", side_effect=controlled_run):
            code = gate.main([str(f.repo)])
        self.assertEqual(code, 1, output.getvalue())
        audit = [s for s in seen if s.label == "commit trailers"]
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0].argv[-2:], ["commit-trailers", str(f.repo)])
        diffs = [s.argv for s in seen if s.label == "git diff --check"]
        self.assertEqual(diffs, [["git", "diff", "--check", "origin/main...HEAD"],
                                 ["git", "diff", "--check"], ["git", "diff", "--cached", "--check"]])
        summary = next(f.root.glob("gate-*-summary.md")).read_text()
        self.assertIn("commit trailers", summary)
        self.assertIn("FAIL commit-trailers:", summary)


if __name__ == "__main__":
    unittest.main()
