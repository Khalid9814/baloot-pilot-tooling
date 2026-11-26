"""Focused regressions for escalation and wake receipt reconciliation."""

import hashlib
import json
import shutil
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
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
            timeout=60,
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

    def run_wake_sup(self, host="khalidWorks", pr="42", incident="event"):
        worker = Path(self.temp.name) / f"wake-{host}-{pr}"
        state = worker / "baloot-state"
        (worker / "sup/claim_outcomes").mkdir(parents=True)
        shutil.copy2(MODULE, worker / "sup/claim_outcomes/__init__.py")
        state.mkdir(parents=True)
        binary = Path(self.python_path(worker).split(":", 1)[0])
        command_log = Path(self.temp.name) / f"wake-command-{host}-{pr}"
        fake_systemd = binary / "systemd-run"
        fake_systemd.write_text(
            f'#!/bin/sh\ncase "$*" in *--receipt*) '
            f'[ -d "$EXPECTED_RECEIPTS" ] || exit 31 ;; esac\n'
            f'printf "%s\\n" "$*" >> "{command_log}"\n'
        )
        fake_systemd.chmod(0o755)
        script = ROOT / "sup/prep/wake-supervisor.sh"
        command = ('KW_SSH() { printf "%s\\n" "$1" >> "$COMMAND_LOG"; }; KW_SSH=KW_SSH; '
                   'source "$SCRIPT"; wake_sup key "Wake me" "$PR" wake "$INCIDENT"')
        result = subprocess.run(
            ["bash", "-c", command], capture_output=True, text=True,
            timeout=60,
            env={**os.environ, "D": str(worker), "S": str(state), "KW_S": str(state),
                 "BALOOT_HOST": host, "PR": pr, "INCIDENT": incident, "SCRIPT": str(script),
                 "COMMAND_LOG": str(command_log),
                 "EXPECTED_RECEIPTS": str(state / "wake-receipts"),
                 "PYTHONDONTWRITEBYTECODE": "1", "PATH": str(binary) + ":" + os.environ["PATH"]},
        )
        return result, state, command_log

    def run_retry_driver(self, state, receipt_root, timeout_seconds="30", ssh_command='eval "$1"'):
        source = (ROOT / "sup/prep/select-work.sh").read_text()
        start = source.index("_reconcile_pending_wakes() {")
        function_end = source.index("\n}\nif [", start) + 2
        wrapper_end = source.index("\nfor cand in $ORDERED; do", function_end)
        function = source[start:function_end]
        wrapper = source[function_end:wrapper_end].replace(
            "timeout 30 bash -c", f"timeout {timeout_seconds} bash -c")
        command = function + f'\nKW_SSH() {{ {ssh_command}; }}\n' + wrapper + "\n"
        return subprocess.run(
            ["bash", "-c", command], capture_output=True, text=True,
            timeout=60,
            env={**os.environ, "D": str(ROOT), "S": str(state), "KW_S": str(receipt_root),
                 "BALOOT_HOST": "sknana", "PYTHONDONTWRITEBYTECODE": "1"},
        )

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
            timeout=60,
            env={**os.environ, "D": str(worker), "S": str(state), "KW_S": str(remote),
                 "BALOOT_HOST": "sknana", "MIRROR_SCRIPT": str(ROOT / "sup/prep/mirror-escalation.sh"),
                 "PYTHONDONTWRITEBYTECODE": "1", "PATH": self.python_path(worker)},
        )
        self.assertEqual(result.returncode, 1)
        connection = sqlite3.connect(state / "claim-outcomes.sqlite3")
        row = connection.execute("SELECT delivery FROM outcomes").fetchone()
        self.assertEqual(row, ("pending",))

    def test_lost_wake_response_remains_pending_until_reconcile(self):
        result, state, command_log = self.run_wake_sup()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--receipt", command_log.read_text())
        pending = self.run_module("pending-wakes", state)
        self.assertEqual(len(json.loads(pending.stdout)), 1)

    def test_successful_wake_schedule_stays_pending_without_terminal_receipt(self):
        result, state, command_log = self.run_wake_sup()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--receipt", command_log.read_text())
        connection = sqlite3.connect(state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT delivery FROM outcomes").fetchone()[0], "pending")
        reconcile = subprocess.run(
            [sys.executable, "-B", str(MODULE), "state-reconcile", str(state),
             str(state / "wake-receipts")], capture_output=True, text=True,
            timeout=60,
        )
        self.assertEqual(json.loads(reconcile.stdout), {"checked": 1, "delivered": 0, "pending": 1})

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

    def test_wake_check_refuses_receipt_with_wrong_key(self):
        row = self.wake()
        receipt = {"attempt": row["attempt"], "key": "different-key",
                   "message_sha256": row["message_sha256"], "status": "success",
                   "completed_at": 1}
        result = self.run_module(
            "wake-check", "--stdin", row["generation"], row["attempt"], row["key"],
            row["message_sha256"], input_text=json.dumps(receipt),
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout), {"valid": False})

    def test_state_check_reconciles_pending_escalation_receipt(self):
        root = Path(self.temp.name) / "central"
        state = root / "baloot-state"
        module = root / "sup/claim_outcomes/__init__.py"
        module.parent.mkdir(parents=True)
        shutil.copy2(MODULE, module)
        state.mkdir()
        row = subprocess.run(
            [sys.executable, "-B", str(module), "wake-begin", str(state), self.pr,
             "wake", self.incident, "wake-key", "Wake me"],
            capture_output=True, text=True,
            timeout=60,
        )
        self.assertEqual(row.returncode, 0, row.stderr)
        row = json.loads(row.stdout)
        receipt_dir = state / "wake-receipts"
        receipt_dir.mkdir()
        receipt = {"attempt": row["attempt"], "key": row["key"],
                   "message_sha256": row["message_sha256"], "status": "success",
                   "completed_at": "now"}
        (receipt_dir / f"{row['generation']}-{row['attempt']}.json").write_text(json.dumps(receipt))
        source = (ROOT / "sup/state-check.sh").read_text()
        script = root / "state-check.sh"
        script.write_text(source.replace("/home/khalid/work/baloot-autopilot3", str(root)))
        binary = root / "bin"
        binary.mkdir()
        fake_gh = binary / "gh"
        fake_gh.write_text("#!/bin/sh\nexit 0\n")
        fake_gh.chmod(0o755)
        result = subprocess.run(
            ["bash", str(script)], capture_output=True, text=True, timeout=60,
            env={**os.environ, "PATH": f"{binary}:{os.environ['PATH']}",
                 "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        connection = sqlite3.connect(state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT delivery FROM outcomes").fetchone()[0], "delivered")
        repeated = subprocess.run(
            ["bash", str(script)], capture_output=True, text=True, timeout=60,
            env={**os.environ, "PATH": f"{binary}:{os.environ['PATH']}",
                 "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(repeated.returncode, 0, repeated.stderr)
        self.assertEqual(connection.execute("SELECT delivery FROM outcomes").fetchone()[0], "delivered")

    def test_same_incident_retries_one_pending_mirror_record(self):
        self.record()
        self.record()
        connection = sqlite3.connect(self.state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM outcomes").fetchone()[0], 1)

    def test_ssh_outage_keeps_local_pending_record(self):
        self.test_mirror_failure_keeps_one_durable_pending_mirror_record()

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

    def test_wake_without_incident_keeps_legacy_behavior(self):
        result, state, command_log = self.run_wake_sup(pr="", incident="")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("--receipt", command_log.read_text())
        self.assertFalse((state / "claim-outcomes.sqlite3").exists())

    def test_sknana_wake_begin_failure_adds_one_message_suffix(self):
        result, state, command_log = self.run_wake_sup(host="sknana", pr="bad")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(command_log.read_text().count("(from sknana)"), 1)
        self.assertEqual(
            command_log.read_text().splitlines(),
            ["systemd-run --user --collect --quiet /usr/bin/python3 -B "
             "/home/khalid/work/baloot-autopilot3/sup/run-landed.py "
             "sup/wake-supervisor.sh 'key' 'Wake me (from sknana)'"],
        )
        self.assertFalse((state / "claim-outcomes.sqlite3").exists())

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
            timeout=60,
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
                ["bash", str(script)], capture_output=True, text=True, timeout=60,
                env={**os.environ, "PATH": f"{binary}:/usr/bin:/bin",
                     "PYTHONDONTWRITEBYTECODE": "1"},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((copied / "called").exists())

    def test_narrative_escalation_preserves_sealed_evidence_and_mirrors_notes(self):
        self.test_mirror_transport_keeps_function_ssh_and_publishes_notes()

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
            timeout=60,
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
        worker = Path(self.temp.name) / "mismatch-worker"
        remote = Path(self.temp.name) / "mismatch-central"
        state = worker / "baloot-state"
        (worker / "sup/claim_outcomes").mkdir(parents=True)
        shutil.copy2(MODULE, worker / "sup/claim_outcomes/__init__.py")
        state.mkdir(parents=True)
        remote.mkdir()
        (state / "ESCALATE-42").write_text("local marker")
        command = ('KW_SSH() { case "$1" in *sha256sum*) echo "' + "0" * 64 +
                   '  marker" ;; *) eval "$1" ;; esac; }; KW_SSH=KW_SSH; '
                   'source "$MIRROR_SCRIPT"; log() { :; }; mirror_esc 42')
        result = subprocess.run(
            ["bash", "-c", command], capture_output=True, text=True,
            timeout=60,
            env={**os.environ, "D": str(worker), "S": str(state), "KW_S": str(remote),
                 "BALOOT_HOST": "sknana", "MIRROR_SCRIPT": str(ROOT / "sup/prep/mirror-escalation.sh"),
                 "PYTHONDONTWRITEBYTECODE": "1", "PATH": self.python_path(worker)},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        connection = sqlite3.connect(state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT delivery FROM outcomes").fetchone()[0], "pending")

    def test_module_mirror_check_rejects_real_unmatching_digest(self):
        marker = self.state / "ESCALATE-42"
        marker.write_text("marker bytes")
        wrong_digest = hashlib.sha256(b"different marker").hexdigest()
        result = self.run_module(
            "mirror-check", self.state, self.pr, self.incident, wrong_digest,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), {"delivered": False})

    def test_worker_wake_retry_polls_same_central_receipt(self):
        row = self.wake()
        repeated = self.wake()
        self.assertEqual(row["attempt"], repeated["attempt"])
        receipt_root = Path(self.temp.name) / "central"
        receipts = receipt_root / "wake-receipts"
        receipts.mkdir(parents=True)
        receipt = {"attempt": row["attempt"], "key": row["key"],
                   "message_sha256": row["message_sha256"], "status": "success",
                   "completed_at": "now"}
        (receipts / f"{row['generation']}-{row['attempt']}.json").write_text(json.dumps(receipt))
        result = self.run_retry_driver(self.state, receipt_root)
        self.assertEqual(result.returncode, 0, result.stderr)
        connection = sqlite3.connect(self.state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT delivery FROM outcomes").fetchone()[0], "delivered")

    def test_retry_driver_keeps_missing_receipt_pending(self):
        self.wake()
        receipt_root = Path(self.temp.name) / "empty-central"
        receipt_root.mkdir()
        result = self.run_retry_driver(self.state, receipt_root)
        self.assertEqual(result.returncode, 0, result.stderr)
        connection = sqlite3.connect(self.state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT delivery FROM outcomes").fetchone()[0], "pending")

    def test_retry_driver_rotates_past_ten_missing_receipts(self):
        rows = [self.wake(f"event-{index}") for index in range(11)]
        connection = sqlite3.connect(self.state / "claim-outcomes.sqlite3")
        connection.execute("UPDATE outcomes SET updated_at='2020-01-01 00:00:00'")
        connection.execute(
            "UPDATE outcomes SET updated_at='2021-01-01 00:00:00' WHERE incident=?",
            ("event-10",),
        )
        connection.commit()
        connection.close()
        receipt_root = Path(self.temp.name) / "central"
        receipts = receipt_root / "wake-receipts"
        receipts.mkdir(parents=True)
        newest = rows[-1]
        receipt = {"attempt": newest["attempt"], "key": newest["key"],
                   "message_sha256": newest["message_sha256"], "status": "success",
                   "completed_at": "now"}
        (receipts / f"{newest['generation']}-{newest['attempt']}.json").write_text(
            json.dumps(receipt))
        for _ in range(2):
            result = self.run_retry_driver(self.state, receipt_root)
            self.assertEqual(result.returncode, 0, result.stderr)
        connection = sqlite3.connect(self.state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute(
            "SELECT delivery FROM outcomes WHERE incident=?", ("event-10",)
        ).fetchone(), ("delivered",))

    def test_cli_rejects_unrequested_shell_output_options(self):
        commands = (
            ("mirror-check", self.state, self.pr, self.incident, "0" * 64, "--shell-result"),
            ("wake-begin", self.state, self.pr, "wake", self.incident,
             "wake-key", "Wake me", "--shell-fields"),
            ("pending-wakes", self.state, "--shell-lines"),
        )
        for command in commands:
            result = self.run_module(*command)
            self.assertEqual(result.returncode, 2)
            self.assertIn('"error"', result.stderr)

    def test_state_reconcile_keeps_uncertain_receipt_pending(self):
        row = self.wake()
        receipt_root = self.state / "wake-receipts"
        receipt_root.mkdir()
        receipt = {"attempt": row["attempt"], "key": row["key"],
                   "message_sha256": row["message_sha256"], "status": "uncertain",
                   "completed_at": "now"}
        (receipt_root / f"{row['generation']}-{row['attempt']}.json").write_text(
            json.dumps(receipt))
        result = self.run_module("state-reconcile", self.state, receipt_root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"checked": 1, "delivered": 0, "pending": 1})

    def test_state_reconcile_records_failure_receipt_as_reconciled(self):
        row = self.wake()
        receipt_root = self.state / "wake-receipts"
        receipt_root.mkdir()
        receipt = {"attempt": row["attempt"], "key": row["key"],
                   "message_sha256": row["message_sha256"], "status": "failure",
                   "completed_at": "now"}
        (receipt_root / f"{row['generation']}-{row['attempt']}.json").write_text(
            json.dumps(receipt))
        result = self.run_module("state-reconcile", self.state, receipt_root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"checked": 1, "delivered": 0, "pending": 0})
        connection = sqlite3.connect(self.state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute(
            "SELECT delivery,stderr FROM outcomes"
        ).fetchone(), ("reconciled", "wake receipt failure"))

    def test_wake_begin_refuses_rebinding_key_or_message(self):
        row = self.wake()
        for key, message in (("changed-key", "Wake me"), ("wake-key", "Changed message")):
            result = self.run_module("wake-begin", self.state, self.pr, "wake", self.incident,
                                     key, message)
            self.assertEqual(result.returncode, 2)
            self.assertIn("wake identity already bound", result.stderr)
        connection = sqlite3.connect(self.state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute(
            "SELECT wake_attempt,wake_key,wake_message_sha256 FROM outcomes"
        ).fetchone(), (row["attempt"], row["key"], row["message_sha256"]))

    def test_failure_receipt_is_visible_without_rescheduling(self):
        root = Path(self.temp.name) / "central"
        receipt_root = root / "wake-receipts"
        receipt_root.mkdir(parents=True)
        rows = [self.wake(f"event-{index}") for index in range(11)]
        for row in rows:
            receipt = {"attempt": row["attempt"], "key": row["key"],
                       "message_sha256": row["message_sha256"], "status": "failure",
                       "completed_at": "now"}
            (receipt_root / f"{row['generation']}-{row['attempt']}.json").write_text(
                json.dumps(receipt))
        result = self.run_retry_driver(self.state, root)
        self.assertEqual(result.returncode, 0, result.stderr)
        connection = sqlite3.connect(self.state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute(
            "SELECT COUNT(*) FROM outcomes WHERE delivery='reconciled'"
        ).fetchone()[0], 10)
        self.assertEqual(connection.execute(
            "SELECT COUNT(*) FROM outcomes WHERE delivery='pending'"
        ).fetchone()[0], 1)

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

    def test_wake_begin_preserves_existing_bound_columns(self):
        self.wake()
        connection = sqlite3.connect(self.state / "claim-outcomes.sqlite3")
        pinned_attempt = "f" * 32
        pinned_key = "immutable-key"
        pinned_digest = "e" * 64
        connection.execute(
            "CREATE TRIGGER preserve_wake_binding BEFORE INSERT ON outcomes "
            f"BEGIN UPDATE outcomes SET wake_attempt='{pinned_attempt}',wake_key='{pinned_key}',"
            f"wake_message_sha256='{pinned_digest}' "
            "WHERE pr=NEW.pr AND operation=NEW.operation AND incident=NEW.incident; END"
        )
        connection.commit()
        connection.close()
        result = self.run_module("wake-begin", self.state, self.pr, "wake", self.incident,
                                 "wake-key", "Wake me")
        self.assertEqual(result.returncode, 0, result.stderr)
        connection = sqlite3.connect(self.state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute(
            "SELECT wake_attempt,wake_key,wake_message_sha256 FROM outcomes"
        ).fetchone(), (pinned_attempt, pinned_key, pinned_digest))

    def test_sknana_message_suffix_is_part_of_the_bound_digest(self):
        result, state, command_log = self.run_wake_sup(host="sknana")
        self.assertEqual(result.returncode, 0, result.stderr)
        connection = sqlite3.connect(state / "claim-outcomes.sqlite3")
        digest = connection.execute("SELECT wake_message_sha256 FROM outcomes").fetchone()[0]
        self.assertEqual(digest, hashlib.sha256(b"Wake me (from sknana)").hexdigest())
        commands = command_log.read_text().splitlines()
        self.assertIn("mkdir -p -- '" + str(state) + "/wake-receipts'", commands)
        generation = hashlib.sha256(b"42\0wake\0event").hexdigest()
        attempt = sqlite3.connect(state / "claim-outcomes.sqlite3").execute(
            "SELECT wake_attempt FROM outcomes"
        ).fetchone()[0]
        self.assertEqual(
            commands[-1],
            "systemd-run --user --collect --quiet /usr/bin/python3 -B "
            "/home/khalid/work/baloot-autopilot3/sup/run-landed.py "
            "sup/wake-supervisor.sh 'key' 'Wake me (from sknana)' --receipt "
            f"'{state}/wake-receipts/{generation}-{attempt}.json' --attempt '{attempt}'",
        )

    def test_khalidworks_wake_creates_receipt_directory_before_schedule(self):
        result, state, _ = self.run_wake_sup()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((state / "wake-receipts").is_dir())

    def test_hung_receipt_read_does_not_block_claim_tick(self):
        row = self.wake()
        receipt_root = Path(self.temp.name) / "missing-receipts"
        receipt_root.mkdir()
        started = time.monotonic()
        result = self.run_retry_driver(self.state, receipt_root, "0.2", "sleep 1; return 1")
        elapsed = time.monotonic() - started
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLess(elapsed, 0.8)
        connection = sqlite3.connect(self.state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT delivery FROM outcomes").fetchone()[0], "pending")


if __name__ == "__main__":
    unittest.main()
