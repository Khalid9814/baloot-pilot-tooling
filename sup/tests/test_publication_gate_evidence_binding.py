"""Publication executor and evidence binding tests."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from sup.tests.support.publication_gate_mode_binding import PublicationHarness, ROOT, function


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
    --executed)
      printf '%s %s\n' "${2:-full}" "${3:-}" >> "$W/executed"
      [ "${EXECUTED_RC:-0}" = 0 ] || return "$EXECUTED_RC"
      if [ "${ECHO_EXECUTED_MODE:-0}" = 1 ]; then
        printf '%s\\n' "${2:-full}"
      else
        printf '%s\\n' "$EXECUTED_KEY"
      fi
      ;;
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

    def test_wrapper_writes_proof_and_defaults_proof_mode_to_heavy(self):
        result = self.run_local({
            "KEY_BEFORE": "same", "KEY_AFTER": "same", "EXECUTED_KEY": "same", "EXEC_MODE": "",
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "publication-gate-pending").read_text(), "same\nheavy\n")

    def test_wrapper_clears_stale_publication_state_before_running(self):
        result = self.run_local(
            {
                "KEY_BEFORE": "same", "KEY_AFTER": "same", "EXECUTED_KEY": "same",
                "LAST_GATE_MODE": "stale", "GATE_LIGHT_AUTHOR": "stale",
            },
            {"publication-gate-head": "stale\n", "publication-gate-pending": "stale\n"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.work / "publication-gate-head").exists())
        self.assertEqual((self.work / "publication-gate-pending").read_text(), "same\nheavy\n")
        self.assertEqual((self.work / "executor").read_text(), "1|x:|x:\n")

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
        for status, seeded in (
            (7, None),
            (9, {"publication-gate-head": "stale\n", "publication-gate-pending": "old-proof\n"}),
        ):
            result = self.run_local(
                {
                    "KEY_BEFORE": "same", "KEY_AFTER": "same", "EXECUTED_KEY": "same",
                    "EXEC_RC": str(status),
                },
                seeded,
            )
            self.assertEqual(result.returncode, status)
            self.assertFalse((self.work / "publication-gate-pending").exists())
        self.assertFalse((self.work / "publication-gate-head").exists())

    def test_a_failing_executed_key_refuses_the_cache_without_a_mode_message(self):
        result = self.run_local(
            {
                "KEY_BEFORE": "same", "KEY_AFTER": "same", "EXECUTED_KEY": "same",
                "EXECUTED_RC": "8",
            },
        )
        self.assertEqual(result.returncode, 1)
        message = (self.work / "log").read_text() if (self.work / "log").exists() else ""
        self.assertEqual(message, "")
        self.assertFalse((self.work / "publication-gate-pending").exists())

    def test_executor_receipt_preserves_mode_author_and_default(self):
        for mode, author in (("light", "worker"), ("full", ""), ("", "")):
            result = self.run_local({
                "KEY_BEFORE": "full", "KEY_AFTER": "full", "EXECUTED_KEY": "full",
                "EXEC_MODE": mode, "EXEC_AUTHOR": author,
            })
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "executed").read_text(), "light worker\nfull \nfull \n")
        self.assertEqual((self.work / "publication-gate-pending").read_text(), "full\nheavy\n")

    def test_wrapper_does_not_resolve_metadata_a_second_time(self):
        source = self.local_source() + '''
gate_light_authorized() {
  printf '%s\\n' "$*" >> "$W/gh-calls"
  return 1
}
gh() {
  printf '%s\\n' "$*" >> "$W/gh-calls"
}
'''
        result = self.run_shell(
            source,
            "local_gate",
            {
                "KEY_BEFORE": "same", "KEY_AFTER": "same", "EXECUTED_KEY": "same",
                "LAST_GATE_MODE": "stale", "GATE_LIGHT_AUTHOR": "stale",
            },
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "executor").read_text(), "1|x:|x:\n")
        calls = (self.work / "gh-calls").read_text() if (self.work / "gh-calls").exists() else ""
        self.assertEqual(calls, "")


class EvidenceOrdering(PublicationHarness):
    def test_promotion_records_evidence_before_head_and_consumes_proof(self):
        key = self.policy_key()
        (self.work / "publication-gate-pending").write_text(key + "\nlight\n")
        source = self.key_source() + self.key_stubs() + '''
record_gate_pass() {
  [ ! -e "$W/publication-gate-head" ] || return 8
  printf record >> "$W/order"
  printf '%s\\n' "$LAST_GATE_MODE" > "$W/recorded-mode"
}
'''
        result = self.run_shell(source, "publication_gate", {"LAST_GATE_MODE": "stale"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "order").read_text(), "record")
        self.assertEqual((self.work / "publication-gate-head").read_text(), key + "\n")
        self.assertFalse((self.work / "publication-gate-pending").exists())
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
  printf '%s\\n' "$LAST_GATE_MODE" > "$W/recorded-mode"
  printf record > "$W/recorded"
}
'''
        expected = self.policy_key()
        result = self.run_shell(source, "publication_gate")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "recorded").read_text(), "record")
        self.assertEqual((self.work / "recorded-mode").read_text(), "heavy\n")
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
  [ ! -e "$W/publication-gate-head" ] || return 8
  printf record > "$W/order"
}
'''
        result = self.run_shell(source, "publication_gate")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "publication-gate-head").read_text(), proof_key + "\n")
        self.assertEqual((self.work / "order").read_text(), "record")
        self.assertFalse((self.work / "publication-gate-pending").exists())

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
local_gate() {
  unset LAST_GATE_MODE
  if [ "$WRITE_PROOF" = yes ]; then
    printf 'proof\\nheavy\\n' > "$W/publication-gate-pending"
  else
    printf changed > "$W/setup-tree"
  fi
}
record_gate_pass() {
  printf record > "$W/recorded"
}
'''
        for write_proof in ("no", "yes"):
            with self.subTest(write_proof=write_proof):
                (self.work / "log").unlink(missing_ok=True)
                (self.work / "recorded").unlink(missing_ok=True)
                result = self.run_shell(source, "publication_gate", {"WRITE_PROOF": write_proof})
                self.assertEqual(result.returncode, 1)
                self.assertEqual(
                    (self.work / "log").read_text() if (self.work / "log").exists() else "",
                    "publication authority changed during the gate; no cached pass\n",
                )
                self.assertFalse((self.work / "publication-gate-head").exists())
                self.assertFalse((self.work / "recorded").exists())
                if write_proof == "no":
                    self.assertFalse((self.work / "publication-gate-pending").exists())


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

    def test_revocation_during_a_stubbed_gate_cannot_cache_a_pass(self):
        (self.work / "publication-gate-head").write_text("stale-head\n")
        source = self.prep_source() + '''
setup_tree() { :; }
publication_gate() {
  if [ "$1" = --key ]; then
    KEY_CALLS=$(cat "$W/key-calls" 2>/dev/null || echo 0)
    KEY_CALLS=$(( KEY_CALLS + 1 ))
    printf '%s\\n' "$KEY_CALLS" > "$W/key-calls"
    if [ "$KEY_CALLS" = 1 ]; then echo before; else echo revoked; fi
    return 0
  fi
  return 1
}
gate_and_fix() {
  return 0
}
record_gate_pass() { :; }
'''
        result = self.run_shell(source, "prep_gate_and_fix")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.work / "publication-gate-head").exists())


class SealedRecords(PublicationHarness):
    def test_closure_verifier_accepts_the_sealed_publication_source(self):
        with tempfile.TemporaryDirectory() as directory:
            copied_root = Path(directory) / "candidate"
            shutil.copytree(
                ROOT,
                copied_root,
                ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", "node_modules"),
            )
            self.assertFalse((copied_root / ".git").exists())
            result = subprocess.run(
                ["python3", "-B", "sup/checks/verify_prep_extraction.py", str(copied_root)],
                cwd=copied_root,
                text=True,
                capture_output=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
