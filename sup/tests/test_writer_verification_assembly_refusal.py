"""Typed admission outcomes for a refused writer body assembly."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import shutil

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
  if [ "{case}" = bad-created ]; then printf 'bad-date';
  elif [ "{case}" = legacy ]; then printf '2020-01-01T00:00:00Z';
  else printf '2026-11-20T00:00:00Z'; fi
}}
mkdir -p .autopilot
la_get() {{
  case "$1" in
    by-pr/7)
      case "{case}" in map-44|legacy) return 44;; map-255|unreadable) return 255;; esac
      printf '%s' "${{MAP_TEXT:-TASK}}" ;;
    TASK/latest.md) case "{case}" in archive-44) return 44;; archive-45) return 45;; esac; printf 'admission';;
    TASK/latest.meta)
      if [ "{case}" = bad-meta ]; then printf 'not: [valid';
      else printf 'task_code: TASK\\nsha256: %s\\n' "$(printf admission | sha256sum | cut -d' ' -f1)"; fi;;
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
        result = subprocess.run(
            ["bash", "-c", f"W={self.work}; LA_ARCH={self.archive}; BALOOT_HOST=khalidWorks; . {LIBRARY}; la_get leaf; echo $?"],
            text=True, capture_output=True, timeout=20,
        )
        self.assertEqual(result.stdout.strip(), "45")
        self.assert_result("archive-45", "1|authority-invalid|")

    def test_created_at_parse_failure_is_authority_invalid(self):
        self.assert_result("bad-created", "1|authority-invalid|")

    def test_invalid_mapping_text_is_authority_invalid(self):
        self.assert_result("invalid-map", "1|authority-invalid|", 'MAP_TEXT="../bad"')

    def test_both_admission_copy_failures_are_transport_errors(self):
        # Exercise the la_load_pr retrieval copy and transition frozen copy.
        self.assert_result("valid", "1|transport-error|", 'cp() { return 1; }')
        script = f'''
W={self.work}
R=owner/repo
LA_ARCH={self.archive}
. {LIBRARY}
la_get() {{ printf TASK; }}
la_load_pr() {{ LA_TC=TASK; LA_LOAD_RESULT=modern; return 0; }}
cp() {{ return 1; }}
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



if __name__ == "__main__":
    unittest.main()
