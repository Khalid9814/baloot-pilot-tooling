"""Regressions for lifecycle ordering and remote publication admission."""

import os
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEASE = ROOT / "sup" / "lease-publish.py"
LIFECYCLE = ROOT / "sup" / "pr_lifecycle.py"


class PublicationFenceLifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / "baloot-state"
        self.state.mkdir()
        (self.root / "sup").symlink_to(ROOT / "sup", target_is_directory=True)
        self.env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", BALOOT_STATE=str(self.state))
        self.snapshot = None
        self.holder = None

    def wait_for(self, path):
        deadline = time.monotonic() + 5
        while not path.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(path.exists(), f"{path.name} did not appear")

    def stop(self, pr):
        return subprocess.Popen(
            [sys.executable, "-B", str(LIFECYCLE), str(self.state), str(pr), "stop"],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def test_fenced_mutation_serializes_same_pr_stop_only(self):
        ready = self.root / "ready"
        release = self.root / "release"
        script = "\n".join(
            [
                "import sys, time",
                "from pathlib import Path",
                "from publication_fence import mutate",
                "ready, release = map(Path, sys.argv[2:])",
                "def action():",
                "    ready.touch()",
                "    while not release.exists():",
                "        time.sleep(.02)",
                "mutate(sys.argv[1], 7310, 'head', lambda: 'head', action)",
            ]
        )
        env = dict(self.env, PYTHONPATH=str(ROOT / "sup"))
        mutation = subprocess.Popen(
            [sys.executable, "-B", "-c", script, str(self.state), str(ready), str(release)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(lambda: mutation.poll() is None and mutation.kill())
        self.wait_for(ready)
        same = self.stop(7310)
        other = self.stop(7311)
        self.addCleanup(lambda: same.poll() is None and same.communicate(timeout=5))
        self.addCleanup(release.touch)
        _, other_error = other.communicate(timeout=3)
        self.assertEqual(other.returncode, 0, other_error.decode())
        time.sleep(0.1)
        self.assertIsNone(same.poll(), "same-PR stop must wait for fenced mutation")
        release.touch()
        _, mutation_error = mutation.communicate(timeout=5)
        self.assertEqual(mutation.returncode, 0, mutation_error.decode())
        _, same_error = same.communicate(timeout=5)
        self.assertEqual(same.returncode, 0, same_error.decode())

    def install_remote_shims(self, first_lookup_delay):
        bindir = self.root / "bin"
        bindir.mkdir(exist_ok=True)
        ssh = bindir / "ssh"
        ssh.write_text(
            "#!/bin/sh\n"
            "for arg do\n"
            "    last=$arg\n"
            "done\n"
            "exec env -u CLAIM_TOKEN sh -c \"$last\"\n"
        )
        ssh.chmod(0o755)
        gh = bindir / "gh"
        count = self.root / "lookup-count"
        gh.write_text(
            "#!/bin/sh\n"
            f"if [ ! -e '{count}' ]; then\n"
            f"    touch '{count}'\n"
            f"    sleep {first_lookup_delay}\n"
            "fi\n"
            "printf '%s\\n' '{\"state\":\"open\",\"head\":{\"sha\":\"abc\"}}'\n"
        )
        gh.chmod(0o755)
        return dict(self.env, PATH=str(bindir) + os.pathsep + os.environ["PATH"])

    def run_remote(self, budget, env, marker):
        claim = self.state / "claimlock-7312"
        claim.mkdir()
        generation = "a" * 32
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        sys.path.insert(0, str(ROOT / "sup"))
        import psutil
        import claim_snapshot
        import decision_inventory

        (claim / "holder").write_text(f"khalidWorks {os.getpid()}\n")
        (claim / "generation").write_text(generation + "\n")
        (claim / "purpose").write_text("repair\n")
        created = psutil.Process(os.getpid()).create_time()
        (claim / "identity.json").write_text(json.dumps(
            dict(pid=os.getpid(), boot=boot, created=created)
        ))
        decision_inventory.publish_current(self.state)
        self.holder = dict(
            host="khalidWorks", pid=os.getpid(), boot_id=boot,
            start_time=created, claim_generation=generation,
        )
        self.snapshot = claim_snapshot.acquire(self.state, 7312, self.holder)
        env = dict(env, CLAIM_TOKEN=self.snapshot["token"])
        return subprocess.run(
            [
                sys.executable,
                "-B",
                str(LEASE),
                "--budget-seconds",
                str(budget),
                "--state",
                str(self.state),
                "--pr",
                "7312",
                "--host",
                "khalidWorks",
                "--pid",
                str(os.getpid()),
                "--generation",
                generation,
                "--lease-token",
                "--expected-head",
                "abc",
                "--ssh",
                "timeout 60 ssh -o ConnectTimeout=10 host",
                "--",
                "/bin/sh",
                "-c",
                f"touch {marker}",
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=budget + 8,
        )

    def test_twenty_second_lookup_fits_shared_budget_and_exhaustion_refuses(self):
        marker = self.root / "published"
        result = self.run_remote(180, self.install_remote_shims(20), marker)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(marker.exists())
        import claim_snapshot

        claim_snapshot.release(self.state, 7312, self.holder, self.snapshot["token"])
        (self.state / "claimlock-7312").rename(self.state / "claimlock-7312-finished")
        marker.unlink()
        (self.root / "lookup-count").unlink()
        exhausted = self.run_remote(3, self.install_remote_shims(20), marker)
        self.assertNotEqual(exhausted.returncode, 0)
        self.assertFalse(marker.exists(), "publisher must not start after admission budget expires")


if __name__ == "__main__":
    unittest.main()
