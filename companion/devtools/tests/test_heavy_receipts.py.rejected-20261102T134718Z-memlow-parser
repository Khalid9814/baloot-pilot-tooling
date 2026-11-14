import json
import contextlib
import io
import os
import runpy
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from heavy_receipts import Ancestry, Journal, completion_exit, episodes, suspension_summary


HEADER = "1970-01-01T00:00:00Z start HIGH=20.0 LOW=14.0 dry=False\n"
STOP = "1970-01-01T00:16:41Z STOP load=21.0 roots=[30] pids=1 :: test\n"
RESUME = "1970-01-01T00:16:43Z RESUME 1 pids (load=13.0)\n"
MEM_HEADER = "1970-01-01T00:00:00Z start HIGH=12.0 LOW=8.0 MEM_LOW=1.0 dry=False\n"
MEM_STOP = STOP.replace("load=21.0", "load=21.0 mem=0.8GB")


class GovernorFormatTests(unittest.TestCase):
    def test_start_with_mem_low_preserves_dry_flag(self):
        for dry in (False, True):
            with self.subTest(dry=dry):
                header = MEM_HEADER.replace("dry=False", f"dry={dry}")
                events = episodes((header + STOP + RESUME).encode())
                self.assertEqual(len(events), 1)
                self.assertIs(events[0]["dry"], dry)

    def test_hold_with_memory_parses(self):
        holds = ("1970-01-01T00:00:01Z HOLD on load=13.0 mem=0.8GB\n"
                 "1970-01-01T00:00:02Z HOLD off load=7.0 mem=1.2GB\n")
        self.assertEqual(episodes((HEADER + holds).encode()), [])

    def test_non_finite_mem_low_is_rejected(self):
        for value in ("nan", "inf", "-inf", "Infinity", "1e309", "9" * 400):
            with self.subTest(value=value), self.assertRaises(ValueError):
                episodes(MEM_HEADER.replace("MEM_LOW=1.0", f"MEM_LOW={value}").encode())

    def test_legacy_formats_parse(self):
        holds = ("1970-01-01T00:00:01Z HOLD on load=21.0\n"
                 "1970-01-01T00:00:02Z HOLD off load=13.0\n")
        for dry in (False, True):
            for reason in ("load=13.0", "max-stop-reached", "sigterm"):
                with self.subTest(dry=dry, reason=reason):
                    header = HEADER.replace("dry=False", f"dry={dry}")
                    resume = RESUME.replace("load=13.0", reason)
                    events = episodes((header + holds + STOP + resume).encode())
                    self.assertEqual(len(events), 1)
                    self.assertIs(events[0]["dry"], dry)
                    self.assertEqual(events[0]["root_pids"], [30])
                    self.assertEqual(events[0]["resume_at"] - events[0]["stop_at"], 2)

    def test_truly_unknown_record_raises(self):
        with self.assertRaisesRegex(ValueError, "unsupported governor record"):
            episodes((HEADER + "1970-01-01T00:00:01Z UNKNOWN load=13.0\n").encode())

    def test_stop_with_memory_and_resume_aliases_parse(self):
        stop = MEM_STOP.replace("[30] pids=1 :: test", "[30, 40] pids=3 :: cmd-a; cmd-b")
        for reason in ("calm", "max-stop"):
            with self.subTest(reason=reason):
                resume = RESUME.replace("RESUME 1", "RESUME 3").replace("load=13.0", reason)
                events = episodes((HEADER + stop + resume).encode())
                self.assertEqual(len(events), 1)
                self.assertEqual(events[0]["root_pids"], [30, 40])
                self.assertEqual(events[0]["pids"], 3)
                self.assertEqual(events[0]["stop_event"], stop.rstrip())
                self.assertEqual(events[0]["resume_event"], resume.rstrip())
                self.assertEqual(events[0]["resume_at"] - events[0]["stop_at"], 2)

    def test_resume_aliases_with_legacy_stop_parse(self):
        for reason in ("calm", "max-stop"):
            with self.subTest(reason=reason):
                events = episodes((HEADER + STOP + RESUME.replace("load=13.0", reason)).encode())
                self.assertEqual(events[0]["resume_at"], 1003)

    def test_optional_memory_fields_accept_finite_floats(self):
        for value in ("0", "1.25", ".5", "-0.5", "+1.0", "1e-3"):
            with self.subTest(value=value):
                header = MEM_HEADER.replace("MEM_LOW=1.0", f"MEM_LOW={value}")
                hold = f"1970-01-01T00:00:01Z HOLD on load=13.0 mem={value}GB\n"
                stop = MEM_STOP.replace("mem=0.8GB", f"mem={value}GB")
                self.assertEqual(len(episodes((header + hold + stop + RESUME).encode())), 1)

    def test_non_finite_or_malformed_hold_and_stop_memory_is_rejected(self):
        for value in ("nan", "inf", "-inf", "Infinity", "1e309", "9" * 400, "bad", "1.2.3"):
            for record in (f"1970-01-01T00:00:01Z HOLD on load=13.0 mem={value}GB\n",
                           MEM_STOP.replace("mem=0.8GB", f"mem={value}GB") + RESUME):
                with self.subTest(value=value, record=record), self.assertRaises(ValueError):
                    episodes((HEADER + record).encode())

    def test_memory_format_keeps_existing_validation(self):
        resume = RESUME.replace("load=13.0", "calm")
        variants = [resume, MEM_STOP + MEM_STOP,
                    MEM_STOP + resume.replace("RESUME 1", "RESUME 2"),
                    MEM_STOP + resume.replace("00:16:43", "00:16:40"),
                    MEM_STOP + resume.replace("calm", "unknown-reason"),
                    MEM_STOP + MEM_HEADER.replace("00:00:00", "00:16:42"),
                    MEM_STOP.replace("[30]", "[]") + resume,
                    MEM_STOP.replace("[30]", "[true]") + resume,
                    MEM_STOP.replace("[30]", "[0]") + resume,
                    MEM_STOP.replace("[30]", "[-30]") + resume,
                    MEM_STOP.replace("[30]", "[30, 30]") + resume,
                    MEM_STOP.replace("[30]", "[30, 40]") + resume,
                    MEM_STOP.replace("load=21.0", "load=" + "9" * 400) + resume,
                    "1970-01-01T00:00:01Z HOLD on load=" + "9" * 400 + " mem=1.0GB\n",
                    MEM_HEADER.replace("HIGH=12.0", "HIGH=" + "9" * 400)]
        for record in variants:
            with self.subTest(record=record), self.assertRaises(ValueError):
                episodes((MEM_HEADER + record).encode())

    def test_extra_or_misplaced_tokens_are_rejected(self):
        variants = [MEM_HEADER.replace("MEM_LOW=1.0", "MEM_LOW=1.0 MEM_LOW=2.0"),
                    MEM_HEADER.replace("dry=False", "dry=False extra=1"),
                    MEM_HEADER.replace("MEM_LOW=1.0", "MEM_LOW=bad"),
                    "1970-01-01T00:00:01Z HOLD on load=13.0 mem=1.0GB extra=1\n",
                    "1970-01-01T00:00:01Z HOLD on load=13.0 mem=1.0\n",
                    "1970-01-01T00:00:01Z HOLD on mem=1.0GB load=13.0\n",
                    MEM_STOP.replace("mem=0.8GB", "mem=0.8GB mem=1.0GB") + RESUME,
                    MEM_STOP.replace("mem=0.8GB roots=[30]", "roots=[30] mem=0.8GB") + RESUME,
                    MEM_STOP.replace("mem=0.8GB", "mem=0.8GB extra=1") + RESUME]
        for record in variants:
            with self.subTest(record=record), self.assertRaises(ValueError):
                episodes((HEADER + record).encode())


class ReceiptTests(unittest.TestCase):
    def tracker(self):
        tracker = Ancestry(10, boot_time=0, ticks_per_second=100)
        table = {1: (0, 1), 10: (1, 100), 20: (10, 200), 30: (20, 300), 90: (1, 400)}
        tracker.observe(table, 999.5)
        tracker.observe(table, 1001.5)
        return tracker

    def assess(self, content, start=1000.5, end=1004, tracker=None, header=HEADER):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "loadgov.log"
            path.write_text(header)
            journal = Journal(path)
            path.write_text(header + content)
            return journal.finish(start, end, tracker or self.tracker())

    def test_overlapping_descendant_stop_is_invalid(self):
        result = self.assess(STOP + RESUME)
        self.assertEqual(result["validity"], "INVALID_SUSPENDED")
        self.assertTrue(result["suspended"])
        self.assertEqual(len(result["suspended_intervals"]), 1)
        interval = result["suspended_intervals"][0]
        self.assertEqual(interval["roots"][0]["relation"], "tree")
        self.assertIn("RESUME", interval["resume_event"])
        self.assertEqual(result["loadgov_log_range"]["first_event_line"], 2)

    def test_memory_guard_format_has_identical_suspension_windows(self):
        for start, end in ((999, 1000), (1000.5, 1004), (1002, 1004),
                           (1003.5, 1003.6), (1004, 1005)):
            for root in (1, 30, 90, 99):
                stop = STOP.replace("[30]", f"[{root}]")
                old = self.assess(stop + RESUME, start, end)
                for reason in ("calm", "max-stop"):
                    with self.subTest(start=start, end=end, root=root, reason=reason):
                        content = (stop.replace("load=21.0", "load=21.0 mem=0.8GB")
                                   + RESUME.replace("load=13.0", reason))
                        new = self.assess(content, start, end, header=MEM_HEADER)
                        for key in ("validity", "suspended", "provenance_errors"):
                            self.assertEqual(new[key], old[key], key)
                        for key in ("suspended_intervals", "loadgov_intervals"):
                            self.assertEqual(len(new[key]), len(old[key]), key)
                            for new_event, old_event in zip(new[key], old[key]):
                                for field in ("stop_at", "resume_at", "root_pids", "pids", "dry", "roots"):
                                    self.assertEqual(new_event[field], old_event[field], field)

    def test_memory_guard_dry_run_and_open_stop_keep_existing_judgement(self):
        for dry in (False, True):
            for resume in ("", RESUME):
                with self.subTest(dry=dry, resumed=bool(resume)):
                    old_header = HEADER.replace("dry=False", f"dry={dry}")
                    new_header = MEM_HEADER.replace("dry=False", f"dry={dry}")
                    old = self.assess(STOP + resume, header=old_header)
                    new = self.assess(MEM_STOP + resume, header=new_header)
                    self.assertEqual(new["validity"], old["validity"])
                    self.assertEqual(new["validity"], "VALID" if dry else "INVALID_SUSPENDED")
                    self.assertEqual(new["suspended"], old["suspended"])
                    self.assertEqual(len(new["loadgov_intervals"]), 1)
                    self.assertEqual(new["loadgov_intervals"][0]["resume_at"],
                                     old["loadgov_intervals"][0]["resume_at"])

    def test_non_overlapping_stop_is_valid(self):
        for start, end in [(999, 1000), (1004, 1005)]:
            with self.subTest(start=start):
                result = self.assess(STOP + RESUME, start, end)
                self.assertEqual(result["validity"], "VALID")
                self.assertFalse(result["suspended"])
                self.assertEqual(result["loadgov_intervals"], [])

    def test_unrelated_stop_is_valid_and_retains_events(self):
        result = self.assess(STOP.replace("[30]", "[90]") + RESUME)
        self.assertEqual(result["validity"], "VALID")
        self.assertFalse(result["suspended"])
        self.assertEqual(result["suspended_intervals"], [])
        self.assertEqual(result["loadgov_intervals"][0]["roots"][0]["relation"], "unrelated")

    def test_ancestor_stop_and_open_stop_are_invalid(self):
        result = self.assess(STOP.replace("[30]", "[1]"))
        self.assertEqual(result["validity"], "INVALID_SUSPENDED")
        self.assertIsNone(result["suspended_intervals"][0]["resume_utc"])
        self.assertEqual(result["suspended_intervals"][0]["roots"][0]["relation"], "ancestor")

    def test_stop_before_window_resume_inside_is_included(self):
        result = self.assess(STOP + RESUME, start=1002, end=1004)
        self.assertEqual(result["validity"], "INVALID_SUSPENDED")

    def test_second_precision_resume_boundary_is_conservative(self):
        self.assertEqual(self.assess(STOP + RESUME, 1003.5, 1003.6)["validity"],
                         "INVALID_SUSPENDED")

    def test_unknown_root_and_reused_pid_fail_closed(self):
        result = self.assess(STOP.replace("[30]", "[99]") + RESUME)
        self.assertEqual(result["validity"], "INVALID_UNKNOWN")
        tracker = self.tracker()
        tracker.observe({10: (1, 100), 30: (10, 100400)}, 1004.5)
        result = self.assess(STOP.replace("[30]", "[30, 99]").replace("pids=1", "pids=2")
                             + RESUME.replace("RESUME 1", "RESUME 2"), tracker=tracker)
        self.assertEqual(result["validity"], "INVALID_SUSPENDED")
        reused = Ancestry(10, boot_time=0, ticks_per_second=100)
        reused.observe({10: (1, 100), 30: (10, 100400)}, 1004.5)
        self.assertEqual(self.assess(STOP + RESUME, tracker=reused)["validity"], "INVALID_UNKNOWN")
        newly_unrelated = Ancestry(10, boot_time=0, ticks_per_second=100)
        newly_unrelated.observe({10: (1, 100), 30: (1, 100150)}, 1001.6)
        self.assertEqual(self.assess(STOP + RESUME, tracker=newly_unrelated)["validity"],
                         "INVALID_UNKNOWN", "a reused unrelated PID first seen after STOP proves no old ancestry")

    def test_reparented_descendant_stays_in_tree(self):
        tracker = self.tracker()
        tracker.observe({10: (1, 100), 30: (1, 300), 40: (30, 350)}, 1002.5)
        self.assertEqual(self.assess(STOP.replace("[30]", "[40]") + RESUME, tracker=tracker)["validity"],
                         "INVALID_SUSPENDED")

    def test_dry_run_does_not_claim_a_signal(self):
        result = self.assess("1970-01-01T00:16:40Z start HIGH=20.0 LOW=14.0 dry=True\n"
                             + STOP + RESUME)
        self.assertEqual(result["validity"], "VALID")

    def test_bad_log_never_becomes_valid(self):
        variants = ["garbage\n", STOP.rstrip(), STOP.replace("[30]", "[true]"),
                    STOP.replace("load=21.0", "load=nan"), RESUME,
                    STOP + STOP, STOP + RESUME.replace("RESUME 1", "RESUME 2"),
                    STOP + RESUME.replace("00:16:43", "00:16:40"),
                    "1970-01-01T00:16:41Z UNKNOWN\n", "\n",
                    STOP + RESUME.replace("load=13.0", "unknown-reason"),
                    STOP.replace("21.0", "9" * 400)]
        for content in variants:
            with self.subTest(content=content):
                self.assertEqual(self.assess(content)["validity"], "INVALID_UNKNOWN")

    def test_missing_observer_snapshot_cannot_claim_coverage(self):
        with self.assertRaises(ValueError):
            self.tracker().observe({90: (1, 400)}, 1002)

    def test_worker_crash_cannot_erase_already_recorded_suspension(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "receipt.json"
            path.write_text(json.dumps({"suspended": True, "suspended_intervals": [{}],
                                        "child_exit_code": 7}))
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(completion_exit(directory, 1), 75)
            receipt = json.loads(path.read_text())
            self.assertEqual(receipt["validity"], "INVALID_SUSPENDED")
            self.assertEqual(receipt["child_exit_code"], 7)
            self.assertFalse(receipt["evidence_eligible"])

    def test_missing_empty_truncated_replaced_or_rewritten_log_is_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "loadgov.log"
            self.assertEqual(Journal(path).finish(1000, 1004, self.tracker())["validity"],
                             "INVALID_UNKNOWN")
            path.write_text(HEADER)
            journal = Journal(path)
            path.unlink()
            self.assertEqual(journal.finish(1000, 1004, self.tracker())["validity"], "INVALID_UNKNOWN")
            for mode in ["empty", "truncate", "replace", "rewrite"]:
                path.write_text(HEADER)
                journal = Journal(path)
                if mode == "replace":
                    path.rename(path.with_suffix(".old"))
                    path.write_text(HEADER)
                else:
                    path.write_text({"empty": "", "truncate": HEADER[:-2],
                                     "rewrite": HEADER.replace("20.0", "21.0")}[mode])
                self.assertEqual(journal.finish(1000, 1004, self.tracker())["validity"],
                                 "INVALID_UNKNOWN", mode)

    def test_summary_counts_only_recent_completed_invalid_suspensions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index, (validity, ended) in enumerate([
                ("INVALID_SUSPENDED", "1970-01-02T00:00:01Z"),
                ("INVALID_SUSPENDED", "1970-01-01T23:59:59Z"),
                ("INVALID_SUSPENDED", "1970-01-03T00:00:01Z"),
                ("VALID", "1970-01-02T00:00:01Z"),
                ("INVALID_UNKNOWN", "1970-01-02T00:00:01Z"),
            ]):
                job = root / f"job-{index}"
                job.mkdir()
                (job / "receipt.json").write_text(json.dumps({"validity": validity, "end_utc": ended}))
            bad = root / "job-bad"
            bad.mkdir()
            (bad / "receipt.json").write_text("{")
            report = suspension_summary(root, now=172800)
            self.assertIn("INVALID_SUSPENDED last24h=1", report)
            self.assertIn("unreadable_receipts=1", report)

    def test_supervise_prints_count_after_p0_header(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as directory:
            job = Path(directory) / "job-invalid"
            job.mkdir()
            from heavy_receipts import utc
            (job / "receipt.json").write_text(json.dumps({
                "validity": "INVALID_SUSPENDED", "end_utc": utc()}))
            output = io.StringIO()
            with mock.patch.dict(os.environ, {"BALOOT_HEAVY_JOB_DIR": directory}), \
                    mock.patch.dict(sys.modules, {
                        "conductor": types.SimpleNamespace(supervise_report=lambda: print("report")),
                        "common": types.SimpleNamespace(ClosedError=RuntimeError)}), \
                    mock.patch.object(sys, "path", [str(root), *sys.path]), \
                    contextlib.redirect_stdout(output):
                runpy.run_path(str(root / "supervise.py"), run_name="__main__")
            lines = output.getvalue().splitlines()
            self.assertTrue(lines[0].startswith("P0-AGENTS:"))
            self.assertIn("INVALID_SUSPENDED last24h=1", lines[1])


if __name__ == "__main__":
    unittest.main()
