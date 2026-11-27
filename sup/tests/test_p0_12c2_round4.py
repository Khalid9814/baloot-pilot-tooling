"""Round 4 behavioral checks for mirror incidents and wake rotation."""

import json
import os
import shutil
import sqlite3
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "sup/claim_outcomes/__init__.py"


class RoundFourTests(unittest.TestCase):
    def setUp(self):
        from sup.tests.test_p0_12c_escalation_reconciliation import ReconciliationTests
        self.support = ReconciliationTests
        self.support.setUp(self)

    def tearDown(self):
        self.support.tearDown(self)

    def run_module(self, *args, **kwargs):
        return self.support.run_module(self, *args, **kwargs)

    def python_path(self, root):
        return self.support.python_path(self, root)

    def wake(self, *args, **kwargs):
        return self.support.wake(self, *args, **kwargs)

    def record(self, *args, **kwargs):
        return self.support.record(self, *args, **kwargs)

    def run_wake_sup(self, *args, **kwargs):
        return self.support.run_wake_sup(self, *args, **kwargs)

    def test_mirror_incident_survives_for_wake_sup_on_both_hosts(self):
        for host in ("sknana", "khalidWorks"):
            with self.subTest(host=host):
                worker = Path(self.temp.name) / f"mirror-wake-{host}"
                central = Path(self.temp.name) / f"central-{host}"
                state = worker / "baloot-state"
                remote_state = central / "baloot-state"
                (worker / "sup/claim_outcomes").mkdir(parents=True)
                shutil.copy2(MODULE, worker / "sup/claim_outcomes/__init__.py")
                state.mkdir()
                remote_state.mkdir(parents=True)
                (state / "ESCALATE-42").write_text("marker bytes")
                binary = Path(self.python_path(worker).split(":", 1)[0])
                fake_systemd = binary / "systemd-run"
                fake_systemd.write_text("#!/bin/sh\nexit 0\n")
                fake_systemd.chmod(0o755)
                target_state = remote_state if host == "sknana" else state
                command = """\
KW_SSH() {
  bash -c "$1"
}
KW_SSH=KW_SSH
set -e
source "$MIRROR_SCRIPT"
source "$WAKE_SCRIPT"
log() {
  :
}
mirror_esc "$PR"
[[ "$MIRROR_INCIDENT" =~ ^[0-9a-f]{32}$ ]]
wake_sup "esc-$PR" "Escalated" "$PR" wake "$MIRROR_INCIDENT"
"""
                result = subprocess.run(
                    ["bash", "-c", command],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    env={**os.environ, "D": str(worker), "S": str(state),
                         "KW_S": str(target_state), "BALOOT_HOST": host, "PR": "42",
                         "MIRROR_SCRIPT": str(ROOT / "sup/prep/mirror-escalation.sh"),
                         "WAKE_SCRIPT": str(ROOT / "sup/prep/wake-supervisor.sh"),
                         "PYTHONDONTWRITEBYTECODE": "1",
                         "PATH": f"{binary}:{os.environ['PATH']}"},
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                connection = sqlite3.connect(state / "claim-outcomes.sqlite3")
                incidents = connection.execute(
                    "SELECT incident FROM outcomes WHERE operation='wake' AND pr=42"
                ).fetchall()
                connection.close()
                self.assertEqual(len(incidents), 1)
                self.assertRegex(incidents[0][0], r"^[0-9a-f]{32}$")
                self.assertTrue((target_state / "wake-receipts").is_dir())

    def test_retry_case_rotation_moves_updated_pending_row_after_future_ties(self):
        self.wake("rotation-0")
        self.wake("rotation-1")
        connection = sqlite3.connect(self.state / "claim-outcomes.sqlite3")
        connection.execute("UPDATE outcomes SET updated_at='2999-01-01 00:00:00'")
        connection.commit()
        connection.close()
        result = self.run_module(
            self.state, self.pr, "wake", "rotation-0", "record", "-", "pending",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        pending = json.loads(self.run_module("pending-wakes", self.state).stdout)
        self.assertEqual(pending[-1]["incident"], "rotation-0")

    def test_pending_wakes_excludes_legacy_rows_without_attempt(self):
        result = self.record(operation="wake", incident="legacy-wake")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = json.loads(self.run_module("pending-wakes", self.state).stdout)
        self.assertEqual(rows, [])

    def test_same_incident_retries_one_pending_mirror_record(self):
        self.record()
        self.record()
        connection = sqlite3.connect(self.state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM outcomes").fetchone()[0], 1)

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
