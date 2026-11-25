import fcntl
import hashlib
import json
import os
import psutil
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
        (self.remote / "sup" / "claim.sh").write_text(self.claim_stub())
        (self.directory / "sup" / "prep").mkdir()
        (self.remote / "sup" / "prep").mkdir()
        shutil.copytree(SUP / "disposition", self.directory / "sup" / "disposition")
        shutil.copytree(SUP / "repair_projection", self.directory / "sup" / "repair_projection", dirs_exist_ok=True)
        for name in ("claims.sh",):
            shutil.copy2(SUP / "prep" / name, self.directory / "sup" / "prep" / name)
        (self.directory / "sup" / "claim.sh").write_text(self.claim_stub())
        self.write_executable("ssh", self.ssh_stub())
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
    printf '%s\n' "$2" >> "$D/claim-attempts"
    if [ "${CLAIM_RC:-0}" != 0 ]; then
      case "$CLAIM_RC" in
        11) echo 'CLAIM_OUTCOME=held-lease' >&2 ;;
        13) echo 'CLAIM_OUTCOME=busy-lease' >&2 ;;
      esac
      echo "claim diagnostic ${CLAIM_RC}" >&2
      exit "$CLAIM_RC"
    fi
    mkdir -p "$S/claimlock-$2"
    echo '{"holder":{"claim_generation":"0123456789abcdef0123456789abcdef"},"token":"abcdef0123456789abcdef0123456789"}'
    ;;
  check) exit 0 ;;
  release)
    printf '%s\n' "$2" >> "$D/release-attempts"
    if [ "${FAIL_FIRST_RELEASE:-0}" = 1 ] && [ ! -e "$D/first-release" ]; then
      touch "$D/first-release"
      echo 'release diagnostic' >&2
      exit 1
    fi
    if [ "${RELEASE_RC:-0}" != 0 ]; then
      echo 'release diagnostic' >&2
      exit "$RELEASE_RC"
    fi
    rmdir "$S/claimlock-$2" 2>/dev/null || true
    exit 0
    ;;
esac
"""
    @staticmethod
    def ssh_stub():
        return """#!/bin/bash
if [ "${SSH_FAIL:-0}" != 0 ]; then
  echo 'ssh mirror diagnostic' >&2
  exit 1
fi
if [ "${SSH_PROBE_FAIL:-0}" != 0 ] && [[ "$1" == *"if [ -f"* ]]; then
  echo 'ssh outcome probe diagnostic' >&2
  exit 1
fi
case "$1" in
  *claim_outcomes*)
    if [ "${SSH_RECORD_FAIL:-0}" != 0 ] && [[ "$1" == *" record "* ]]; then
      echo 'ssh record diagnostic' >&2
      exit 1
    fi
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

    def test_real_claim_entry_preserves_statuses_and_emits_typed_channel(self):
        self.install_real_claim_entry()
        mutex = self.state / ".claimlock.mutex"
        mutex.parent.mkdir(parents=True, exist_ok=True)
        with mutex.open("a") as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)
            result = self.real_claim("claim-repair-leased-v1", "41", "khalidWorks", str(os.getpid()))
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("CLAIM_OUTCOME=busy-lease", result.stderr)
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
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        created = psutil.Process(os.getpid()).create_time()
        (lease / "holder").write_text(f"khalidWorks {os.getpid()}\n")
        (lease / "identity.json").write_text(json.dumps({
            "pid": os.getpid(), "boot": boot, "created": created,
        }))
        result = self.real_claim("claim-repair-leased-v1", "41", "khalidWorks", str(os.getpid()))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("CLAIM_OUTCOME=held-lease", result.stderr)

    def test_unreadable_claim_records_keep_generic_refusal_status(self):
        self.install_real_claim_entry()
        lease = self.state / "claimlock-41"
        lease.mkdir()
        os.mkfifo(lease / "holder")
        result = self.real_claim("claim-repair-leased-v1", "41", "khalidWorks", str(os.getpid()))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn("CLAIM_OUTCOME=held-lease", result.stderr)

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

    def test_worker_claim_success_resolves_local_and_central_pending_failure(self):
        result = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            'claim_fence() { return 0; }\n'
            'CLAIM_RC=12 claim_pr 41 && exit 2\n'
            'test "${CLAIM_OUTCOME:-}" = stopped-incident || exit 3\n'
            'CLAIM_RC=0 claim_pr 41 || exit 4\n',
            {"BALOOT_HOST": "sknana", "CLAIM_RC": "12"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        for state in (self.state, self.remote_state):
            rows = self.outcome_rows(state)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["delivery"], "reconciled")

    def test_local_claim_resolution_failure_is_reported_after_remote_success(self):
        for state in (self.state, self.remote_state):
            seeded = subprocess.run(
                [sys.executable, "-B", str(SUP / "claim_outcomes" / "__init__.py"),
                 str(state), "41", "claim", "attempt-one", "record", "busy-lease", "pending", ""],
                env=self.env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(seeded.returncode, 0, seeded.stderr)
        module = self.directory / "sup" / "claim_outcomes" / "__init__.py"
        module.write_text("raise SystemExit(19)\n")
        result = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            'claim_outcome_resolve 41\n',
            {"BALOOT_HOST": "sknana"},
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.outcome_rows()[0]["delivery"], "pending")
        self.assertEqual(self.outcome_rows(self.remote_state)[0]["delivery"], "reconciled")

    def test_remote_claim_outcome_record_failure_is_reported_after_local_prepersist(self):
        result = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            'claim_outcome_record 41 claim attempt-one busy-lease pending outage\n',
            {"BALOOT_HOST": "sknana", "SSH_RECORD_FAIL": "1"},
        )
        self.assertNotEqual(result.returncode, 0)
        local = self.outcome_rows()
        self.assertEqual(len(local), 1)
        self.assertEqual(local[0]["delivery"], "pending")
        self.assertEqual(self.outcome_rows(self.remote_state), [])

    def test_local_claim_outcome_prepersist_failure_prevents_remote_write(self):
        module = self.directory / "sup" / "claim_outcomes" / "__init__.py"
        module.write_text("raise SystemExit(1)\n")
        result = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            'claim_outcome_record 41 claim attempt-one busy-lease pending outage\n',
            {"BALOOT_HOST": "sknana"},
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.outcome_rows(self.remote_state), [])

    def test_successful_remote_claim_outcome_updates_local_delivery(self):
        result = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            'claim_outcome_record 41 claim attempt-one busy-lease delivered outage\n',
            {"BALOOT_HOST": "sknana"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.outcome_rows()[0]["delivery"], "delivered")
        self.assertEqual(self.outcome_rows(self.remote_state)[0]["delivery"], "delivered")

    def test_ssh_outage_keeps_local_claim_outcome_pending(self):
        result = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            'claim_outcome_record 41 release attempt-one - delivered outage\n',
            {"BALOOT_HOST": "sknana", "SSH_FAIL": "1"},
        )
        self.assertNotEqual(result.returncode, 0)
        rows = self.outcome_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["delivery"], "pending")
        self.assertEqual(rows[0]["stderr"], "outage")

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

    def test_release_outcome_probe_failure_keeps_claim_context(self):
        result = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            'CLAIM_GENERATION=0123456789abcdef0123456789abcdef\n'
            'CLAIM_TOKEN=abcdef0123456789abcdef0123456789\n'
            'release_pr 41\n'
            'status=$?\n'
            'printf "STATUS=%s GENERATION=%s TOKEN=%s\\n" "$status" "$CLAIM_GENERATION" "$CLAIM_TOKEN"\n',
            {"BALOOT_HOST": "sknana", "SSH_PROBE_FAIL": "1"},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("STATUS=1 GENERATION=0123456789abcdef0123456789abcdef", result.stdout)
        self.assertIn("TOKEN=abcdef0123456789abcdef0123456789", result.stdout)
        rows = [item for item in self.outcome_rows() if item["operation"] == "release"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["delivery"], "pending")

    def test_release_local_final_update_failure_is_reported(self):
        module = self.directory / "sup" / "claim_outcomes" / "__init__.py"
        real_module = module.read_bytes()
        backup = module.with_name("real_claim_outcomes.py")
        backup.write_bytes(real_module)
        count = self.root / "local-record-count"
        module.write_text(
            "from pathlib import Path\n"
            f"real = Path({str(backup)!r})\n"
            f"count = Path({str(count)!r})\n"
            "calls = int(count.read_text()) if count.exists() else 0\n"
            "count.write_text(str(calls + 1))\n"
            "if calls == 1:\n"
            "    raise SystemExit(19)\n"
            "exec(compile(real.read_bytes(), str(real), 'exec'))\n"
        )
        result = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            'CLAIM_GENERATION=0123456789abcdef0123456789abcdef\n'
            'CLAIM_TOKEN=abcdef0123456789abcdef0123456789\n'
            'release_pr 41\n',
            {"BALOOT_HOST": "sknana"},
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.outcome_rows()[0]["delivery"], "pending")
        self.assertEqual(self.outcome_rows(self.remote_state)[0]["delivery"], "delivered")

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

    def test_claim_resolve_failure_releases_lease_and_clears_token(self):
        result = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            'set -u\n'
            'claim_outcome_resolve() { return 1; }\n'
            'claim_pr 41\n'
            'status=$?\n'
            'printf "AFTER=%s STATUS=%s\\n" "$CLAIM_OUTCOME" "$status"\n'
            'printf "TOKEN=%s\\n" "${CLAIM_TOKEN:-}"\n'
            'test ! -e "$S/claimlock-41"\n',
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("AFTER=claimed STATUS=1", result.stdout)
        self.assertIn("TOKEN=", result.stdout)

    def test_failed_cleanup_stops_selection_and_exit_releases_stranded_lease(self):
        source = (SUP / "prep" / "select-work.sh").read_text()
        start = source.index("for cand in $ORDERED; do\n")
        stop = '[ "${claim_selection_stop:-0}" = 1 ] && exit 0\n'
        end = source.index(stop, start) + len(stop)
        loop = source[start:end]
        trap = source.splitlines()[0] + "\n"
        script = (
            '. "$D/sup/prep/claims.sh"\n'
            'claim_outcome_resolve() { return 1; }\n'
            'capture_existing_exit() { :; }; repair_round_complete() { :; }\n'
            'task_release() { :; }; pg_stop() { :; }; log() { :; }\n'
            'rb_waiting() { return 1; }; writer_verification_candidates() { :; }\n'
            'ORDERED="41 42"; _writer_recoveries=""; fixpr=""; adopt=""; SLOT=1\n'
            + trap
            + loop
            + 'printf "SELECTION_CONTINUED\\n"\n'
            + 'test "$fixpr" = 41 || exit 3\n'
            + 'test "$(cat "$D/claim-attempts")" = 41 || exit 4\n'
            + 'test -e "$D/first-release" || exit 5\n'
        )
        self.write_executable("gh", '#!/bin/sh\nprintf \'["autopilot:needs-fix"]\\n\'\n')
        result = self.shell(script, {"FAIL_FIRST_RELEASE": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("SELECTION_CONTINUED", result.stdout)
        self.assertFalse((self.state / "claimlock-41").exists())
        self.assertFalse((self.state / "claimlock-42").exists())
        self.assertTrue((self.directory / "first-release").exists())
        self.assertEqual((self.directory / "release-attempts").read_text().splitlines(), ["41", "41"])

    def test_adoption_cleanup_failure_stops_with_lease_tracked_for_exit(self):
        source = (SUP / "prep" / "select-work.sh").read_text()
        start = source.index('if [ -n "$adopt" ]; then\n  if claim_pr')
        stop = "\n_cp=${fixpr:-$adopt}"
        end = source.index(stop, start)
        adoption = source[start:end]
        trap = source.splitlines()[0] + "\n"
        script = (
            '. "$D/sup/prep/claims.sh"\n'
            'claim_outcome_resolve() { return 1; }\n'
            'capture_existing_exit() { :; }; repair_round_complete() { :; }\n'
            'task_release() { :; }; pg_stop() { :; }; log() { :; }\n'
            'fixpr=""; adopt=41; SLOT=1\n'
            + trap
            + adoption
            + "\n"
            + 'printf "ADOPTION_CONTINUED\\n"\n'
        )
        result = self.shell(script, {"FAIL_FIRST_RELEASE": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("ADOPTION_CONTINUED", result.stdout)
        self.assertFalse((self.state / "claimlock-41").exists())
        self.assertEqual((self.directory / "release-attempts").read_text().splitlines(), ["41", "41"])

    def test_acquisition_failure_release_probe_keeps_lease_credentials(self):
        result = self.shell(
            '. "$D/sup/prep/claims.sh"\n'
            'CLAIM_GENERATION=0123456789abcdef0123456789abcdef\n'
            'CLAIM_TOKEN=abcdef0123456789abcdef0123456789\n'
            'claim_release_after_acquisition_failure 41 || true\n'
            'printf "GENERATION=%s TOKEN=%s\\n" "$CLAIM_GENERATION" "$CLAIM_TOKEN"\n',
            {"BALOOT_HOST": "sknana", "SSH_PROBE_FAIL": "1"},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("GENERATION=0123456789abcdef0123456789abcdef", result.stdout)
        self.assertIn("TOKEN=abcdef0123456789abcdef0123456789", result.stdout)

    def test_recover_publication_exits_when_each_release_fails(self):
        workspace = self.root / "work"
        (workspace / "repo").mkdir(parents=True)
        script = (
            'task_lease() { printf "fixpr=41\\nadopt=42\\n"; }\n'
            'release_pr() { printf "RELEASE=%s\\n" "$1"; '
            '[ "$1" != "$FAIL_RELEASE_PR" ]; }\n'
            'resource_lease() { return 0; }\n'
            'initial_publish() { printf "PUBLISHED\\n"; return 0; }\n'
            'log() { printf "LOG=%s\\n" "$*"; }\n'
            'SLOT=1; W="$TEST_WORK"; fixpr=41; adopt=42\n'
            f'. "{SUP / "prep" / "recover-publication.sh"}"\n'
        )
        for failing_pr in ("41", "42"):
            with self.subTest(failing_pr=failing_pr):
                result = self.shell(script, {
                    "BALOOT_HOST": "khalidWorks",
                    "TEST_WORK": str(workspace),
                    "FAIL_RELEASE_PR": failing_pr,
                })
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("RELEASE=" + failing_pr, result.stdout)
                self.assertNotIn("PUBLISHED", result.stdout)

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
