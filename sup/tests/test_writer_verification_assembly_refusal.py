"""Typed admission outcomes for a refused writer body assembly."""
# LIBRARY_ADMISSION: child execution | Python@3.12 subprocess | subprocess.run with argv and timeout |
#   Python 3.12 Library Reference, subprocess, checked 2026-11-26 |
#   sup/tests/test_writer_verification_assembly_refusal.py
# LIBRARY_ADMISSION: interpreter selection | Python@3.12 sys | sys.executable |
#   Python 3.12 Library Reference, sys, checked 2026-11-26 | sup/tests/test_writer_verification_assembly_refusal.py
# LIBRARY_ADMISSION: fixture paths | Python@3.12 pathlib | Path/read_text/write_text |
#   Python 3.12 Library Reference, pathlib, checked 2026-11-26 | sup/tests/test_writer_verification_assembly_refusal.py
# LIBRARY_ADMISSION: fixture digest | Python@3.12 hashlib | hashlib.sha256 |
#   Python 3.12 Library Reference, hashlib, checked 2026-11-26 | sup/tests/test_writer_verification_assembly_refusal.py
# LIBRARY_ADMISSION: fixture isolation | Python@3.12 tempfile | TemporaryDirectory |
#   Python 3.12 Library Reference, tempfile, checked 2026-11-26 |
#   sup/tests/test_writer_verification_assembly_refusal.py
# LIBRARY_ADMISSION: fixture metadata | Python@3.12 json | json.dumps/json.loads |
#   Python 3.12 Library Reference, json, checked 2026-11-26 |
#   sup/tests/test_writer_verification_assembly_refusal.py
# LIBRARY_ADMISSION: fixture copy | Python@3.12 shutil | shutil.copyfile/copytree |
#   Python 3.12 Library Reference, shutil, checked 2026-11-26 |
#   sup/tests/test_writer_verification_assembly_refusal.py
import json
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import shutil

from sup.tests.test_polish3_b1_prep import Prep, function

ROOT = Path(__file__).resolve().parents[2]
LIBRARY = ROOT / "sup/prep/library-admission.sh"


class AdmissionClassification(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.work = self.root / "work"
        self.archive = self.root / "archive"
        self.work.mkdir()
        self.archive.mkdir()
        (self.root / "autopilot").mkdir()

    def lookup(self, case, command=""):
        script = f'''
set +e
W={self.work!s}
R=owner/repo
LA_ARCH={self.archive!s}
. {LIBRARY!s}
gh() {{
          [ "{case}" != gh-failure ] || return 1
  if [ "{case}" = bad-created ]; then
    printf 'bad-date'
  elif [ "{case}" = legacy ]; then
    printf '2020-01-01T00:00:00Z'
  else
    printf '2026-11-20T00:00:00Z'
  fi
}}
mkdir -p .autopilot
la_get() {{
  case "$1" in
    by-pr/7)
      case "{case}" in
        map-44|legacy)
          return 44
          ;;
        map-255|unreadable)
          return 255
          ;;
      esac
      printf '%s' "${{MAP_TEXT:-TASK}}"
      ;;
    TASK/latest.md)
      case "{case}" in
        archive-44)
          return 44
          ;;
        archive-45)
          return 45
          ;;
      esac
      printf 'admission'
      ;;
    TASK/latest.meta)
      if [ "{case}" = bad-meta ]; then
        printf 'not: [valid'
      else
        printf 'task_code: TASK\\nsha256: %s\\n' "$(printf admission | sha256sum | cut -d' ' -f1)"
      fi
      ;;
  esac
}}
{command}
la_load_pr 7
status=$?
printf '%s|%s|%s' "$status" "$LA_LOAD_RESULT" "$LA_TC"
'''
        result = subprocess.run(
            ["bash", "-c", script], cwd=self.root, text=True,
            capture_output=True, timeout=20,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.rsplit("\n", 1)[-1]

    def assert_result(self, case, expected, command=""):
        self.assertEqual(self.lookup(case, command), expected)

    def test_mapping_lookup_44_is_authority_missing(self):
        self.assert_result("map-44", "1|authority-missing|")

    def test_mapping_lookup_255_is_transport_error(self):
        self.assert_result("map-255", "1|transport-error|")

    def test_unreadable_mapping_parent_is_transport_error(self):
        self.assert_result("unreadable", "1|transport-error|")

    def test_mapped_archive_lookup_44_is_authority_missing(self):
        self.assert_result("archive-44", "1|authority-missing|")

    def test_nonregular_archive_leaf_is_authority_invalid(self):
        target = self.archive / "leaf"
        target.mkdir()
        (target / "marker").write_text("directory")
        script = (
            f"W={self.work}\n"
            f"LA_ARCH={self.archive}\n"
            "BALOOT_HOST=khalidWorks\n"
            f". {LIBRARY}\n"
            "la_get leaf\n"
            "echo $?"
        )
        result = subprocess.run(
            ["bash", "-c", script],
            text=True, capture_output=True, timeout=20,
        )
        self.assertEqual(result.stdout.strip(), "45")
        self.assert_result("archive-45", "1|authority-invalid|")
        remote = subprocess.run(
            ["bash", "-c", f'''
W={self.work}
LA_ARCH={self.archive}
BALOOT_HOST=sknana
KW_SSH=kw_ssh
kw_ssh() {{
  case "$1" in
    *'test -f'*'exit 45'*)
      return 45
      ;;
    *)
      return 1
      ;;
  esac
}}
. {LIBRARY}
la_get leaf
printf '%s|%s' "$?" "$BALOOT_HOST"
'''], text=True, capture_output=True, timeout=20,
        )
        self.assertEqual(remote.stdout, "45|sknana")

    def test_created_at_parse_failure_is_authority_invalid(self):
        self.assert_result("bad-created", "1|authority-invalid|")

    def test_invalid_mapping_text_is_authority_invalid(self):
        self.assert_result("invalid-map", "1|authority-invalid|", 'MAP_TEXT="../bad"')

    def test_both_admission_copy_failures_are_transport_errors(self):
        # Exercise the la_load_pr retrieval copy and transition frozen copy.
        self.assert_result("valid", "1|transport-error|", "cp() {\n  return 1\n}")
        script = f'''
W={self.work}
R=owner/repo
LA_ARCH={self.archive}
. {LIBRARY}
la_get() {{
  printf TASK
}}
la_load_pr() {{
  LA_TC=TASK
  LA_LOAD_RESULT=modern
  return 0
}}
cp() {{
  return 1
}}
la_transition_pr 7 legacy
printf '%s|%s' "$?" "$LA_LOAD_RESULT"
'''
        result = subprocess.run(["bash", "-c", script], cwd=self.root,
                                text=True, capture_output=True, timeout=20)
        self.assertEqual(result.stdout, "1|transport-error")

    def test_malformed_archive_yaml_or_digest_is_authority_invalid(self):
        self.assert_result("bad-meta", "1|authority-invalid|")

    def test_gh_pr_view_failure_is_transport_error(self):
        self.assert_result("gh-failure", "1|transport-error|")

    def test_successful_lookup_is_modern(self):
        self.assert_result("valid", "0|modern|TASK")

    def test_real_assembler_refuses_without_authority(self):
        body = self.root / "body.md"
        admission = self.root / "frozen.md"
        receipt = self.root / "receipt.json"
        fallback = self.root / "fallback.md"
        body.write_text("body without an admission record\n")
        admission.write_text("")
        fallback.write_text("")
        result = subprocess.run(
            [sys.executable, str(ROOT / "sup/author_selfcheck.py"), "--assemble",
             str(body), str(admission), str(receipt), str(fallback)],
            cwd=self.root, text=True, capture_output=True, timeout=20,
            env={key: value for key, value in os.environ.items() if key != "PYTHONPATH"},
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("body assembly refused:", result.stderr)

    def test_legacy_lookup_preserves_explicit_marker(self):
        self.assert_result("legacy", "0|legacy|")


class WriterAssemblyRefusal(unittest.TestCase):
    """Run the real round and assembler with isolated archive/service adapters."""

    git = Prep.git
    sh = Prep.sh

    def setUp(self):
        Prep.setUp(self)
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("update-ref", "refs/remotes/origin/work", "HEAD")
        self.git("checkout", "-qb", "work")
        self.base = self.git("rev-parse", "HEAD")
        (self.repo / ".git/info/exclude").write_text(".autopilot/\n")
        (self.repo / ".autopilot/task-packet.md").write_text(
            'EXPECTED_FILES: ["source"]\nSAFETY_CHECK: same repair\n')
        (self.repo / ".autopilot/pr-body-current.md").write_text("body without admission\n")
        (self.repo / ".autopilot/round-verdict.json").write_text(
            '{"verdict":"NEEDS_SUPERVISOR","blocker":"OUTSIDE_SANDBOX_VERIFICATION",'
            '"paths":["source"],"reason":"fixture"}\n')
        (self.repo / "source").write_text("repair\n")
        self.git("add", "source")
        self.git("commit", "-qm", "writer repair")
        self.git("update-ref", "refs/remotes/origin/main", self.base)
        for name in ("nochange_preflight.py", "primary_evidence.py", "pr_lifecycle.py"):
            shutil.copyfile(ROOT / "sup" / name, self.root / "tools/sup" / name)
        shutil.copytree(ROOT / "sup/author_check_result", self.root / "tools/sup/author_check_result")
        shutil.copyfile(ROOT / "sup/author_selfcheck.py", self.root / "tools/sup/author_selfcheck.py")
        shutil.copytree(ROOT / "sup/repair_lifecycle", self.root / "tools/sup/repair_lifecycle", dirs_exist_ok=True)
        (self.root / "tools/sup").joinpath("nochange_preflight.py").write_bytes(
            (ROOT / "sup/nochange_preflight.py").read_bytes())
        (self.root / "tools/prep.sh").write_text("fixture\n")
        (self.root / "tools/gate.sh").write_text("fixture\n")
        (self.root / "tools/gate-summary.sh").write_text("fixture\n")
        (self.root / "work/libadmit-frozen.md").write_text("")
        setup_paths = (
            "package.json", "package-lock.json", "apps/api/package.json",
            "apps/api/package-lock.json", "apps/api/prisma", "prisma",
            "apps/mobile/pubspec.yaml", "apps/mobile/pubspec.lock",
        )
        setup_tree = subprocess.check_output(
            ["git", "ls-tree", "-r", "HEAD", "--", *setup_paths],
            cwd=self.repo,
        )
        (self.root / "work/setup-tree").write_text(
            hashlib.sha256(setup_tree).hexdigest()
        )
        (self.root / "work/setup-db-port").write_text("")
        (self.root / "state/required-7.txt").write_text("\n")
        (self.root / "archive/TASK").mkdir(parents=True)
        (self.root / "archive/by-pr").mkdir()
        (self.root / "archive/by-pr/7").write_text("TASK")
        admission = b"LIBRARY_ADMISSION: frozen\n"
        (self.root / "archive/TASK/latest.md").write_bytes(admission)
        meta = {"task_code": "TASK", "sha256": hashlib.sha256(admission).hexdigest()}
        (self.root / "archive/TASK/latest.meta").write_text(json.dumps(meta))
        (self.root / "work/events").write_text("")
        (self.root / "state/events").write_text("")

    def run_round(self, case="missing", before="", check_rc="1"):
        helpers = "\n".join(function(name) for name in (
            "writer_verification_check", "writer_verification_attempt", "writer_verification_round",
            "writer_verification_alert", "writer_verification_capture", "task_incident", "setup_tree"))
        script = r'''
set -uo pipefail
S="$CASE/state"
W="$CASE/work"
D="$CASE/tools"
R=owner/repo
LA_ARCH="$CASE/archive"
BALOOT_HOST=khalidWorks
fixpr=7
br=work
FIX_START_HEAD=BASE
WRITER_VERIFICATION_BASE=$FIX_START_HEAD
log(){
  echo "$*" >> "$S/events"
}
claim_fence(){
  :
}
timeout(){
  shift
  echo checker >> "$S/events"
  "$@"
}
codex_run(){
  echo codex-run >> "$S/events"
}
writer_admission_before(){
  echo writer-admission-before >> "$S/events"
}
writer_admission_after(){
  echo writer-admission-after >> "$S/events"
}
wake_sup(){
  echo "wake $*" >> "$S/events"
}
local_gate(){
  echo gate >> "$S/events"
  return 1
}
fix_escalate(){
  echo "escalate $*" >> "$S/events"
}
. "$LIBRARY"
_la_get_fn=$(declare -f la_get | sed '1s/la_get/la_get_real/')
eval "$_la_get_fn"
gh(){
  if [ "$CASE_KIND" = legacy ]; then
    printf '2020-01-01T00:00:00Z'
  else
    printf '2026-11-20T00:00:00Z'
  fi
}
la_get(){
  echo "archive-read $1" >> "$S/events"
  case "$CASE_KIND:$1" in
    mapping-*:by-pr/7)
      la_get_real "$1"
      return $?
      ;;
  esac
  case "$1" in
    by-pr/7)
      case "$CASE_KIND" in
        missing|legacy)
          return 44
          ;;
        transport)
          return 255
          ;;
        invalid)
          printf '../bad'
          return 0
          ;;
        *)
          printf 'TASK'
          return 0
          ;;
      esac
      ;;
    TASK/latest.md)
      cat "$CASE/archive/TASK/latest.md"
      ;;
    TASK/latest.meta)
      cat "$CASE/archive/TASK/latest.meta"
      ;;
  esac
}
writer_verification_capture(){
  TASK_INCIDENT="$S/custody"
  mkdir -p "$TASK_INCIDENT"
  echo capture >> "$S/events"
}
'''
        script += helpers + r'''
_attempt_fn=$(declare -f writer_verification_attempt |
  sed '1s/writer_verification_attempt/_writer_verification_attempt_real/')
eval "$_attempt_fn"
writer_verification_attempt(){
  if [ "$1" = finish ]; then
    echo finish >> "$S/events"
  fi
  _writer_verification_attempt_real "$@"
}
''' + before + r'''
writer_verification_round
printf 'round_rc=%s\n' "$?"
'''
        script = script.replace("FIX_START_HEAD=BASE", "FIX_START_HEAD=" + self.base)
        script = script.replace('"$LIBRARY"', repr(str(LIBRARY)))
        return self.sh(script, CASE_KIND=case, LIBRARY=str(LIBRARY),
                       CODEX_TASKS_DEVTOOLS=str(self.root / "missing-devtools"),
                       CHECK_RC=check_rc)

    def attempts(self):
        return list((self.root / "state/writer-verification/7").glob("*.json"))

    def assert_mapping_refusal_alerted(self, process):
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(len(self.attempts()), 1)
        row = json.loads(self.attempts()[0].read_text())
        self.assertEqual(row["status"], "ADMISSION_AUTHORITY_MISSING")
        events = (self.root / "state/events").read_text().splitlines()
        self.assertEqual(sum(event.startswith("wake ") for event in events), 1)

    def run_mapping_round(self):
        return self.run_round("mapping-malformed")

    def test_mapping_directory_is_typed_and_alerted(self):
        mapping = self.root / "archive/by-pr/7"
        mapping.unlink()
        mapping.mkdir()
        self.assert_mapping_refusal_alerted(self.run_mapping_round())

    def test_mapping_fifo_is_typed_and_alerted(self):
        mapping = self.root / "archive/by-pr/7"
        mapping.unlink()
        os.mkfifo(mapping)
        self.assert_mapping_refusal_alerted(self.run_mapping_round())

    def test_mapping_dangling_symlink_is_typed_and_alerted(self):
        mapping = self.root / "archive/by-pr/7"
        mapping.unlink()
        mapping.symlink_to("missing-mapping-target")
        self.assert_mapping_refusal_alerted(self.run_mapping_round())

    def test_missing_frozen_authority_is_typed_and_retained(self):
        p = self.run_round()
        self.assertEqual(p.returncode, 0, p.stderr)
        row = json.loads(self.attempts()[0].read_text())
        self.assertEqual(row["status"], "ADMISSION_AUTHORITY_MISSING")
        archive = self.attempts()[0].with_suffix("")
        self.assertTrue((archive / "pr-body-current.md").is_file())
        self.assertTrue((archive / "libadmit-frozen.md").is_file())
        self.assertIn("body assembly refused:", (archive / "writer-verification-checks.log").read_text())
        self.assertIn("wake ", (self.root / "state/events").read_text())

    def test_assembly_refusal_archives_assembler_diagnostic(self):
        p = self.run_round()
        self.assertEqual(p.returncode, 0, p.stderr)
        archive = self.attempts()[0].with_suffix("")
        log = archive / "writer-verification-checks.log"
        self.assertIn("body assembly refused:", log.read_text())

    def test_assembler_failure_with_verified_authority_is_typed(self):
        (self.root / "work/libadmit-frozen.md").write_text("LIBRARY_ADMISSION: frozen\n")
        (self.root / "archive/TASK/latest.md").write_text("LIBRARY_ADMISSION: frozen\n")
        (self.root / "work/body-assembly.json").mkdir()
        p = self.run_round("modern")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(self.attempts()[0].read_text())["status"],
                         "ADMISSION_BODY_REPAIR_UNAVAILABLE")

    def test_admission_authority_check_never_calls_codex(self):
        p = self.run_round("missing", 'codex_run(){\n  echo forbidden >> "$S/events"\n}\n')
        self.assertEqual(p.returncode, 0, p.stderr)
        events = (self.root / "state/events").read_text()
        self.assertNotIn("codex-run", events)
        self.assertNotIn("forbidden", events)
        self.assertNotIn("writer-admission-before", events)
        self.assertNotIn("writer-admission-after", events)

    def test_admission_transport_error_remains_retryable_without_attempt(self):
        p = self.run_round("transport")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.attempts(), [])

    def test_malformed_frozen_authority_is_typed_and_retained(self):
        p = self.run_round("invalid")
        self.assertEqual(p.returncode, 0, p.stderr)
        row = json.loads(self.attempts()[0].read_text())
        self.assertEqual(row["status"], "ADMISSION_AUTHORITY_MISSING")

    def test_legacy_eligible_frozen_admission_remains_authoritative(self):
        (self.root / "work/libadmit-frozen.md").write_text("LIBRARY_ADMISSION: legacy\n")
        (self.root / "work/body-assembly.json").mkdir()
        p = self.run_round("legacy")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(self.attempts()[0].read_text())["status"],
                         "ADMISSION_BODY_REPAIR_UNAVAILABLE")
        self.assertTrue((self.root / "work/admission-legacy-7").is_file())

    def test_assembly_refusal_has_attempt_custody(self):
        p = self.run_round()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(len(self.attempts()), 1)
        self.assertNotEqual(json.loads(self.attempts()[0].read_text())["status"], "running")
        recovery = list((self.root / "state").glob("task-incident-*"))
        self.assertEqual(len(recovery), 1)
        self.assertTrue((recovery[0] / "incident").is_file())

    def test_assembly_refusal_never_reaches_checks_or_publish(self):
        p = self.run_round(
            "missing",
            'local_gate(){\n  echo forbidden >> "$S/events"\n  return 0\n}\n',
        )
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("round_rc=1", p.stdout)
        row = json.loads(self.attempts()[0].read_text())
        self.assertEqual(row["status"], "ADMISSION_AUTHORITY_MISSING")
        events = (self.root / "state/events").read_text()
        self.assertNotIn("gate", events)
        self.assertNotIn("forbidden", events)
        self.assertNotIn("checker", events.splitlines())

    def test_checker_failure_keeps_checks_failed_status(self):
        admission = "LIBRARY_ADMISSION: frozen\n"
        (self.root / "work/libadmit-frozen.md").write_text(admission)
        (self.repo / ".autopilot/pr-body-current.md").write_text(admission)
        p = self.run_round("success", check_rc="1")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(self.attempts()[0].read_text())["status"], "checks-failed")

    def test_stubbed_assembler_success_never_loads_authority(self):
        admission = "LIBRARY_ADMISSION: frozen\n"
        (self.root / "work/libadmit-frozen.md").write_text(admission)
        (self.repo / ".autopilot/pr-body-current.md").write_text(admission)
        p = self.run_round("success", check_rc="1")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("archive-read ", (self.root / "state/events").read_text())

    def test_repeated_assembly_refusal_is_blocked_not_refinished(self):
        first = self.run_round()
        self.assertEqual(first.returncode, 0, first.stderr)
        before = len(list((self.root / "state/writer-verification/7").glob("*.json")))
        second = self.run_round()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("round_rc=1", second.stdout)
        after = len(list((self.root / "state/writer-verification/7").glob("*.json")))
        self.assertEqual(before, after)
        self.assertEqual(json.loads(self.attempts()[0].read_text())["status"],
                         "ADMISSION_AUTHORITY_MISSING")
        events = (self.root / "state/events").read_text().splitlines()
        self.assertEqual(sum(event.startswith("wake ") for event in events), 2)
        self.assertEqual(events.count("finish"), 1)

    def test_identical_restore_after_checks_failed_is_suppressed(self):
        admission = "LIBRARY_ADMISSION: frozen\n"
        (self.root / "work/libadmit-frozen.md").write_text(admission)
        (self.repo / ".autopilot/pr-body-current.md").write_text("body\n")
        first = self.run_round("success", check_rc="1")
        self.assertEqual(first.returncode, 0, first.stderr)
        archive = self.attempts()[0].with_suffix("")
        assembled = (archive / "pr-body-current.md").read_bytes()
        (self.repo / ".autopilot/pr-body-current.md").write_bytes(assembled)
        (self.repo / ".autopilot/TASK-libadmit.md").write_text("retrieved\n")
        (self.root / "work/libadmit-retrieved.md").write_text("retrieved\n")
        (self.root / "work/admission-legacy-7").write_text("legacy\n")
        second = self.run_round("success", check_rc="1")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(len(self.attempts()), 1)
        key = self.attempts()[0].stem
        self.assertEqual(json.loads(self.attempts()[0].read_text())["key"], key)
        (self.repo / ".autopilot/pr-body-current.md").write_text("changed narrative\n")
        third = self.run_round("success", check_rc="1")
        self.assertEqual(third.returncode, 0, third.stderr)
        self.assertEqual(len(self.attempts()), 2)
        events = (self.root / "state/events").read_text().splitlines()
        self.assertEqual(events.count("checker"), 2)



if __name__ == "__main__":
    unittest.main()
