"""Regression coverage for pruning all slot markers after a CLOSED observation."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

# LIBRARY_ADMISSION: temporary fixture tree | tempfile@Python 3.12 | tempfile.TemporaryDirectory |
#   Python 3.12 Library Reference tempfile, checked 2026-11-24 | sup/tests/test_baloot_active_slot_closed_prune.py
# LIBRARY_ADMISSION: fixture paths | pathlib@Python 3.12 | pathlib.Path |
#   Python 3.12 Library Reference pathlib, checked 2026-11-24 | sup/tests/test_baloot_active_slot_closed_prune.py
# LIBRARY_ADMISSION: running the shell fragment | subprocess@Python 3.12 | subprocess.run |
#   Python 3.12 Library Reference subprocess, checked 2026-11-24 | sup/tests/test_baloot_active_slot_closed_prune.py

SUP = Path(__file__).resolve().parents[1]
ROOT = SUP.parent
sys.path.insert(0, str(SUP))


class ClosedSlotPruneTests(unittest.TestCase):
    def test_closed_pr_removes_current_fix_and_reviewed(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = Path(temporary)
            state = fixture / "state"
            work = fixture / "work"
            source = fixture / "source"
            binary = fixture / "bin"
            state.mkdir()
            (source / "sup").mkdir(parents=True)
            binary.mkdir()

            (state / "current").write_text(f"7 {work}\n", encoding="utf-8")
            (state / "fix").write_text("3\n", encoding="utf-8")
            (state / "reviewed").write_text("head\n", encoding="utf-8")
            (source / "sup" / "resource-lifetime.sh").write_text(
                "resource_lease() { return 0; }\n", encoding="utf-8"
            )
            (source / "sup" / "merge-slot-yield.sh").write_text(
                "merge_slot_yield() { return 0; }\n", encoding="utf-8"
            )
            gh = binary / "gh"
            gh.write_text(
                "#!/bin/sh\n"
                "printf '%s\\n' \"$*\" >> \"$GH_CALLS\"\n"
                "case \"$*\" in\n"
                "  *--jq*) printf 'false\\n' ;;\n"
                "  *) printf '{\"state\":\"CLOSED\"}\\n' ;;\n"
                "esac\n",
                encoding="utf-8",
            )
            gh.chmod(0o755)
            jq = binary / "jq"
            jq.write_text(
                "#!/bin/sh\n"
                "cat >/dev/null\n"
                "printf 'CLOSED\\n'\n",
                encoding="utf-8",
            )
            jq.chmod(0o755)

            fragment = Path(
                os.environ.get("ACTIVE_SLOT_SOURCE", str(SUP / "baloot" / "active-slot.sh"))
            )
            runner = (
                'S="$TEST_STATE"\n'
                'D="$TEST_D"\n'
                'R=fixture/repo\n'
                'GOAL=1\n'
                'merged=0\n'
                'log() {\n'
                '  printf "%s\\n" "$*"\n'
                '}\n'
                'source "$ACTIVE_SLOT_SOURCE"\n'
            )
            env = dict(os.environ)
            env.pop("PYTHONPATH", None)
            env.update(
                {
                    "ACTIVE_SLOT_SOURCE": str(fragment),
                    "BALOOT_SOURCE_ROOT": str(source),
                    "TEST_STATE": str(state),
                    "TEST_D": str(fixture),
                    "GH_CALLS": str(fixture / "gh-calls"),
                    "PATH": f"{binary}:{os.environ['PATH']}",
                }
            )
            result = subprocess.run(
                ["bash", "-c", runner],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=10,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("PR #7 closed", result.stdout)
            calls = (fixture / "gh-calls").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(calls), 2)
            for marker in ("current", "fix", "reviewed"):
                with self.subTest(marker=marker):
                    self.assertFalse((state / marker).exists())


if __name__ == "__main__":
    unittest.main()
