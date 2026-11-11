#!/usr/bin/env python3
"""Tests for DAILY-POLISH F3 sup/verifier-slice-check.py. Run: python3 -m unittest sup/tests/test_verifier_slice.py"""
import importlib.util, os, subprocess, sys, tempfile, unittest

SUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
_s = importlib.util.spec_from_file_location("vsc", os.path.join(SUP, "verifier-slice-check.py")); vsc = importlib.util.module_from_spec(_s); _s.loader.exec_module(vsc)

GOOD = ("REQUIRED PROPERTIES: classification is closed-world: an explicit allowlist of node kinds; everything else fails closed.\n"
        "  A generated negative test enumerates every excluded node kind and must reject each one.\n")


def pk(expected, props=GOOD, extra=""):
    return f"# PRIORITY TASK — x\nTASK_CODE: X-1\nEXPECTED_FILES: {expected}\n{props}SAFETY_CHECK: only EXPECTED_FILES\n{extra}"


class Paths(unittest.TestCase):
    def test_each_verifier_path_family_is_detected(self):
        for p in ("scripts/verify-platform-v2-architecture.mjs", "scripts/move-identity/syntax.mjs", "tools/shared-ast-verifier/core.ts",
                  "scripts/ci/Verifier-targets.json"):
            self.assertEqual(vsc.judge(pk(p, props=""))[0], 1, p)

    def test_non_verifier_packet_passes_without_properties(self):
        self.assertEqual(vsc.judge(pk("apps/api/src/db/prisma.service.ts, scripts/file-size-budget.baseline.json", props=""))[0], 0)

    def test_paths_outside_expected_files_do_not_count(self):
        self.assertEqual(vsc.judge(pk("apps/mobile/lib/a.dart", props="", extra="VERIFICATION: node --test scripts/verify-x.test.mjs\n"))[0], 0)

    def test_multiline_expected_files(self):
        t = "TASK_CODE: Y\nEXPECTED_FILES:\n- apps/api/src/a.ts\n- scripts/verify-y.mjs\nSAFETY_CHECK: x\n"
        self.assertEqual(vsc.judge(t)[0], 1)


class Properties(unittest.TestCase):
    def test_both_properties_pass(self):
        self.assertEqual(vsc.judge(pk("scripts/verify-a.mjs"))[0], 0)

    def test_underscore_key_spelling(self):
        self.assertEqual(vsc.judge(pk("scripts/verify-a.mjs", props=GOOD.replace("REQUIRED PROPERTIES", "REQUIRED_PROPERTIES")))[0], 0)

    def test_allowlist_without_fail_closed_refused(self):
        r = vsc.judge(pk("scripts/verify-a.mjs", props="REQUIRED PROPERTIES: an explicit allowlist of kinds; exhaustive negative tests per kind.\n"))
        self.assertEqual(r[0], 1); self.assertIn("closed-world", r[1])

    def test_fail_closed_without_allowlist_refused(self):
        r = vsc.judge(pk("scripts/verify-a.mjs", props="REQUIRED PROPERTIES: fail closed; generated negative tests.\n"))
        self.assertEqual(r[0], 1)

    def test_missing_generated_negative_test_refused(self):
        r = vsc.judge(pk("scripts/verify-a.mjs", props="REQUIRED PROPERTIES: one closed allowlist; anything else is rejected; one bypass test per family.\n"))
        self.assertEqual(r[0], 1); self.assertIn("generated or exhaustive negative test", r[1])

    def test_properties_elsewhere_do_not_count(self):
        r = vsc.judge(pk("scripts/verify-a.mjs", props="", extra=GOOD.replace("REQUIRED PROPERTIES", "MANDATORY TESTS")))
        self.assertEqual(r[0], 1)

    def test_section_stops_at_next_key(self):
        props = "REQUIRED PROPERTIES: an explicit allowlist; everything else fails closed.\nVERIFICATION: exhaustive negative test run\n"
        self.assertEqual(vsc.judge(pk("scripts/verify-a.mjs", props=props))[0], 1)


class RefactorOnlyExemption(unittest.TestCase):
    LINE = "VERIFIER-SCOPE: refactor-only (behaviour-preserving; no classification or acceptance logic added or changed)\n"

    def test_exact_line_exempts_and_says_so(self):
        rc, why = vsc.judge(pk("scripts/verify-platform-v2-architecture.mjs, new files under scripts/platform-v2-architecture/", props="", extra=self.LINE))
        self.assertEqual(rc, 0); self.assertTrue(why.startswith("EXEMPT"))

    def test_line_before_expected_files_also_counts_and_ends_that_section(self):
        t = "TASK_CODE: Z\n" + self.LINE + "EXPECTED_FILES: scripts/verify-draft-pr-workflows.test.mjs\nSAFETY_CHECK: x\n"
        self.assertEqual(vsc.judge(t)[0], 0)

    def test_partial_or_paraphrased_line_does_not_exempt(self):
        for bad in ("VERIFIER-SCOPE: refactor-only\n", "VERIFIER-SCOPE: refactor (behaviour-preserving)\n",
                    "NOTE: VERIFIER-SCOPE: refactor-only (behaviour-preserving; no classification or acceptance logic added or changed)\n",
                    self.LINE.replace("behaviour", "behavior")):
            self.assertEqual(vsc.judge(pk("scripts/verify-a.mjs", props="", extra=bad))[0], 1, bad)

    def test_non_verifier_packet_unaffected(self):
        self.assertEqual(vsc.judge(pk("apps/api/src/a.ts", props="", extra=self.LINE)), (0, "not a verifier slice"))


class Cli(unittest.TestCase):
    def test_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "p.md"); open(f, "w").write(pk("scripts/verify-a.mjs", props=""))
            self.assertEqual(subprocess.run([sys.executable, os.path.join(SUP, "verifier-slice-check.py"), f], capture_output=True).returncode, 1)
            self.assertEqual(subprocess.run([sys.executable, os.path.join(SUP, "verifier-slice-check.py"), os.path.join(d, "none")], capture_output=True).returncode, 2)


if __name__ == "__main__":
    unittest.main()
