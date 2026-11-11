#!/usr/bin/env python3
"""Tests for DAILY-POLISH P2 sup/overlap-hunks.py on a temp origin/clone. Run: python3 -m unittest sup/tests/test_overlap_hunks.py"""
import importlib.util, os, subprocess, sys, tempfile, unittest

SUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
_s = importlib.util.spec_from_file_location("oh", os.path.join(SUP, "overlap-hunks.py")); oh = importlib.util.module_from_spec(_s); _s.loader.exec_module(oh)
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
BASE = "".join(f"line {i}\n" for i in range(1, 41))


def g(*a, cwd):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True, env=ENV).stdout.strip()


def report(*prs, path="scripts/x.mjs"):
    return "".join(f"CONFLICT {path}  <-  open PR #{n} (title)\n" for n in prs) + "RESULT: CONFLICT\n"


class Hunks(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); d = self.d = self.t.name
        os.makedirs(f"{d}/o.git"); g("init", "-q", "--bare", "-b", "main", cwd=f"{d}/o.git")
        g("clone", "-q", f"{d}/o.git", "w", cwd=d); self.w = f"{d}/w"
        os.makedirs(f"{self.w}/scripts"); self.write(BASE)
        g("add", "-A", cwd=self.w); g("commit", "-qm", "base", cwd=self.w); g("push", "-q", "origin", "HEAD:main", cwd=self.w)
        self.base = g("rev-parse", "HEAD", cwd=self.w)
        g("clone", "-q", f"{d}/o.git", "repo", cwd=d); self.repo = f"{d}/repo"

    def tearDown(self):
        self.t.cleanup()

    def write(self, text, path="scripts/x.mjs"):
        with open(f"{self.w}/{path}", "w") as f:
            f.write(text)

    def pr(self, ref, edit_lines=(), new_file=None, base=None):
        g("checkout", "-q", "--detach", base or self.base, cwd=self.w)
        lines = BASE.splitlines(True)
        for i in edit_lines:
            lines[i - 1] = f"changed {i} by {ref}\n"
        self.write("".join(lines))
        if new_file:
            self.write("new\n", new_file)
        g("add", "-A", cwd=self.w); g("commit", "-qm", ref, cwd=self.w)
        g("push", "-q", "-f", "origin", f"HEAD:{ref}", cwd=self.w)

    def self_pr(self, lines):
        self.pr("refs/heads/self", lines)
        g("fetch", "-q", "origin", "+refs/heads/self:refs/remotes/origin/self", cwd=self.repo)
        return "origin/self"

    def test_disjoint_hunks_exempt(self):
        ref = self.self_pr([5]); self.pr("refs/pull/9/head", [30])
        ok, why = oh.judge(self.repo, ref, report(9))
        self.assertTrue(ok, why); self.assertTrue(why.startswith("overlap exempt: disjoint hunks"))

    def test_within_three_lines_holds(self):
        ref = self.self_pr([5]); self.pr("refs/pull/9/head", [8])
        self.assertFalse(oh.judge(self.repo, ref, report(9))[0])

    def test_four_lines_apart_exempt(self):
        ref = self.self_pr([5]); self.pr("refs/pull/9/head", [9])
        self.assertTrue(oh.judge(self.repo, ref, report(9))[0])

    def test_same_line_holds(self):
        ref = self.self_pr([20]); self.pr("refs/pull/9/head", [20])
        self.assertFalse(oh.judge(self.repo, ref, report(9))[0])

    def test_every_conflicting_pr_must_be_disjoint(self):
        ref = self.self_pr([5]); self.pr("refs/pull/9/head", [30]); self.pr("refs/pull/10/head", [6])
        self.assertFalse(oh.judge(self.repo, ref, report(9, 10))[0])

    def test_packet_conflict_holds(self):
        ref = self.self_pr([5]); self.pr("refs/pull/9/head", [30])
        rep = report(9) + "CONFLICT scripts/x.mjs  <-  packet comment 123 (2026-11-11T10:00Z)\n"
        self.assertFalse(oh.judge(self.repo, ref, rep)[0])

    def test_new_file_in_both_holds(self):
        g("checkout", "-q", "--detach", self.base, cwd=self.w)
        for ref in ("refs/heads/self", "refs/pull/9/head"):
            g("checkout", "-q", "--detach", self.base, cwd=self.w); self.write(f"{ref}\n", "scripts/n.mjs")
            g("add", "-A", cwd=self.w); g("commit", "-qm", ref, cwd=self.w); g("push", "-q", "-f", "origin", f"HEAD:{ref}", cwd=self.w)
        g("fetch", "-q", "origin", "+refs/heads/self:refs/remotes/origin/self", cwd=self.repo)
        self.assertFalse(oh.judge(self.repo, "origin/self", report(9, path="scripts/n.mjs"))[0])

    def test_file_differs_between_merge_bases_holds(self):
        ref = self.self_pr([5])
        g("checkout", "-q", "--detach", self.base, cwd=self.w); lines = BASE.splitlines(True); lines[39] = "main moved\n"
        self.write("".join(lines)); g("commit", "-qam", "main moves", cwd=self.w); g("push", "-q", "origin", "HEAD:main", cwd=self.w)
        newbase = g("rev-parse", "HEAD", cwd=self.w)
        g("fetch", "-q", "origin", cwd=self.repo)
        self.pr("refs/pull/9/head", [30], base=newbase)
        self.assertFalse(oh.judge(self.repo, ref, report(9))[0])

    def test_no_conflict_lines_is_not_exempt(self):
        self.assertFalse(oh.judge(self.repo, "origin/main", "RESULT: CLEAR\n", fetch=False)[0])

    def test_cli_fails_closed_on_error(self):
        r = subprocess.run([sys.executable, os.path.join(SUP, "overlap-hunks.py"), self.repo, "no-such-ref"], input=report(9), capture_output=True, text=True)
        self.assertEqual(r.returncode, 1); self.assertIn("hold", r.stdout)

    def test_ranges_and_near(self):
        self.assertEqual(oh.ranges(b"@@ -5 +5 @@\n@@ -10,0 +11,2 @@\n@@ -20,3 +22,3 @@\n"), [(5, 5), (10, 10), (20, 22)])
        self.assertTrue(oh.near([(5, 5)], [(8, 8)])); self.assertFalse(oh.near([(5, 5)], [(9, 9)]))


if __name__ == "__main__":
    unittest.main()
