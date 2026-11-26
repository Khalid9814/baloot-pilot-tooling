"""Focused regressions for escalation and wake receipt reconciliation."""

import hashlib
import json
import shutil
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "sup/claim_outcomes/__init__.py"


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = Path(self.temp.name) / "state"
        self.state.mkdir()
        self.pr = "42"
        self.incident = "incident-one"

    def tearDown(self):
        self.temp.cleanup()

    def run_module(self, *args, input_text=None):
        return subprocess.run(
            [sys.executable, "-B", str(MODULE), *map(str, args)],
            input=input_text,
            text=True,
            capture_output=True,
            env={"PYTHONDONTWRITEBYTECODE": "1"},
        )

    def python_path(self, root):
        binary = root / "bin"
        binary.mkdir(exist_ok=True)
        launcher = binary / "python3"
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        launcher.chmod(0o755)
        return f"{binary}:{os.environ['PATH']}"

    def record(self, operation="mirror", incident=None, delivery="pending"):
        return self.run_module(
            self.state, self.pr, operation, incident or self.incident,
            "record", "-", delivery,
        )

    def wake(self, incident=None, message="Wake me"):
        result = self.run_module(
            "wake-begin", self.state, self.pr, "wake", incident or self.incident,
            "wake-key", message,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_mirror_failure_keeps_one_durable_pending_mirror_record(self):
        worker = Path(self.temp.name) / "failed-worker"
        remote = Path(self.temp.name) / "failed-central"
        state = worker / "baloot-state"
        (worker / "sup/claim_outcomes").mkdir(parents=True)
        shutil.copy2(MODULE, worker / "sup/claim_outcomes/__init__.py")
        state.mkdir(parents=True)
        remote.mkdir()
        (state / "ESCALATE-42").write_text("marker bytes")
        result = subprocess.run(
            ["bash", "-c", 'KW_SSH() { return 1; }; KW_SSH=KW_SSH; '
             'source "$MIRROR_SCRIPT"; log() { :; }; mirror_esc 42'],
            capture_output=True, text=True,
            env={**os.environ, "D": str(worker), "S": str(state), "KW_S": str(remote),
                 "BALOOT_HOST": "sknana", "MIRROR_SCRIPT": str(ROOT / "sup/prep/mirror-escalation.sh"),
                 "PYTHONDONTWRITEBYTECODE": "1", "PATH": self.python_path(worker)},
        )
        self.assertEqual(result.returncode, 1)
        connection = sqlite3.connect(state / "claim-outcomes.sqlite3")
        row = connection.execute("SELECT delivery FROM outcomes").fetchone()
        self.assertEqual(row, ("pending",))

    def test_lost_wake_response_remains_pending_until_reconcile(self):
        self.wake()
        self.assertEqual(len(json.loads(self.run_module("pending-wakes", self.state).stdout)), 1)

    def test_successful_wake_schedule_stays_pending_without_terminal_receipt(self):
        self.wake()
        result = self.run_module("state-reconcile", self.state, self.state / "wake-receipts")
        self.assertEqual(json.loads(result.stdout), {"checked": 1, "delivered": 0, "pending": 1})

    def test_receipt_digest_mismatch_is_refused(self):
        row = self.wake()
        receipt = {"attempt": row["attempt"], "key": row["key"],
                   "message_sha256": "0" * 64, "status": "success", "completed_at": 1}
        result = self.run_module(
            "wake-check", "--stdin", row["generation"], row["attempt"], row["key"],
            row["message_sha256"], input_text=json.dumps(receipt),
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout), {"valid": False})

    def test_state_check_reconciles_pending_escalation_receipt(self):
        row = self.wake()
        receipt_dir = self.state / "wake-receipts"
        receipt_dir.mkdir()
        receipt = {"attempt": row["attempt"], "key": row["key"],
                   "message_sha256": row["message_sha256"], "status": "success",
                   "completed_at": "now"}
        (receipt_dir / f"{row['generation']}-{row['attempt']}.json").write_text(json.dumps(receipt))
        result = self.run_module("state-reconcile", self.state, receipt_dir)
        self.assertEqual(json.loads(result.stdout), {"checked": 1, "delivered": 1, "pending": 0})

    def test_same_incident_retries_one_pending_mirror_record(self):
        self.record()
        self.record()
        connection = sqlite3.connect(self.state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM outcomes").fetchone()[0], 1)

    def test_ssh_outage_keeps_local_pending_record(self):
        self.record()
        connection = sqlite3.connect(self.state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT delivery FROM outcomes").fetchone()[0], "pending")

    def test_second_escalation_uses_new_wake_generation(self):
        first = self.wake("event-a")
        second = self.wake("event-b")
        self.assertNotEqual(first["generation"], second["generation"])
        self.assertNotEqual(first["attempt"], second["attempt"])
        self.assertNotEqual(
            f"{first['generation']}-{first['attempt']}.json",
            f"{second['generation']}-{second['attempt']}.json",
        )

    def test_central_wake_row_uses_mirror_incident_on_khalidworks(self):
        row = self.wake("mirror-event")
        pending = json.loads(self.run_module("pending-wakes", self.state).stdout)
        self.assertEqual(pending[0]["incident"], "mirror-event")
        self.assertEqual(pending[0]["identity"], row["generation"])
        self.assertIn('${MIRROR_INCIDENT:-}', (ROOT / "sup/prep/select-work.sh").read_text())

    def test_wake_without_incident_keeps_legacy_behavior(self):
        script = (ROOT / "sup/prep/wake-supervisor.sh").read_text()
        self.assertIn('if [ -n "$incident" ]', script)
        self.assertIn('"$m" > /dev/null 2>&1 || true', script)
        self.assertIn("--receipt", script)

    def test_mirror_without_optional_outcome_module_preserves_success(self):
        worker = Path(self.temp.name) / "old-worker"
        remote = Path(self.temp.name) / "old-central"
        state = worker / "baloot-state"
        state.mkdir(parents=True)
        remote.mkdir()
        (state / "ESCALATE-42").write_text("marker bytes")
        result = subprocess.run(
            ["bash", "-c", 'KW_SSH() { eval "$1"; }; KW_SSH=KW_SSH; '
             'source "$MIRROR_SCRIPT"; log() { :; }; mirror_esc 42'],
            capture_output=True, text=True,
            env={**os.environ, "D": str(worker), "S": str(state), "KW_S": str(remote),
                 "BALOOT_HOST": "sknana", "MIRROR_SCRIPT": str(ROOT / "sup/prep/mirror-escalation.sh"),
                 "PYTHONDONTWRITEBYTECODE": "1", "PATH": self.python_path(worker)},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((remote / "ESCALATE-42").read_text(), "marker bytes")

    def test_state_check_skips_reconcile_when_outcome_module_or_db_is_absent(self):
        source = (ROOT / "sup/state-check.sh").read_text()
        for missing in ("module", "database"):
            copied = Path(self.temp.name) / missing
            state = copied / "baloot-state"
            state.mkdir(parents=True)
            module = copied / "sup/claim_outcomes/__init__.py"
            module.parent.mkdir(parents=True)
            if missing == "module":
                (state / "claim-outcomes.sqlite3").touch()
            else:
                module.write_text(f"from pathlib import Path\nPath({str(copied / 'called')!r}).touch()\n")
            script = copied / "state-check.sh"
            script.write_text(source.replace("/home/khalid/work/baloot-autopilot3", str(copied)))
            binary = copied / "bin"
            binary.mkdir()
            fake_gh = binary / "gh"
            fake_gh.write_text("#!/bin/sh\nexit 0\n")
            fake_gh.chmod(0o755)
            result = subprocess.run(
                ["bash", str(script)], capture_output=True, text=True,
                env={**os.environ, "PATH": f"{binary}:/usr/bin:/bin",
                     "PYTHONDONTWRITEBYTECODE": "1"},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((copied / "called").exists())

    def test_narrative_escalation_preserves_sealed_evidence_and_mirrors_notes(self):
        script = (ROOT / "sup/prep/mirror-escalation.sh").read_text()
        self.assertIn(r'cat > \"\$t\" && mv -fT', script)
        self.assertIn('"$S/repair-notes-$p.md"', script)
        self.assertIn('"$S/ESCALATE-$p"', script)

    def test_mirror_transport_keeps_function_ssh_and_publishes_notes(self):
        worker = Path(self.temp.name) / "worker"
        remote = Path(self.temp.name) / "central"
        state = worker / "baloot-state"
        (worker / "sup/claim_outcomes").mkdir(parents=True)
        shutil.copy2(MODULE, worker / "sup/claim_outcomes/__init__.py")
        state.mkdir(parents=True)
        remote.mkdir()
        (state / "ESCALATE-42").write_text("marker bytes")
        (state / "repair-notes-42.md").write_text("notes bytes")
        result = subprocess.run(
            ["bash", "-c",
             'KW_SSH() { eval "$1"; }; KW_SSH=KW_SSH; '
             'source "$MIRROR_SCRIPT"; log() { :; }; mirror_esc 42'],
            capture_output=True, text=True,
            env={**os.environ, "D": str(worker), "S": str(state), "KW_S": str(remote),
                 "BALOOT_HOST": "sknana", "MIRROR_SCRIPT": str(ROOT / "sup/prep/mirror-escalation.sh"),
                 "PYTHONDONTWRITEBYTECODE": "1", "PATH": self.python_path(worker)},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((remote / "ESCALATE-42").read_text(), "marker bytes")
        self.assertEqual((remote / "repair-notes-42.md").read_text(), "notes bytes")
        connection = sqlite3.connect(state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT delivery FROM outcomes").fetchone()[0], "delivered")

    def test_mirror_digest_mismatch_keeps_row_pending(self):
        marker = self.state / f"ESCALATE-{self.pr}"
        marker.write_text("local marker")
        result = self.run_module("mirror-check", self.state, self.pr, self.incident, "0" * 64)
        self.assertEqual(json.loads(result.stdout), {"delivered": False})

    def test_worker_wake_retry_polls_same_central_receipt(self):
        row = self.wake()
        repeated = self.wake()
        self.assertEqual(row["attempt"], repeated["attempt"])
        self.assertIn("wake-check --stdin", (ROOT / "sup/prep/select-work.sh").read_text())

    def test_failure_receipt_is_visible_without_rescheduling(self):
        row = self.wake()
        root = self.state / "wake-receipts"
        root.mkdir()
        receipt = {"attempt": row["attempt"], "key": row["key"],
                   "message_sha256": row["message_sha256"], "status": "failure",
                   "completed_at": "now"}
        (root / f"{row['generation']}-{row['attempt']}.json").write_text(json.dumps(receipt))
        self.run_module("state-reconcile", self.state, root)
        connection = sqlite3.connect(self.state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT delivery FROM outcomes").fetchone()[0], "reconciled")
        self.assertEqual(self.wake()["delivery"], "reconciled")
        self.assertIn("-le 10", (ROOT / "sup/prep/select-work.sh").read_text())

    def test_schema_upgrade_from_c1_database_keeps_rows(self):
        database = self.state / "claim-outcomes.sqlite3"
        connection = sqlite3.connect(database)
        connection.execute(
            "CREATE TABLE outcomes (pr INTEGER NOT NULL, operation TEXT NOT NULL, "
            "incident TEXT NOT NULL, outcome TEXT, delivery TEXT, stderr TEXT, "
            "updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(pr,operation,incident))"
        )
        connection.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        connection.execute(
            "INSERT INTO outcomes(pr,operation,incident,delivery,stderr) "
            "VALUES(42,'claim','old','pending','')"
        )
        connection.execute("INSERT INTO metadata(key,value) VALUES('legacy_import_v1','done')")
        connection.commit()
        connection.close()
        result = self.run_module("pending-wakes", self.state)
        self.assertEqual(result.returncode, 0, result.stderr)
        connection = sqlite3.connect(database)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(outcomes)")}
        self.assertTrue({"wake_attempt", "wake_key", "wake_message_sha256"}.issubset(columns))
        self.assertEqual(connection.execute("SELECT incident FROM outcomes").fetchone()[0], "old")

    def test_legacy_record_and_resolve_cli_unchanged(self):
        self.assertEqual(self.record("claim").returncode, 0)
        result = self.run_module(self.state, self.pr, "claim", "-", "resolve")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_sknana_message_suffix_is_part_of_the_bound_digest(self):
        row = self.wake(message="Wake me (from sknana)")
        self.assertEqual(row["message_sha256"], hashlib.sha256(b"Wake me (from sknana)").hexdigest())

    def test_hung_receipt_read_does_not_block_claim_tick(self):
        script = (ROOT / "sup/prep/select-work.sh").read_text()
        self.assertIn("timeout 30 bash -c _reconcile_pending_wakes", script)
        self.assertIn("timeout 20 $KW_SSH", script)


if __name__ == "__main__":
    unittest.main()
