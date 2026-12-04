"""Publication cache keys bind the actual executor decision and evidence."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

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
        self.assertEqual(
            result.stdout.strip(),
            self.policy_key({"OWNER_GRANT": "yes", "GH_AUTHOR": "worker"}),
        )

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
            ({"OWNER_GRANT": "yes", "GH_AUTHOR": "worker"}, "light author decision"),
        )
        for env, label in cases:
            self.assertNotEqual(baseline, self.policy_key(env), label)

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

    def test_mode_and_author_are_both_policy_key_inputs(self):
        full = self.policy_key()
        light_worker = self.policy_key({"OWNER_GRANT": "yes", "GH_AUTHOR": "worker"})
        light_other = self.policy_key({"OWNER_GRANT": "yes", "GH_AUTHOR": "other"})
        self.assertNotEqual(full, light_worker)
        self.assertNotEqual(light_worker, light_other)

    def test_light_author_resolution_uses_fresh_metadata(self):
        source = self.key_source() + self.key_stubs() + '''
gate_light_authorized() {
  printf '%s\\n' "${GH_NOCACHE:-unset}" > "$W/metadata-cache"
  GATE_LIGHT_AUTHOR=worker
  return 0
}
'''
        result = self.run_shell(source, "publication_gate --key")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "metadata-cache").read_text(), "1\n")

    def test_task_code_changes_the_policy_key(self):
        baseline = self.policy_key()
        (self.work / "task.md").write_text("TASK_CODE: OTHER\n")
        self.assertNotEqual(baseline, self.policy_key())

    def test_pr_number_changes_the_policy_key(self):
        self.assertNotEqual(self.policy_key(), self.policy_key({"pr": "707"}))

    def test_task_payload_changes_the_policy_key(self):
        self.assertNotEqual(self.policy_key(), self.policy_key({"BALOOT_TASK": "task-705"}))

    def test_executed_mode_changes_the_policy_key(self):
        full = self.run_shell(self.key_source() + self.key_stubs(), 'publication_gate --executed full ""')
        light = self.run_shell(self.key_source() + self.key_stubs(), 'publication_gate --executed light ""')
        self.assertEqual(full.returncode, 0, full.stderr)
        self.assertEqual(light.returncode, 0, light.stderr)
        self.assertNotEqual(full.stdout, light.stdout)

    def test_executed_author_changes_the_policy_key(self):
        worker = self.run_shell(self.key_source() + self.key_stubs(), 'publication_gate --executed light worker')
        other = self.run_shell(self.key_source() + self.key_stubs(), 'publication_gate --executed light other')
        self.assertEqual(worker.returncode, 0, worker.stderr)
        self.assertEqual(other.returncode, 0, other.stderr)
        self.assertNotEqual(worker.stdout, other.stdout)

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
            with self.assertRaisesRegex(ValueError, "changed prep closure member"):
                read_prep(copied_root / "prep.sh")


class ExecutorContract(PublicationHarness):
    def local_source(self):
        return function("local_gate") + '''
publication_gate() {
  case "$1" in
    --key)
      KEY_CALLS=$(cat "$W/key-calls" 2>/dev/null || echo 0)
      KEY_CALLS=$((KEY_CALLS + 1))
      printf '%s\\n' "$KEY_CALLS" > "$W/key-calls"
      if [ "$KEY_CALLS" = 1 ]; then
        printf '%s\\n' "$KEY_BEFORE"
      else
        printf '%s\\n' "$KEY_AFTER"
      fi
      ;;
    --executed) printf '%s\\n' "$EXECUTED_KEY" ;;
  esac
}
prep_local_gate() {
  printf '%s|' "${GH_NOCACHE:-unset}" > "$W/executor"
  printf '%s:' "${LAST_GATE_MODE+x}" >> "$W/executor"
  printf '%s|' "$LAST_GATE_MODE" >> "$W/executor"
  printf '%s:' "${GATE_LIGHT_AUTHOR+x}" >> "$W/executor"
  printf '%s\\n' "$GATE_LIGHT_AUTHOR" >> "$W/executor"
  LAST_GATE_MODE=${EXEC_MODE-heavy}
  GATE_LIGHT_AUTHOR=${EXEC_AUTHOR:-}
  return "${EXEC_RC:-0}"
}
git() {
  [ "$1" != diff ] || [ "${GIT_DIRTY:-0}" = 0 ]
}
log() {
  printf '%s\\n' "$*" >> "$W/log"
}
'''

    def run_local(self, env=None, seeded=None):
        for name, value in (seeded or {}).items():
            (self.work / name).write_text(value)
        return self.run_shell(self.local_source(), "local_gate", env)

    def test_wrapper_rejects_a_different_executed_gate(self):
        result = self.run_local({
            "KEY_BEFORE": "before", "KEY_AFTER": "before", "EXECUTED_KEY": "other",
        })
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            (self.work / "log").read_text(),
            "executed gate mode differs from the publication decision\n",
        )

    def test_wrapper_mismatch_refusal_has_exact_message(self):
        result = self.run_local({
            "KEY_BEFORE": "before", "KEY_AFTER": "before", "EXECUTED_KEY": "other",
        })
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            (self.work / "log").read_text().strip(),
            "executed gate mode differs from the publication decision",
        )

    def test_wrapper_writes_proof_and_defaults_proof_mode_to_heavy(self):
        result = self.run_local({
            "KEY_BEFORE": "same", "KEY_AFTER": "same", "EXECUTED_KEY": "same", "EXEC_MODE": "",
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.work / "publication-gate-pending").is_file())
        self.assertEqual((self.work / "publication-gate-pending").read_text(), "same\nheavy\n")

    def test_wrapper_clears_stale_publication_state_before_running(self):
        result = self.run_local(
            {"KEY_BEFORE": "same", "KEY_AFTER": "same", "EXECUTED_KEY": "same"},
            {"publication-gate-head": "stale\n", "publication-gate-pending": "stale\n"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.work / "publication-gate-head").exists())
        self.assertEqual((self.work / "publication-gate-pending").read_text(), "same\nheavy\n")

    def test_wrapper_resets_mode_and_author_before_executor(self):
        result = self.run_local({
            "KEY_BEFORE": "same", "KEY_AFTER": "same", "EXECUTED_KEY": "same",
            "LAST_GATE_MODE": "stale", "GATE_LIGHT_AUTHOR": "stale",
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "executor").read_text(), "1|x:|x:\n")

    def test_wrapper_requests_fresh_executor_metadata(self):
        result = self.run_local({
            "KEY_BEFORE": "same", "KEY_AFTER": "same", "EXECUTED_KEY": "same",
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "executor").read_text().split("|", 1)[0], "1")

    def test_wrapper_rejects_changed_inputs_or_dirty_tree(self):
        changed = self.run_local({
            "KEY_BEFORE": "before", "KEY_AFTER": "after", "EXECUTED_KEY": "before",
        })
        dirty = self.run_local({
            "KEY_BEFORE": "same", "KEY_AFTER": "same", "EXECUTED_KEY": "same", "GIT_DIRTY": "1",
        })
        self.assertEqual(changed.returncode, 1)
        self.assertEqual(dirty.returncode, 1)

    def test_wrapper_preserves_executor_failure_status_and_writes_no_proof(self):
        result = self.run_local({
            "KEY_BEFORE": "same", "KEY_AFTER": "same", "EXECUTED_KEY": "same", "EXEC_RC": "7",
        })
        self.assertEqual(result.returncode, 7)
        self.assertFalse((self.work / "publication-gate-pending").exists())


class EvidenceOrdering(PublicationHarness):
    def test_promotion_records_evidence_before_head_and_consumes_proof(self):
        key = self.policy_key()
        (self.work / "publication-gate-pending").write_text(key + "\nlight\n")
        source = self.key_source() + self.key_stubs() + '''
record_gate_pass() {
  [ ! -e "$W/publication-gate-head" ] || return 8
  printf record >> "$W/order"
}
'''
        result = self.run_shell(source, "publication_gate", {"LAST_GATE_MODE": "stale"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "order").read_text(), "record")
        self.assertEqual((self.work / "publication-gate-head").read_text(), key + "\n")
        self.assertFalse((self.work / "publication-gate-pending").exists())
        self.assertEqual(result.stdout, "")

    def test_promotion_restores_mode_from_the_proved_execution(self):
        key = self.policy_key()
        (self.work / "publication-gate-pending").write_text(key + "\nlight\n")
        source = self.key_source() + self.key_stubs() + '''
record_gate_pass() {
  printf '%s\\n' "$LAST_GATE_MODE" > "$W/recorded-mode"
}
'''
        result = self.run_shell(source, "publication_gate", {"LAST_GATE_MODE": "stale"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "recorded-mode").read_text(), "light\n")

    def test_promotion_does_not_write_head_when_record_fails(self):
        key = self.policy_key()
        (self.work / "publication-gate-pending").write_text(key + "\nlight\n")
        source = self.key_source() + self.key_stubs() + "\nrecord_gate_pass() {\n  return 9\n}\n"
        result = self.run_shell(source, "publication_gate")
        self.assertEqual(result.returncode, 1)
        self.assertFalse((self.work / "publication-gate-head").exists())
        self.assertTrue((self.work / "publication-gate-pending").exists())

    def test_final_writer_records_proof_before_head_and_consumes_pending(self):
        source = self.key_source() + self.key_stubs() + '''
LAST_GATE_MODE=heavy
prep_local_gate() {
  LAST_GATE_MODE=heavy
  return 0
}
local_gate() {
  prep_local_gate || return $?
  proof=$(publication_gate --executed full "") || return 1
  printf '%s\\n%s\\n' "$proof" heavy > "$W/publication-gate-pending"
}
record_gate_pass() {
  [ ! -e "$W/publication-gate-head" ] || return 8
  printf record >> "$W/order"
}
'''
        result = self.run_shell(source, "publication_gate")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "order").read_text(), "record")
        self.assertTrue((self.work / "publication-gate-head").exists())
        self.assertFalse((self.work / "publication-gate-pending").exists())

    def test_promotion_rejects_mismatched_pending_proof(self):
        key = self.policy_key()
        (self.work / "publication-gate-pending").write_text("stale-proof\nlight\n")
        source = self.key_source() + self.key_stubs() + '''
local_gate() {
  printf local-gate >> "$W/local-gate-called"
  printf '%s\\n%s\\n' "$EXPECTED_KEY" heavy > "$W/publication-gate-pending"
}
record_gate_pass() {
  :
}
'''
        result = self.run_shell(source, "publication_gate", {"EXPECTED_KEY": key})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.work / "local-gate-called").is_file())
        self.assertEqual((self.work / "local-gate-called").read_text(), "local-gate")
        self.assertEqual((self.work / "publication-gate-head").read_text(), key + "\n")

    def test_final_writer_falls_back_to_starting_key_when_no_proof_is_written(self):
        source = self.key_source() + self.key_stubs() + '''
local_gate() {
  rm -f "$W/publication-gate-pending"
  return 0
}
record_gate_pass() {
  printf record > "$W/recorded"
}
'''
        expected = self.policy_key()
        result = self.run_shell(source, "publication_gate")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "recorded").read_text(), "record")
        self.assertEqual((self.work / "publication-gate-head").read_text(), expected + "\n")

    def test_final_writer_uses_proof_and_not_starting_key(self):
        starting_key = self.policy_key()
        (self.work / "setup-tree").write_text("changed\n")
        proof_key = self.policy_key()
        (self.work / "setup-tree").write_text("tree\n")
        self.assertNotEqual(starting_key, proof_key)
        source = self.key_source() + self.key_stubs() + '''
prep_local_gate() {
  LAST_GATE_MODE=light
  GATE_LIGHT_AUTHOR=worker
  return 0
}
local_gate() {
  prep_local_gate || return $?
  printf changed > "$W/setup-tree"
  proof=$(publication_gate --executed full "") || return 1
  printf '%s\\nheavy\\n' "$proof" > "$W/publication-gate-pending"
}
record_gate_pass() {
  :
}
'''
        result = self.run_shell(source, "publication_gate")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "publication-gate-head").read_text(), proof_key + "\n")

    def test_final_writer_record_failure_leaves_head_unwritten(self):
        source = self.key_source() + self.key_stubs() + '''
prep_local_gate() {
  LAST_GATE_MODE=heavy
  return 0
}
local_gate() {
  prep_local_gate || return $?
  proof=$(publication_gate --executed full "") || return 1
  printf '%s\\nheavy\\n' "$proof" > "$W/publication-gate-pending"
}
record_gate_pass() {
  return 4
}
'''
        result = self.run_shell(source, "publication_gate")
        self.assertEqual(result.returncode, 1)
        self.assertFalse((self.work / "publication-gate-head").exists())

    def test_final_writer_refuses_authority_change_with_exact_message(self):
        source = self.key_source() + self.key_stubs() + '''
prep_local_gate() {
  LAST_GATE_MODE=heavy
  return 0
}
local_gate() {
  prep_local_gate
  printf 'proof\\nheavy\\n' > "$W/publication-gate-pending"
}
publication_gate_key() {
  if [ "$KEY_CALLS" = 1 ]; then
    echo start
  else
    echo other
  fi
  KEY_CALLS=$((KEY_CALLS + 1))
}
'''
        result = self.run_shell(source, "publication_gate", {"KEY_CALLS": "0"})
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            (self.work / "log").read_text(),
            "publication authority changed during the gate; no cached pass\n",
        )


class TwoPathsOneBinding(PublicationHarness):
    def prep_source(self):
        return function("prep_gate_and_fix")

    def prep_stubs(self):
        return '''
setup_tree() {
  :
}
publication_gate() {
  if [ "$1" = --key ]; then
    printf '%s\\n' "$START_KEY"
    return 0
  fi
  return 1
}
gate_and_fix() {
  printf '%s\\n' "${GATE_RC:-0}"
  return "${GATE_RC:-0}"
}
record_gate_pass() {
  return "${RECORD_RC:-0}"
}
log() {
  printf '%s\\n' "$*" >> "$W/log"
}
'''

    def run_prep_gate(self, env=None, pending=None):
        if pending is not None:
            (self.work / "publication-gate-pending").write_text(pending)
        source = self.prep_source() + self.prep_stubs()
        return self.run_shell(source, "prep_gate_and_fix", env)

    def test_prep_gate_reads_execution_proof_for_final_comparison(self):
        result = self.run_prep_gate(
            {"START_KEY": "starting", "GATE_RC": "0"},
            "proof\nlight\n",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.work / "publication-gate-head").exists())
        self.assertFalse((self.work / "publication-gate-pending").exists())

    def test_prep_gate_uses_key_fallback_when_no_executor_proof_exists(self):
        result = self.run_prep_gate({"START_KEY": "starting", "GATE_RC": "0"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "publication-gate-head").read_text(), "starting\n")

    def test_prep_gate_does_not_publish_after_evidence_record_failure(self):
        result = self.run_prep_gate(
            {"START_KEY": "starting", "GATE_RC": "0", "RECORD_RC": "1"},
            "proof\nlight\n",
        )
        self.assertEqual(result.returncode, 1)
        self.assertFalse((self.work / "publication-gate-head").exists())

    def test_prep_gate_consumes_pending_after_successful_record(self):
        result = self.run_prep_gate(
            {"START_KEY": "proof", "GATE_RC": "0"},
            "proof\nlight\n",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.work / "publication-gate-pending").exists())
        self.assertEqual((self.work / "publication-gate-head").read_text(), "proof\n")

    def test_prep_gate_preserves_gate_failure_status_and_stale_evidence(self):
        result = self.run_prep_gate(
            {"START_KEY": "starting", "GATE_RC": "7"},
            "proof\nlight\n",
        )
        self.assertEqual(result.returncode, 7)
        self.assertTrue((self.work / "publication-gate-pending").exists())
        self.assertFalse((self.work / "publication-gate-head").exists())

    def test_prep_gate_stub_without_publication_helper_keeps_legacy_result(self):
        source = self.prep_source() + '''
setup_tree() {
  :
}
gate_and_fix() {
  return 0
}
record_gate_pass() {
  printf record > "$W/recorded"
}
'''
        result = self.run_shell(source, "prep_gate_and_fix")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "recorded").read_text(), "record")
        self.assertFalse((self.work / "publication-gate-head").exists())

    def test_prep_gate_refuses_a_final_key_that_differs_from_executor_proof(self):
        source = self.prep_source() + '''
setup_tree() {
  :
}
publication_gate() {
  if [ "$1" = --key ]; then
    echo final
    return 0
  fi
  return 1
}
gate_and_fix() {
  printf 'proof\\nlight\\n' > "$W/publication-gate-pending"
  return 0
}
record_gate_pass() {
  printf record > "$W/recorded"
}
'''
        result = self.run_shell(source, "prep_gate_and_fix")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "recorded").read_text(), "record")
        self.assertFalse((self.work / "publication-gate-head").exists())


class SealedRecords(PublicationHarness):
    def test_publication_revision_reason_has_one_slice_clause(self):
        revisions = json.loads((ROOT / "sup/prep/behavior-revisions.json").read_text())
        record = next(
            row for row in revisions["behavior_revisions"]
            if row["path"] == "sup/prep/publication.sh"
        )
        clause = "Issue 705 P0-13b slice 1: bind the reusable publication pass"
        self.assertEqual(record["reason"].count(clause), 1)

    def test_closure_verifier_accepts_the_sealed_publication_source(self):
        result = subprocess.run(
            ["python3", "-B", "sup/checks/verify_prep_extraction.py"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
