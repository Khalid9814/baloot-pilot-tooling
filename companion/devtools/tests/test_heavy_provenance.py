import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import heavy_run
from tests import test_heavy
from tests.heavy_tool_fixtures import verify_fixture


class HeavyProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.script = test_heavy.HeavyAsyncTests().isolated_script(self.temporary.name)
        self.env = {**os.environ, "BALOOT_HEAVY_JOB_DIR": str(self.root / "jobs"),
                    "BALOOT_LOADGOV_LOG": str(self.root / "loadgov.log"),
                    "BALOOT_LOADHOLD": str(self.root / ".loadhold"), "BALOOT_QUALIFY": "0"}

    def run_command(self, code, prefix=()):
        return subprocess.run([str(self.script), *prefix, "python3", "-c", code],
                              env=self.env, capture_output=True, text=True, timeout=20)

    def receipts(self):
        return [json.loads(path.read_text()) for path in (self.root / "jobs").glob("job-*/receipt.json")]

    def stop_code(self, raw=0, root="os.getpid()", resume=True):
        observed = ("import json,os,time\n"
                    "deadline=time.monotonic()+5\n"
                    "while os.getpid() not in [r['pid'] for r in json.load(open(os.environ['BALOOT_HEAVY_RECEIPT']))['process_tree']]:\n"
                    " assert time.monotonic()<deadline, 'fixture process was never observed'\n"
                    " time.sleep(.01)\n")
        return (observed + "import os,time; "
                "p=os.environ['BALOOT_LOADGOV_LOG']; "
                "stamp=lambda:time.strftime('%FT%TZ',time.gmtime()); "
                f"open(p,'a').write(stamp()+f' STOP load=21.0 roots=[{{{root}}}] pids=1 :: fixture\\n'); "
                + ("open(p,'a').write(stamp()+' RESUME 1 pids (load=13.0)\\n'); " if resume else "")
                + f"print('raw-child-output'); raise SystemExit({raw})")

    def test_child_zero_and_failure_both_return_distinct_suspension_exit(self):
        for raw in (0, 7):
            with self.subTest(raw=raw):
                result = self.run_command(self.stop_code(raw))
                self.assertEqual(result.returncode, 75, result.stderr)
                self.assertIn("INVALID_SUSPENDED", result.stderr)
                self.assertIn("RERUN_REQUIRED", result.stderr)
                self.assertIn("raw-child-output", result.stdout)
        receipts = self.receipts()
        self.assertEqual(len(receipts), 2, "reruns must preserve both attempt receipts")
        self.assertEqual({receipt["child_exit_code"] for receipt in receipts}, {0, 7})
        for receipt in receipts:
            self.assertFalse(receipt["evidence_eligible"])
            self.assertTrue(receipt["suspended"])
            self.assertEqual(receipt["exit_code"], 75)
            self.assertTrue(receipt["rerun_required"])
            self.assertLessEqual(receipt["start_utc"], receipt["end_utc"])
            self.assertIsInstance(receipt["load1_start"], float)
            self.assertIsInstance(receipt["load1_end"], float)
            self.assertTrue(receipt["process_tree"])

    def test_worker_alone_returns_suspension_code_and_ineligible_receipt(self):
        job = self.root / "jobs" / "job-direct"
        job.mkdir(parents=True)
        result = subprocess.run(["python3", str(self.root / "devtools" / "heavy_run.py"),
                                 str(job), "1", "python3", "-c", self.stop_code()],
                                env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 75, result.stderr)
        receipt = self.receipts()[0]
        self.assertFalse(receipt["evidence_eligible"])
        self.assertEqual(receipt["child_exit_code"], 0)

    def test_reserved_child_exits_are_never_suspension_or_unknown(self):
        for raw in (75, 76):
            result = self.run_command(f"raise SystemExit({raw})")
            self.assertEqual(result.returncode, 77, result.stderr)
        for receipt in self.receipts():
            self.assertEqual(receipt["validity"], "VALID")
            self.assertEqual(receipt["state"], "failed")
            self.assertIn(receipt["raw_exit_code"], (75, 76))

    def test_async_wait_propagates_invalid_receipt_and_raw_log(self):
        result = self.run_command(self.stop_code(7), ("submit",))
        self.assertEqual(result.returncode, 0, result.stderr)
        job_id = result.stdout.split("job_id=", 1)[1].splitlines()[0]
        waited = subprocess.run([str(self.script), "wait", job_id], env=self.env,
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(waited.returncode, 75, waited.stdout + waited.stderr)
        self.assertIn("state=INVALID_SUSPENDED", waited.stdout)
        self.assertIn("raw_exit=7", waited.stdout)
        self.assertIn("raw-child-output", waited.stdout)
        status = subprocess.run([str(self.script), "status", job_id], env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertIn("state=INVALID_SUSPENDED", status.stdout)
        self.assertIn("exit_code=75", status.stdout)
        self.assertIn("receipt=", status.stdout)

    def test_unrelated_stop_and_old_stop_preserve_raw_exit(self):
        sibling = subprocess.Popen(["sleep", "20"])
        try:
            # Establish an observation before the STOP's whole-second timestamp.
            # Stamp the same clock sample that satisfies the boundary wait.
            code = self.stop_code(7, str(sibling.pid))
            boundary = ("seen=next(r['first_seen'] for r in "
                        "json.load(open(os.environ['BALOOT_HEAVY_RECEIPT']))['process_tree'] "
                        "if r['pid']==os.getpid());\n"
                        "while int(stop_time := time.time()) <= seen:\n time.sleep(.01)\n")
            code = code.replace("stamp=lambda:time.strftime('%FT%TZ',time.gmtime())",
                                boundary + "stamp=lambda:time.strftime('%FT%TZ',time.gmtime(stop_time))")
            result = self.run_command(code)
            self.assertEqual(result.returncode, 7, result.stderr)
            self.assertEqual(self.receipts()[0]["validity"], "VALID")
        finally:
            sibling.terminate()
            sibling.wait(timeout=5)
        (self.root / "loadgov.log").write_text(
            "1970-01-01T00:00:00Z start HIGH=20.0 LOW=14.0 dry=False\n"
            "1970-01-01T00:00:01Z STOP load=21.0 roots=[99] pids=1 :: old\n"
            "1970-01-01T00:00:02Z RESUME 1 pids (load=13.0)\n")
        result = self.run_command("print('ordinary-pass')")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_missing_and_malformed_log_fail_closed_with_child_exit_preserved(self):
        for raw, content in [(0, None), (7, "broken log\n")]:
            path = self.root / "loadgov.log"
            if content is None:
                path.unlink()
            else:
                path.write_text(content)
            result = self.run_command(f"raise SystemExit({raw})")
            self.assertEqual(result.returncode, 76, result.stderr)
            self.assertIn("INVALID_UNKNOWN", result.stderr)
        for receipt in self.receipts():
            self.assertFalse(receipt["evidence_eligible"])
            self.assertEqual(receipt["validity"], "INVALID_UNKNOWN")
            self.assertIn(receipt["child_exit_code"], (0, 7))

    def test_descendant_and_unclosed_stop_are_invalid(self):
        nested = self.stop_code(0, resume=False)
        code = f"import subprocess; subprocess.run(['python3','-c',{nested!r}],check=True)"
        result = self.run_command(code)
        self.assertEqual(result.returncode, 75, result.stderr)
        receipt = self.receipts()[0]
        self.assertNotEqual(receipt["suspended_intervals"][0]["roots"][0]["pid"], receipt["child_pid"])
        self.assertIsNone(receipt["suspended_intervals"][0]["resume_utc"])

    def test_qualification_flag_and_env_reach_sync_and_submit_workers(self):
        # This stub only probes Bash option/env forwarding; headroom is tested below.
        (self.root / "devtools" / "heavy_run.py").write_text(
            "import json,os,sys\nfrom pathlib import Path\nfrom heavy_receipts import utc, tool_snapshot\n"
            "p=Path(sys.argv[1])/'receipt.json'\n"
            "v,_=tool_snapshot()\n"
            "p.write_text(json.dumps({'tool_versions':{'start':v,'end':v},'tool_versions_stable':True,'qualify':os.environ.get('BALOOT_QUALIFY'), 'end_utc':utc(),"
            "'validity':'VALID','state':'succeeded','exit_code':0,'child_exit_code':0,'evidence_eligible':True}))\n"
            "if sys.argv[2]=='async':\n"
            " (p.parent/'exit-code').write_text('0\\n')\n"
            " (p.parent/'state').write_text('succeeded\\n')\n")
        verify_fixture(self.root)
        for prefix in [("--qualify", "--"), ("--qualify", "submit", "--"),
                       ("submit", "--qualify", "--")]:
            result = self.run_command("pass", prefix)
            self.assertEqual(result.returncode, 0, result.stderr)
            if "submit" in prefix:
                job = result.stdout.split("job_id=", 1)[1].splitlines()[0]
                waited = subprocess.run([str(self.script), "wait", job], env=self.env,
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(waited.returncode, 0, waited.stdout)
        self.env["BALOOT_QUALIFY"] = "1"
        self.assertEqual(self.run_command("pass").returncode, 0)
        self.assertEqual(len(self.receipts()), 4)
        self.assertTrue(all(receipt["qualify"] == "1" for receipt in self.receipts()))

    def test_signal_exit_keeps_raw_signal_and_shell_exit(self):
        result = self.run_command("import os,signal; os.kill(os.getpid(),signal.SIGTERM)")
        self.assertEqual(result.returncode, 143, result.stderr)
        self.assertEqual(self.receipts()[0]["child_exit_code"], -15)

    def test_log_removed_during_child_is_unknown(self):
        result = self.run_command("import os; os.unlink(os.environ['BALOOT_LOADGOV_LOG'])")
        self.assertEqual(result.returncode, 76, result.stderr)
        self.assertEqual(self.receipts()[0]["child_exit_code"], 0)

    def test_worker_crash_or_missing_receipt_is_unknown_never_child_failure(self):
        worker = self.root / "devtools" / "heavy_run.py"
        for payload in ({"validity": "INVALID_UNKNOWN", "end_utc": None}, None):
            code = "import json,sys\nfrom pathlib import Path\n"
            if payload is not None:
                code += f"(Path(sys.argv[1])/'receipt.json').write_text({json.dumps(payload)!r})\n"
            worker.write_text(code + "raise SystemExit(1)\n")
            result = self.run_command("pass")
            self.assertEqual(result.returncode, 76, result.stderr)
        for receipt in self.receipts():
            self.assertEqual(receipt["validity"], "INVALID_UNKNOWN")
            self.assertFalse(receipt["evidence_eligible"])
            self.assertTrue(receipt["end_utc"])


class QualificationTests(unittest.TestCase):
    def test_exact_load_boundary_waits_then_admits(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch("heavy_run.load1", side_effect=[14.0, 13.99]), \
                    mock.patch("heavy_run.time.sleep") as sleep:
                self.assertTrue(heavy_run.wait_for_headroom(Path(directory) / ".loadhold"))
                sleep.assert_called_once()

    def test_hold_blocks_even_low_load_and_is_rechecked(self):
        with tempfile.TemporaryDirectory() as directory:
            hold = Path(directory) / ".loadhold"
            hold.touch()
            with mock.patch("heavy_run.load1", return_value=1), \
                    mock.patch("heavy_run.time.sleep", side_effect=lambda _: hold.unlink()) as sleep:
                self.assertTrue(heavy_run.wait_for_headroom(hold))
                sleep.assert_called_once()

    def test_wait_has_a_fixed_bound(self):
        with mock.patch("heavy_run.load1", return_value=20), \
                mock.patch("heavy_run.time.monotonic", side_effect=[0, 0, 0, 1200]), \
                mock.patch("heavy_run.time.sleep") as sleep:
            self.assertFalse(heavy_run.wait_for_headroom(Path("/nonexistent-heavy-hold")))
            sleep.assert_called_once_with(2)

    def test_late_low_load_does_not_extend_deadline(self):
        with mock.patch("heavy_run.load1", return_value=13) as load, \
                mock.patch("heavy_run.time.monotonic", side_effect=[0, 1201]):
            self.assertFalse(heavy_run.wait_for_headroom(Path("/nonexistent-heavy-hold")))
            load.assert_not_called()

    def test_timeout_never_starts_child_and_writes_unknown_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            with mock.patch.dict(os.environ, {"BALOOT_QUALIFY": "1"}), \
                    mock.patch("heavy_run.wait_for_headroom", return_value=False), \
                    mock.patch("heavy_run.subprocess.Popen", side_effect=RuntimeError("unexpected child launch")) as spawn, \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(heavy_run.execute(path, 1, ["must-not-start"]), 76)
            spawn.assert_not_called()
            receipt = json.loads((path / "receipt.json").read_text())
            self.assertEqual(receipt["validity"], "INVALID_UNKNOWN")
            self.assertIsNone(receipt["child_exit_code"])
            self.assertTrue(receipt["qualify"])

    def test_invalid_pressure_and_unreadable_hold_fail_closed(self):
        with mock.patch("heavy_run.os.getloadavg", return_value=(float("nan"), 0, 0)):
            with self.assertRaises(ValueError):
                heavy_run.wait_for_headroom(Path("/nonexistent-heavy-hold"))
        with mock.patch("heavy_run.load1", return_value=1), \
                mock.patch.object(Path, "stat", side_effect=PermissionError("hold unreadable")):
            with self.assertRaises(PermissionError):
                heavy_run.wait_for_headroom(Path("/nonexistent-heavy-hold"))


if __name__ == "__main__":
    unittest.main()
