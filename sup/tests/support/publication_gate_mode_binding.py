"""Shared shell fixture for publication gate binding tests."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from sup.tests.owner_fixture import write as owner_fixture

ROOT = Path(__file__).resolve().parents[3]


def function(name):
    source = (ROOT / "sup/prep/publication.sh").read_text()
    match = re.search(rf"(?ms)^{name}\(\) \{{.*?^\}}", source)
    if match is None:
        raise AssertionError(f"missing production function {name}")
    return match.group()


class PublicationHarness(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.work = self.root / "work"
        self.work.mkdir()
        self.tools = self.root / "devtools"
        self.tools.mkdir()
        self.repo = self.root / "repo"
        (self.repo / "sup").mkdir(parents=True)
        (self.repo / "gate.sh").write_text("gate\n")
        (self.repo / "gate-summary.sh").write_text("summary\n")
        (self.repo / "sup/author_selfcheck.py").write_text("selfcheck\n")
        for name in ("gate.py", "overlapcheck.py", "extra.cjs"):
            (self.tools / name).write_text(name)
        (self.work / "task.md").write_text("TASK_CODE: SAFE\n")
        (self.work / "setup-tree").write_text("tree\n")
        self.owner = owner_fixture(self.root)
        (self.root / "state").mkdir()
        self.env = {
            "W": str(self.work),
            "S": str(self.root / "state"),
            "D": str(self.repo),
            "R": "KhalidWorks/Autopilot-tooling",
            "CODEX_TASKS_DEVTOOLS": str(self.tools),
            **self.owner,
        }

    def run_shell(self, source, tail, env=None):
        allowed = ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "TZ")
        selected = {key: os.environ[key] for key in allowed if key in os.environ}
        selected.update(self.env)
        selected.update(env or {})
        selected["PATH"] = "/usr/bin:/bin"
        return subprocess.run(
            ["bash", "--noprofile", "--norc", "-c", source + "\n" + tail],
            cwd=self.work,
            env=selected,
            text=True,
            capture_output=True,
            timeout=30,
        )

    def key_source(self):
        return function("publication_gate")

    def policy_key(self, env=None):
        setup = self.key_source() + "\n" + self.key_stubs()
        result = self.run_shell(setup, "publication_gate --key", env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def key_stubs(self):
        return '''
setup_tree() {
  printf setup >> "$W/tree-calls"
}
git() {
  if [ "$1" = diff ]; then
    return 0
  fi
  if [ "$1" = rev-parse ] && [ "$2" = HEAD ]; then
    echo head
    return 0
  fi
  if [ "$1" = rev-parse ] && [ "$2" = origin/main ]; then
    echo "${BASE_REF:-base}"
    return 0
  fi
  if [ "$1" = rev-parse ] && [ "$2" = refs/remotes/origin/work ]; then
    echo "${PUBLISHED_REF:-absent}"
    return 0
  fi
  return 1
}
log() {
  printf '%s\\n' "$*" >> "$W/log"
}
gh() {
  printf '%s\\n' "$*" >> "$W/gh-calls"
  printf '%s\\n' "$GH_AUTHOR"
}
gate_light_authorized() {
  GATE_LIGHT_AUTHOR=$(gh pr view "$1")
  [ "$OWNER_GRANT" = yes ]
}
'''
