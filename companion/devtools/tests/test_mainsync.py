"""Real Git controls for sync creation and the fail-closed trailer gate."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


TOOLS = Path(__file__).resolve().parents[1]
NAME = "Baloot Autopilot (Codex)"
EMAIL = "200409231+Khalid9814@users.noreply.github.com"
TRAILERS = "Co-Authored-By: Codex <noreply@openai.com>\nAuthored-by-agent: Codex"


class GitFixture:
    def __init__(self, root, conflict=False):
        self.root = Path(root)
        self.source = self.root / "origin"
        self.repo = self.root / "wt-topic"
        self.source.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_TERMINAL_PROMPT="0", PYTHONDONTWRITEBYTECODE="1")
        self.git("init", "-b", "main", cwd=self.source)
        self.identity(self.source)
        self.commit(self.source, "base.txt", "base\n", "base")
        self.base = self.git("rev-parse", "HEAD", cwd=self.source).stdout.strip()
        self.git("clone", str(self.source), str(self.repo), cwd=self.root)
        self.identity(self.repo)
        self.git("switch", "-c", "codex/topic")
        self.commit(self.repo, "base.txt" if conflict else "feature.txt", "feature\n", "feature")
        self.before = self.git("rev-parse", "HEAD").stdout.strip()
        self.commit(self.source, "base.txt" if conflict else "main.txt", "main\n", "main")
        self.main = self.git("rev-parse", "HEAD", cwd=self.source).stdout.strip()

    def git(self, *args, cwd=None, check=True, env=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=env or self.env,
                              text=True, capture_output=True, check=check)

    def identity(self, repo):
        self.git("config", "user.name", NAME, cwd=repo)
        self.git("config", "user.email", EMAIL, cwd=repo)
        self.git("config", "commit.gpgsign", "false", cwd=repo)

    def commit(self, repo, name, content, subject, message=None, env=None):
        (repo / name).write_text(content)
        self.git("add", name, cwd=repo)
        self.git("commit", "--cleanup=verbatim", "-m", message or f"{subject}\n\n{TRAILERS}", cwd=repo, env=env)

    def tool(self, name, *args, env=None):
        return subprocess.run([sys.executable, str(TOOLS / name), *map(str, args)],
                              env=env or self.env, text=True, capture_output=True)

    def audit(self, *args):
        return self.tool("gate.py", "commit-trailers", self.repo, *args)

    def sync(self):
        return self.tool("mainsync.py", self.repo)


class MainSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = GitFixture(self.tmp.name)

    def test_default_merge_fails_specific_trailer_audit(self):
        f = self.fixture
        f.git("fetch", "origin", "main")
        f.git("merge", "--no-edit", "origin/main")
        merge = f.git("rev-parse", "HEAD").stdout.strip()
        result = f.audit()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FAIL commit-trailers:", result.stdout + result.stderr)
        self.assertIn(merge, result.stdout + result.stderr)
        self.assertIn("final paragraph", result.stdout + result.stderr)

    def test_sync_creates_exact_tree_parents_message_and_passing_audit(self):
        f = self.fixture
        f.git("fetch", "origin", "main")
        expected = f.git("merge-tree", "--write-tree", "HEAD", "origin/main").stdout.strip()
        result = f.sync()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(f.git("rev-parse", "HEAD^{tree}").stdout.strip(), expected)
        self.assertEqual(f.git("show", "-s", "--format=%P", "HEAD").stdout.strip(),
                         f"{f.before} {f.main}")
        message = f.git("show", "-s", "--format=%B", "HEAD").stdout.rstrip("\n")
        self.assertEqual(message, f"Merge origin/main into codex/topic\n\n"
                                 f"Main sync: {f.base} -> {f.main}\n\n{TRAILERS}")
        for label in ("BEFORE parents=", "BEFORE tree=", "BEFORE patch-id=",
                      "AFTER parents=", "AFTER tree=", "AFTER patch-id=", "PASS merge-tree"):
            self.assertIn(label, result.stdout)
        self.assertEqual(f.audit().returncode, 0)

    def test_conflict_stops_without_merge_state_or_changes(self):
        with tempfile.TemporaryDirectory() as root:
            f = GitFixture(root, conflict=True)
            result = f.sync()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("STOP", result.stderr)
            self.assertIn("conflict", result.stderr.lower())
            self.assertEqual(f.git("rev-parse", "HEAD").stdout.strip(), f.before)
            self.assertEqual(f.git("status", "--porcelain").stdout, "")
            self.assertNotEqual(f.git("rev-parse", "--verify", "MERGE_HEAD", check=False).returncode, 0)

    def test_dirty_tracked_staged_and_untracked_refuse_before_fetch(self):
        f = self.fixture
        for kind in ("tracked", "staged", "untracked"):
            with self.subTest(kind=kind):
                name = "feature.txt" if kind != "untracked" else "untracked.txt"
                original = (f.repo / name).read_bytes() if (f.repo / name).exists() else None
                (f.repo / name).write_text("dirty\n")
                if kind == "staged":
                    f.git("add", name)
                before_status = f.git("status", "--porcelain").stdout
                before_main = f.git("rev-parse", "origin/main").stdout
                result = f.sync()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("dirty worktree", result.stderr)
                self.assertEqual(f.git("status", "--porcelain").stdout, before_status)
                self.assertEqual(f.git("rev-parse", "origin/main").stdout, before_main)
                self.assertEqual(f.git("rev-parse", "HEAD").stdout.strip(), f.before)
                if original is None:
                    (f.repo / name).unlink()
                else:
                    (f.repo / name).write_bytes(original)
                if kind == "staged":
                    f.git("add", name)

    def test_already_contains_main_refuses(self):
        f = self.fixture
        result = f.sync()
        self.assertEqual(result.returncode, 0, result.stderr)
        merged = f.git("rev-parse", "HEAD").stdout
        result = f.sync()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("already contains origin/main", result.stderr)
        self.assertEqual(f.git("rev-parse", "HEAD").stdout, merged)

    def test_fetch_failure_stops(self):
        f = self.fixture
        f.git("remote", "set-url", "origin", str(f.root / "absent"))
        result = f.sync()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("STOP", result.stderr)
        self.assertIn("fetch", result.stderr)
        self.assertEqual(f.git("rev-parse", "HEAD").stdout.strip(), f.before)

    def test_detached_head_refuses(self):
        f = self.fixture
        f.git("switch", "--detach")
        result = f.sync()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("STOP", result.stderr)
        self.assertEqual(f.git("rev-parse", "HEAD").stdout.strip(), f.before)

    def test_identity_override_refuses_before_merge(self):
        f = self.fixture
        for field in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
            with self.subTest(field=field):
                env = dict(f.env, **{field: "other@example.com"})
                result = f.tool("mainsync.py", f.repo, env=env)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("identity", result.stderr)
                self.assertEqual(f.git("rev-parse", "HEAD").stdout.strip(), f.before)

    def test_wt_sync_uses_registered_worktree(self):
        f = self.fixture
        f.git("worktree", "add", "-b", "codex/registered", str(f.root / "wt-registered"))
        env = dict(f.env, BALOOT_REPO_ROOT=str(f.repo))
        result = f.tool("wt.py", "sync", "registered", env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(f.git("rev-parse", "HEAD").stdout.strip(), f.before)
        audited = f.tool("gate.py", "commit-trailers", f.root / "wt-registered")
        self.assertEqual(audited.returncode, 0, audited.stdout + audited.stderr)
        result = f.tool("wt.py", "sync", "../escape", env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("safe path component", result.stderr)


class TrailerAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.f = GitFixture(self.tmp.name)

    def test_valid_native_and_empty_range_pass(self):
        result = self.f.audit()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PASS commit-trailers: 1 commits", result.stdout)
        result = self.f.audit("--head", self.f.base)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PASS commit-trailers: 0 commits", result.stdout)

    def test_every_nonmerge_commit_is_checked(self):
        f = self.f
        f.commit(f.repo, "bad.txt", "bad\n", "bad", message="missing trailers")
        bad = f.git("rev-parse", "HEAD").stdout.strip()
        f.commit(f.repo, "good.txt", "good\n", "good")
        result = f.audit()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(bad, result.stdout + result.stderr)

    def test_trailer_near_misses_fail(self):
        f = self.f
        variants = ("Authored-by-agent: Codex", TRAILERS.splitlines()[0],
                       TRAILERS + "\n\nafter trailers", TRAILERS + " ",
                       TRAILERS.replace("Codex", "codex"), TRAILERS.replace("\n", "\n\n"))
        for index, suffix in enumerate(variants):
            with self.subTest(suffix=suffix):
                f.git("switch", "-c", f"variant-{index}", f.before)
                f.commit(f.repo, "variant.txt", suffix, "variant", message=f"variant\n\n{suffix}")
                result = f.audit()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("final paragraph", result.stdout + result.stderr)

    def test_wrong_author_and_committer_fail(self):
        f = self.f
        for field in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
            with self.subTest(field=field):
                f.git("switch", "-c", field, f.before)
                f.commit(f.repo, "identity.txt", field, field, env=dict(f.env, **{field: "other@example.com"}))
                bad = f.git("rev-parse", "HEAD").stdout.strip()
                result = f.audit()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(bad, result.stdout + result.stderr)
                self.assertIn("identity", result.stdout + result.stderr)

    def test_missing_config_or_base_or_head_fails_closed(self):
        f = self.f
        result = f.audit("--head", "absent")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FAIL commit-trailers:", result.stdout + result.stderr)
        f.git("config", "--unset", "user.email")
        result = f.audit()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FAIL commit-trailers:", result.stdout + result.stderr)
        f.identity(f.repo)
        f.git("branch", "-dr", "origin/main")
        result = f.audit()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FAIL commit-trailers:", result.stdout + result.stderr)

    def test_invalid_repository_fails_closed(self):
        result = self.f.tool("gate.py", "commit-trailers", self.tmp.name)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FAIL commit-trailers:", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
