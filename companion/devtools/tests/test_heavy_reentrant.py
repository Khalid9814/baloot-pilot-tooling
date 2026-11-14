"""Real flock/process regressions, using only temporary locks and fake loadgov data."""
import fcntl
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests import test_heavy as heavy_fixtures
from tests.heavy_tool_fixtures import verify_fixture


class HeavyReentrantTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="heavy-reentrant-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.script = heavy_fixtures.HeavyAsyncTests().isolated_script(temporary.name)
        worker = self.root / "devtools" / "heavy_run.py"
        worker.write_text(worker.read_text().replace("load = os.getloadavg()[0]", "load = 1.0"))
        verify_fixture(self.root)
        self.env = {**os.environ, "BALOOT_HEAVY_JOB_DIR": str(self.root / "jobs"),
                    "BALOOT_LOADGOV_LOG": str(self.root / "loadgov.log"),
                    "BALOOT_LOADHOLD": str(self.root / ".loadhold"), "BALOOT_QUALIFY": "0"}
        self.env.pop("HEAVY_SLOT_TOKEN", None)
        self.env.pop("BALOOT_HEAVY_RECEIPT", None)

    def wait_for(self, predicate, description, timeout=8):
        deadline = time.monotonic() + timeout
        while not predicate():
            self.assertLess(time.monotonic(), deadline, description)
            time.sleep(.02)

    def start(self, label, code, env=None):
        log = (self.root / (label + ".log")).open("w+")
        self.addCleanup(log.close)
        process = subprocess.Popen([str(self.script), "--qualify", sys.executable, "-B", "-c", code],
                                   env=env or self.env, stdout=log, stderr=log, start_new_session=True)
        def stop_fixture_group():
            # Each fixture has its own session; never signal another task's group.
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=3)
        self.addCleanup(stop_fixture_group)
        return process, log

    def wait_process(self, process, log, timeout=10):
        try:
            rc = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.fail("nested-heavy-slot-deadlock: fixture did not complete with both slots occupied")
        log.seek(0)
        output = log.read()
        return rc, output

    def hold_root(self, label="owner"):
        ready, release = self.root / (label + ".ready"), self.root / (label + ".release")
        code = ("import json,os,time\nfrom pathlib import Path\n"
                f"Path({str(ready)!r}).write_text(json.dumps({{'token':os.environ.get('HEAVY_SLOT_TOKEN'),"
                "'receipt':os.environ['BALOOT_HEAVY_RECEIPT']}))\n"
                f"while not Path({str(release)!r}).exists(): time.sleep(.02)\n")
        process, log = self.start(label, code)
        self.wait_for(ready.exists, "outer job was not admitted")
        return process, log, json.loads(ready.read_text()), release

    def hold_second_slot(self):
        file = (self.root / "lock-2.lock").open("a+")
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.addCleanup(file.close)
        return file

    def receipts(self):
        return [json.loads(path.read_text()) for path in (self.root / "jobs").glob("job-*/receipt.json")]

    def nested_code(self, label, inner="print('nested-completed')", barrier=None, scrub_token=False):
        code = "import os,subprocess,sys,time\nfrom pathlib import Path\n"
        if barrier:
            code += (f"Path({str(self.root / (label + '.ready'))!r}).touch()\n"
                     f"while not Path({str(barrier)!r}).exists(): time.sleep(.02)\n")
        code += "env=dict(os.environ)\n"
        if scrub_token:
            code += "env.pop('HEAVY_SLOT_TOKEN',None)\n"
        code += (f"r=subprocess.run([{str(self.script)!r},'--qualify',sys.executable,'-B','-c',{inner!r}],env=env)\n"
                 "raise SystemExit(r.returncode)\n")
        return code

    def test_nested_completes_while_outer_and_other_slot_are_held(self):
        self.hold_second_slot()
        process, log = self.start("nested", self.nested_code("nested"))
        rc, output = self.wait_process(process, log)
        self.assertEqual(rc, 0, output)
        self.assertIn("nested-completed", output)
        receipts = self.receipts()
        self.assertEqual(len(receipts), 2)
        nested = next(r for r in receipts if r["slot_ownership"]["mode"] == "inherited")
        outer = next(r for r in receipts if r["slot_ownership"]["mode"] == "acquired")
        self.assertEqual(nested["slot"], outer["slot"])
        self.assertEqual(nested["slot_ownership"]["parent_receipt"],
                         str(self.root / "jobs" / ("job-" + outer["job_id"]) / "receipt.json"))
        for receipt in receipts:
            self.assertEqual(receipt["validity"], "VALID")
            self.assertTrue(receipt["qualify"])
            self.assertTrue(receipt["process_tree"])
            self.assertIn("sha256", receipt["loadgov_log_range"])

    def test_two_outers_two_inners_known_bad_deadlock_and_independent_limit(self):
        barrier = self.root / "start-nested"
        first, first_log = self.start("first", self.nested_code("first", barrier=barrier))
        second, second_log = self.start("second", self.nested_code("second", barrier=barrier))
        self.wait_for(lambda: all((self.root / (name + ".ready")).exists() for name in ("first", "second")),
                      "both outer gates must hold their slots before starting either inner")
        marker = self.root / "independent.started"
        third, third_log = self.start("independent", f"from pathlib import Path; Path({str(marker)!r}).touch()")
        self.wait_for(lambda: any((self.root / "jobs").glob("job-*/slot-waiting")),
                      "independent third job must demonstrate real slot contention")
        self.assertFalse(marker.exists(), "a third independent root bypassed the limit")
        barrier.touch()
        for process, log in ((first, first_log), (second, second_log), (third, third_log)):
            rc, output = self.wait_process(process, log)
            self.assertEqual(rc, 0, output)
        receipts = self.receipts()
        roots = [r for r in receipts if r["slot_ownership"]["mode"] == "acquired"]
        nested = [r for r in receipts if r["slot_ownership"]["mode"] == "inherited"]
        self.assertEqual((len(roots), len(nested)), (3, 2))
        events = sorted([(r["start_utc"], 1) for r in roots] + [(r["end_utc"], -1) for r in roots])
        active = maximum = 0
        for _, delta in events:
            active += delta
            maximum = max(maximum, active)
        self.assertEqual(maximum, 2, "at most two independent root execution intervals may overlap")
        self.assertTrue(marker.exists())

    def test_forged_token_is_refused_even_when_slots_are_free(self):
        env = {**self.env, "HEAVY_SLOT_TOKEN": "forged-not-a-live-slot"}
        process, log = self.start("forged", "print('MUST-NOT-EXECUTE')", env)
        rc, output = self.wait_process(process, log)
        self.assertEqual(rc, 76, output)
        self.assertNotIn("MUST-NOT-EXECUTE", output)
        receipt = self.receipts()[0]
        self.assertFalse(receipt["evidence_eligible"])
        self.assertIsNone(receipt["child_exit_code"])

    def test_stale_token_after_parent_exit_is_refused(self):
        parent, log, info, release = self.hold_root()
        self.assertTrue(info["token"], "admitted roots must export their slot token")
        release.touch()
        self.assertEqual(self.wait_process(parent, log)[0], 0)
        process, output = self.start("stale", "print('MUST-NOT-EXECUTE')",
                                     {**self.env, "HEAVY_SLOT_TOKEN": info["token"]})
        rc, text = self.wait_process(process, output)
        self.assertEqual(rc, 76, text)
        self.assertNotIn("MUST-NOT-EXECUTE", text)

    def test_unrelated_process_with_live_token_waits_for_normal_acquisition(self):
        second_lock = self.hold_second_slot()
        parent, log, info, release = self.hold_root()
        self.assertTrue(info["token"], "admitted roots must export their slot token")
        marker = self.root / "unrelated.started"
        unrelated, unrelated_log = self.start("unrelated", f"from pathlib import Path; Path({str(marker)!r}).touch()",
                                               {**self.env, "HEAVY_SLOT_TOKEN": info["token"]})
        self.wait_for(lambda: any((self.root / "jobs").glob("job-*/slot-waiting")),
                      "an unrelated process carrying the real token must still wait")
        self.assertFalse(marker.exists())
        second_lock.close()
        rc, output = self.wait_process(unrelated, unrelated_log)
        self.assertEqual(rc, 0, output)
        receipt = next(r for r in self.receipts() if "unrelated.started" in " ".join(r["command"]))
        self.assertEqual(receipt["slot_ownership"]["mode"], "acquired")
        self.assertEqual(receipt["slot"], 2)
        release.touch()
        self.assertEqual(self.wait_process(parent, log)[0], 0)

    def test_foreign_machine_token_is_refused(self):
        parent, log, info, release = self.hold_root()
        self.assertTrue(info["token"], "admitted roots must export their slot token")
        path = self.root / "lock-1.lock"
        record = json.loads(path.read_text())
        record["hostname"] = "different-machine"
        path.write_text(json.dumps(record))
        process, output = self.start("foreign", "print('MUST-NOT-EXECUTE')",
                                     {**self.env, "HEAVY_SLOT_TOKEN": info["token"]})
        rc, text = self.wait_process(process, output)
        self.assertEqual(rc, 76, text)
        self.assertNotIn("MUST-NOT-EXECUTE", text)
        release.touch()
        self.assertEqual(self.wait_process(parent, log)[0], 0)

    def test_ancestry_recovers_slot_when_child_environment_omits_token(self):
        self.hold_second_slot()
        process, log = self.start("scrubbed", self.nested_code("scrubbed", scrub_token=True))
        self.assertEqual(self.wait_process(process, log)[0], 0)

    def test_nested_submit_and_wait_reuses_outer_slot(self):
        self.hold_second_slot()
        code = ("import subprocess,sys\n"
                f"r=subprocess.run([{str(self.script)!r},'submit',sys.executable,'-c',\"print('async-nested')\"],"
                "capture_output=True,text=True,check=True)\n"
                "job=r.stdout.split('job_id=',1)[1].splitlines()[0]\n"
                f"raise SystemExit(subprocess.run([{str(self.script)!r},'wait',job]).returncode)\n")
        process, log = self.start("async-nested", code)
        rc, output = self.wait_process(process, log)
        self.assertEqual(rc, 0, output)
        self.assertIn("async-nested", output)
        self.assertEqual(sorted(r["slot_ownership"]["mode"] for r in self.receipts()),
                         ["acquired", "inherited"])

    def test_async_nested_reference_keeps_slot_after_outer_exit(self):
        self.hold_second_slot()
        inner_ready, inner_release = self.root / "inner.ready", self.root / "inner.release"
        inner = ("import time\nfrom pathlib import Path\n"
                 f"Path({str(inner_ready)!r}).touch()\n"
                 f"while not Path({str(inner_release)!r}).exists(): time.sleep(.02)\n")
        code = ("import subprocess,sys\n"
                f"subprocess.run([{str(self.script)!r},'submit',sys.executable,'-c',{inner!r}],check=True)\n")
        outer, outer_log = self.start("outer-detach", code)
        self.assertEqual(self.wait_process(outer, outer_log)[0], 0)
        self.wait_for(inner_ready.exists, "nested async child did not start")
        marker = self.root / "after-outer.started"
        independent, log = self.start("after-outer", f"from pathlib import Path; Path({str(marker)!r}).touch()")
        self.wait_for(lambda: any((self.root / "jobs").glob("job-*/slot-waiting")),
                      "nested reference must retain the slot after the outer owner exits")
        self.assertFalse(marker.exists())
        inner_release.touch()
        self.assertEqual(self.wait_process(independent, log)[0], 0)
        self.wait_for(lambda: len([r for r in self.receipts() if r["end_utc"]]) == 3,
                      "detached nested receipt must complete")
        nested = next(r for r in self.receipts() if r["slot_ownership"]["mode"] == "inherited")
        self.assertEqual(nested["validity"], "VALID")

    def test_async_descendant_can_reenter_after_original_owner_exits(self):
        self.hold_second_slot()
        release = self.root / "enter-after-owner-exit"
        inner = ("import subprocess,sys,time\nfrom pathlib import Path\n"
                 f"while not Path({str(release)!r}).exists(): time.sleep(.02)\n"
                 f"raise SystemExit(subprocess.run([{str(self.script)!r},sys.executable,'-c',\"print('third-level')\"]).returncode)\n")
        code = ("import subprocess,sys\n"
                f"r=subprocess.run([{str(self.script)!r},'submit',sys.executable,'-c',{inner!r}],capture_output=True,text=True,check=True)\n"
                f"open({str(self.root / 'detached-job')!r},'w').write(r.stdout.split('job_id=',1)[1].splitlines()[0])\n")
        outer, log = self.start("handoff", code)
        self.assertEqual(self.wait_process(outer, log)[0], 0)
        release.touch()
        job = (self.root / "detached-job").read_text()
        waited = subprocess.run([str(self.script), "wait", job], env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(waited.returncode, 0, waited.stdout + waited.stderr)
        self.assertIn("third-level", waited.stdout)
        self.assertEqual(len(self.receipts()), 3)
        self.assertTrue(all(r["validity"] == "VALID" for r in self.receipts()))

    def test_reused_identity_and_unlocked_metadata_never_authorize_inheritance(self):
        parent, log, info, release = self.hold_root()
        self.assertTrue(info["token"])
        path = self.root / "lock-1.lock"
        original = json.loads(path.read_text())
        variants = [{"holder_start_ticks": original["holder_start_ticks"] + 1},
                    {"holder_session": original["holder_session"] + 1},
                    {"holder_fd": 0}, {"boot_id": "another-boot"},
                    {"machine_id": "another-machine-id"}]
        for index, changed in enumerate(variants):
            with self.subTest(changed=changed):
                path.write_text(json.dumps({**original, **changed}))
                process, output = self.start(f"tamper-{index}", "print('MUST-NOT-EXECUTE')",
                                             {**self.env, "HEAVY_SLOT_TOKEN": info["token"]})
                rc, text = self.wait_process(process, output)
                self.assertEqual(rc, 76, text)
                self.assertNotIn("MUST-NOT-EXECUTE", text)
        path.write_text(json.dumps(original))
        release.touch()
        self.assertEqual(self.wait_process(parent, log)[0], 0)
        # A record naming a live PID with the correct start/session still needs
        # a real flock on that exact fd; metadata and liveness alone are insufficient.
        with path.open("r+") as unlocked:
            fields = Path(f"/proc/{os.getpid()}/stat").read_text().rpartition(")")[2].split()
            original.update(holder_pid=os.getpid(), holder_fd=unlocked.fileno(),
                            holder_session=os.getsid(0), holder_start_ticks=int(fields[19]))
            path.write_text(json.dumps(original))
            process, output = self.start("unlocked", "print('MUST-NOT-EXECUTE')",
                                         {**self.env, "HEAVY_SLOT_TOKEN": info["token"]})
            rc, text = self.wait_process(process, output)
            self.assertEqual(rc, 76, text)
            self.assertNotIn("MUST-NOT-EXECUTE", text)

    def test_nested_run_still_records_stop_windows_and_is_not_valid(self):
        self.hold_second_slot()
        inner = ("import json,os,time\n"
                 "receipt=json.load(open(os.environ['BALOOT_HEAVY_RECEIPT']))\n"
                 "parent=receipt['slot_ownership']['parent_receipt']\n"
                 "deadline=time.monotonic()+5\n"
                 "while os.getpid() not in [r['pid'] for r in json.load(open(parent))['process_tree']]:\n"
                 " assert time.monotonic()<deadline, 'parent did not observe nested command'\n"
                 " time.sleep(.01)\n"
                 "stamp=time.strftime('%FT%TZ',time.gmtime())\n"
                 "with open(os.environ['BALOOT_LOADGOV_LOG'],'a') as f:\n"
                 " f.write(stamp+f' STOP load=21.0 roots=[{os.getpid()}] pids=1 :: nested-fixture\\n')\n"
                 " f.write(stamp+' RESUME 1 pids (load=13.0)\\n')\n")
        process, log = self.start("suspended", self.nested_code("suspended", inner))
        rc, output = self.wait_process(process, log)
        self.assertEqual(rc, 75, output)
        receipts = self.receipts()
        self.assertEqual(len(receipts), 2)
        for receipt in receipts:
            self.assertEqual(receipt["validity"], "INVALID_SUSPENDED")
            self.assertFalse(receipt["evidence_eligible"])
            self.assertTrue(receipt["suspended_intervals"])
            self.assertTrue(receipt["loadgov_intervals"])


if __name__ == "__main__":
    unittest.main()


class HeavySlotCountTests(unittest.TestCase):
    def test_slot_count_default_pinned_and_invalid(self):
        import heavy_slots
        with tempfile.TemporaryDirectory() as tmp:
            setting = Path(tmp) / ".heavy-slots"
            self.assertEqual(heavy_slots.slot_count(setting), 2)
            setting.write_text("1\n")
            self.assertEqual(heavy_slots.slot_count(setting), 1)
            for bad in ("0", "3", "", "two", "1 2"):
                setting.write_text(bad)
                with self.assertRaises(heavy_slots.SlotRefused):
                    heavy_slots.slot_count(setting)
