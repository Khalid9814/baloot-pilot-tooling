#!/usr/bin/env python3
"""Tests for sup/health_invariants.py (owner DAILY-POLISH F1 b/c/d and F5). Run: python3 -m unittest sup/tests/test_health_invariants.py"""
import os, subprocess, sys, tempfile, time, types, unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import health_invariants as h  # noqa: E402

from sup.tests.host_deps_fixture import healthy
ALL = healthy()


class Deps(unittest.TestCase):
    def test_equal_sets_are_clean(self):
        self.assertEqual(h.deps_alerts(ALL, ALL, 60), {})

    def test_difference_is_crit_and_names_tool(self):
        a = h.deps_alerts(ALL, ALL.replace("flutter present", "flutter missing"), 60)
        self.assertEqual(a["host-deps"][0], "CRIT")
        self.assertIn("flutter kW=present sknana=missing", a["host-deps"][1])

    def test_tool_absent_from_one_list_is_a_difference(self):
        a = h.deps_alerts(ALL, ALL.replace("socat present\n", ""), 60)
        self.assertIn("socat kW=present sknana=unknown", a["host-deps"][1])

    def test_missing_on_both_is_crit(self):
        both = ALL.replace("strace present", "strace missing")
        self.assertEqual(h.deps_alerts(both, both, 60)["host-deps"][0], "CRIT")

    def test_missing_remote_file_warns(self):
        self.assertEqual(h.deps_alerts(ALL, "", None)["host-deps"][0], "WARN")

    def test_stale_remote_warns(self):
        self.assertEqual(h.deps_alerts(ALL, ALL, 3 * 3600)["host-deps"][0], "WARN")

    def test_unreadable_local_is_crit(self):
        self.assertEqual(h.deps_alerts("", ALL, 60)["host-deps"][0], "CRIT")

    def test_real_script_output_parses(self):
        out = subprocess.run(["bash", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "host-deps.sh")], capture_output=True, text=True).stdout
        self.assertEqual(set(h.parse_deps(out)), h.expected_deps())


class Lessons(unittest.TestCase):
    def test_numeric_only_and_short_are_flagged(self):
        txt = "HEADER\n1. A long enough lesson text that certainly exceeds forty chars. (2026-11-01)\n2. 212 (2026-11-10)\n3. too short (2026-11-10)\n4.\n"
        self.assertEqual([n for n, _ in h.bad_lessons(txt)], [2, 3, 4])

    def test_continuation_and_inner_numbered_list(self):
        txt = ("5. Short head line\n   continued with enough words to pass the forty character floor.\n"
               "    1. an inner numbered list item that is not a new lesson\n6. Another lesson that is long enough to pass the floor. (2026-11-11)\n")
        self.assertEqual(h.bad_lessons(txt), [])

    def test_live_file_is_clean(self):
        # Inspect the candidate bytes under a private stable reader/writer lock.
        # The source checkout is read-only and does not carry runtime lock files.
        import shutil
        with tempfile.TemporaryDirectory() as tmp:
            rules=Path(tmp)/'rules'
            shutil.copytree(Path(h.A)/'rules',rules)
            (rules/'standing-lessons.md.lock').touch()
            self.assertEqual(h.lessons_alerts(rules/'standing-lessons.md'), {})

    def test_busy_lock_with_pending_journal_is_warn_not_crit(self):
        import shutil
        with tempfile.TemporaryDirectory() as tmp:
            rules=Path(tmp)/'rules'
            shutil.copytree(Path(h.A)/'rules',rules)
            lock_path=rules/'standing-lessons.md.lock'
            lock_path.touch()
            (rules/'.standing-lessons.pending').write_text('pending')
            code = '\n'.join((
                'import fcntl',
                'import sys',
                'import time',
                'lock = open(sys.argv[1], "rb")',
                'fcntl.flock(lock, fcntl.LOCK_EX)',
                'print("locked", flush=True)',
                'time.sleep(30)',
            ))
            holder=subprocess.Popen(
                [sys.executable, '-c', code, str(lock_path)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                self.assertEqual(holder.stdout.readline().strip(), 'locked')
                alerts=h.lessons_alerts(rules/'standing-lessons.md')
                self.assertEqual(alerts['lessons-index-shadow'][0], 'WARN')
                self.assertNotIn('lessons-journal-recovery', alerts)
            finally:
                holder.terminate()
                holder.wait(timeout=5)
                holder.stdout.close()
                holder.stderr.close()

    def test_unreadable_is_crit(self):
        self.assertEqual(h.lessons_alerts("/nonexistent/lessons.md")["lessons-text"][0], "CRIT")


class Ledger(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(h.ledger_alerts(lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="ok", stderr="")), {})

    def test_failure_is_crit(self):
        r = h.ledger_alerts(lambda *a, **k: types.SimpleNamespace(returncode=1, stdout="", stderr="chain broken at 7"))
        self.assertEqual(r["ledger-chain"][0], "CRIT")
        self.assertIn("chain broken at 7", r["ledger-chain"][1])

    def test_crash_is_crit(self):
        def boom(*a, **k):
            raise OSError("x")
        self.assertEqual(h.ledger_alerts(boom)["ledger-chain"][0], "CRIT")


class Results(unittest.TestCase):
    def test_individual_ack_warns_only_for_current_unread_reports(self):
        with tempfile.TemporaryDirectory() as d:
            old, marker, new = (os.path.join(d, n) for n in ("a-result.md", "seen", "b-result.md"))
            for p, t in ((old, 1000), (marker, 2000), (new, 3000)):
                open(p, "w").close(); os.utime(p, (t, t))
            open(os.path.join(d, "c-last.md"), "w").close()   # not a result file
            from health_parts import submitted_reports as reports
            reports.initialize(d,d)
            old_report=reports.submit(d,d,"old","a-result.md","run-1")
            new_report=reports.submit(d,d,"new","b-result.md","run-1")
            ticket=reports.read_report(d,d,old_report["id"],lambda raw:None)
            reports.acknowledge(d,d,old_report["id"],ticket["read_token"])
            r = h.results_alerts(d, marker)
            self.assertEqual(r["unread-results"][0], "WARN")
            self.assertIn("1 agent result", r["unread-results"][1])
            self.assertIn("b-result.md", r["unread-results"][1])
            ticket=reports.read_report(d,d,new_report["id"],lambda raw:None)
            reports.acknowledge(d,d,new_report["id"],ticket["read_token"])
            os.utime(marker, (time.time() + 10, time.time() + 10))
            self.assertEqual(h.results_alerts(d, marker), {})

    def test_explicit_submission_warns_without_a_legacy_marker(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "x-result.md"), "w").close()
            from health_parts import submitted_reports as reports
            reports.initialize(d,d);reports.submit(d,d,"x","x-result.md","run-1")
            self.assertIn("unread-results", h.results_alerts(d, os.path.join(d, "nope")))


if __name__ == "__main__":
    unittest.main()
