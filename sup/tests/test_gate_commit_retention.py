"""F03: execute both gate definitions with real Git and rejecting hooks."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class GateCommitRetention(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / 'repo'
        self.work = self.root / 'work'
        self.state = self.root / 'state'
        for path in (self.repo / '.autopilot', self.work, self.state):
            path.mkdir(parents=True)
        self.git('init', '-q')
        self.git('config', 'user.name', 'F03 fixture')
        self.git('config', 'user.email', 'f03@example.invalid')
        (self.repo / '.git/info/exclude').write_text('.autopilot/\n')
        (self.repo / 'source.txt').write_text('base\n')
        (self.repo / 'binary.dat').write_bytes(b'old\0binary')
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture')
        self.head = self.git('rev-parse', 'HEAD').stdout.strip()

    def git(self, *args, cwd=None):
        return subprocess.run(['git', '-C', str(cwd or self.repo), *args],
                              check=True, capture_output=True, text=True)

    def hook(self, body):
        path = self.repo / '.git/hooks/pre-commit'
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o755)

    def run_gate(self, mode='effective', setup='', fault='', initial=1):
        source = (ROOT / 'gate.sh').read_text().replace(
            '. /home/khalid/work/baloot-autopilot3/gate-summary.sh',
            '. "$ROOT/gate-summary.sh"')
        if mode == 'legacy':
            match = re.search(r'^gate_and_fix\(\) \{.*?^\}', source, re.M | re.S)
            source += '\n' + match[0] + '\n'
        (self.work / 'loaded-gate.sh').write_text(source)
        script = '''set -uo pipefail
W="$CASE/work"; S="$CASE/state"; D="$ROOT"; pr=7
source "$CASE/work/loaded-gate.sh"
log(){ printf '%s\n' "$*" >> "$W/events"; }
record_gate_pass(){ echo RECEIPT >> "$W/events"; }
local_gate(){
  calls=$((calls+1)); echo GATE >> "$W/events"
  printf '### test\n### FAILED: test\n' > "$W/gate.log"
  # Model the real gate's destructive cleanup: it must never see unsaved work.
  git reset -q --hard HEAD; git clean -qfd -e .autopilot
  [ "$calls" -gt "$INITIAL" ]
}
gate_only_infra(){ return 1; }
codex_run(){
  echo MODEL >> "$W/events"
  printf 'repaired\n' > source.txt
  printf 'new\\0binary' > binary.dat
  printf 'new file\n' > 'added file.txt'
  echo 'Repair completed' > "$3"
  echo '{"verdict":"CHANGED","paths":["source.txt","binary.dat","added file.txt"],"reason":"repair completed"}' > .autopilot/round-verdict.json
}
git(){
  case "$FAULT:$1" in
    add:add) echo 'injected add failure' >&2; return 29 ;;
  esac
  if [ "$FAULT" = diff ] && [ "${1:-} ${2:-} ${3:-}" = 'diff --cached --quiet' ]; then
    echo 'injected index read failure' >&2; return 128
  fi
  command git "$@"
}
calls=0
''' + setup + '''
gate_and_fix
rc=$?
echo "RETURNED:$rc" >> "$W/events"
if [ "$rc" = 0 ]; then echo PUSH >> "$W/events"; fi
exit "$rc"
'''
        return subprocess.run(['bash', '-c', script], cwd=self.repo,
                              env=dict(os.environ, ROOT=str(ROOT), CASE=str(self.root),
                                       FAULT=fault, INITIAL=str(initial)),
                              capture_output=True, text=True, timeout=30)

    def events(self):
        return (self.work / 'events').read_text() if (self.work / 'events').exists() else ''

    def assert_stopped(self, result, gate_calls):
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.events().splitlines().count('GATE'), gate_calls)
        self.assertNotIn('PUSH', self.events())
        self.assertNotIn('RECEIPT', self.events())
        # Stop the whole invocation, including callers that inspect rc too late.
        self.assertNotIn('RETURNED:', self.events())

    def test_repair_hook_rejection_preserves_work_and_blocks_publication(self):
        self.hook('echo REJECTED_F03 >&2; exit 23')
        result = self.run_gate()
        self.assert_stopped(result, 1)
        self.assertEqual((self.repo / 'source.txt').read_text(), 'repaired\n')
        self.assertEqual((self.repo / 'binary.dat').read_bytes(), b'new\0binary')
        self.assertEqual((self.repo / 'added file.txt').read_text(), 'new file\n')
        self.assertEqual(self.git('rev-parse', 'HEAD').stdout.strip(), self.head)
        self.assertIn('REJECTED_F03', '\n'.join(p.read_text() for p in self.work.glob('gate-save-*.log')))
        recovery = next(self.state.glob('gate-save-failure.*'))
        self.assertTrue((recovery / 'complete').is_file())

    def test_legacy_definition_uses_the_same_safe_commit_path(self):
        self.hook('exit 23')
        result = self.run_gate(mode='legacy')
        self.assert_stopped(result, 1)
        self.assertEqual((self.repo / 'source.txt').read_text(), 'repaired\n')

    def test_generated_commit_rejection_never_enters_local_gate(self):
        self.hook('echo GENERATED_REJECTED >&2; exit 23')
        result = self.run_gate(setup='regen_generated(){ echo generated > source.txt; git add source.txt; }')
        self.assert_stopped(result, 0)
        self.assertEqual((self.repo / 'source.txt').read_text(), 'generated\n')
        self.assertNotIn('MODEL', self.events())

    def test_successful_repair_still_commits_and_reaches_publication(self):
        result = self.run_gate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('PUSH', self.events())
        self.assertEqual(self.events().splitlines().count('GATE'), 2)
        self.assertEqual(self.git('show', 'HEAD:source.txt').stdout, 'repaired\n')
        self.assertEqual(self.git('status', '--porcelain').stdout, '')
        self.assertEqual(list(self.state.glob('gate-save-failure.*')), [])

    def test_successful_generated_commit_still_reaches_gate(self):
        result = self.run_gate(initial=0, setup='regen_generated(){ echo generated > source.txt; git add source.txt; }')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git('show', 'HEAD:source.txt').stdout, 'generated\n')
        self.assertNotIn('MODEL', self.events())
        self.assertIn('PUSH', self.events())

    def test_clean_no_change_gate_does_not_create_a_commit(self):
        result = self.run_gate(initial=0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git('rev-parse', 'HEAD').stdout.strip(), self.head)
        self.assertIn('PUSH', self.events())

    def test_add_failure_preserves_untracked_and_tracked_repairs(self):
        result = self.run_gate(fault='add')
        self.assert_stopped(result, 1)
        self.assertEqual((self.repo / 'source.txt').read_text(), 'repaired\n')
        self.assertTrue((self.repo / 'added file.txt').is_file())

    def test_index_read_error_is_not_treated_as_a_diff_to_commit(self):
        result = self.run_gate(fault='diff')
        self.assert_stopped(result, 1)
        self.assertEqual(self.git('rev-parse', 'HEAD').stdout.strip(), self.head)
        self.assertEqual((self.repo / 'source.txt').read_text(), 'repaired\n')

    def test_capture_failure_still_keeps_original_worktree_and_stops(self):
        self.hook('exit 23')
        result = self.run_gate(setup='mkdir -p "$CASE/unusable"; echo x > "$CASE/unusable/file"; S="$CASE/unusable/file"')
        self.assert_stopped(result, 1)
        self.assertEqual((self.repo / 'source.txt').read_text(), 'repaired\n')

    def test_recovery_can_restore_index_worktree_and_untracked_hook_output(self):
        self.hook("echo hook-edit >> source.txt; printf 'untracked\\0data' > 'hook output.bin'; exit 23")
        result = self.run_gate()
        self.assert_stopped(result, 1)
        recovery = next(self.state.glob('gate-save-failure.*'))
        restored = self.root / 'restored'
        self.git('clone', '-q', str(self.repo), str(restored))
        self.git('apply', '--index', str(recovery / 'index.patch'), cwd=restored)
        self.git('apply', str(recovery / 'worktree.patch'), cwd=restored)
        subprocess.run(['tar', '-xf', str(recovery / 'untracked.tar'), '-C', str(restored)], check=True)
        for name in ('source.txt', 'binary.dat', 'added file.txt', 'hook output.bin'):
            self.assertEqual((restored / name).read_bytes(), (self.repo / name).read_bytes())
        self.assertEqual(self.git('diff', '--cached', '--binary').stdout,
                         self.git('diff', '--cached', '--binary', cwd=restored).stdout)

    def test_successful_hook_with_unsaved_changes_cannot_reach_cleanup(self):
        self.hook('echo hook-edit >> source.txt; exit 0')
        result = self.run_gate()
        self.assert_stopped(result, 1)
        self.assertIn('hook-edit', (self.repo / 'source.txt').read_text())

    def test_preexisting_dirty_tree_is_not_cleaned_by_gate(self):
        (self.repo / 'source.txt').write_text('unsaved\n')
        result = self.run_gate(initial=0)
        self.assert_stopped(result, 0)
        self.assertEqual((self.repo / 'source.txt').read_text(), 'unsaved\n')

    def test_unfinished_merge_from_writer_is_retained_without_abort(self):
        setup = '''codex_run(){
  echo MODEL >> "$W/events"
  echo resolving > source.txt
  git rev-parse HEAD > .git/MERGE_HEAD
}'''
        result = self.run_gate(setup=setup)
        self.assert_stopped(result, 1)
        self.assertTrue((self.repo / '.git/MERGE_HEAD').exists())
        self.assertEqual((self.repo / 'source.txt').read_text(), 'resolving\n')

    def test_generated_commit_failure_also_stops_legacy_definition(self):
        self.hook('exit 23')
        result = self.run_gate(mode='legacy', setup='regen_generated(){ echo generated > source.txt; git add source.txt; }')
        self.assert_stopped(result, 0)
        self.assertEqual((self.repo / 'source.txt').read_text(), 'generated\n')


if __name__ == '__main__':
    unittest.main()
