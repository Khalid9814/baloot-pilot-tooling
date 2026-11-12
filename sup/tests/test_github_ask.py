#!/usr/bin/env python3
"""Tests for DAILY-POLISH F4 sup/github-ask.sh with a stub gh, a stub checks judge and a temp origin/clone (no GitHub access).
Run: python3 -m unittest sup/tests/test_github_ask.py"""
import hashlib, json, os, subprocess, tempfile, unittest
from pathlib import Path
from sup.tests import review_fixture

SUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
PR = "7"


def sh(*a, cwd=None):
    return subprocess.run(a, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class GithubAsk(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); d = self.d = self.t.name
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        self.genv = env
        g = lambda *a, cwd: subprocess.run(a, cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout.strip()
        self.g = g
        os.makedirs(f"{d}/origin.git"); g("git", "init", "-q", "--bare", "-b", "main", cwd=f"{d}/origin.git")
        g("git", "clone", "-q", f"{d}/origin.git", "w", cwd=d); w = f"{d}/w"
        os.makedirs(f"{w}/.github/workflows"); open(f"{w}/.github/workflows/ci.yml", "w").write("on: push\n"); open(f"{w}/a.txt", "w").write("a\n")
        g("git", "add", "-A", cwd=w); g("git", "commit", "-qm", "base", cwd=w); g("git", "push", "-q", "origin", "HEAD:main", cwd=w)
        g("git", "checkout", "-qb", "pr", cwd=w)
        open(f"{w}/.github/workflows/ci.yml", "a").write("jobs: {}\n"); open(f"{w}/.github/workflows/new.yml", "w").write("on: pull_request\nx: 1\n")
        g("git", "add", "-A", cwd=w); g("git", "commit", "-qm", "gh change", cwd=w); g("git", "push", "-q", "origin", f"HEAD:refs/pull/{PR}/head", cwd=w)
        self.head = g("git", "rev-parse", "HEAD", cwd=w)
        self.base = g("git", "rev-parse", "origin/main", cwd=w)
        g("git", "clone", "-q", f"{d}/origin.git", "repo", cwd=d)
        os.makedirs(f"{d}/state"); os.makedirs(f"{d}/bin")
        open(f"{d}/state/sup-reviewed", "w").write(f"{PR} {self.head} pid https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-8 8 2026-11-11T00:00:00Z\n")
        self.verdict = "PASS"; self.conclusion = "success"; self.write_stubs()

    # G009: PR endpoint provides canonical repo/base/branch/head coordinates.
    def write_stubs(self):
        d = self.d
        metadata=dict(number=int(PR),title="fix (S)",body="",draft=True,head=dict(sha=self.head,ref="pr",repo=dict(full_name="Khalid9814/baloot-platform")),base=dict(ref="main",sha=self.base,repo=dict(full_name="Khalid9814/baloot-platform")),labels=[dict(name="autopilot:prepared")],state="open")
        comment=dict(id=8,html_url="https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-8",issue_url="https://api.github.com/repos/Khalid9814/baloot-platform/issues/7",created_at="2026-11-11T00:00:00Z",updated_at="2026-11-11T00:00:00Z",user=dict(login="Khalid9814"),body="Claude review "+self.verdict+" at head "+self.head)
        review_fixture.install(Path(d)/'state',comment,int(PR),self.head,metadata=metadata,context='CI (pull_request) / test')
        open(f"{d}/bin/gh", "w").write(f"""#!/bin/bash
case "$*" in
  "pr list"*)
    if [[ "$*" == *--jq* ]]; then echo "{PR} {self.head}";
    else echo '{json.dumps([dict(number=int(PR),title="fix (S)",headRefOid=self.head,headRefName="pr",files=[dict(path=".github/workflows/ci.yml")],labels=[dict(name="autopilot:prepared")])])}'; fi ;;
  *pulls/{PR}/files*) echo '{json.dumps([[dict(filename=".github/workflows/ci.yml"),dict(filename=".github/workflows/new.yml")]])}' ;;
  *pulls/{PR}/comments*) echo '[[]]' ;;
  *pulls/{PR}*) echo '{json.dumps(metadata)}' ;;
  *rules/branches/main*) echo '["test"]' ;;
  *issues/{PR}/comments*) echo '{json.dumps([[comment]])}' ;;
  *) exit 1 ;;
esac
""")
        open(f"{d}/cj.sh", "w").write(f"printf 'CI (pull_request) / test\\tcompleted\\t{self.conclusion}\\turl\\n'\n")
        open(f"{d}/wake.sh", "w").write(f"#!/bin/bash\necho \"$1|$2\" >> {d}/woken\n")
        for f in ("bin/gh", "wake.sh"):
            os.chmod(f"{d}/{f}", 0o755)

    def tearDown(self):
        self.t.cleanup()

    def run_ask(self):
        d = self.d
        env = dict(os.environ, PILOT_PLAN=f"{d}/missing-plan.json", GA_STATE=f"{d}/state", GA_REPO=f"{d}/repo", GA_REQ=f"{d}/req.md", GA_LOG=f"{d}/log.txt",
                   GA_CHECKS_JUDGE=f"{d}/cj.sh", GA_WAKE=f"{d}/wake.sh", GA_PATH_PREFIX=f"{d}/bin")
        return subprocess.run(["bash", os.path.join(SUP, "github-ask.sh")], env=env, capture_output=True, text=True)

    def req(self):
        p = f"{self.d}/req.md"
        return open(p).read() if os.path.exists(p) else ""

    def test_ready_pr_asks_once_with_exact_diff_sha(self):
        self.assertEqual(self.run_ask().returncode, 0)
        r = self.req()
        diff = subprocess.run(["git", "-C", f"{self.d}/repo", "diff", "--full-index", f"origin/main...pr/{PR}", "--", ".github"], capture_output=True).stdout
        want = hashlib.sha256(diff).hexdigest()
        self.assertIn(f"- PR #{PR}, head {self.head}, .github diff sha256 {want}", r)
        self.assertIn(".github/workflows/ci.yml (+1/-0)", r); self.assertIn(".github/workflows/new.yml (+2/-0)", r); self.assertIn("(+3/-0)", r)
        self.assertIn(f"sup/approve-github.sh {PR} {self.head[:12]} ledger:<ts>", r)
        self.assertEqual(open(f"{self.d}/woken").read().count("|"), 1)
        self.run_ask()
        self.assertEqual(self.req().count("## "), 1, "asked twice for the same head")
        self.assertFalse(os.path.exists(f"{self.d}/state/owner-approved-github-{PR}"), "must never record an approval")

    def test_unverified_recorded_approval_cannot_skip(self):
        open(f"{self.d}/state/owner-approved-github-{PR}", "w").write(f"abc ledger:2026 {self.head}\n")
        # F140/F141: a bare same-head marker is not chained owner authority.
        self.run_ask(); self.assertIn(".github exact-diff", self.req())

    def test_changes_verdict_skips(self):
        self.verdict = "CHANGES REQUESTED"; self.write_stubs(); self.run_ask(); self.assertEqual(self.req(), "")

    def test_missing_review_record_skips(self):
        open(f"{self.d}/state/sup-reviewed", "w").write(""); self.run_ask(); self.assertEqual(self.req(), "")

    def test_failed_check_does_not_delay_reviewed_draft_owner_question(self):
        self.conclusion = "failure"; self.write_stubs(); self.run_ask(); self.assertIn(".github exact-diff", self.req())

    def test_behind_main_skips(self):
        w = f"{self.d}/w"
        self.g("git", "checkout", "-q", "main", cwd=w); open(f"{w}/a.txt", "a").write("b\n")
        self.g("git", "commit", "-qam", "main moves", cwd=w); self.g("git", "push", "-q", "origin", "HEAD:main", cwd=w)
        self.run_ask(); self.assertEqual(self.req(), "")


if __name__ == "__main__":
    unittest.main()
