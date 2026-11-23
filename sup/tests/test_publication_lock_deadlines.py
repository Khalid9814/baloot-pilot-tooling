"""Subprocess regressions for publication custody and its shared deadline."""

import fcntl, importlib.util, json, os, shlex, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import psutil

ROOT = Path(__file__).resolve().parents[2]
LEASE = ROOT / "sup" / "lease-publish.py"
CLAIM = ROOT / "sup" / "claim.sh"
PRODUCTION_SSH = "timeout 60 ssh -i /fixture/key -p 2222 -o BatchMode=yes -o ConnectTimeout=10 khalid@192.168.100.100"


class PublicationLockDeadlines(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / "baloot-state"
        self.state.mkdir()
        (self.root / "sup").symlink_to(ROOT / "sup", target_is_directory=True)
        self.env = dict(
            os.environ,
            PYTHONDONTWRITEBYTECODE="1",
            BALOOT_STATE=str(self.state),
            BALOOT_HOST="khalidWorks",
            BALOOT2_SHADOW="0",
        )

    def run_claim(self, pr, pid=None):
        return subprocess.run(
            ["bash", str(CLAIM), "claim", str(pr), "khalidWorks", str(pid or os.getpid())],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=10,
        )

    def seed_claim(self, pr):
        lock = self.state / f"claimlock-{pr}"
        lock.mkdir()
        (lock / "holder").write_text(f"khalidWorks {os.getpid()}\n")
        (lock / "generation").write_text("fixture\n")
        (lock / "purpose").write_text("repair\n")

    def lease(self, pr, command, *extra, budget=5, ssh=None):
        self.seed_claim(pr)
        args = [
            sys.executable,
            "-B",
            str(LEASE),
            "--budget-seconds",
            str(budget),
            "--state",
            str(self.state),
            "--pr",
            str(pr),
            "--host",
            "khalidWorks",
            "--pid",
            str(os.getpid()),
            "--generation",
            "fixture",
        ]
        if ssh:
            args += ["--ssh", ssh]
        return subprocess.run(
            [*args, *extra, "--", *command], env=self.env, capture_output=True, text=True, timeout=budget + 10
        )

    def start_publisher(self, pr, ready, release):
        self.seed_claim(pr)
        return subprocess.Popen(
            [sys.executable, "-B", str(LEASE), "--budget-seconds", "15", "--state", str(self.state),
             "--pr", str(pr), "--host", "khalidWorks", "--pid", str(os.getpid()), "--generation", "fixture",
             "--", "/bin/sh", "-c", f"touch {ready}; while [ ! -e {release} ]; do sleep .02; done"],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )

    def wait_for(self, path, message, timeout=5):
        deadline = time.monotonic() + timeout
        while not path.exists() and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertTrue(path.exists(), message)

    def test_remote_hold_uses_remote_python3_interpreter(self):
        spec = importlib.util.spec_from_file_location("lease_publish_test", LEASE)
        module = importlib.util.module_from_spec(spec)
        with patch("sys.path", [str(ROOT / "sup"), *sys.path]):
            spec.loader.exec_module(module)
        child = MagicMock(pid=12345, returncode=0)
        child.poll.return_value = 0
        server = MagicMock()
        server.stdout.readline.return_value = "LEASE-GRANTED\n"
        server.poll.side_effect = [None, 0]
        server.returncode = 0
        server.wait.return_value = 0
        args = SimpleNamespace(
            command=["true"], state=str(self.state), pr=7124, host="khalidWorks",
            pid=os.getpid(), generation="fixture", ssh="ssh host", expected_head=None, result_head=None,
        )
        with patch.object(module, "publisher", return_value=child), patch.object(
            module, "identity", return_value={"pid": 12345}
        ), patch.object(module.subprocess, "Popen", return_value=server) as popen, patch.object(
            module.select, "select", return_value=([server.stdout], [], [])
        ):
            module.remote(args, time.monotonic() + 10)
        hold_command = shlex.split(popen.call_args.args[0][-1])
        self.assertEqual(hold_command[0], "python3")
        self.assertNotEqual(hold_command[0], sys.executable)

    def start_stop(self, pr):
        return subprocess.Popen(
            [sys.executable, "-B", str(ROOT / "sup" / "pr_lifecycle.py"), str(self.state), str(pr), "stop"],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )

    def test_same_pr_stop_waits_until_publication_settles(self):
        ready, release = self.root / "same-ready", self.root / "same-release"
        publisher = self.start_publisher(7120, ready, release)
        self.addCleanup(lambda: publisher.poll() is None and publisher.kill())
        self.wait_for(self.state / "publication-7120.json", "publication reservation did not appear")
        self.wait_for(ready, "publisher did not start after GO")
        stopped = self.start_stop(7120)
        try:
            time.sleep(.1)
            self.assertIsNone(stopped.poll(), "same-PR stop must wait for publication custody")
            release.touch()
            _, error = publisher.communicate(timeout=8)
            _, stop_error = stopped.communicate(timeout=8)
            self.assertEqual(publisher.returncode, 0, error)
            self.assertEqual(stopped.returncode, 0, stop_error.decode())
        finally:
            release.touch()
            if stopped.poll() is None:
                stopped.communicate(timeout=8)

    def test_different_pr_stop_proceeds_during_publication(self):
        ready, release = self.root / "other-ready", self.root / "other-release"
        publisher = self.start_publisher(7121, ready, release)
        self.addCleanup(lambda: publisher.poll() is None and publisher.kill())
        self.wait_for(ready, "publisher did not start after GO")
        stopped = self.start_stop(7122)
        try:
            _, stop_error = stopped.communicate(timeout=3)
            self.assertEqual(stopped.returncode, 0, stop_error.decode())
            self.assertIsNone(publisher.poll(), "different-PR stop must not wait for active publication")
        finally:
            release.touch()
            publisher.communicate(timeout=8)

    def test_lock_order_has_no_deadlock_when_publisher_waits_for_global_mutex(self):
        ready, release = self.root / "order-ready", self.root / "order-release"
        global_lock = (self.state / ".claimlock.mutex").open("a")
        fcntl.flock(global_lock, fcntl.LOCK_EX)
        publisher = self.start_publisher(7123, ready, release)
        stopped = None
        try:
            lock_path = self.state / ".pr-lifecycle-7123.mutex"
            self.wait_for(lock_path, "publisher did not create its PR lifecycle lock")
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                probe = lock_path.open("a")
                try:
                    try:
                        fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        break
                    else:
                        fcntl.flock(probe, fcntl.LOCK_UN)
                finally:
                    probe.close()
                time.sleep(.02)
            else:
                self.fail("publisher did not hold its PR lock before waiting for the global mutex")
            stopped = self.start_stop(7123)
            time.sleep(.1)
            self.assertIsNone(stopped.poll(), "same-PR stop must queue behind publisher")
            fcntl.flock(global_lock, fcntl.LOCK_UN)
            global_lock.close()
            global_lock = None
            self.wait_for(ready, "publisher deadlocked instead of proceeding")
            release.touch()
            _, error = publisher.communicate(timeout=8)
            _, stop_error = stopped.communicate(timeout=8)
            self.assertEqual(publisher.returncode, 0, error)
            self.assertEqual(stopped.returncode, 0, stop_error.decode())
        finally:
            release.touch()
            try:
                if global_lock is not None:
                    fcntl.flock(global_lock, fcntl.LOCK_UN)
                    global_lock.close()
            except OSError:
                pass
            if publisher.poll() is None:
                publisher.communicate(timeout=8)
            if stopped is not None and stopped.poll() is None:
                stopped.communicate(timeout=8)

    def test_second_pr_claims_while_first_pr_publishes(self):
        self.seed_claim(7101)
        ready = self.root / "ready"
        release = self.root / "release"
        first = subprocess.Popen(
            [
                sys.executable,
                "-B",
                str(LEASE),
                "--budget-seconds",
                "15",
                "--state",
                str(self.state),
                "--pr",
                "7101",
                "--host",
                "khalidWorks",
                "--pid",
                str(os.getpid()),
                "--generation",
                "fixture",
                "--",
                "/bin/sh",
                "-c",
                f"touch {ready}; while [ ! -e {release} ]; do sleep .02; done",
            ],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(lambda: first.poll() is None and first.kill())
        limit = time.monotonic() + 8
        while not (self.state / "publication-7101.json").exists() and time.monotonic() < limit:
            time.sleep(0.02)
        self.assertTrue((self.state / "publication-7101.json").exists(), "publication reservation did not appear")
        second = self.run_claim(7102)
        self.assertEqual(second.returncode, 0, second.stderr)
        while not ready.exists() and time.monotonic() < limit:
            time.sleep(0.02)
        self.assertTrue(ready.exists(), "publisher did not start after GO")
        release.touch()
        out, err = first.communicate(timeout=10)
        self.assertEqual(first.returncode, 0, err)

    def test_second_publication_refuses_live_same_pr_custody(self):
        self.seed_claim(7110)
        release = self.root / "release-same-pr"
        first = subprocess.Popen(
            [
                sys.executable,
                "-B",
                str(LEASE),
                "--budget-seconds",
                "15",
                "--state",
                str(self.state),
                "--pr",
                "7110",
                "--host",
                "khalidWorks",
                "--pid",
                str(os.getpid()),
                "--generation",
                "fixture",
                "--",
                "/bin/sh",
                "-c",
                f"while [ ! -e {release} ]; do sleep .02; done",
            ],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(lambda: first.poll() is None and first.kill())
        path = self.state / "publication-7110.json"
        limit = time.monotonic() + 8
        while not path.exists() and time.monotonic() < limit:
            time.sleep(0.02)
        self.assertTrue(path.exists(), "publication reservation did not appear")
        before = path.read_bytes()
        second = subprocess.run(
            [
                sys.executable,
                "-B",
                str(LEASE),
                "--budget-seconds",
                "5",
                "--state",
                str(self.state),
                "--pr",
                "7110",
                "--host",
                "khalidWorks",
                "--pid",
                str(os.getpid()),
                "--generation",
                "fixture",
                "--",
                "true",
            ],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=8,
        )
        self.assertNotEqual(second.returncode, 0)
        self.assertIn("active publication custody", second.stderr)
        self.assertEqual(path.read_bytes(), before)
        release.touch()
        out, err = first.communicate(timeout=10)
        self.assertEqual(first.returncode, 0, err)

    def test_publication_fence_recovers_dead_custody_after_failure(self):
        script = """
import sys
from publication_fence import mutate
mutate(sys.argv[1], 7111, 'head', lambda: 'head',
       lambda: (_ for _ in ()).throw(RuntimeError('publisher failed')))
"""
        env = dict(self.env, PYTHONPATH=str(ROOT / "sup"))
        failed = subprocess.run(
            [sys.executable, "-B", "-c", script, str(self.state)], env=env, capture_output=True, text=True, timeout=5
        )
        self.assertNotEqual(failed.returncode, 0)
        path = self.state / "publication-7111.json"
        self.assertTrue(path.exists())
        retry_script = """
import sys
from publication_fence import mutate
mutate(sys.argv[1], 7111, 'head', lambda: 'head', lambda: 0)
"""
        retried = subprocess.run(
            [sys.executable, "-B", "-c", retry_script, str(self.state)],
            env=env,
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(retried.returncode, 0, retried.stderr)
        self.assertFalse(path.exists())

    def test_same_pr_claim_refuses_with_live_publication_and_dead_claim_holder(self):
        lock = self.state / "claimlock-7103"
        lock.mkdir()
        (lock / "holder").write_text("khalidWorks 2147483647\n")
        (lock / "purpose").write_text("repair\n")
        (lock / "generation").write_text("generation\n")
        record = self.state / "publication-7103.json"
        row = {
            "host": "khalidWorks",
            "identity": {
                "pid": os.getpid(),
                "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                "created": __import__("psutil").Process().create_time(),
                "observed": time.time(),
            },
        }
        record.write_text(json.dumps(row))
        before = record.read_bytes()
        result = self.run_claim(7103)
        self.assertEqual(result.returncode, 1)
        self.assertIn("active publication custody", result.stderr)
        self.assertTrue(lock.exists())
        self.assertEqual(record.read_bytes(), before)

    def test_remote_publish_completes_inside_declared_budget(self):
        self.assertIn("timeout 60 ssh", PRODUCTION_SSH)
        # Exercise the production argument parser without waiting for the 60-second wrapper.
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                "\n".join(
                    [
                        "import sys",
                        "import importlib.util",
                        "sys.path.insert(0, sys.argv[1])",
                        "spec = importlib.util.spec_from_file_location('lp', sys.argv[2])",
                        "module = importlib.util.module_from_spec(spec)",
                        "spec.loader.exec_module(module)",
                        "assert module.ssh_argv(sys.argv[3]) == [",
                        "    'ssh', '-i', '/fixture/key', '-p', '2222',",
                        "    '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10',",
                        "    'khalid@192.168.100.100',",
                        "]",
                    ]
                ),
                str(ROOT / "sup"),
                str(LEASE),
                PRODUCTION_SSH,
            ],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        shimdir = self.root / "bin"
        shimdir.mkdir()
        shim = shimdir / "ssh"
        argvlog = self.root / "ssh-argv"
        shim.write_text(
            "#!/bin/sh\n"
            'printf "%s\\n" "$@" > "$SSH_ARGV_LOG"\n'
            'printf "%s\\n" "$PPID" > "$SSH_PPID_LOG"\n'
            "for last do :; done\n"
            'exec sh -c "$last"\n'
        )
        shim.chmod(0o755)
        self.seed_claim(7106)
        ppidlog = self.root / "ssh-ppid"
        env = dict(
            self.env,
            PATH=str(shimdir) + os.pathsep + os.environ["PATH"],
            SSH_ARGV_LOG=str(argvlog),
            SSH_PPID_LOG=str(ppidlog),
        )
        command = [sys.executable, "-c", "import time\ntime.sleep(65)"]
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(LEASE),
                "--budget-seconds",
                "180",
                "--state",
                str(self.state),
                "--pr",
                "7106",
                "--host",
                "khalidWorks",
                "--pid",
                str(os.getpid()),
                "--generation",
                "fixture",
                "--ssh",
                PRODUCTION_SSH,
                "--",
                *command,
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=190,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("timeout", argvlog.read_text().splitlines()[0])
        self.assertIn("--budget-seconds", argvlog.read_text())
        self.assertTrue(int(ppidlog.read_text()) > 0)
        self.seed_claim(7112)
        pidfile = self.root / "remote-limited-publisher-pid"
        limited = subprocess.run(
            [
                sys.executable,
                "-B",
                str(LEASE),
                "--budget-seconds",
                "3",
                "--state",
                str(self.state),
                "--pr",
                "7112",
                "--host",
                "khalidWorks",
                "--pid",
                str(os.getpid()),
                "--generation",
                "fixture",
                "--ssh",
                PRODUCTION_SSH,
                "--",
                "/bin/sh",
                "-c",
                f"echo $$ > {pidfile}; sleep 10",
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=8,
        )
        self.assertNotEqual(limited.returncode, 0)
        self.assertTrue((self.state / "publication-7112.json").exists())
        self.assertTrue(pidfile.exists())
        with self.assertRaises(psutil.NoSuchProcess):
            psutil.Process(int(pidfile.read_text()))

    def test_connection_loss_stops_child_and_retains_custody(self):
        shimdir = self.root / "loss-bin"
        shimdir.mkdir()
        shim = shimdir / "ssh"
        fifo = self.root / "ssh-output"
        shim.write_text(
            "\n".join(
                [
                    "#!/bin/sh",
                    "for last do",
                    "    :",
                    "done",
                    'mkfifo "$SSH_FIFO"',
                    'setsid sh -c "$last" > "$SSH_FIFO" &',
                    "remote=$!",
                    'IFS= read -r grant < "$SSH_FIFO"',
                    'printf "%s\\n" "$grant"',
                    'kill -TERM -- -"$remote" 2>/dev/null || true',
                    'wait "$remote" 2>/dev/null || true',
                    "exit 0",
                    "",
                ]
            )
        )
        shim.chmod(0o755)
        pidfile = self.root / "remote-publisher-pid"
        self.seed_claim(7104)
        env = dict(self.env, PATH=str(shimdir) + os.pathsep + os.environ["PATH"], SSH_FIFO=str(fifo))
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(LEASE),
                "--budget-seconds",
                "20",
                "--state",
                str(self.state),
                "--pr",
                "7104",
                "--host",
                "khalidWorks",
                "--pid",
                str(os.getpid()),
                "--generation",
                "fixture",
                "--ssh",
                PRODUCTION_SSH,
                "--",
                "/bin/sh",
                "-c",
                f"echo $$ > {pidfile}; sleep 20",
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=25,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((self.state / "publication-7104.json").exists())
        self.assertTrue(pidfile.exists())
        with self.assertRaises(psutil.NoSuchProcess):
            psutil.Process(int(pidfile.read_text()))

    def test_budget_cli_validation_and_subprocess_deadline(self):
        base = [
            sys.executable,
            "-B",
            str(LEASE),
            "--state",
            str(self.state),
            "--pr",
            "7105",
            "--host",
            "khalidWorks",
            "--pid",
            str(os.getpid()),
            "--generation",
            "fixture",
        ]
        for value in ("x", "0", "-1", "301", "1.5"):
            result = subprocess.run(
                [*base, "--budget-seconds", value, "--", "true"],
                env=self.env,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertNotEqual(result.returncode, 0, value)
            self.assertFalse((self.state / "publication-7105.json").exists())
        self.seed_claim(7105)
        pidfile = self.root / "publisher-pid"
        result = subprocess.run(
            [*base, "--budget-seconds", "3", "--", "/bin/sh", "-c", f"echo $$ > {pidfile}; sleep 10"],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=7,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((self.state / "publication-7105.json").exists())
        self.assertTrue(pidfile.exists())
        with self.assertRaises(psutil.NoSuchProcess):
            psutil.Process(int(pidfile.read_text()))


if __name__ == "__main__":
    unittest.main()
