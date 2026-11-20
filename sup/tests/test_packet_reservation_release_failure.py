"""Lease release failures preserve the slot for recovery."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class PacketReservationReleaseFailure(unittest.TestCase):
    def run_release(self, selector=""):
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary) / "state"
            (state / "task-leases").mkdir(parents=True)
            slot = state / "task-lease-slot1.json"
            packet = "TASK_CODE: B15-66-TEST"
            setup = f'''\
set -u
D={json.dumps(str(ROOT))}
S={json.dumps(str(state))}
SLOT=1
BALOOT_HOST=khalidWorks
BALOOT2_SHADOW=0
source "$D/sup/prep/packet-reservation.sh"
TASK_LEASE_RECORD=$(printf '%s\\n' {json.dumps(packet)} | TASK_RECOVERY_PID="$$" python3 -B "$D/sup/task_custody.py" reserve "$S" khalidWorks "$$") || exit 10
printf '%s\\n' "$TASK_LEASE_RECORD" > "$S/task-lease-slot$SLOT.json"
cp "$S/task-lease-slot$SLOT.json" "$S/expected-slot.json"
python3 -B - "$S/task-leases/B15-66-TEST.json" <<'PY'
import json,sys
p=sys.argv[1]
r=json.load(open(p));r['generation']='changed-after-slot-capture'
json.dump(r,open(p,'w'))
PY
unset TASK_LEASE_RECORD
{selector}
task_release
release_rc=$?
exit "$release_rc"
'''
            environment = dict(os.environ, BALOOT_HOST="khalidWorks", BALOOT2_SHADOW="0",
                               PYTHONDONTWRITEBYTECODE="1")
            result = subprocess.run(["bash", "-c", setup], cwd=ROOT, env=environment,
                                    capture_output=True, text=True, timeout=20)
            return result, slot.read_bytes() if slot.exists() else None, (state / "expected-slot.json").read_bytes() if (state / "expected-slot.json").exists() else b""

    def assert_failed_update_preserves_slot(self, selector):
        result, slot, expected = self.run_release(selector)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIsNotNone(slot, "failed lease update removed the slot")
        self.assertEqual(slot, expected)

    def test_bound_update_failure_retains_slot(self):
        self.assert_failed_update_preserves_slot("newpr=123")

    def test_terminal_held_update_failure_retains_slot(self):
        self.assert_failed_update_preserves_slot("TASK_INCIDENT=fixture-incident")

    def test_recovery_head_effects_update_failure_retains_slot(self):
        self.assert_failed_update_preserves_slot("TASK_START_HEAD=fixture-head")

    def test_recovery_else_update_failure_retains_slot(self):
        self.assert_failed_update_preserves_slot("")

    def test_no_record_is_a_successful_noop(self):
        with tempfile.TemporaryDirectory() as temporary:
            script = f'''\
D={json.dumps(str(ROOT))}
S={json.dumps(temporary)}
SLOT=1
BALOOT_HOST=khalidWorks
BALOOT2_SHADOW=0
source "$D/sup/prep/packet-reservation.sh"
task_release
'''
            result = subprocess.run(["bash", "-c", script], cwd=ROOT,
                env=dict(os.environ, BALOOT_HOST="khalidWorks", BALOOT2_SHADOW="0",
                         PYTHONDONTWRITEBYTECODE="1"), capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((Path(temporary) / "task-lease-slot1.json").exists())


if __name__ == "__main__":
    unittest.main()
