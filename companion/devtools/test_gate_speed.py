"""Tests for gate_speed (lesson 75). Run: python3 -m unittest test_gate_speed (from devtools/)."""
import os, subprocess, tempfile, unittest
from dataclasses import dataclass
from pathlib import Path

os.environ["BALOOT_GATE_CACHE"] = tempfile.mkdtemp()
import gate_speed as gs  # noqa: E402


@dataclass
class Spec:
    label: str
    display: str
    not_applicable: str | None = None
    unavailable: str | None = None


SEC04 = "/x/heavy.sh bash -lc 'node --test scripts/verify-sec04-private-delivery-boundary.test.mjs'"
AUTH = "node --test --test-concurrency=4 scripts/verify-authoritative-bot-drain-ownership.test.mjs"
TSPEC = "npm --prefix apps/api run typecheck:specs"
OTHER = "node --test scripts/verify-mobile-legal-consent.test.mjs"


class AreaSkip(unittest.TestCase):
    def specs(self):
        return [Spec("a", SEC04), Spec("b", AUTH), Spec("c", TSPEC), Spec("d", OTHER)]

    def test_mobile_only_skips_server_lanes_only(self):
        s = self.specs(); n = gs.area_skip(s, ["apps/mobile/lib/a.dart", "docs/x.md", "README.md"], None)
        self.assertEqual(n, 3); self.assertIsNone(s[3].not_applicable)

    def test_any_server_path_runs_everything(self):
        for p in ["apps/api/src/x.ts", "scripts/verify-x.mjs", "package.json", "packages/a/b.ts", ".github/workflows/x.yml"]:
            s = self.specs(); self.assertEqual(gs.area_skip(s, ["apps/mobile/a.dart", p], None), 0, p)

    def test_protected_docs_and_governance_not_safe(self):
        for p in ["docs/rules/rules-v1.md", "docs/agents/GOVERNANCE.md", "AGENTS.md", "CLAUDE.md"]:
            s = self.specs(); self.assertEqual(gs.area_skip(s, [p], None), 0, p)

    def test_empty_or_error_runs_everything(self):
        s = self.specs(); self.assertEqual(gs.area_skip(s, [], None), 0)
        s = self.specs(); self.assertEqual(gs.area_skip(s, ["apps/mobile/a.dart"], "git failed"), 0)


class Cache(unittest.TestCase):
    def test_pass_is_reused_only_for_same_tree_and_command(self):
        s = Spec("a", SEC04)
        self.assertFalse(gs.cached_pass("t1", s))
        gs.record_pass("t1", s, 0)
        self.assertTrue(gs.cached_pass("t1", s))
        self.assertFalse(gs.cached_pass("t2", s))
        self.assertFalse(gs.cached_pass("t1", Spec("a", SEC04 + " --x")))

    def test_failures_and_not_applicable_never_cached(self):
        s = Spec("b", AUTH); gs.record_pass("t3", s, 1); self.assertFalse(gs.cached_pass("t3", s))
        n = Spec("c", TSPEC, not_applicable="x"); gs.record_pass("t3", n, 0); self.assertFalse(gs.cached_pass("t3", n))

    def test_opt_out(self):
        s = Spec("d", OTHER); gs.record_pass("t4", s, 0)
        os.environ["BALOOT_GATE_NO_CACHE"] = "1"
        try:
            self.assertFalse(gs.cached_pass("t4", s))
        finally:
            del os.environ["BALOOT_GATE_NO_CACHE"]

    def test_tree_sha_reads_real_repo(self):
        d = Path(tempfile.mkdtemp()); subprocess.run(["git", "init", "-q", str(d)], check=True)
        (d / "f").write_text("x"); subprocess.run(["git", "-C", str(d), "add", "f"], check=True)
        subprocess.run(["git", "-C", str(d), "-c", "user.email=a@b", "-c", "user.name=t", "commit", "-qm", "m"], check=True)
        self.assertRegex(gs.tree_sha(d), r"^[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
