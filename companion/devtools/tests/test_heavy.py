import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from tests.heavy_tool_fixtures import verify_fixture


HEAVY = Path(__file__).resolve().parents[2] / "heavy.sh"


class HeavyAsyncTests(unittest.TestCase):
    def isolated_script(self, directory: str) -> Path:
        source = HEAVY.read_text(encoding="utf-8")
        default_lock_prefix = 'LOCK_PREFIX="/tmp/baloot-heavy-"'
        self.assertIn(default_lock_prefix, source, "default usage must retain the shared two-slot locks")
        isolated_prefix = str(Path(directory) / "lock-")
        script = Path(directory) / "heavy.sh"
        script.write_text(source.replace(default_lock_prefix, f'LOCK_PREFIX="{isolated_prefix}"', 1), encoding="utf-8")
        script.chmod(0o755)
        worker_dir = Path(directory) / "devtools"
        worker_dir.mkdir()
        for helper in (HEAVY.parent / "devtools").glob("heavy_*.py"):
            shutil.copy2(helper, worker_dir / helper.name)
        (Path(directory) / "loadgov.log").write_text(
            "1970-01-01T00:00:00Z start HIGH=20.0 LOW=14.0 dry=False\n", encoding="utf-8")
        verify_fixture(Path(directory))
        return script

    def test_existing_synchronous_usage_still_runs_under_a_slot(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [str(self.isolated_script(directory)), "python3", "-c", "print('sync-output')"],
                env={**os.environ, "BALOOT_HEAVY_JOB_DIR": str(Path(directory) / "jobs")},
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("sync-output", result.stdout)

    def test_wait_returns_async_command_exit_code_and_log(self):
        with tempfile.TemporaryDirectory() as directory:
            env = os.environ.copy()
            env["BALOOT_HEAVY_JOB_DIR"] = directory
            script = self.isolated_script(directory)
            lock_paths = [Path(directory) / "lock-1.lock", Path(directory) / "lock-2.lock"]
            holder_code = (
                "import fcntl,sys,time; "
                "files=[open(path,'a') for path in sys.argv[1:]]; "
                "[fcntl.flock(file, fcntl.LOCK_EX) for file in files]; "
                "print('locks-held', flush=True); time.sleep(60)"
            )
            holder = subprocess.Popen(
                ["python3", "-c", holder_code, *map(str, lock_paths)],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            try:
                self.assertEqual(holder.stdout.readline().strip(), "locks-held")
                submitted = subprocess.run(
                    [str(script), "submit", "python3", "-c", "import sys; print('async-output'); sys.exit(7)"],
                    env=env,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    check=False,
                )
                self.assertEqual(submitted.returncode, 0, submitted.stdout)
                match = re.search(r"job_id=([A-Za-z0-9._-]+)", submitted.stdout)
                self.assertIsNotNone(match, submitted.stdout)
                job_id = match.group(1)
                job = Path(directory) / f"job-{job_id}"
                deadline = time.monotonic() + 5
                while not (job / "slot-waiting").exists():
                    if (job / "state").read_text().strip() != "queued" or time.monotonic() >= deadline:
                        break
                    time.sleep(.01)
                self.assertTrue((job / "slot-waiting").exists(),
                                "worker must demonstrate slot contention before asserting queued")
                status = subprocess.run(
                    [str(script), "status", job_id],
                    env=env,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    check=False,
                )
                self.assertEqual(status.returncode, 0, status.stdout)
                self.assertIn("state=queued", status.stdout)
                self.assertIn("exit_code=pending", status.stdout)
                self.assertIn("command=python3", status.stdout)
            finally:
                holder.terminate()
                holder.wait(timeout=5)
                if holder.stdout is not None:
                    holder.stdout.close()

            waited = subprocess.run(
                [str(script), "wait", job_id],
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=False,
            )
            self.assertEqual(waited.returncode, 7, waited.stdout)
            self.assertIn("exit_code=7", waited.stdout)
            self.assertIn("async-output", waited.stdout)

    def test_wait_marks_a_dead_worker_lost_instead_of_waiting_forever(self):
        with tempfile.TemporaryDirectory() as directory:
            env = os.environ.copy()
            env["BALOOT_HEAVY_JOB_DIR"] = directory
            job = Path(directory) / "job-dead-worker"
            job.mkdir()
            (job / "state").write_text("queued\n", encoding="utf-8")
            (job / "command").write_text("python3 -c pass\n", encoding="utf-8")
            (job / "pid").write_text("not-a-pid\n", encoding="utf-8")
            result = subprocess.run(
                [str(HEAVY), "wait", "dead-worker"],
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=False,
            )
            self.assertEqual(result.returncode, 125, result.stdout)
            self.assertIn("state=lost", result.stdout)
            self.assertIn("exit_code=125", result.stdout)


if __name__ == "__main__":
    unittest.main()
