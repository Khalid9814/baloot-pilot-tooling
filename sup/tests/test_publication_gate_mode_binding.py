"""Publication cache keys bind the actual executor decision and evidence."""
import os
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from sup.checks.prep_source import read_prep
from sup.tests.test_audit8_b4_gate import source_gate
from sup.tests.owner_fixture import write as owner_fixture

ROOT = Path(__file__).resolve().parents[2]


def function(name):
    source = (ROOT / "sup/prep/publication.sh").read_text()
    match = re.search(rf"(?ms)^{name}\(\) \{{.*?^\}}", source)
    if match is None:
        raise AssertionError(f"missing production function {name}")
    return match.group()


class PublicationKey(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.work = self.root / "work"
        self.work.mkdir()
        self.tools = self.root / "devtools"
        self.tools.mkdir()
        for name in ("gate.py", "overlapcheck.py", "extra.cjs"):
            (self.tools / name).write_text(name)
        (self.work / "task.md").write_text("TASK_CODE: SAFE\n")
        (self.work / "setup-tree").write_text("tree\n")
        self.owner = owner_fixture(self.root)
        self.prefix = function("publication_gate") + "\n"
        self.env = {
            "W": str(self.work),
            "S": str(self.root / "state"),
            "D": str(ROOT),
            "R": "KhalidWorks/Autopilot-tooling",
            "CODEX_TASKS_DEVTOOLS": str(self.tools),
            **self.owner,
        }
        (self.root / "state").mkdir()
        self.script = self.prefix + '''
setup_tree() { printf setup >> "$W/tree-calls"; }
git() {
  if [ "$1" = diff ]; then return 0; fi
  if [ "$1" = rev-parse ] && [ "$2" = HEAD ]; then echo head; return 0; fi
  if [ "$1" = rev-parse ] && [ "$2" = origin/main ]; then echo base; return 0; fi
  return 1
}
log() { :; }
gh() { printf '%s\n' "$GH_AUTHOR"; }
gate_light_authorized() { GATE_LIGHT_AUTHOR=$(gh pr view "$1"); [ "$OWNER_GRANT" = yes ]; }
'''

    def run_shell(self, tail, env=None):
        selected = dict(os.environ)
        for key in list(selected):
            if key.startswith("BALOOT_") or key.startswith("OWNER_"):
                selected.pop(key)
        selected.update(self.env)
        selected.update(env or {})
        selected["PATH"] = "/usr/bin:/bin"
        return subprocess.run(["bash", "--noprofile", "--norc", "-c", self.script + tail],
                              cwd=self.work, env=selected, text=True, capture_output=True,
                              timeout=30)

    def key(self, env=None):
        result = self.run_shell('publication_gate --key', env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_executed_arguments_are_taken_as_given_without_any_call(self):
        result = self.run_shell('publication_gate --executed light worker')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.work / "tree-calls").exists())
        self.assertEqual(result.stdout.strip(), self.key({"OWNER_GRANT": "yes", "GH_AUTHOR": "worker"}))

    def test_executed_key_reads_pinned_inputs_and_never_runs_the_setup(self):
        initial = self.run_shell('publication_gate --executed full ""')
        (self.work / "setup-tree").unlink()
        changed = self.run_shell('publication_gate --executed full ""')
        self.assertEqual(initial.returncode, 0)
        self.assertEqual(changed.returncode, 0)
        self.assertNotEqual(initial.stdout, changed.stdout)
        self.assertFalse((self.work / "tree-calls").exists())

    def test_policy_code_files_lock_count_and_overlap_identity_change_the_key(self):
        baseline = self.key()
        self.assertNotEqual(baseline, self.key({"BALOOT_HEAVY_LOCKS": "2"}))
        for name in ("gate.py", "overlapcheck.py", "extra.cjs"):
            path = self.tools / name
            original = path.read_text()
            path.write_text(original + "changed")
            self.assertNotEqual(baseline, self.key(), name)
            path.write_text(original)
            self.assertEqual(baseline, self.key(), name)
        (self.work / "task.md").write_text("TASK_CODE: OTHER\n")
        self.assertNotEqual(baseline, self.key())

    def test_prep_closure_binds_the_revised_publication_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            copied_root = Path(directory)
            shutil.copy(ROOT / "prep.sh", copied_root / "prep.sh")
            (copied_root / "sup/prep").mkdir(parents=True)
            shutil.copy(ROOT / "sup/prep/closure.json", copied_root / "sup/prep/closure.json")
            manifest = json.loads((ROOT / "sup/prep/closure.json").read_bytes())
            for name in manifest["files"]:
                destination = copied_root / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, destination)
            target = copied_root / "sup/prep/publication.sh"
            target.write_text(target.read_text() + "\n")
            with self.assertRaisesRegex(ValueError, "changed prep closure member"):
                read_prep(copied_root / "prep.sh")

    def test_source_helpers_are_real_and_owner_fixture_is_chain_backed(self):
        self.assertIn("gate_light_authorized", source_gate())
        self.assertTrue(Path(self.owner["OWNER_CHAIN"]).is_file())


if __name__ == "__main__":
    unittest.main()
