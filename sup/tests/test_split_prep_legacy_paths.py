"""Copied legacy shell helpers must retain their original Python API roots."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from sup.tests.test_split_prep_proof import ROOT, SNAP, writable_remove


class LegacyPaths(unittest.TestCase):
    def setUp(self):
        retirement = patch.object(SNAP, 'retire_snapshots')
        retirement.start()
        self.addCleanup(retirement.stop)

    def test_resource_and_premerge_python_apis_after_shell_snapshot(self):
        manifest = (ROOT/'sup/prep/closure.json').read_bytes()
        snapshot = Path(SNAP.pin(ROOT/'prep.sh', manifest))
        self.addCleanup(writable_remove, snapshot)
        with tempfile.TemporaryDirectory() as temporary:
            case = Path(temporary)
            repo = case/'repo'; repo.mkdir()
            (case/'run').mkdir()
            def git(*args):
                return subprocess.run(['git','-C',str(repo),*args], check=True,
                                      capture_output=True, text=True)
            git('init','-q')
            (repo/'file.txt').write_text('before\n')
            git('add','file.txt')
            git('-c','user.name=Fixture','-c','user.email=fixture@invalid',
                '-c','commit.gpgsign=false','commit','-qm','fixture')
            (repo/'file.txt').write_text('after\n')
            script = '''set -uo pipefail
D="$TOOLS_ROOT"
RESOURCE_LEASE_FDS=()
. "$PINNED_SHELL/sup/resource-lifetime.sh"
resource_lease "$CASE/run" || exit 11
resource_release "$RESOURCE_LEASE_LAST_FD" || exit 12
. "$PINNED_SHELL/premerge.sh"
INTEGRATION_SCOPE='["file.txt"]'
scope_stage || exit 13
[ "$(git diff --cached --name-only)" = file.txt ] || exit 14
# Resolve-count/structured probes observe the Python API path while adapting
# only conflict inputs and the resolver's output; real scope staging ran above.
git() { case "$1" in diff) printf '%s\\n' "$ONE_CONFLICT";; show) printf '{}';; esac; }
python3() { printf '%s\\n' "$*" >> "$CASE/resolvers"; printf 'RESOLVED\\n'; }
jq() { cat >/dev/null; }
scope_path() { return 0; }
mkdir -p scripts; touch scripts/generate_state_machine_proof_counts.py
ONE_CONFLICT=contracts/state_machine_test_bindings.json
resolve_count_conflicts
ONE_CONFLICT=conflict.json
resolve_structured_conflicts
'''
            result = subprocess.run(['bash','-c',script], cwd=repo,
                env=dict(os.environ, CASE=str(case), TOOLS_ROOT=str(ROOT),
                         PINNED_SHELL=str(snapshot)), capture_output=True,
                text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
            calls = (case/'resolvers').read_text()
            self.assertIn(str(ROOT/'resolve_counts.py'), calls)
            self.assertIn(str(ROOT/'resolve_json3.py'), calls)
            self.assertTrue(list((case/'.resource-lifetimes').glob('*.lock')))
