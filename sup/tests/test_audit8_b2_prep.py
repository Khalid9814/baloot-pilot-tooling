"""Offline extracted prep paths, using real git repositories for repair retention."""
from sup.tests.support.prep_source import read_prep
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(os.environ.get('AUDIT8_B2_PREP', ROOT / 'prep.sh'))


def function(name, source=None):
    source = source if source is not None else read_prep(SOURCE)
    match = re.search(r'^'+re.escape(name)+r'\(\) \{.*?^\}', source, re.M | re.S)
    return match.group(0) if match else ''


class Prep(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for d in ('state', 'work', 'repo/.autopilot'):(self.root / d).mkdir(parents=True)
        self.repo = self.root / 'repo'
        self.shell('git init -q; git config user.email fixture@example.invalid; git config user.name Fixture; echo original > source; git add source; git commit -qm initial; git update-ref refs/remotes/origin/main HEAD')

    def shell(self, script, **env):
        pre = 'set -uo pipefail\nW="$CASE/work"; S="$CASE/state"; D="$ROOT"; SLOT=2; R=fixture\nlog(){ echo "$*" >> "$W/events"; }\n'
        return subprocess.run(['bash', '-c', pre+script], cwd=self.repo,
                              env=dict(os.environ, CASE=str(self.root), ROOT=str(ROOT), **env), text=True, capture_output=True)

    def test_f077_shadow_stops_before_snapshot_cleanup_or_live_helpers(self):
        source = read_prep(SOURCE)
        before = source.split('# Lesson 174', 1)[0]
        before = before.replace('source /home/khalid/work/baloot-autopilot3/sup/patch-id.sh', ':')
        p = self.root / 'prep.sh'; p.write_text(before+'\necho UNSAFE\n')
        result = subprocess.run(['bash', str(p), '2'], env=dict(os.environ, BALOOT2_SHADOW='1', BALOOT_SNAPSHOT=str(p)), text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('UNSAFE', result.stdout)

    def test_f057_missing_malformed_and_unsupported_verdict_stop_handover(self):
        source = read_prep(SOURCE)
        a = source.index('    _verdict=$(fix_verdict .autopilot/round-verdict.json)')
        b = source.index('    _legacy=', a)
        route = source[a:b]
        for text in ('', '{bad', json.dumps(dict(verdict='BOGUS', paths=[], reason='why'))):
            with self.subTest(text=text):
                (self.repo / '.autopilot/round-verdict.json').write_text(text)
                r = self.shell(function('fix_verdict')+'\nfix_escalate(){ echo "$*"; }; fixpr=7; br=branch\n'+route+'\necho HANDED_OVER\n')
                self.assertNotIn('HANDED_OVER', r.stdout)
                self.assertIn('INVALID_VERDICT', r.stdout)

    def test_f057_changed_without_repair_is_terminal(self):
        source = read_prep(SOURCE)
        a = source.index('    _verdict=$(fix_verdict .autopilot/round-verdict.json)'); b = source.index('    _legacy=', a)
        (self.repo / '.autopilot/round-verdict.json').write_text(json.dumps(dict(verdict='CHANGED', paths=['source'], reason='fixed')))
        r = self.shell(function('fix_verdict')+'\nfix_escalate(){ echo "$*"; }; nochange_has_repair(){ return 1; }; fixpr=7; br=branch\n'+source[a:b]+'\necho HANDED_OVER\n')
        self.assertNotIn('HANDED_OVER', r.stdout)
        self.assertIn('CHANGED_WITHOUT_REPAIR', r.stdout)

    def test_f062_unknown_named_check_failure_does_not_ready_rerun(self):
        source = read_prep(SOURCE)
        a = source.index('    if head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q \'(checks\'; then', source.index('  if ! nochange_has_repair'))
        b = source.index('\n    gh pr edit "$fixpr"', source.index('      log "PR #$fixpr: no change and no test/assertion', a))
        (self.root / 'state/evidence-7.md').write_text('# Why PR #7 (checks, now)\n- job 9 build FAILURE\n')
        r = self.shell('fixpr=7; gh(){ :; }; mark_prepared(){ echo READY; };\n'+source[a:b])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('READY', r.stdout)

    def test_f072_rejected_commits_preserve_staged_patch_and_stop_before_gate(self):
        hook = self.repo / '.git/hooks/commit-msg'; hook.write_text('#!/bin/bash\necho REJECTED >&2\nexit 1\n'); hook.chmod(0o755)
        (self.repo / 'source').write_text('completed repair\n')
        source = read_prep(SOURCE)
        # Execute all three real commit call sites, with the common retention helper.
        for phrase in ('fix: address merge-slot findings', 'chore: finish preparation for merge', 'fix: address pre-push hook findings'):
            with self.subTest(phrase=phrase):
                line = next(x for x in source.splitlines() if phrase in x)
                # Preserve the publisher call site's function return context.
                r = self.shell(function('commit_repair')+'\ncommit_attempt() {\nfixpr=7; adopt=7\n'+line+'\necho GATE_RAN\n}\ncommit_attempt\n')
                self.assertNotIn('GATE_RAN', r.stdout)
                self.assertEqual((self.repo / 'source').read_text(), 'completed repair\n')
                self.assertIn('source', self.shell('git diff --cached --name-only').stdout)
                self.assertTrue(list((self.root / 'state').glob('commit-rejected-*/work.patch')))
                self.assertTrue(any('REJECTED' in p.read_text() for p in (self.root / 'state').glob('commit-rejected-*/hook.log')))

    def selfcheck_functions(self):
        return '\n'.join(function(x) for x in ('nochange_snapshot_tree', 'author_selfcheck_key', 'author_selfcheck_once'))

    def test_f073_base_qualified_gate_is_used_instead_of_raw_pinned_rejection(self):
        script = self.selfcheck_functions()+'''
python3(){ return 0; }
timeout(){ shift; "$@"; }
gate_pinned_tests(){ echo scripts/existing.test.mjs; }
node(){ echo RAW_REJECT; return 1; }
publication_gate(){ echo BASE_QUALIFIED_GATE; return 0; }
author_selfcheck_once packet body admission
'''
        r = self.shell(script)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('RAW_REJECT', r.stdout)
        self.assertIn('BASE_QUALIFIED_GATE', r.stdout)

    def test_f074_selfcheck_reuses_exact_inputs_and_invalidates_body_tool_and_tree(self):
        (self.repo / 'packet').write_text('packet'); (self.repo / 'body').write_text('body'); (self.repo / 'admission').write_text('admission')
        self.shell('git add packet body admission; git commit -qm inputs')
        # A private copy of the deterministic helper is also part of the fingerprint.
        tool = self.root / 'tools/sup'; tool.mkdir(parents=True)
        (tool / 'author_selfcheck.py').write_text('# identity one')
        r = self.shell(self.selfcheck_functions()+'''
D="$CASE/tools"
python3(){ [ "${2:-}" = --assemble ] || echo check >> "$W/checks"; return 0; }
timeout(){ shift; "$@"; }
publication_gate(){ return 0; }
author_selfcheck_once packet body admission || exit 1
author_selfcheck_once packet body admission || exit 2
[ "$(wc -l < "$W/checks")" = 1 ] || exit 3
echo changed > body
author_selfcheck_once packet body admission || exit 4
[ "$(wc -l < "$W/checks")" = 2 ] || exit 5
echo '# identity two' > "$D/sup/author_selfcheck.py"
author_selfcheck_once packet body admission || exit 6
[ "$(wc -l < "$W/checks")" = 3 ] || exit 7
echo more > source
author_selfcheck_once packet body admission || exit 8
[ "$(wc -l < "$W/checks")" = 4 ] || exit 9
''')
        self.assertEqual(r.returncode, 0, r.stdout+r.stderr)

    def test_f075_active_composition_archives_both_gate_success_routes(self):
        # B1 already repairs the prep consumer in our base. Verify the sourced
        # active wrapper's immediate-pass and repaired-pass routes independently.
        entry = 'prep_gate_and_fix' if function('prep_gate_and_fix') else 'gate_and_fix'
        for initial_failure in (False, True):
            with self.subTest(initial_failure=initial_failure):
                r = self.shell(function('prep_gate_and_fix')+'''
setup_tree(){ :; }
record_gate_pass(){ echo ARCHIVED; }
'''+(ROOT / 'gate-summary.sh').read_text().split('\ngate_failed()')[0]+'''
local_gate(){ calls=$((calls+1)); [ "$calls" -gt "$initial" ]; }
gate_only_infra(){ return 1; }
gate_failures(){ :; }
codex_run(){
  echo completed > "$3"
  echo '{"verdict":"CHANGED","paths":["source"],"reason":"fixture repair"}' > .autopilot/round-verdict.json
}
calls=0
initial='''+str(int(initial_failure))+'''
printf '# fixture gate log\\n' > "$W/gate.log"
prep_gate_and_fix
'''.replace('\nprep_gate_and_fix\n', '\n'+entry+'\n'))
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn('ARCHIVED', r.stdout)

    def test_f073_new_failure_remains_blocking(self):
        r = self.shell(self.selfcheck_functions()+'''
python3(){ return 0; }
timeout(){ shift; "$@"; }
publication_gate(){ return 1; }
author_selfcheck_once packet body admission
''')
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.root / 'work/author-selfcheck-key').exists())

if __name__ == '__main__':
    unittest.main()
