"""Author route tests: execute the functions prep.sh actually calls, in private run dirs."""
from sup.tests.support.prep_source import read_prep
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import shutil
import shlex
import tempfile
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]


class Routes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.w = Path(self.tmp.name)
        self.repo = self.w / 'repo'
        self.repo.mkdir()
        (self.w / 'state').mkdir()
        (self.w / 'bin').mkdir()
        (self.w / 'tools').mkdir()
        # Service-only transport: real claim/protocol and lease-publish run
        # against private state; no live gh executable or provider is reachable.
        gh = self.w / 'bin/gh'
        gh.write_text('#!' + sys.executable + '\n' + r'''import json,os,subprocess,sys
from pathlib import Path
root=Path(os.environ['CASE']);args=sys.argv[1:]
with (root/'events').open('a') as log:log.write('gh '+' '.join(args)+'\n')
if args==['api','repos/Khalid9814/baloot-platform/pulls/42']:
    head=subprocess.check_output(['git','-C',str(root/'repo'),'rev-parse','HEAD'],text=True).strip()
    print(json.dumps(dict(state='open',head=dict(sha=head))))
elif args[:2]==['pr','edit'] and args[2:3]==['42']:
    if '--body-file' in args:
        body=Path(args[args.index('--body-file')+1])
        if not body.is_file():raise SystemExit('missing fixture publication body')
elif args[:2]==['pr','view'] and args[2:3]==['42'] and '--json' in args and args[args.index('--json')+1]=='body':
    print((root/'repo/.autopilot/pr-body-current.md').read_text(),end='')
elif args[:1]==['api'] and len(args)>1 and args[1]=='repos/owner/repo/pulls/42/files?per_page=100':
    print('scripts/tool.mjs')
else:raise SystemExit('unexpected fixture gh call: '+repr(args))
''')
        gh.chmod(0o755)
        # G027: no external deps in this fixture; observe both owned installs.
        (self.w / 'tools/nm-cache.sh').write_text('echo setup-$1 >> "$CASE/setups"\n')
        # Node 24's isolated child runner loses TAP in this container. Run the real tests in process.
        shim = self.w / 'bin/node'
        shim.write_text(('#!/bin/bash\nif [ "${1:-}" = --test ]; then exec /usr/bin/node --test-isolation=none "$@"; else exec /usr/bin/node "$@"; fi\n').replace('/usr/bin/node',shlex.quote(shutil.which('node'))))
        shim.chmod(0o755)
        self.auto = self.repo / '.autopilot'
        self.auto.mkdir()
        self.git('init', '-q')
        self.git('config', 'user.email', 'test@example.com')
        self.git('config', 'user.name', 'Test')
        self.write('.gitignore', '.autopilot/\n')
        (self.repo / 'scripts').mkdir()
        self.write('scripts/tool.mjs', 'export const x = 1;\n')
        self.write('scripts/check.test.mjs', "import test from 'node:test'; import assert from 'node:assert/strict';\ntest('a sufficiently long known main assertion', () => assert.equal(1, 2));\n")
        self.write('other.js', 'const other = 1;\n')
        self.write('package.json', json.dumps({'scripts': {'verify:source-file-size': 'node -e "process.exit(0)"'}}))
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.write('scripts/tool.mjs', 'export const x = 2;\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'change')
        self.git('update-ref', 'refs/remotes/origin/fix', 'HEAD')
        self.head = self.git('rev-parse', 'HEAD').strip()
        self.ev = self.w / 'state/evidence-42.md'
        self.ev.write_text('# review\nscripts/tool.mjs:1: fix this\n')
        (self.auto / 'fix-evidence.md').write_text(self.ev.read_text())
        (self.auto / 'task-packet.md').write_text('EXPECTED_FILES:\n- scripts/tool.mjs\nSAFETY_CHECK: safe\n')
        (self.auto / 'pr-body-current.md').write_text('## LIBRARY_ADMISSION\nNONE: no generic logic\n')
        (self.w / 'libadmit-A.md').write_text('NONE: no generic logic\n')

    def write(self, path, value):
        dest = self.repo / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(value)

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args], text=True, stderr=subprocess.DEVNULL)

    def run_shell(self, body, extra=''):
        (self.w / 'events').unlink(missing_ok=True)
        prep = read_prep((ROOT / 'prep.sh'))
        marker = '# BEGIN nochange_partBC'
        self.assertTrue(marker in prep, 'missing real prep.sh BC seams')
        block = prep.split(marker, 1)[1].split('# END nochange_partBC', 1)[0]
        block = block.replace('nochange_record_round() {', 'fixture_record_nochange() {', 1)
        from sup.tests.repair_round_fixture import shell_initialize
        shell = '''set -uo pipefail
W=$CASE; S=$W/state; D=$ROOT; R=owner/repo; fixpr=42; br=fix; cnt=0
cd "$W/repo"
export PATH="$W/bin:$PATH" BALOOT_STATE="$S"
log() { echo "$*" >> "$W/events"; }
mirror_esc() { :; }
publication_gate() { return 0; } # F070/F073: shared gate dependency of self-check
codex_run() { :; }
# G027: only the external dependency installer is adapted, never policy helpers.
bash() { if [ "$1" = "$D/nm-cache.sh" ]; then command bash "$CASE/tools/nm-cache.sh" "${@:2}"; else command bash "$@"; fi; }
gh() { command gh "$@"; }
''' + (ROOT/'sup/prep/claims.sh').read_text().replace('lifecycle() {','fixture_central_lifecycle() {',1) + '\n' + shell_initialize(42) + r'''
lifecycle() {
  if [ "$1" = ask-continue ]; then echo owner-request-deferred >> "$W/events"; return 0; fi
  if [ "$1" = ask-scope ]; then echo scope-owner-request >> "$W/events"; return 0; fi
  fixture_central_lifecycle "$@"
}
fixture_writer() {
  [ -n "${REPAIR_ATTEMPT:-}" ] && return 0
  printf 'private synthetic writer effect\n' > "$W/fixture-writer.md"
  REPAIR_GUIDANCE_SHA=-
  repair_writer_reserve "$PWD" "$W/fixture-writer.md"
}
nochange_record_round() {
  fixture_writer || return
  fixture_record_nochange "$@" || return
  REPAIR_WRITER_UNCERTAIN=0 repair_round_complete 0 || return
  unset REPAIR_ATTEMPT REPAIR_ATTEMPT_PR REPAIR_STEP
  # A second no-change call represents a second real claimed writer, rather
  # than replaying the first attempt's accounting receipt.
''' + shell_initialize(42) + r'''
}
''' + '\n. "$ROOT/gate.sh"\n' + block + '\n' + extra + r'''
# Adapt the external model effect only. Every copied mock still enters the
# actual round reservation/substep boundary before that effect can occur.
_fixture_definition=$(declare -f codex_run)
eval "${_fixture_definition/#codex_run /fixture_model_effect }"
codex_run() {
  REPAIR_GUIDANCE_SHA=-
  repair_writer_reserve "$1" "$2" || return
  fixture_model_effect "$@"
}
''' + '\n' + body
        p = subprocess.run(['bash', '-c', shell], env=dict(os.environ, CASE=str(self.w), ROOT=str(ROOT)), capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        return (self.w / 'events').read_text() if (self.w / 'events').exists() else ''

    def test_private_claim_and_publication_reject_stale_generation_before_service_effect(self):
        events = self.run_shell('''claim_fence 42 || exit 91
CLAIM_GENERATION=00000000000000000000000000000000
if claim_fence 42; then echo forbidden-claim >> "$W/events"; fi
if lease_publish gh pr edit 42 -R "$R" --add-label forbidden; then echo forbidden-publish >> "$W/events"; fi
log stale-claim-refused
''')
        self.assertIn('stale-claim-refused', events)
        self.assertNotIn('forbidden-claim', events)
        self.assertNotIn('forbidden-publish', events)
        self.assertNotIn('--add-label forbidden', events)
        row=json.loads((self.w/'state/pr-lifecycle-42.json').read_text())
        self.assertEqual(row['rounds']['attempts'], [])

    def evidence(self, value):
        self.ev.write_text(value)
        (self.auto / 'fix-evidence.md').write_text(value)

    def prelaunch(self):
        return self.run_shell('if nochange_prelaunch 42 fix; then echo launch >> "$W/events"; fi')

    def pinned(self):
        # F084: full original diagnostics, not just an assertion-name fragment.
        tap=subprocess.run([shutil.which('node'),'--test-isolation=none','--test','--test-reporter=tap','scripts/check.test.mjs'],cwd=self.repo,capture_output=True,text=True).stdout
        self.evidence('# checks: local\n### node --test scripts/check.test.mjs\n'+tap+'### FAILED: node --test scripts/check.test.mjs\n')
        (self.auto / 'task-packet.md').write_text('EXPECTED_FILES:\n- scripts/tool.mjs\n- scripts/check.test.mjs\nSAFETY_CHECK: safe\n')

    def test_main_pinned_failure_prevents_launch_and_escalates(self):
        self.pinned()
        events = self.prelaunch()
        self.assertNotIn('launch\n', events)
        self.assertIn('NOCHANGE-PREVENTED reason=main-defect pr=42', events)
        self.assertIn('checks-infra main-defect', (self.w/'state/repair-notes-42.md').read_text())
        self.assertNotIn('checks-infra main-defect', self.ev.read_text())
        self.assertIn('42 main-defect', (self.w / 'state/ESCALATE-42').read_text())
        self.assertFalse(list(self.w.glob('baseline-*/checkout')))
        # G027: real comparison reached two independently owned setup roots.
        setups=(self.w/'setups').read_text().splitlines()
        self.assertEqual(len(setups),2)
        self.assertNotEqual(setups[0],setups[1])

    def test_head_only_pinned_failure_launches(self):
        self.pinned()
        self.git('checkout', '-q', 'origin/main')
        self.write('scripts/check.test.mjs', "import test from 'node:test'; test('passes', () => {});\n")
        self.git('add', '.')
        self.git('commit', '-qm', 'main fixed')
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.git('checkout', '-q', self.head)
        self.assertIn('launch', self.prelaunch())

    def test_different_base_failure_launches(self):
        self.pinned()
        self.write('scripts/check.test.mjs', "import test from 'node:test'; import assert from 'node:assert/strict'; test('new head assertion', () => assert.fail('new'));\n")
        self.assertIn('launch', self.prelaunch())

    def test_no_tap_timeout_is_not_main_defect(self):
        self.pinned()
        self.write('scripts/check.test.mjs', 'throw new Error("loader failure");\n')
        self.assertIn('launch', self.prelaunch())

    def test_review_and_github_are_unmapped_even_with_known_failure(self):
        for suffix in ['\nP1 | scripts/tool.mjs:1 | fix it\n', '\n## job 123\n✖ a sufficiently long known main assertion\n']:
            with self.subTest(suffix=suffix):
                self.pinned()
                self.evidence(self.ev.read_text() + suffix)
                self.assertIn('launch', self.prelaunch())

    def test_known_registry_requires_fresh_base_reproduction(self):
        # The shell uses the same gate command on base; only its expensive execution is replaced.
        self.evidence(f'# Local CI gate summary: 2 passed, 1 failed\nFull log (read only the section you need): {self.w}/full.log\n')
        import hashlib
        from sup.tests.test_main_known import KnownOnly
        tap=KnownOnly.FAIL.replace('all runner lanes use a disposable worktree and leave the checkout byte-identical','a sufficiently long known main assertion')
        (self.w/'qualified.tap').write_text(tap)
        command_log=self.w/'qualified.command.log';command_log.write_text(tap)
        def terminal(log,text):
            log.write_text(text);census=Path(str(log)+'.commands.jsonl')
            census.write_text(json.dumps(dict(command='node --test scripts/check.test.mjs',exit_code=1,output_path=str(command_log),output_sha256=hashlib.sha256(command_log.read_bytes()).hexdigest()))+'\n')
            Path(str(log)+'.commands.seal.json').write_text(json.dumps(dict(log_sha256=hashlib.sha256(log.read_bytes()).hexdigest(),census_sha256=hashlib.sha256(census.read_bytes()).hexdigest())))
        terminal(self.w/'full.log','### /usr/bin/python3 /home/khalid/work/codex-tasks/devtools/gate.py "$PWD" --base origin/main\n'+tap+'### FAILED: /usr/bin/python3 /home/khalid/work/codex-tasks/devtools/gate.py "$PWD" --base origin/main\n')
        terminal(self.w/'known-main.log',tap)
        (self.w / 'state/main-known-failures.txt').write_text('a sufficiently long known main assertion | FIX | abcdef123456\n')
        events = self.run_shell('if nochange_prelaunch 42 fix; then echo launch >> "$W/events"; fi', '''gate_known_main_run() { echo "$(git rev-parse HEAD) $PWD" > "$W/base-called"; cp "$W/qualified.tap" "$1"; return 1; }''')
        self.assertIn('main-defect', events)
        self.assertIn(self.git('rev-parse', 'origin/main').strip(), (self.w / 'base-called').read_text())

    def test_registry_alone_does_not_skip_unrecognised_check(self):
        self.pinned()
        self.evidence(self.ev.read_text() + '\n### FAILED: npm run unknown\n')
        self.assertIn('launch', self.prelaunch())

    def test_same_evidence_regates_without_launch(self):
        self.run_shell('nochange_store_signature 42 fix')
        events = self.prelaunch()
        self.assertIn('reason=same-evidence', events)
        self.assertIn('regate', events)
        self.assertNotIn('launch\n', events)

    def test_signature_normalises_timestamps_and_tracks_head(self):
        self.evidence('# review 2026-11-11T10:00:00Z\nscripts/tool.mjs:1: fix this\n')
        self.run_shell('nochange_store_signature 42 fix')
        self.evidence('# review 2026-11-11T11:00:00Z\nscripts/tool.mjs:1: fix this\n')
        self.assertIn('same-evidence', self.prelaunch())
        self.git('commit', '--allow-empty', '-qm', 'new head')
        self.git('update-ref', 'refs/remotes/origin/fix', 'HEAD')
        self.assertIn('launch', self.prelaunch())

    def test_stale_evidence_regates(self):
        self.evidence('# review\nHEAD: ' + 'a' * 40 + '\nscripts/tool.mjs:1: fix this\n')
        events = self.prelaunch()
        self.assertIn('reason=stale-head', events)
        self.assertNotIn('launch\n', events)

    def test_current_head_and_changed_findings_launch(self):
        self.evidence(f'# review\nHEAD: {self.head}\nscripts/tool.mjs:1: fix this\n')
        self.run_shell('nochange_store_signature 42 fix')
        self.evidence(f'# review\nHEAD: {self.head}\nscripts/tool.mjs:1: another finding\n')
        self.assertIn('launch', self.prelaunch())

    def test_outside_scope_citations_escalate(self):
        for citation in ['other.js:1: wrong', 'at fn (other.js:1:2)', 'not ok 1 - scripts/check.test.mjs']:
            with self.subTest(citation=citation):
                self.evidence('# review\n' + citation + '\n')
                events = self.prelaunch()
                self.assertIn('SCOPE_UPDATE_REQUIRED', events)
                self.assertNotIn('launch\n', events)
                self.assertIn(citation.split('(')[-1].split(':')[0].split()[-1], (self.w / 'state/ESCALATE-42').read_text())

    def test_guidance_requires_admitted_scope_update(self):
        self.evidence('# review\nother.js:1: wrong\n')
        (self.auto / 'supervisor-guidance.md').write_text('AUTHORIZED: add other.js to scope\n')
        # G018: prose guidance cannot expand the authoritative packet scope.
        self.assertIn('SCOPE_UPDATE_REQUIRED', self.prelaunch())
        self.assertNotIn('launch\n', self.prelaunch())
        packet = self.auto / 'task-packet.md'
        packet.write_text(packet.read_text().replace('- scripts/tool.mjs', '- scripts/tool.mjs\n- other.js'))
        self.assertIn('launch', self.prelaunch())

    def test_mention_in_guidance_does_not_authorise(self):
        self.evidence('# review\nother.js:1: wrong\n')
        (self.auto / 'supervisor-guidance.md').write_text('Do not modify other.js\n')
        self.assertIn('SCOPE_UPDATE_REQUIRED', self.prelaunch())

    def selfcheck(self, extra=''):
        before=self.ev.read_bytes()
        result=self.run_shell('if author_selfcheck 42; then echo handover >> "$W/events"; else echo needs-fix >> "$W/events"; fi', extra)
        self.assertEqual(self.ev.read_bytes(),before)
        return result

    def test_selfcheck_pass(self):
        events = self.selfcheck()
        self.assertIn('result=pass', events)
        self.assertIn('handover', events)

    def test_selfcheck_repairs_once(self):
        self.write('package.json', json.dumps({'scripts': {'verify:source-file-size': 'node -e "process.exit(1)"'}}))
        # package.json is intentionally in scope for this fixture.
        with (self.auto / 'task-packet.md').open('a') as f:
            f.write('')
        self.git('add', 'package.json')
        self.git('commit', '-qm', 'budget failure')
        events = self.selfcheck('''codex_run() { echo repair >> "$W/events"; git checkout origin/main -- package.json; git commit -qm repair; }''')
        self.assertEqual(events.count('repair\n'), 1)
        self.assertIn('result=pass', events)

    def test_selfcheck_persistent_budget_failure_stops(self):
        self.write('package.json', json.dumps({'scripts': {'verify:source-file-size': 'node -e "process.exit(1)"'}}))
        events = self.selfcheck('codex_run() { echo repair >> "$W/events"; }')
        self.assertEqual(events.count('repair\n'), 1)
        self.assertIn('result=fail', events)
        self.assertNotIn('handover', events)
        self.assertIn('file-size', (self.w/'state/repair-notes-42.md').read_text())

    def test_missing_budget_script_stops(self):
        self.write('package.json', '{"scripts":{}}')
        self.assertIn('result=fail', self.selfcheck('codex_run() { :; }'))

    def test_selfcheck_assembles_frozen_admission_after_spent_repair(self):
        for body in ['no admission', '## LIBRARY_ADMISSION\nNONE: something else\n']:
            with self.subTest(body=body):
                (self.auto / 'pr-body-current.md').write_text(body)
                (self.auto / 'pr-body-update.md').unlink(missing_ok=True)
                # The default author checker remains a read-only verifier.
                events = self.run_shell('''if python3 "$D/sup/author_selfcheck.py" "$PWD" .autopilot/task-packet.md .autopilot/pr-body-current.md "$W/libadmit-A.md" .autopilot/supervisor-guidance.md; then echo unexpected-pass >> "$W/events"; else echo refused >> "$W/events"; fi''')
                self.assertIn('refused', events)
                self.assertNotIn('unexpected-pass', events)
                self.assertEqual((self.auto/'pr-body-current.md').read_text(), body)
                (self.w/'selfcheck-repair-used').touch()
                events = self.selfcheck('codex_run() { echo repair >> "$W/events"; }')
                self.assertIn('result=pass', events)
                self.assertIn('handover', events)
                self.assertNotIn('repair\n', events)
                assembled = (self.auto/'pr-body-update.md').read_text()
                self.assertTrue(assembled.startswith(body))
                self.assertIn((self.w/'libadmit-A.md').read_text(), assembled)
                self.assertIn('--body-file .autopilot/pr-body-update.md', events)

    def test_selfcheck_missing_authoritative_admission_stops(self):
        (self.w/'libadmit-A.md').unlink()
        (self.auto/'pr-body-current.md').write_text('No admission record')
        events = self.selfcheck('codex_run() { :; }')
        self.assertIn('result=fail', events)
        self.assertNotIn('handover', events)
        self.assertIn('no authoritative admission entries', (self.w/'state/repair-notes-42.md').read_text())

    def test_selfcheck_outside_expected_paths_stops(self):
        self.write('other.js', 'const other = 2;\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'outside scope')
        self.assertIn('result=fail', self.selfcheck('codex_run() { :; }'))
        self.assertIn('other.js', (self.w/'state/repair-notes-42.md').read_text())

    def test_selfcheck_discovers_and_runs_pinned_test(self):
        # F073: self-check delegates pins to the shared base-qualified gate.
        (self.auto/'task-packet.md').write_text('EXPECTED_FILES: scripts/tool.mjs scripts/check.test.mjs\nSAFETY_CHECK: safe\n')
        self.write('scripts/check.test.mjs', (self.repo / 'scripts/check.test.mjs').read_text() + '\n// tool.mjs\n')
        events = self.selfcheck('publication_gate() { gate_pinned_tests origin/main | while read -r pin; do node --test --test-reporter=tap "$pin" || return 1; done; }; codex_run() { echo repair >> "$W/events"; }')
        self.assertIn('result=fail', events)
        self.assertIn('known main assertion', (self.w/'state/repair-notes-42.md').read_text())

    def test_owner_escalation_after_two_nochange_rounds(self):
        events = self.run_shell('nochange_record_round 42 fix; nochange_record_round 42 fix')
        self.assertIn('ESCALATE 42 nochange-owner', events)
        self.assertIn('42 nochange-owner', (self.w / 'state/ESCALATE-42').read_text())

    def test_real_push_boundary_refuses_failed_selfcheck(self):
        # F076: extracted gpush needs its successful draft dependency explicitly.
        prep = read_prep((ROOT / 'prep.sh'))
        push = prep.split('gpush() {', 1)[1].split('\n}\n', 1)[0]
        events = self.run_shell('if gpush origin HEAD; then echo pushed >> "$W/events"; fi',
            'gpush() {' + push + '\n}\n' + 'ensure_draft() { return 0; }; publication_gate() { author_selfcheck; }; author_selfcheck() { echo checked >> "$W/events"; return 1; }\n' +
            'git() { echo git-$* >> "$W/events"; return 0; }')
        self.assertIn('checked', events)
        self.assertNotIn('git-push', events)
        self.assertNotIn('pushed', events)

    def test_real_review_boundary_refuses_failed_selfcheck(self):
        prep = read_prep((ROOT / 'prep.sh'))
        review = 'prereview() {' + prep.split('prereview() {', 1)[1].split('\n}\nmark_prepared()', 1)[0] + '\n}'
        extra = review + '\n' + \
            'author_selfcheck() { echo checked >> "$W/events"; return 1; }\n' + \
            'pilot_patch_id() { echo pid; }; rb_start() { echo dispatched >> "$W/events"; exit 0; }\n' + \
            'git() { case "$1" in fetch) return 0;; *) command git "$@";; esac; }'
        events = self.run_shell('prereview 42 || :', extra)
        self.assertIn('checked', events)
        self.assertNotIn('dispatched', events)

    def test_second_handover_does_not_get_another_repair(self):
        self.write('package.json', json.dumps({'scripts': {'verify:source-file-size': 'node -e "process.exit(1)"'}}))
        events = self.run_shell('author_selfcheck 42 || :; author_selfcheck 42 || :', 'codex_run() { echo repair >> "$W/events"; }')
        self.assertEqual(events.count('repair\n'), 1)
        self.assertEqual(events.count('result=fail'), 2)

    def test_pinned_report_is_reproduced_rather_than_trusted(self):
        self.pinned()
        self.evidence('PR #42 light gate: pinned tests also failing on base: scripts/check.test.mjs\n')
        self.assertIn('main-defect', self.prelaunch())

    def test_evidence_failure_names_must_also_match_base(self):
        self.pinned()
        self.evidence(self.ev.read_text().replace('not ok 1 - a sufficiently long known main assertion', 'not ok 1 - an old failure absent on current main'))
        self.assertIn('launch', self.prelaunch())

    def test_packet_inline_and_glob_scope(self):
        (self.auto / 'task-packet.md').write_text('EXPECTED_FILES: scripts/* other.js\nSAFETY_CHECK: safe\n')
        self.evidence('# review\nother.js:1: fix this\n')
        self.assertIn('launch', self.prelaunch())

    def test_main_gate_reuses_original_affected_input_selection(self):
        fake = self.w / 'devtools'
        fake.mkdir()
        (fake / 'gate.py').write_text('def main(argv):\n assert git_changed_files(None, None) == (["scripts/tool.mjs"], None)\n print("original selection reused")\n return 0\n')
        changed = self.w / 'changed.json'
        changed.write_text('["scripts/tool.mjs"]')
        p = subprocess.run(['python3', str(ROOT / 'sup/nochange_main_gate.py'), str(changed)], cwd=self.repo,
            env=dict(os.environ, CODEX_TASKS_DEVTOOLS=str(fake)), text=True, capture_output=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('original selection reused', p.stdout)

    def test_mark_prepared_checks_even_when_prereview_cannot_run(self):
        prep = read_prep((ROOT / 'prep.sh'))
        mark = 'mark_prepared() {' + prep.split('mark_prepared() {', 1)[1].split('\n}\n', 1)[0] + '\n}'
        events = self.run_shell('mark_prepared 42 || :', mark + '\n' +
            # F071: mark_prepared requires completed review/publication; prereview owns self-check.
            'author_selfcheck() { echo checked >> "$W/events"; return 1; }; prereview() { author_selfcheck; }')
        self.assertIn('checked', events)
        self.assertNotIn('--add-label autopilot:prepared', events)
        self.assertIn('--add-label autopilot:needs-fix',events)

    def test_selfcheck_uses_frozen_task_packet(self):
        (self.w / 'author-packet.md').write_text((self.auto / 'task-packet.md').read_text())
        (self.auto / 'task-packet.md').write_text('EXPECTED_FILES: scripts/tool.mjs other.js\nSAFETY_CHECK: safe\n')
        self.write('other.js', 'changed outside original scope\n')
        events = self.selfcheck('codex_run() { :; }')
        self.assertIn('result=fail', events)
        self.assertIn('other.js', (self.w/'state/repair-notes-42.md').read_text())

    def test_signature_regate_does_not_run_gate_repair_agent(self):
        events = self.run_shell('nochange_regate 42',
            'local_gate() { echo gated >> "$W/events"; return 1; }; gate_failed() { echo needs-fix >> "$W/events"; }; codex_run() { echo agent >> "$W/events"; }')
        self.assertIn('gated', events)
        self.assertIn('needs-fix', events)
        self.assertNotIn('agent', events)

    def test_prelaunch_precedes_conflict_writer(self):
        prep = read_prep((ROOT / 'prep.sh'))
        actual = prep.index('  nochange_prelaunch "$fixpr" "$br"')
        conflict = prep.index('EFFORT=high ISOLATION_FLOW=prep-fix codex_run "$W/repo" "$W/conflict.md"')
        self.assertLess(actual, conflict)

    def test_github_log_is_attached_before_unmapped_job_launch(self):
        self.evidence('# Why PR #42 (checks, now)\n- job 123 contracts\n')
        prep = read_prep((ROOT / 'prep.sh'))
        enrich = 'nochange_job_evidence() {' + prep.split('nochange_job_evidence() {', 1)[1].split('# END nochange_job_evidence', 1)[0]
        events = self.run_shell('nochange_job_evidence 42 || exit 1; cp "$S/evidence-42.md" .autopilot/fix-evidence.md; if nochange_prelaunch 42 fix; then echo launch >> "$W/events"; fi',
            enrich + '\n' + 'gh() { echo "gh $*" >> "$W/events"; echo "✖ a GitHub-only failing assertion"; }')
        self.assertIn('✖ a GitHub-only failing assertion', (self.auto / 'fix-evidence.md').read_text())
        self.assertIn('launch', events)
        self.assertLess(events.index('run view --job 123 --log'), events.index('launch'))
        self.assertNotIn('main-defect', events)

    def test_unmapped_plain_review_finding_does_not_become_main_defect(self):
        self.pinned()
        self.evidence(self.ev.read_text() + '\nscripts/tool.mjs:1: incorrect calculation needs repair\n')
        self.assertIn('launch', self.prelaunch())

    def test_early_verified_main_and_unverified_stale_preserve_accounting(self):
        # F058: only pilot-reproduced MAIN_DEFECT is reclassified.
        prep=read_prep((ROOT/'prep.sh'))
        flow='case "$_verdict" in'+prep.split('    case "$_verdict" in',1)[1].split('    esac',1)[0]+'esac'
        extra='nochange_main_defect() { return 0; }; fix_escalate() { echo "escalated $*" >> "$W/events"; }'
        events=self.run_shell('_verdict=MAIN_DEFECT; _detail=reason; '+flow,extra)
        self.assertTrue((self.w/'state/nochange-sig-42').is_file())
        self.assertIn('NOCHANGE class=main',events)
        self.run_shell('_verdict=MAIN_DEFECT; _detail=reason; '+flow,extra)
        self.assertIn('42 nochange-owner',(self.w/'state/ESCALATE-42').read_text())
        events=self.run_shell('_verdict=STALE; _detail=reason; '+flow,extra)
        self.assertIn('escalated unverified STALE',events)
        self.assertEqual((self.w/'state/nochange-count-42').read_text(),'2\n')

    def test_empty_commit_is_recorded_as_early_nochange(self):
        self.git('commit', '--allow-empty', '-qm', 'agent changed head')
        events = self.run_shell('nochange_verdict_round 42 fix main')
        # F063: an empty commit is not a substantive repair.
        self.assertTrue((self.w / 'state/nochange-sig-42').exists())
        self.assertIn('NOCHANGE class=', events)

    def test_early_scope_decision_also_stores_nochange_signature(self):
        prep = read_prep((ROOT / 'prep.sh'))
        escalate = 'fix_escalate() {' + prep.split('fix_escalate() {', 1)[1].split('\n}\n', 1)[0] + '\n}'
        events = self.run_shell('fix_escalate SCOPE_UPDATE_REQUIRED scope', escalate + '\nwake_sup() { :; }')
        self.assertTrue((self.w / 'state/nochange-sig-42').is_file())
        self.assertIn('NOCHANGE class=scope', events)

    def test_scope_owner_request_fixture_stub_is_observable(self):
        events = self.run_shell('lifecycle ask-scope 42 "scripts/a.py"')
        self.assertIn('scope-owner-request', events)

    def test_selfcheck_repair_commit_rejection_prevents_handover(self):
        (self.auto / 'task-packet.md').write_text('EXPECTED_FILES: scripts/tool.mjs package.json\nSAFETY_CHECK: safe\n')
        self.write('package.json', json.dumps({'scripts': {'verify:source-file-size': 'node -e "process.exit(1)"'}}))
        self.git('add', 'package.json')
        self.git('commit', '-qm', 'budget failure')
        (self.w / 'fixed-package.json').write_text(json.dumps({'scripts': {'verify:source-file-size': 'node -e "process.exit(0)"'}}))
        events = self.selfcheck('codex_run() { cp "$W/fixed-package.json" package.json; }; git() { if [ "$1" = commit ]; then return 1; else command git "$@"; fi; }')
        self.assertIn('result=fail', events)
        self.assertNotIn('handover', events)

    def test_handover_sites_are_guarded(self):
        prep = read_prep((ROOT / 'prep.sh'))
        self.assertIn('author_selfcheck "${fixpr:-${adopt:-${newpr:-}}}" --stage-only || return 1', prep)
        self.assertIn('author_selfcheck "$pr" --stage-only || return 1', prep)
        self.assertIn('author_selfcheck "" || return 0', prep)
        self.assertIn('nochange_prelaunch "$fixpr" "$br"', prep)
        self.assertIn('nochange_record_round "$fixpr" "$br"', prep)


class Monitoring(unittest.TestCase):
    def test_both_logs_legacy_not_run_and_prevented(self):
        from sup import nochange_metrics as m
        now = dt.datetime(2026, 11, 11, 12, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / 'a', Path(tmp) / 'b'
            a.write_text('2026-11-11T10:00:00Z [prep1] fixing PR #42 (round 1, effort high) in /tmp/a\n2026-11-11T10:01:00Z [prep1] PR #42: fix agent did not run (INFRA, not counted)\n2026-11-11T10:02:00Z [prep1] NOCHANGE-PREVENTED reason=same-evidence pr=43\n')
            b.write_text('2026-11-11T11:00:00Z [prep2] fixing PR #42 (round 2, effort high) in /tmp/b\n2026-11-11T11:01:00Z [prep2] PR #42 fix round 2 produced no change\n2026-11-11T11:01:01Z [prep2] NOCHANGE class=UNCLASSIFIED pr=42 round=2\n')
            r = m.collect([a, b], now)
            self.assertEqual((r['rounds'], r['nochange'], r['unclassified'], r['preventable'], r['prevented']), (1, 1, 1, 0, 1))
            # F238: launcher failures are separate from completed owner rounds.
            self.assertEqual(r['launch_failures'],1)
            self.assertEqual(r['nochange_rate'], 1)
            from sup import health_invariants as h
            # Lesson 330: only post-activation rounds of an OPEN PR escalate.
            # Keep this fixture offline and prove missing activation cannot
            # manufacture an owner violation from historical telemetry.
            from unittest.mock import patch
            with patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0, '[{"number":42}]', '')):
                alerts = h.nochange_alerts([a, b], now, state=Path(tmp))
            self.assertIn('nochange-unclassified', alerts)
            self.assertNotIn('nochange-preventable', alerts)  # F238
            self.assertFalse((Path(tmp) / 'ESCALATE-42').exists())
            marker = Path(tmp) / 'nochange-owner-since'; marker.touch()
            import time
            started = now.timestamp() - 24 * 3600; os.utime(marker, (started, started))
            # Two completed no-change outcomes, in addition to a failed launch.
            with b.open('a') as log:
                log.write('2026-11-11T11:02:00Z [prep2] NOCHANGE class=UNCLASSIFIED pr=42 round=3\n')
            from sup.pr_lifecycle import transact
            transact(Path(tmp),42,'nochange',signature='one');transact(Path(tmp),42,'nochange',signature='two')
            with patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0, '[{"number":42}]', '')):
                h.nochange_alerts([a, b], now, state=Path(tmp))
            self.assertIn('42 nochange-owner', (Path(tmp) / 'ESCALATE-42').read_text())

    def test_report_daily_totals_and_seven_day_trend(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'log'
            stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            log.write_text(f'{stamp} [prep1] NOCHANGE-PREVENTED reason=main-defect pr=42\n')
            p = subprocess.run(['python3', str(ROOT / 'sup/nochange-report.py'), str(log)], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn('prevented=1', p.stdout)
            self.assertIn('unclassified=0', p.stdout)
            self.assertIn('7-day trend', p.stdout)

    def test_rate_threshold_and_warns(self):
        from sup import nochange_metrics as m
        now = dt.datetime(2026, 11, 11, 12, tzinfo=dt.timezone.utc)
        starts = ''.join(f'2026-11-11T10:{i:02}:00Z [prep1] fixing PR #{i} (round 1, effort high) in /tmp/run\n' for i in range(10))
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'log'
            log.write_text(starts + '2026-11-11T11:00:00Z [prep1] PR #0: fix agent did not run (INFRA, not counted)\n')
            r = m.collect([log], now)
            self.assertNotIn('nochange-rate', m.alerts(r))
            # F238/F243: launch failures and incomplete starts cannot inflate rates.
            self.assertNotIn('nochange-preventable',m.alerts(r))
            self.assertEqual(r['launch_failures'],1)
            self.assertEqual(r['incomplete'],9)
            with log.open('a') as out:
                out.write('2026-11-11T11:01:00Z [prep1] PR #1 fix round 1 produced no change\n')
                for i in range(2,10):out.write(f'2026-11-11T11:02:{i:02}Z [prep1] PR #{i} fixed; pre-reviewing\n')
                out.write('2026-11-11T11:03:00Z [prep1] fixing PR #10 (round 1, effort high) in /tmp/run\n2026-11-11T11:04:00Z [prep1] NOCHANGE class=main pr=10 round=1\n')
            r = m.collect([log], now)
            self.assertEqual(m.alerts(r)['nochange-rate'][0], 'CRIT')
            self.assertEqual(m.alerts(r)['nochange-unclassified'][0], 'WARN')
