#!/usr/bin/env python3
"""Tests for DAILY-POLISH F2: sup/main-known-auto.py (exact failing names from a main baseline) and sup/main-known-only.py reading
the manual + auto registries. Run: python3 -m unittest sup/tests/test_main_known.py"""
import importlib.util, os, subprocess, sys, tempfile, unittest

SUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
_s = importlib.util.spec_from_file_location("mka", os.path.join(SUP, "main-known-auto.py")); mka = importlib.util.module_from_spec(_s); _s.loader.exec_module(mka)
SHA = "a3440cd3ea83447996e19a4bb644ebdf0b58f87b"

LOG = """✔ a passing node test that must never be listed (1.2ms)
✖ all runner lanes use a disposable worktree and leave the checkout byte-identical (32308.463651ms)
✖ failing tests:
✖ packages/rule-engine/test/rul001-give-three.test.mjs (465.860086ms)
not ok 3 - parent-only SIGTERM promptly kills a hung lane process group
not ok 4 - skipped thing # SKIP not relevant
ok 5 - passing tap test
 FAIL  apps/api/src/game/turn.spec.ts > turn order > rejects a stale stateVersion action
 \x1b[31m×\x1b[39m rejects a duplicate bot drain claim 15ms
FAIL commit-trailers: configured identity must be Baloot Autopilot (Codex) with the owner-approved email
FAIL 12s npm run lint
not ok 9 - a name with a | pipe cannot be stored
"""


class Extract(unittest.TestCase):
    def test_exact_names_only(self):
        self.assertEqual(mka.names(LOG.splitlines(True)), sorted([
            "all runner lanes use a disposable worktree and leave the checkout byte-identical",
            "packages/rule-engine/test/rul001-give-three.test.mjs",
            "parent-only SIGTERM promptly kills a hung lane process group",
            "skipped thing",
            "apps/api/src/game/turn.spec.ts > turn order > rejects a stale stateVersion action",
            "rejects a duplicate bot drain claim",
        ]))

    def test_writes_registry_format_and_replaces(self):
        with tempfile.TemporaryDirectory() as d:
            lg, out = os.path.join(d, "gate.log"), os.path.join(d, "main-known-failures.auto.txt")
            open(lg, "w").write(LOG)
            self.assertEqual(mka.main([SHA, out, lg, os.path.join(d, "missing.log")]), 0)
            rows = [l for l in open(out).read().splitlines() if not l.startswith("#")]
            self.assertIn("rejects a duplicate bot drain claim | MAIN-BASELINE | a3440cd3ea83", rows)
            self.assertTrue(all(r.count("|") == 2 and r.endswith(" | MAIN-BASELINE | a3440cd3ea83") for r in rows))
            open(lg, "w").write("ok 1 - all fixed\n")
            mka.main([SHA, out, lg])
            self.assertEqual([l for l in open(out).read().splitlines() if not l.startswith("#")], [])

    def test_bad_sha_refused(self):
        self.assertEqual(mka.main(["nothex", "/tmp/x", "/tmp/y"]), 2)


class KnownOnly(unittest.TestCase):
    def run_only(self, full_log, manual, auto=None):
        with tempfile.TemporaryDirectory() as d:
            fl, ev, reg = os.path.join(d, "gate-full.log"), os.path.join(d, "evidence.md"), os.path.join(d, "main-known-failures.txt")
            open(fl, "w").write(full_log)
            open(ev, "w").write(f"# Local CI gate summary: 30 passed, 1 failed\nFull log (read only the section you need): {fl}\n")
            open(reg, "w").write(manual)
            if auto is not None:
                open(os.path.join(d, "main-known-failures.auto.txt"), "w").write(auto)
            return subprocess.run([sys.executable, os.path.join(SUP, "main-known-only.py"), ev, reg]).returncode

    FAIL = "✖ all runner lanes use a disposable worktree and leave the checkout byte-identical (32308.4ms)\n"
    AUTO = "# auto\nall runner lanes use a disposable worktree and leave the checkout byte-identical | MAIN-BASELINE | a3440cd3ea83\n"

    def test_auto_registry_counts(self):
        self.assertEqual(self.run_only(self.FAIL, "# manual only header\n", self.AUTO), 0)

    def test_without_auto_file_unchanged_behaviour(self):
        self.assertEqual(self.run_only(self.FAIL, "# manual only header\n"), 1)

    def test_manual_still_works(self):
        self.assertEqual(self.run_only(self.FAIL, self.AUTO.replace("MAIN-BASELINE", "FIX-X")), 0)

    def test_other_failure_not_covered_by_auto(self):
        self.assertEqual(self.run_only(self.FAIL + "✖ a different failing test that main does not have (1.0ms)\n", "# m\n", self.AUTO), 1)


if __name__ == "__main__":
    unittest.main()
