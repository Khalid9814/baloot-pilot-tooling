import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / "sup"


class ClaimEscalationOutcomeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.directory = self.root / "pilot"
        self.state = self.directory / "baloot-state"
        self.remote = self.root / "remote"
        self.remote_state = self.remote / "baloot-state"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for state in (self.state, self.remote_state):
            (state / "claim-outcomes").mkdir(parents=True)
        for base in (self.directory, self.remote):
            (base / "sup" / "claim_outcomes").mkdir(parents=True)
            shutil.copy2(SUP / "claim_outcomes" / "__init__.py", base / "sup" / "claim_outcomes" / "__init__.py")
            shutil.copy2(SUP / "pr_lifecycle.py", base / "sup" / "pr_lifecycle.py")
        (self.directory / "sup" / "prep").mkdir()
        (self.remote / "sup" / "prep").mkdir()
        shutil.copytree(SUP / "disposition", self.directory / "sup" / "disposition")
        shutil.copytree(SUP / "repair_projection", self.directory / "sup" / "repair_projection", dirs_exist_ok=True)
        for name in ("claims.sh", "wake-supervisor.sh", "mirror-escalation.sh"):
            shutil.copy2(SUP / "prep" / name, self.directory / "sup" / "prep" / name)
        (self.directory / "sup" / "claim.sh").write_text(self.claim_stub())
        self.write_executable("ssh", self.ssh_stub())
        self.write_executable("systemd-run", self.systemd_stub())
        self.env = dict(os.environ)
        self.env.update({
            "D": str(self.directory),
            "S": str(self.state),
            "KW_S": str(self.remote_state),
            "KW_SSH": "ssh",
            "BALOOT_HOST": "khalidWorks",
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
        })

    def install_real_claim_entry(self):
        for name in ("claim.sh", "claim_identity.py", "claim_snapshot.py", "decision_inventory.py"):
            shutil.copy2(SUP / name, self.directory / "sup" / name)
        shutil.copytree(SUP / "repair_lifecycle", self.directory / "sup" / "repair_lifecycle")
        shutil.copytree(SUP / "repair_projection", self.directory / "sup" / "repair_projection", dirs_exist_ok=True)
        shutil.copytree(SUP / "disposition", self.directory / "sup" / "disposition", dirs_exist_ok=True)

    def real_claim(self, *args):
        self.state.mkdir(parents=True, exist_ok=True)
        inventory = {"version": 1, "generation": hashlib.sha256(b"{}").hexdigest(), "files": {}}
        inventory_path = self.state / "decision-inventory.json"
        if not inventory_path.exists():
            inventory_path.write_text(json.dumps(inventory))
        result = subprocess.run(
            ["bash", str(self.directory / "sup" / "claim.sh"), *args],
            env={**self.env, "BALOOT_STATE": str(self.state)},
            text=True,
            capture_output=True,
            check=False,
        )
        return result

    def tearDown(self):
        self.temporary.cleanup()

    def write_executable(self, name, content):
        path = self.bin / name
        path.write_text(content)
        path.chmod(0o755)
        return path

    @staticmethod
    def claim_stub():
        return """#!/bin/bash
case "$1" in
  claim-repair-leased-v1)
    if [ "${CLAIM_RC:-0}" != 0 ]; then
      echo "claim diagnostic ${CLAIM_RC}" >&2
      exit "$CLAIM_RC"
    fi
    echo '{"holder":{"claim_generation":"0123456789abcdef0123456789abcdef"},"token":"abcdef0123456789abcdef0123456789"}'
    ;;
  check) exit 0 ;;
  release)
    if [ "${RELEASE_RC:-0}" != 0 ]; then
      echo 'release diagnostic' >&2
      exit "$RELEASE_RC"
    fi
    exit 0
    ;;
esac
"""

    @staticmethod
    def ssh_stub():
        return """#!/bin/bash
case "$1" in
  *claim_outcomes*)
    bash -c "$1"
    exit $?
    ;;
esac
if [ "${SSH_CRASH:-0}" != 0 ]; then
  kill -9 "$PPID"
  exit 1
fi
if [[ "$1" == *systemd-run* ]] && [ "${SSH_LOST_RESPONSE:-0}" != 0 ]; then
  bash -c "$1"
  echo 'ssh response lost after command completion' >&2
  exit 255
fi
if [ "${SSH_FAIL:-0}" != 0 ]; then
  echo 'ssh mirror diagnostic' >&2
  exit 1
fi
bash -c "$1"
"""

    @staticmethod
    def systemd_stub():
        return """#!/bin/bash
printf '%s\\n' "$@" > "$SYSTEMD_ARGS"
if [ "${SYSTEMD_FAIL:-0}" != 0 ]; then
  echo 'schedule diagnostic' >&2
  exit 1
fi
exit 0
"""

    def shell(self, source, env=None):
        return subprocess.run(
            ["bash", "-c", source],
            env={**self.env, **(env or {})},
            cwd=self.root,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_remote_claim_diagnostic_uses_stdin_without_shell_interpretation(self):
        diagnostic = "can't observe claim'; touch PWNED; '"
        result = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            'claim_outcome_record 41 claim attempt-one observation-failure pending "$DIAGNOSTIC"\n',
            {"BALOOT_HOST": "sknana", "DIAGNOSTIC": diagnostic},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / "PWNED").exists())
        row = self.outcome_rows(self.remote_state)[0]
        self.assertEqual(row["stderr"], diagnostic)

    def test_claim_outcome_record_does_not_wait_for_lifecycle_lock(self):
        ready = self.root / "lifecycle-ready"
        holder_code = (
            "import sys,time\n"
            "sys.path.insert(0, sys.argv[2])\n"
            "from pr_lifecycle import pr_lifecycle_lock\n"
            "with pr_lifecycle_lock(sys.argv[1], 41):\n"
            "    open(sys.argv[3], 'w').close()\n"
            "    time.sleep(1.5)\n"
        )
        holder = subprocess.Popen(
            [sys.executable, "-B", "-c", holder_code, str(self.state), str(SUP), str(ready)],
            env=self.env,
        )
        self.addCleanup(holder.wait)
        deadline = time.monotonic() + 1
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(ready.exists(), "lifecycle lock holder did not start")
        started = time.monotonic()
        writer = subprocess.run(
            [sys.executable, "-B", str(SUP / "claim_outcomes" / "__init__.py"),
             str(self.state), "41", "claim", "refused", "record", "busy-lease", "pending", ""],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=0.8,
            check=False,
        )
        self.assertEqual(writer.returncode, 0, writer.stderr)
        self.assertLess(time.monotonic() - started, 0.8)
        self.assertEqual(self.outcome_rows()[0]["delivery"], "pending")

    def test_concurrent_outcome_writers_share_the_outcome_lock(self):
        lock_path = self.state / ".claim-outcomes.mutex"
        with lock_path.open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            writers = [
                subprocess.Popen(
                    [sys.executable, "-B", str(SUP / "claim_outcomes" / "__init__.py"),
                     str(self.state), "41", "claim", "same-attempt", "record",
                     "busy-lease", "-", ""],
                    env=self.env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                ),
                subprocess.Popen(
                    [sys.executable, "-B", str(SUP / "claim_outcomes" / "__init__.py"),
                     str(self.state), "41", "claim", "same-attempt", "record", "-", "pending", ""],
                    env=self.env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                ),
            ]
            time.sleep(0.15)
            self.assertTrue(all(writer.poll() is None for writer in writers))
            fcntl.flock(lock, fcntl.LOCK_UN)
        for writer in writers:
            stdout, stderr = writer.communicate(timeout=2)
            self.assertEqual(writer.returncode, 0, stderr or stdout)
        row = self.outcome_rows()[0]
        self.assertEqual(row["outcome"], "busy-lease")
        self.assertEqual(row["delivery"], "pending")

    def outcome_rows(self, state=None):
        root = (state or self.state) / "claim-outcomes"
        return [json.loads(path.read_text()) for path in root.glob("*.json")]

    def test_claim_failure_classes_remain_distinct(self):
        expected = {
            "11": "held-lease",
            "12": "stopped-incident",
            "13": "busy-lease",
            "90": "observation-failure",
        }
        for code, outcome in expected.items():
            with self.subTest(code=code):
                result = self.shell(
                    '. "$D/sup/prep/claims.sh"\n'
                    'claim_pr 41\n'
                    'printf "OUT=%s\\n" "$CLAIM_OUTCOME"\n',
                    {"CLAIM_RC": code},
                )
                self.assertIn("OUT=" + outcome, result.stdout)
                row = self.outcome_rows()[-1]
                self.assertEqual(row["outcome"], outcome, f"expected {outcome}")
                self.assertEqual(row["stderr"], "claim diagnostic " + code if outcome == "observation-failure" else "")
        cleared = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            'claim_pr 41\n',
        )
        self.assertEqual(cleared.returncode, 0, cleared.stderr)
        self.assertEqual(self.outcome_rows()[0]["delivery"], "reconciled")

    def test_real_claim_entry_exit_codes_are_distinct(self):
        self.install_real_claim_entry()
        mutex = self.state / ".claimlock.mutex"
        mutex.parent.mkdir(parents=True, exist_ok=True)
        with mutex.open("a") as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)
            result = self.real_claim("claim-repair-leased-v1", "41", "khalidWorks", str(os.getpid()))
            self.assertEqual(result.returncode, 13, result.stderr)
            fcntl.flock(holder, fcntl.LOCK_UN)

        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "pr-lifecycle-41.json").write_text(
            json.dumps({"epoch": 0, "count": 2, "signature": "", "regate": "", "stopped": True, "grant": ""})
        )
        result = self.real_claim("claim-repair-leased-v1", "41", "khalidWorks", str(os.getpid()))
        self.assertEqual(result.returncode, 12, result.stderr)

        (self.state / "pr-lifecycle-41.json").unlink()
        lease = self.state / "claimlock-41"
        lease.mkdir()
        (lease / "holder").write_text(f"khalidWorks {os.getpid()}\n")
        result = self.real_claim("claim-repair-leased-v1", "41", "khalidWorks", str(os.getpid()))
        self.assertEqual(result.returncode, 11, result.stderr)

    def test_successive_lease_outcomes_keep_generation_identity(self):
        result = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            'CLAIM_TOKEN=abcdef0123456789abcdef0123456789\n'
            'CLAIM_GENERATION=11111111111111111111111111111111\n'
            'RELEASE_RC=1 release_pr 41 || true\n'
            'CLAIM_GENERATION=22222222222222222222222222222222\n'
            'RELEASE_RC=0 release_pr 41\n'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = [item for item in self.outcome_rows() if item["operation"] == "release"]
        self.assertEqual(len(rows), 2)
        self.assertEqual({row["incident"] for row in rows}, {
            "11111111111111111111111111111111",
            "22222222222222222222222222222222",
        })
        self.assertEqual({row["delivery"] for row in rows}, {"pending", "delivered"})

    def test_state_check_reconciles_pending_claim_failure_without_a_lease(self):
        self.shell(
            'python3 -B "$D/sup/claim_outcomes/__init__.py" "$S" 41 claim attempt-one record '
            'busy-lease pending ""'
        )
        result = self.shell(
            'python3 -B "$D/sup/claim_outcomes/__init__.py" "$S" 0 check - reconcile'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.outcome_rows()[0]["delivery"], "reconciled")

    def test_worker_claim_success_resolves_central_pending_failure(self):
        seed = subprocess.run(
            [
                sys.executable,
                "-B",
                str(self.remote / "sup" / "claim_outcomes" / "__init__.py"),
                str(self.remote_state),
                "41",
                "claim",
                "attempt-one",
                "record",
                "busy-lease",
                "pending",
                "",
            ],
            env=self.env,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(seed.returncode, 0, seed.stderr)
        self.env["BALOOT_HOST"] = "sknana"
        result = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            'claim_outcome_resolve 41\n'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.outcome_rows(self.remote_state)[0]["delivery"], "reconciled")

    def test_release_failure_is_not_reported_as_success(self):
        result = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            'claim_pr 41 || exit 2\n'
            'release_pr 41\n',
            {"RELEASE_RC": "1"},
        )
        self.assertNotEqual(result.returncode, 0)
        row = next(item for item in self.outcome_rows() if item["operation"] == "release")
        self.assertEqual(row["delivery"], "pending")
        self.assertEqual(row["stderr"], "release diagnostic")

    def test_release_outcome_clears_after_successful_retry(self):
        result = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            'claim_pr 41 || exit 2\n'
            'RELEASE_RC=1 release_pr 41\n'
            'first=$?\n'
            'RELEASE_RC=0 release_pr 41\n'
            'printf "FIRST=%s\\n" "$first"\n',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("FIRST=1", result.stdout)
        row = next(item for item in self.outcome_rows() if item["operation"] == "release")
        self.assertEqual(row["delivery"], "delivered")
        self.assertEqual(row["stderr"], "release diagnostic")

    def test_mirror_failure_keeps_one_durable_pending_alert(self):
        (self.state / "ESCALATE-41").write_text("41 stop evidence\n")
        self.env["BALOOT_HOST"] = "sknana"
        crashed = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            '. "$D/sup/prep/mirror-escalation.sh"\n'
            'mirror_esc 41\n',
            {"SSH_CRASH": "1"},
        )
        self.assertNotEqual(crashed.returncode, 0)
        self.assertEqual(self.outcome_rows(self.remote_state)[0]["delivery"], "pending")
        failed = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            '. "$D/sup/prep/mirror-escalation.sh"\n'
            'mirror_esc 41\n',
            {"SSH_FAIL": "1"},
        )
        self.assertNotEqual(failed.returncode, 0)
        rows = self.outcome_rows(self.remote_state)
        self.assertEqual(len(rows), 1, failed.stdout + failed.stderr)
        self.assertEqual(rows[0]["delivery"], "pending")
        self.assertEqual(rows[0]["stderr"], "ssh mirror diagnostic")
        retried = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            '. "$D/sup/prep/mirror-escalation.sh"\n'
            'mirror_esc 41\n',
            {"SSH_FAIL": "0"},
        )
        self.assertEqual(retried.returncode, 0, retried.stderr)
        self.assertEqual(len(self.outcome_rows(self.remote_state)), 1)
        self.assertEqual(self.outcome_rows(self.remote_state)[0]["delivery"], "delivered")

    def test_lost_wake_response_remains_pending_until_reconcile(self):
        args_file = self.root / "systemd-args"
        self.env.update({
            "SYSTEMD_ARGS": str(args_file),
            "SYSTEMD_FAIL": "0",
            "SSH_LOST_RESPONSE": "1",
            "BALOOT_HOST": "sknana",
            "KW_S": str(self.state),
        })
        result = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            '. "$D/sup/prep/wake-supervisor.sh"\n'
            'wake_sup esc-41 message 41 wake incident-a\n',
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--receipt", args_file.read_text())
        self.assertIn("--attempt", args_file.read_text())
        row = self.outcome_rows()[0]
        self.assertEqual(row["delivery"], "pending")
        arguments = args_file.read_text().splitlines()
        receipt = arguments[arguments.index("--receipt") + 1]
        target = Path(receipt)
        attempt = target.name.rsplit(".receipt-", 1)[1]
        target.write_text(json.dumps({"attempt": attempt, "status": "success"}))
        (self.directory / "sup" / "state-check.sh").write_bytes((SUP / "state-check.sh").read_bytes())
        self.env["BALOOT_STATE_CHECK_ROOT"] = str(self.directory)
        self.write_executable("gh", "#!/bin/bash\nexit 0\n")
        checked = subprocess.run(["bash", str(self.directory / "sup" / "state-check.sh")], env=self.env,
                                 text=True, capture_output=True, check=False)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertEqual(self.outcome_rows()[0]["delivery"], "delivered")

    def test_same_incident_retries_one_pending_alert(self):
        self.env.update({"SYSTEMD_ARGS": str(self.root / "systemd-args"), "SYSTEMD_FAIL": "1"})
        for _ in range(2):
            self.shell(
                '. "$D/sup/prep/claims.sh"\n'
                '. "$D/sup/prep/wake-supervisor.sh"\n'
                'wake_sup esc-41 message 41 wake incident-a\n',
            )
        rows = self.outcome_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["delivery"], "pending")
        self.assertEqual(rows[0]["stderr"], "schedule diagnostic")

    def test_unhold_error_is_retained_and_retried(self):
        (self.state / "ESCALATE-41.handled-telegram-1").write_text("handled")
        (self.state / ".owner-release-41.json").write_text(json.dumps({
            "phase": "completed",
            "disposition_custody": 1,
            "escalation_sha256": hashlib.sha256(b"incident").hexdigest(),
            "release_generation": "a" * 64,
        }))
        sys.path.insert(0, str(SUP))
        from disposition.store import write_disposition
        write_disposition(self.state, 41, json.loads((self.state / ".owner-release-41.json").read_text()))
        self.write_executable("gh", "#!/bin/bash\necho '41 autopilot:escalated'\n")
        unhold = self.directory / "sup" / "unhold.sh"
        unhold.write_text(
            "#!/bin/bash\n"
            'count_file="$S/unhold-count"\n'
            'count=$(cat "$count_file" 2>/dev/null || echo 0)\n'
            'count=$((count + 1))\n'
            'echo "$count" > "$count_file"\n'
            'if [ "$count" = 1 ]; then\n'
            "  echo 'unhold denied' >&2\n"
            '  exit 1\n'
            'fi\n'
            'exit 0\n',
        )
        unhold.chmod(0o755)
        shutil.copy2(SUP / "state-check.sh", self.directory / "sup" / "state-check.sh")
        self.env["BALOOT_STATE_CHECK_ROOT"] = str(self.directory)
        for _ in range(2):
            result = subprocess.run(["bash", str(self.directory / "sup" / "state-check.sh")], env=self.env,
                                    text=True, capture_output=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
        row = next(item for item in self.outcome_rows() if item["operation"] == "unhold")
        self.assertEqual(row["delivery"], "delivered")
        self.assertEqual(row["stderr"], "unhold denied")
        self.assertEqual((self.state / "unhold-count").read_text().strip(), "2")

    def test_stopped_or_observation_failure_is_not_logged_as_claimed_by_another_slot(self):
        command = (
            '. "$D/sup/prep/claims.sh"\n'
            'log() { echo "$*" >> "$D/baloot-log.txt"; }\n'
            'select_claim_candidate 41 || true\n'
        )
        self.shell(command, {"CLAIM_RC": "12"})
        self.shell(command, {"CLAIM_RC": "90"})
        messages = (self.directory / "baloot-log.txt").read_text()
        self.assertIn("stopped incident requires owner disposition", messages)
        self.assertIn("claim observation failed: claim diagnostic 90", messages)
        self.assertNotIn("claimed by another slot/host", messages)


if __name__ == "__main__":
    unittest.main()
