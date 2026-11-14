"""Retired per-PR scan discovery cannot cancel an independently requested run."""
from pathlib import Path
import subprocess; from sup.checks.baloot_source import read_baloot
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[2]


class Scans(unittest.TestCase):
    def test_G068_actual_legacy_cost_guard_does_not_discover_or_cancel_owner_scan(self):
        source=read_baloot(ROOT/'baloot.sh')
        block=source.split('    cq_now=$(codeql_state "$sha")',1)[1]
        block='    cq_now=$(codeql_state "$sha")'+block.split('    # Supervisor 2026-10-30',1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            script='''source "$1/mergegate.sh"
CALLS="$2/calls"; S="$2"; R=fixture/repo; sha=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa; pr=7
gh() { echo "$*" >> "$CALLS"; case "$*" in *actions/runs?*) echo '42 in_progress';; *jobs*) echo pending;; esac; }
log() { :; }
'''+block+'\n'
            result=subprocess.run(['bash','-c',script,'_',str(ROOT),tmp],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            calls=Path(tmp)/'calls'
            self.assertFalse(calls.exists(),'retired slot scan discovery must perform no GitHub operation')
