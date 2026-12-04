"""Tooling pilot slot: pause, idle and claim-failure paths never touch work."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from sup.engine.diff_size import measure_diff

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
        self.global_git_config = self.tmp / 'gitconfig'
        self.global_gitignore = self.tmp / 'global-gitignore'
        self.global_git_config.write_text(f'[core]\n\texcludesFile = {self.global_gitignore}\n')
        self.global_gitignore.write_text('__pycache__/\n')
        self.fsmonitor_marker = self.tmp / 'fsmonitor-ran'
        fsmonitor = self.tmp / 'fsmonitor-command'
        fsmonitor.write_text(f'#!/bin/sh\ntouch "{self.fsmonitor_marker}"\n')
        fsmonitor.chmod(0o755)
        gh = bins / 'gh'
        gh.write_text('''#!/bin/bash
echo "gh $*" >> "$TEST_CALLS"
case "$*" in
  "label create"*)
    exit "${TEST_LABEL_CREATE_RC:-0}"
    ;;
  "label list"*)
    printf "%s" "${TEST_LABEL_SEARCH_OUTPUT:-}"
    exit "${TEST_LABEL_SEARCH_RC:-0}"
    ;;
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
  echo "git clone $*" >> "$TEST_CALLS"
  dest="${@: -1}"
  if [ "${TEST_REAL_CLONE:-}" = yes ]; then
    "$REAL_GIT" clone -q --depth 200 "file://$TEST_ORIGIN" "$dest" || exit $?
    "$REAL_GIT" -C "$dest" update-ref refs/remotes/origin/main HEAD || exit $?
    if "$REAL_GIT" -C "$dest" cat-file -e 0c06debbdf31e8d3bd2101eaeb433303917978d8^{commit} 2>/dev/null; then
      echo "anchor unexpectedly present in shallow clone" >> "$TEST_CALLS"
      exit 77
    fi
    echo "anchor missing in shallow clone" >> "$TEST_CALLS"
    exit 0
  fi
  mkdir -p "$dest"
  cd "$dest"
  "$REAL_GIT" init -q
  "$REAL_GIT" config user.name seed
  "$REAL_GIT" config user.email seed@example.invalid
  echo seed > b.txt
  "$REAL_GIT" add b.txt
  "$REAL_GIT" commit -qm seed
  "$REAL_GIT" update-ref refs/remotes/origin/main HEAD
  exit 0
fi
if [[ "$1" == fetch ]]; then
  echo "git fetch $*" >> "$TEST_CALLS"
  if [ "${TEST_REAL_CLONE:-}" != yes ]; then exit 0; fi
fi
if [[ "$1" == show && "$*" == *:sup/cmdlink/extraction.json* && "${TEST_REAL_CLONE:-}" != yes ]]; then [ "${TEST_SIZE_GUARD_SHOW_FAIL:-}" != yes ] || exit 1; printf '{"parent_blob":"%s"}\n' "$TEST_PARENT_BLOB"; exit 0; fi
if [[ " $* " == *" status "* ]]; then echo "git status $*" >> "$TEST_CALLS"; fi
if [[ " $* " == *" push "* ]]; then echo "git push $*" >> "$TEST_CALLS"; exit 0; fi
exec "$REAL_GIT" "$@"
''')
        git.chmod(0o755)
        ps = bins / 'ps'
        ps.write_text('''#!/bin/bash
if [ "$TEST_FORCE_PLAN_SURVIVOR" = yes ] && [[ " $* " == *" -s "* ]]; then
  echo S
  exit 0
fi
exec "$REAL_PS" "$@"
''')
        ps.chmod(0o755)
        python = bins / 'python3'
        python.write_text('''#!/bin/bash
if [[ "$*" == *"size_guard.py --root"* ]]; then
  if [ "$TEST_LOG_SIZE_GUARD" = 1 ]; then echo "python3 $*" >> "$TEST_CALLS"; fi
  exit 0
fi
case "$*" in *tooling_pilot.py*)
  if [ -n "$TEST_VALIDATOR_FAILURE" ]; then head -c 700 /dev/zero | tr '\\0' X >&2; exit 1; fi ;;
esac
exec "$REAL_PYTHON" "$@"
''')
        python.chmod(0o755)
        codex = bins / 'codex'
        codex.write_text('''#!/bin/bash
echo "codex $*" >> "$TEST_CALLS"
request=$(cat)
args=("$@")
repo=""
skip_check=0
out=""
for ((i=0; i<${#args[@]}; i++)); do
  case "${args[i]}" in
    -C) repo="${args[i+1]}" ;;
    -o) out="${args[i+1]}" ;;
    --skip-git-repo-check) skip_check=1 ;;
  esac
done
if ! "$REAL_GIT" -C "$repo" rev-parse --is-inside-work-tree >/dev/null 2>&1 && [ "$skip_check" -ne 1 ]; then
  exit 96
fi
if [[ "$5" == read-only ]]; then
  if [ "$TEST_PLAN" = __EMPTY__ ]; then :
  elif [ -n "$TEST_PLAN" ]; then printf '%s' "$TEST_PLAN" > "$out"
  else
    allowed=$(printf '%s\n' "$request" | tr -d '\r' | awk '/^## Allowed files$/{found=1;next} found && /^- `/{sub(/^- `/, "");sub(/`.*/, "");print;exit}')
    cat > "$out" <<JSON
{
  "files": ["$allowed"],
  "approach": "two phases",
  "reuse": "existing gate and label helpers",
  "tests": ["existing tooling pilot tests"],
  "library_admission": ["none | no generic logic is added"]
}
JSON
  fi
  case "$TEST_PLAN_ACTION" in
    write) echo planner > "$repo/planner-output.txt" ;;
    linger) (sleep 1; echo late > "$repo/planner-late.txt") & ;;
    ignored) mkdir -p "$repo/__pycache__"; echo planned > "$repo/__pycache__/planned.pyc" ;;
    config) printf '\n[alias]\n' >> "$repo/.git/config" ;;
    hook) printf '#!/bin/sh\nexit 0\n' > "$repo/.git/hooks/planner-hook" ;;
    fsmonitor) "$REAL_GIT" -C "$repo" config core.fsmonitor "$TEST_FSMONITOR_COMMAND" ;;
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
  two_lines)
    mkdir -p docs
    printf 'one\ntwo\n' > docs/extra.txt
    ;;
  too_many_production)
    mkdir -p sup/engine
    for i in $(seq 1 401)
    do
      printf 'value_%s = %s\n' "$i" "$i"
    done > sup/engine/logic.py
    ;;
  commit) echo changed > b.txt; git add b.txt; git commit -qm agent; echo a > a.txt ;;
  branch) git checkout -q -b other; echo a > a.txt ;;
  binary) printf 'a\\0b' > a.txt ;;
  linger) echo a > a.txt; (sleep 30; echo late > b.txt) & ;;
  replace) echo changed > b.txt; git add b.txt; c=$(git commit-tree "$(git write-tree)" -p HEAD -m fake); git replace HEAD "$c"; git reset -q; echo a > a.txt ;;
  hook) for hook in pre-commit reference-transaction; do printf '#!/bin/sh\ntouch "%s/marker-%s"\n' "$TEST_MARKERS" "$hook" > ".git/hooks/$hook"; chmod +x ".git/hooks/$hook"; done; echo a > a.txt ;;
  hooks_path) git config core.hooksPath x; echo a > a.txt ;;
  config_alias) printf '\n[alias]\n' >> .git/config; echo a > a.txt ;;
  summary) echo a > a.txt; printf 'Closes #999\nsummary text\nDone. Closes #8\n- Closes #9\nCloses: #10\nFixes owner/repo#11\nresolves GH-12\nfoo\rCloses #14\nsee #42 and other/repo#43\nresolved <https://github.com/o/r/pull/5>\nsee https://www.GitHub.com/o/r/issues/6 now\nbreak ``` fence\n' > "$9" ;;
esac
''')
        codex.chmod(0o755)
        self.env = dict(os.environ, PATH=f'{bins}:{os.environ["PATH"]}', PILOT_PROFILE='testp',
                        PILOT_PROFILE_DIR=str(profiles), PILOT_MIN_MEM_MB='0',
                        TEST_CALLS=str(self.calls), TEST_ISSUE='', REAL_GIT=shutil.which('git'),
                        REAL_PYTHON=shutil.which('python3'), TEST_ENGINE=str(ROOT),
                        TEST_PARENT_BLOB='b822e0f6fefcae3647ce248db6d0594630bd5f97')

    def run_slot(self, **extra):
        return subprocess.run(['bash', str(SCRIPT)], env=dict(
            self.env, TEST_FSMONITOR_COMMAND=str(self.tmp / 'fsmonitor-command'),
            TEST_FSMONITOR_MARKER=str(self.fsmonitor_marker), REAL_PS=shutil.which('ps'),
            **extra),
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

    def test_needsfix_entry_refuses_under_cap_repair_when_whole_pr_exceeds_cap(self):
        from sup.tests.test_tooling_needsfix_repair import NeedsFixRepair

        fixture = NeedsFixRepair('test_repair_round_pushes_same_branch_and_completes_once')
        fixture.setUp()
        try:
            base = fixture.sha
            fixture.git(['-C', str(fixture.seed), 'branch', '-M', 'main'])
            fixture.git(['-C', str(fixture.seed), 'push', '-q', 'origin', 'main'])
            logic = fixture.seed / 'sup' / 'engine' / 'logic.py'
            logic.parent.mkdir(parents=True)
            logic.write_text(''.join(f'value_{i} = {i}\n' for i in range(401)))
            fixture.git(['-C', str(fixture.seed), 'add', 'sup/engine/logic.py'])
            subprocess.run(
                [shutil.which('git'), '-C', str(fixture.seed), 'commit', '-qm', 'oversized PR'],
                env=dict(os.environ, GIT_AUTHOR_DATE='2026-11-18T12:01:00Z',
                         GIT_COMMITTER_DATE='2026-11-18T12:01:00Z'),
                check=True,
            )
            fixture.sha = fixture.git(['-C', str(fixture.seed), 'rev-parse', 'HEAD']).stdout.strip()
            fixture.record = fixture.state / 'needs-fix' / f'{fixture.pr}-{fixture.sha}.json'
            fixture.git(['-C', str(fixture.seed), 'push', '-q', '--force', 'origin',
                          f'HEAD:refs/heads/{fixture.branch}'])
            fixture.git(['--git-dir', str(fixture.origin), 'update-ref',
                          f'refs/pull/{fixture.pr}/head', fixture.sha])
            fixture.meta = fixture.metadata()
            fixture.sequence = [fixture.meta] * 4
            fixture.write_github()
            fixture.write_record()
            fixture.env['TEST_SHA'] = fixture.sha
            result = fixture.run_repair()
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr + fixture.log.read_text())
            message = result.stderr + fixture.log.read_text()
            self.assertIn('production: 401 (limit 400)', message)
            fixture.assert_no_external_repair_mutations()
        finally:
            fixture.doCleanups()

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

    def test_size_guard_anchor_is_fetched_after_shallow_clone(self):
        if subprocess.run([shutil.which('git'), '-C', str(ROOT), 'rev-parse', '--git-dir'],
                          capture_output=True).returncode:
            result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed')
            self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())
            self.assertTrue(any('fetch --depth=1 --no-tags origin 0c06debbdf31e8d3bd2101eaeb433303917978d8' in c
                                for c in self.calls_made()), self.calls_made())
            return
        origin = self.tmp / 'origin.git'
        subprocess.run([shutil.which('git'), 'clone', '--bare', str(ROOT), str(origin)],
                       check=True, capture_output=True, text=True, timeout=60)
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed',
                                 TEST_REAL_CLONE='yes', TEST_ORIGIN=str(origin))
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())
        calls = self.calls_made()
        self.assertIn('anchor missing in shallow clone', calls)
        self.assertTrue(any('fetch --depth=1 --no-tags origin 0c06debbdf31e8d3bd2101eaeb433303917978d8' in c
                            for c in calls), calls)
        clone = next((self.state.parent / 'runs').glob('issue-*/repo'))
        subprocess.run([shutil.which('git'), '-C', str(clone), 'cat-file', '-e',
                        '0c06debbdf31e8d3bd2101eaeb433303917978d8^{commit}'],
                       check=True, capture_output=True, text=True, timeout=60)

    def test_size_guard_history_show_failure_refuses_closed(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed',
                                 TEST_SIZE_GUARD_SHOW_FAIL='yes')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('size guard history fetch failed', self.log.read_text())
        self.assertFalse(any(c.startswith('codex ') for c in self.calls_made()))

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

    def test_override_cannot_raise_owner_caps(self):
        allowed = '## Allowed files\n- `sup/engine/logic.py`\n'
        result = self.run_change(
            allowed,
            'too_many_production',
            PILOT_MAX_DIFF_LINES='1499',
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('production: 401 (limit 400)', self.log.read_text())
        repository = next((self.state.parent / 'runs').glob('issue-*/repo'))
        git = shutil.which('git')
        base = subprocess.run(
            [git, '-C', str(repository), 'rev-parse', 'HEAD^{tree}'],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        candidate = subprocess.run(
            [git, '-C', str(repository), 'write-tree'],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        measured = measure_diff(repository, base, candidate)
        self.assertEqual(measured['production_added_logic'], 401)
        self.assertEqual(measured['total_added_lines'], 401)
        self.assertEqual(measured['failures'], ['production: 401 (limit 400)'])
        row_path, = (self.state / 'task-results').glob('*.json')
        row = json.loads(row_path.read_text())
        self.assertEqual(row['changed_lines'], measured['total_added_lines'])
        self.assertEqual(row['reason'], 'gate_failed')

    def test_lower_override_refuses_candidate(self):
        result = self.run_change(
            '## Allowed files\n- `docs/extra.txt`\n',
            'two_lines',
            PILOT_MAX_DIFF_LINES='1',
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('total override: 2 (limit 1)', self.log.read_text())
        self.assertFalse(any('git push' in call for call in self.calls_made()))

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
