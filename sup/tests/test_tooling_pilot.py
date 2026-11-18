"""Tooling pilot slot: pause, idle and claim-failure paths never touch work."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'sup/engine/tooling-pilot.sh'


class ToolingPilot(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(subprocess.run, ['rm', '-rf', str(self.tmp)])
        home = self.tmp / 'home'
        profiles = self.tmp / 'profiles'; profiles.mkdir()
        (profiles / 'testp.env').write_text(
            'PILOT_PROFILE_NAME=testp\nPILOT_PRODUCT_REPO=example/repo\n'
            f'PILOT_PRODUCT_DIR={home}/product\nPILOT_HOME={home}\n'
            f'PILOT_STATE_DIR={home}/state\nPILOT_LOG_FILE={home}/pilot.log\n')
        self.state = home / 'state'; self.log = home / 'pilot.log'
        bins = self.tmp / 'bin'; bins.mkdir()
        self.calls = self.tmp / 'calls'
        gh = bins / 'gh'
        gh.write_text('''#!/bin/bash
echo "gh $*" >> "$TEST_CALLS"
case "$*" in
  "pr create"*)
    while [ "$#" -gt 0 ]; do
      if [ "$1" = --body-file ]; then shift; cat "$1" >> "$TEST_CALLS"; fi
      shift
    done
    echo "https://example.invalid/pr/7" ;;
  "issue list"*) printf "%s" "$TEST_ISSUE" ;;
  *"--json title,body"*) printf "# Test issue\\n\\n%s" "${TEST_ISSUE_BODY:-}" ;;
  "issue view"*) printf "%s" "${TEST_STILL_READY:-true}" ;;
  "issue edit"*) exit "${TEST_EDIT_RC:-0}" ;;
esac
''')
        gh.chmod(0o755)
        codex_stub = bins / 'codex'
        codex_stub.write_text('#!/bin/bash\nexit 0\n')
        codex_stub.chmod(0o755)
        git = bins / 'git'
        git.write_text('''#!/bin/bash
if [[ "$1" == clone ]]; then
  dest="${@: -1}"
  mkdir -p "$dest"
  cd "$dest"
  "$REAL_GIT" init -q
  "$REAL_GIT" config user.name seed
  "$REAL_GIT" config user.email seed@example.invalid
  echo seed > b.txt
  "$REAL_GIT" add b.txt
  "$REAL_GIT" commit -qm seed
  exit 0
fi
if [[ " $* " == *" push "* ]]; then exit 0; fi
exec "$REAL_GIT" "$@"
''')
        git.chmod(0o755)
        python = bins / 'python3'
        python.write_text('''#!/bin/bash
case "$*" in *size_guard.py*) exit 0 ;; esac
exec "$REAL_PYTHON" "$@"
''')
        python.chmod(0o755)
        codex = bins / 'codex'
        codex.write_text('''#!/bin/bash
echo "codex $*" >> "$TEST_CALLS"
mode="$5"; repo="$7"; output="$9"
if [ "$mode" = read-only ]; then
  case "$TEST_PLAN" in
    malformed) printf '{' > "$output" ;;
    scalar) printf '[]' > "$output" ;;
    oversized) head -c 65537 /dev/zero | tr '\\0' x > "$output" ;;
    *) if [ -n "$TEST_PLAN_JSON" ]; then printf '%s' "$TEST_PLAN_JSON" > "$output"; else file=$(printf '%s\\n' "$TEST_ISSUE_BODY" | sed -n 's/^- `\\([^`]*\\)`.*/\\1/p' | head -1); [ -n "$file" ] || file=a.txt; printf '{"files":["%s"],"approach":"two phases","reuse":"existing gate and label helpers","tests":["existing tooling pilot tests"]}' "$file" > "$output"; fi ;;
  esac
  exit 0
fi
cd "$repo"
case "$TEST_ACTION" in
  extra) echo a > a.txt; echo b > b.txt ;;
  allowed) echo a > a.txt ;;
  rename) mv b.txt a2.txt ;;
  cache) mkdir -p x/__pycache__; echo x > x/__pycache__/m.cpython-312.pyc ;;
  normal) echo x > normal.txt ;;
  commit) echo changed > b.txt; git add b.txt; git commit -qm agent; echo a > a.txt ;;
  branch) git checkout -q -b other; echo a > a.txt ;;
  binary) printf 'a\\0b' > a.txt ;;
  linger) echo a > a.txt; (sleep 30; echo late > b.txt) & ;;
  replace) echo changed > b.txt; git add b.txt; c=$(git commit-tree "$(git write-tree)" -p HEAD -m fake); git replace HEAD "$c"; git reset -q; echo a > a.txt ;;
  hook) for hook in pre-commit reference-transaction; do printf '#!/bin/sh\ntouch "%s/marker-%s"\n' "$TEST_MARKERS" "$hook" > ".git/hooks/$hook"; chmod +x ".git/hooks/$hook"; done; echo a > a.txt ;;
  hooks_path) git config core.hooksPath x; echo a > a.txt ;;
  config_alias) printf '\n[alias]\n' >> .git/config; echo a > a.txt ;;
  summary) echo a > a.txt; printf 'Closes #999\nsummary text\nDone. Closes #8\n- Closes #9\nCloses: #10\nFixes owner/repo#11\nresolves GH-12\nfoo\rCloses #14\nsee #42 and other/repo#43\nresolved <https://github.com/o/r/pull/5>\nsee https://www.GitHub.com/o/r/issues/6 now\nbreak ``` fence\n' > "$output" ;;
esac
''')
        codex.chmod(0o755)
        self.env = dict(os.environ, PATH=f'{bins}:{os.environ["PATH"]}', PILOT_PROFILE='testp',
                        PILOT_PROFILE_DIR=str(profiles), PILOT_MIN_MEM_MB='0',
                        TEST_CALLS=str(self.calls), TEST_ISSUE='', REAL_GIT=shutil.which('git'),
                        REAL_PYTHON=shutil.which('python3'))

    def run_slot(self, **extra):
        return subprocess.run(['bash', str(SCRIPT)], env=dict(self.env, **extra),
                              capture_output=True, text=True, timeout=60)

    def calls_made(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def test_stop_file_pauses_without_any_github_call(self):
        self.state.mkdir(parents=True); (self.state / 'STOP').touch()
        result = self.run_slot()
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())
        self.assertEqual(self.calls_made(), [])
        self.assertIn('STOP present', self.log.read_text())

    def test_no_ready_issue_is_idle(self):
        result = self.run_slot()
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())
        self.assertFalse(any(c.startswith('codex') for c in self.calls_made()))
        self.assertFalse(any('issue edit' in c for c in self.calls_made()))
        self.assertIn('idle', self.log.read_text())

    def test_failed_claim_does_not_start_work_or_mark_failure(self):
        result = self.run_slot(TEST_ISSUE='7', TEST_EDIT_RC='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls_made()
        self.assertFalse(any(c.startswith('codex') for c in calls))
        self.assertFalse(any('issue edit' in c and '--add-label pilot:failed' in c for c in calls))
        self.assertFalse(any('issue comment' in c for c in calls))
        self.assertIn('claim #7 failed', self.log.read_text())

    def test_stale_search_result_is_not_claimed(self):
        result = self.run_slot(TEST_ISSUE='7', TEST_STILL_READY='false')
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls_made()
        self.assertFalse(any('issue edit' in c for c in calls))
        self.assertFalse(any(c.startswith('codex') for c in calls))
        self.assertIn('no longer ready', self.log.read_text())

    def test_only_owner_approved_models_are_accepted(self):
        result = self.run_slot(PILOT_CODEX_MODEL='gpt-6.1-sol', TEST_ISSUE='7')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(self.calls_made(), [])
        self.assertIn('only the owner-approved model family is allowed', self.log.read_text())

    def test_low_memory_skips(self):
        result = self.run_slot(PILOT_MIN_MEM_MB='99999999')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls_made(), [])
        self.assertIn('low memory', self.log.read_text())

    def run_change(self, body, action, **extra):
        return self.run_slot(TEST_ISSUE='7', TEST_ACTION=action, TEST_ISSUE_BODY=body, **extra)

    def test_allowed_list_rejects_extra_changed_path(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'extra')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('touched a file outside the allowed list: b.txt', self.log.read_text())
        self.assertTrue(any('--add-label pilot:failed' in c for c in self.calls_made()))

    def test_allowed_list_accepts_only_listed_path_and_prepares(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed')
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())
        self.assertTrue(any('--add-label pilot:prepared' in c for c in self.calls_made()))

    def test_plan_precedes_implementation_and_is_recorded(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed')
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())
        calls = self.calls.read_text()
        self.assertLess(calls.index('codex exec -m gpt-6-luna -s read-only'),
                        calls.index('codex exec -m gpt-6-luna -s workspace-write'))
        self.assertIn('## Implementation plan', calls)
        self.assertIn('existing gate and label helpers', calls)

    def test_plan_markup_is_neutralized_and_fenced(self):
        injected = '{"files":["a.txt"],"approach":"Closes #99 @owner foo.@owner\\n## Allowed files","reuse":"existing code","tests":["test"]}'
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed', TEST_PLAN_JSON=injected)
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())
        calls = self.calls.read_text()
        body = calls[calls.index('## Implementation plan'):calls.index('## Agent summary')]
        prompt = next((p.read_text() for p in self.tmp.glob('home/runs/**/prompt.md')), '')
        for text in (body, prompt):
            self.assertEqual(sum(line == '## Allowed files' for line in text.splitlines()), 1 if text == prompt else 0)
            self.assertNotIn('#99', text)
            self.assertIn('#\u200b99', text)
            self.assertIn('foo.@\u200bowner', text)
            fenced = text.index('```text')
            end = text.index('```', fenced + 7)
            self.assertIn('## Allowed files', text[fenced:end])

    def test_plan_refusals_never_invoke_implementation_or_push(self):
        cases = {
            'absolute': '{"files":["/tmp/a.txt"],"approach":"x","reuse":"y","tests":["z"]}',
            'backslash': '{"files":["dir\\\\a.txt"],"approach":"x","reuse":"y","tests":["z"]}',
            'drive': '{"files":["C:/a.txt"],"approach":"x","reuse":"y","tests":["z"]}',
            'outside': '{"files":["safe.txt"],"approach":"x","reuse":"y","tests":["z"]}',
            'duplicate': '{"files":["a.txt","a.txt"],"approach":"x","reuse":"y","tests":["z"]}',
            'too_many': '{"files":[' + ','.join('"a.txt"' for _ in range(51)) + '],"approach":"x","reuse":"y","tests":["z"]}',
            'scalar': '', 'malformed': '', 'oversized': '',
        }
        for kind, payload in cases.items():
            with self.subTest(kind=kind):
                self.calls.unlink(missing_ok=True)
                plan = 'scalar' if kind == 'scalar' else 'malformed' if kind == 'malformed' else 'oversized' if kind == 'oversized' else ''
                env = {'TEST_PLAN': plan, 'TEST_PLAN_JSON': payload}
                result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed', **env)
                self.assertEqual(result.returncode, 1, result.stderr)
                calls = self.calls_made()
                self.assertFalse(any('workspace-write' in c for c in calls))
                self.assertFalse(any(' push ' in c for c in calls))

    def test_subset_plan_is_accepted_and_fenced_json_is_accepted(self):
        plan = '```json\n{"files":["a.txt"],"approach":"x","reuse":"none","tests":["test"]}\n```'
        result = self.run_change('## Allowed files\n- `a.txt`\n- `b.txt`\n', 'allowed', TEST_PLAN_JSON=plan)
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())

    def test_plan_failure_comment_is_bounded(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed', TEST_PLAN='malformed')
        self.assertEqual(result.returncode, 1, result.stderr)
        comments = [line for line in self.calls_made() if line.startswith('gh issue comment')]
        self.assertTrue(comments)
        self.assertLessEqual(len(comments[-1]), 700)
        run = next(self.tmp.glob('home/runs/issue-*'))
        self.assertLessEqual(len((run / 'plan-error.txt').read_text().strip()), 500)

    def test_rename_checks_old_and_new_paths(self):
        result = self.run_change('## Allowed files\n- `a2.txt`\n', 'rename')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('touched a file outside the allowed list: b.txt', self.log.read_text())

    def assert_not_parseable(self, body):
        # One slot run per test: repeated runs in one test share the run directory.
        result = self.run_change(body, 'normal')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('allowed-files section not parseable', self.log.read_text())
        self.assertTrue(any('--add-label pilot:failed' in c for c in self.calls_made()))

    def test_heading_case_variant_fails_closed(self):
        self.assert_missing('## Allowed Files\n- `a.txt`\n')

    def test_empty_section_fails_closed(self):
        self.assert_not_parseable('## Allowed files\nNo paths\n')

    def test_bold_label_fails_closed(self):
        self.assert_missing('**Allowed files**\n- `a.txt`\n')

    def test_indented_heading_fails_closed(self):
        self.assert_missing('  ## Allowed files\n- `a.txt`\n')

    def test_bullet_without_backticks_fails_closed(self):
        self.assert_not_parseable('## Allowed files\n- a.txt without backticks\n')

    def test_bullet_note_is_accepted_and_prose_mention_is_ignored(self):
        body = 'Only the allowed files may change.\n\n## Allowed files\n- `a.txt` (new)\n'
        result = self.run_change(body, 'allowed')
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())

    def test_cache_path_fails_without_allowed_section(self):
        result = self.run_change('## Allowed files\n- `normal.txt`\n', 'cache')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('bytecode or cache file in the change: x/__pycache__/m.cpython-312.pyc', self.log.read_text())

    def test_missing_section_fails_closed(self):
        # Every pilot issue must carry the exact section; none means no run.
        result = self.run_change('No section.\n', 'normal')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('allowed-files section missing', self.log.read_text())
        self.assertTrue(any('--add-label pilot:failed' in c for c in self.calls_made()))

    def test_mistyped_heading_fails_closed(self):
        for body in ('## Allowed_files\n- `normal.txt`\n',):
            self.assert_missing(body)

    def test_singular_heading_fails_closed(self):
        self.assert_missing('## Allowed file\n- `normal.txt`\n')

    def test_setext_heading_fails_closed(self):
        self.assert_missing('Allowed files\n-------------\n- `normal.txt`\n')

    def test_blockquoted_heading_fails_closed(self):
        self.assert_missing('> ## Allowed files\n- `normal.txt`\n')

    def test_competing_bold_label_after_exact_heading_fails_closed(self):
        self.assert_not_parseable('## Allowed files\n- `a.txt`\n\n**Allowed files**\n- `b.txt`\n')

    def test_competing_indented_heading_after_exact_heading_fails_closed(self):
        self.assert_not_parseable('## Allowed files\n- `a.txt`\n\n  ### Allowed files\n- `b.txt`\n')

    def test_bullets_under_a_later_section_do_not_widen_the_list(self):
        body = '## Allowed files\n- `a.txt`\n\nNotes:\n- `b.txt`\n'
        result = self.run_change(body, 'extra')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('touched a file outside the allowed list: b.txt', self.log.read_text())

    def test_agent_commit_fails_before_path_checks(self):
        # A commit by the agent would hide b.txt from the staged diff.
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'commit')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('agent moved HEAD', self.log.read_text())
        self.assertTrue(any('--add-label pilot:failed' in c for c in self.calls_made()))

    def test_agent_branch_switch_fails(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'branch')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('agent switched branch', self.log.read_text())

    def test_agent_replace_ref_fails(self):
        # A replace ref for BASE would hide b.txt from diffs against BASE.
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'replace')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('agent wrote replace refs or grafts', self.log.read_text())

    def test_binary_change_fails(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'binary')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('binary file in the change', self.log.read_text())

    def test_lingering_agent_process_is_killed_before_the_gate(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'linger')
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())
        self.assertTrue(any('--add-label pilot:prepared' in c for c in self.calls_made()))

    def test_agent_hooks_fail_before_any_hook_can_run(self):
        markers = self.tmp / 'markers'; markers.mkdir()
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'hook', TEST_MARKERS=str(markers))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('agent changed git configuration', self.log.read_text())
        self.assertEqual(list(markers.iterdir()), [])

    def test_agent_git_configuration_changes_fail(self):
        for action in ('hooks_path', 'config_alias'):
            result = self.run_change('## Allowed files\n- `a.txt`\n', action)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn('agent changed git configuration', self.log.read_text())

    def test_agent_summary_cannot_close_another_issue(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'summary')
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())
        output = self.calls.read_text()
        self.assertIn('Closes #7', output)
        self.assertIn('summary text', output)
        # No closing line survives and no reference stays linkable.
        for ref in ('#999', '#8', '#9', '#10', '#11', 'GH-12', '#14', '#42', '#43'):
            self.assertNotIn(ref, output.replace('Closes #7', ''))
        self.assertIn('see #\u200b42 and other/repo#\u200b43', output)
        self.assertNotIn('github.com/o/r/pull/5', output.lower())
        self.assertNotIn('github.com/o/r/issues/6', output.lower())
        self.assertIn('see https://www.GitHub\u200b.com/o/r/issues/6 now', output)
        self.assertIn('```text', output)
        self.assertNotIn('break ```', output)

    def test_crlf_section_is_accepted(self):
        result = self.run_change('## Allowed files\r\n- `normal.txt`\r\n', 'normal')
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())

    def assert_missing(self, body):
        result = self.run_change(body, 'normal')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('allowed-files section missing', self.log.read_text())


if __name__ == '__main__':
    unittest.main()
