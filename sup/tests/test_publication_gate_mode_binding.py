"""Publication cache keys bind the actual executor decision and evidence."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from sup.checks.prep_source import read_prep
from sup.tests.support.publication_gate_mode_binding import PublicationHarness
from sup.tests.support.publication_gate_mode_binding import ROOT, function


class PublicationKey(PublicationHarness):
    def test_source_root_ignores_private_test_root(self):
        expected = Path(__file__).resolve().parents[2]
        env = dict(os.environ, PILOT_TEST_ROOT=str(self.root / "private-expanded-tree"))
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                "from sup.tests.support.publication_gate_mode_binding import ROOT; print(ROOT)",
            ],
            cwd=expected,
            env=env,
            text=True,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), str(expected))

    def test_executed_arguments_are_taken_as_given_without_any_call(self):
        result = self.run_shell(
            self.key_source() + "\n" + self.key_stubs(),
            'publication_gate --executed light worker',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.work / "tree-calls").exists())
        calls = (self.work / "gh-calls").read_text() if (self.work / "gh-calls").exists() else ""
        self.assertEqual(calls, "")
        self.assertEqual(
            result.stdout.strip(),
            self.policy_key({"OWNER_GRANT": "yes", "GH_AUTHOR": "worker"}),
        )

    def test_inherited_host_and_state_variables_never_reach_the_fixture(self):
        canary = self.root / "canary-ran"
        canary_script = self.root / "canary.sh"
        canary_script.write_text(f"#!/bin/sh\ntouch {canary}\n")
        canary_script.chmod(0o700)
        host_state = self.root / "host-state"
        host_ledger = self.root / "host-ledger"
        source = '''
env | sort > "$W/fixture-env"
if [ -n "${KW_SSH:-}" ]; then
  "$KW_SSH"
fi
'''
        with patch.dict(os.environ, {
            "KW_SSH": str(canary_script),
            "BALOOT_STATE": str(host_state),
            "OWNER_CHAIN": str(host_ledger),
        }):
            result = self.run_shell(source, ":")
        self.assertEqual(result.returncode, 0, result.stderr)
        inherited = (self.work / "fixture-env").read_text()
        self.assertNotIn("KW_SSH=", inherited)
        self.assertNotIn(f"BALOOT_STATE={host_state}", inherited)
        self.assertNotIn(f"OWNER_CHAIN={host_ledger}", inherited)
        self.assertIn(f"OWNER_CHAIN={self.env['OWNER_CHAIN']}", inherited)
        self.assertFalse(canary.exists())

    def test_executed_key_reads_pinned_inputs_and_never_runs_the_setup(self):
        source = self.key_source() + "\n" + self.key_stubs()
        initial = self.run_shell(source, 'publication_gate --executed full ""')
        (self.work / "setup-tree").unlink()
        changed = self.run_shell(source, 'publication_gate --executed full ""')
        self.assertEqual(initial.returncode, 0)
        self.assertEqual(changed.returncode, 0)
        self.assertNotEqual(initial.stdout, changed.stdout)
        self.assertFalse((self.work / "tree-calls").exists())

    def test_policy_key_changes_for_every_identity_input(self):
        baseline = self.policy_key()
        cases = (
            ({"BALOOT_HEAVY_LOCKS": "2"}, "heavy lock count"),
            ({"pr": "707"}, "PR number"),
            ({"BALOOT_TASK": "task-705"}, "BALOOT_TASK"),
            ({"BASE_REF": "other-base"}, "origin/main base"),
            ({"OWNER_GRANT": "yes", "GH_AUTHOR": "worker"}, "light author decision"),
        )
        for env, label in cases:
            self.assertNotEqual(baseline, self.policy_key(env), label)

    def test_a_published_ref_does_not_move_the_policy_key(self):
        before = self.policy_key({"PUBLISHED_REF": "published-one"})
        after = self.policy_key({"PUBLISHED_REF": "published-two"})
        self.assertEqual(before, after)

    def test_policy_key_binds_each_configured_code_file(self):
        baseline = self.policy_key()
        files = (
            self.repo / "gate.sh",
            self.repo / "gate-summary.sh",
            self.repo / "sup/author_selfcheck.py",
            self.tools / "gate.py",
            self.tools / "overlapcheck.py",
            self.tools / "extra.cjs",
        )
        for path in files:
            original = path.read_bytes()
            try:
                path.write_bytes(original + b"changed")
                self.assertNotEqual(baseline, self.policy_key(), str(path))
            finally:
                path.write_bytes(original)

    def test_light_author_resolution_uses_fresh_metadata(self):
        source = self.key_source() + self.key_stubs() + '''
gh() {
  printf '%s|%s\\n' "$GH_NOCACHE" "$*" >> "$W/metadata-calls"
  printf worker
}
gate_light_authorized() {
  printf '%s\\n' "${GH_NOCACHE:-unset}" > "$W/metadata-cache"
  GATE_LIGHT_AUTHOR=$(gh pr view "$1")
  return 0
}
'''
        result = self.run_shell(source, "publication_gate --key")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "metadata-cache").read_text(), "1\n")
        self.assertEqual((self.work / "metadata-calls").read_text(), "1|pr view \n")

    def test_task_code_changes_the_policy_key(self):
        baseline = self.policy_key()
        (self.work / "task.md").write_text("TASK_CODE: OTHER\n")
        self.assertNotEqual(baseline, self.policy_key())

    def test_executed_mode_changes_the_policy_key(self):
        full = self.run_shell(self.key_source() + self.key_stubs(), 'publication_gate --executed full ""')
        empty = self.run_shell(self.key_source() + self.key_stubs(), 'publication_gate --executed "" ""')
        light = self.run_shell(self.key_source() + self.key_stubs(), 'publication_gate --executed light ""')
        worker = self.run_shell(self.key_source() + self.key_stubs(), 'publication_gate --executed light worker')
        other = self.run_shell(self.key_source() + self.key_stubs(), 'publication_gate --executed light other')
        self.assertEqual(full.returncode, 0, full.stderr)
        self.assertEqual(empty.returncode, 0, empty.stderr)
        self.assertEqual(light.returncode, 0, light.stderr)
        self.assertEqual(worker.returncode, 0, worker.stderr)
        self.assertEqual(other.returncode, 0, other.stderr)
        self.assertEqual(empty.stdout, full.stdout)
        self.assertNotEqual(full.stdout, light.stdout)
        self.assertNotEqual(worker.stdout, other.stdout)

    def test_without_a_policy_function_the_mode_is_full_and_the_author_empty(self):
        source = self.key_source() + self.key_stubs()
        source = source.replace(self.key_stubs(), """
setup_tree() { :; }
git() {
  if [ "$1" = diff ]; then return 0; fi
  if [ "$1" = rev-parse ] && [ "$2" = HEAD ]; then echo head; return 0; fi
  if [ "$1" = rev-parse ] && [ "$2" = origin/main ]; then echo base; return 0; fi
  return 1
}
gh() {
  printf called >> "$W/gh-calls"
}
log() { :; }
""")
        result = self.run_shell(source, 'publication_gate --key')
        executed = self.run_shell(source, 'publication_gate --executed full ""')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(executed.returncode, 0, executed.stderr)
        self.assertEqual(result.stdout, executed.stdout)
        self.assertEqual(result.stderr, "")
        calls = (self.work / "gh-calls").read_text() if (self.work / "gh-calls").exists() else ""
        self.assertEqual(calls, "")

    def test_publication_reuses_head_when_key_is_unchanged(self):
        source = self.key_source() + "\n" + self.key_stubs() + '''
local_gate() {
  printf called > "$W/local-gate-called"
  return 1
}
gate_only_infra() {
  return 0
}
'''
        key = self.policy_key()
        (self.work / "publication-gate-head").write_text(key + "\n")
        result = self.run_shell(source, "publication_gate", {"LAST_GATE_MODE": "cached"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertFalse((self.work / "publication-gate-pending").exists())
        self.assertFalse((self.work / "log").exists())
        self.assertFalse((self.work / "local-gate-called").exists())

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
            with self.assertRaises(ValueError) as error:
                read_prep(copied_root / "prep.sh")
            self.assertEqual(
                str(error.exception), "changed prep closure member: sup/prep/publication.sh",
            )




if __name__ == "__main__":
    unittest.main()
