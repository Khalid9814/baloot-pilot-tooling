"""Focused offline probes; source fragments execute only in disposable fixtures.
Consumer: sup/enforcement-selftest.sh -> unittest discover -s sup/tests.
"""
from sup.tests.support.prep_source import read_prep
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from sup.tests.c2_fixture_runtime import prefix,install

ROOT = Path(__file__).resolve().parents[2]
PREP = Path(os.environ.get('POLISH3_B1_PREP', ROOT / 'prep.sh'))


def function(name):
    match = re.search(r'^' + re.escape(name) + r'\(\) \{.*?^\}', read_prep(PREP), re.M | re.S)
    return prefix(name,read_prep(PREP))+match[0] if match else name + '() { return 99; }'


def section(start, end):
    source = read_prep(PREP)
    return source[source.index(start):source.index(end, source.index(start))]


class Prep(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        for directory in ('state', 'work', 'tools/sup', 'bin'):
            (self.root / directory).mkdir(parents=True)
        (self.repo / '.autopilot').mkdir()
        install(self.root/'tools/sup')
        self.git('init', '-q')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        (self.repo / '.git/info/exclude').write_text('.autopilot/\nhidden/\nnode_modules/\n')
        (self.repo / 'source').write_text('initial\n')
        self.git('add', 'source')
        self.git('commit', '-qm', 'initial')
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.git('update-ref', 'refs/remotes/origin/work', 'HEAD')

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.repo, text=True).strip()

    def sh(self, script, **env):
        pre = '''set -uo pipefail
S="$CASE/state"; W="$CASE/work"; D="$CASE/tools"; SLOT=2; R=owner/repo
export BALOOT_STATE="$S" BALOOT_HOST="${BALOOT_HOST:-khalidWorks}"
fixpr=7; adopt=""; newpr=""; br=work; cnt=0; PGD=""
log(){ echo "$*" >> "$S/events"; }
mirror_esc(){ :; }; wake_sup(){ :; }; release_pr(){ :; }
gh(){ case "$*" in *"--json title,body,headRefName"*) printf '[]';; esac; }; pg_stop(){ echo pg-stop >> "$S/events"; }
'''
        return subprocess.run(['bash', '-c', pre + script], cwd=self.repo,
                              env=dict(os.environ, CASE=str(self.root), **env),
                              capture_output=True, text=True, timeout=20)

    def identity_guard(self, mutation):
        # On the old script execute the actual HEAD/status purity predicate.
        if 'phase_a_identity() {' in read_prep(PREP):
            code = function('phase_a_identity') + '''
before=$(phase_a_identity .autopilot/TASK-libadmit.md .autopilot/NO_TASK.md) || exit 90
MUTATION
after=$(phase_a_identity .autopilot/TASK-libadmit.md .autopilot/NO_TASK.md) || exit 91
[ "$before" = "$after" ]
'''
        else:
            code = '''before_head=$(git rev-parse HEAD); before=$(git status --porcelain --untracked-files=all)
MUTATION
[ "$(git rev-parse HEAD)" = "$before_head" ] && [ "$(git status --porcelain --untracked-files=all)" = "$before" ]
'''
        return self.sh(code.replace('MUTATION', mutation))

    def test_G017_rejects_ignored_authority_and_same_status_byte_edits(self):
        (self.repo / '.autopilot/task-packet.md').write_text('scope one\n')
        (self.repo / 'source').write_text('already dirty\n')
        for mutation in ["echo 'scope two' > .autopilot/task-packet.md",
                         "echo 'different dirty bytes' > source",
                         "git update-index --assume-unchanged source",
                         "git config core.hooksPath /tmp/foreign-hooks"]:
            with self.subTest(mutation=mutation):
                self.assertNotEqual(self.identity_guard(mutation).returncode, 0)
                self.git('update-index', '--no-assume-unchanged', 'source')

    def test_G017_allows_only_the_declared_phase_artifacts(self):
        p = self.identity_guard("echo 'NONE: fixture' > .autopilot/TASK-libadmit.md; echo blocked > .autopilot/NO_TASK.md")
        self.assertEqual(p.returncode, 0, p.stderr)
        (self.repo / 'hidden').mkdir()
        (self.repo / 'hidden/authority').write_text('first')
        self.assertNotEqual(self.identity_guard('echo second > hidden/authority').returncode, 0)

    def test_G017_real_phase_dispatch_checks_identity_before_archive(self):
        code = section('log "phase A: library admission for $LA_TC in $W"', '\nif [ ! -e .autopilot/NO_TASK.md ]; then\n  printf')
        code = function('phase_a_identity') + '''
LA_TC=TASK; LA_HEAD=$(git rev-parse HEAD)
LA_INPUTS=$(phase_a_identity .autopilot/TASK-libadmit.md .autopilot/NO_TASK.md) || exit 90
la_stop(){ echo STOPPED; exit 0; }
la_archive(){ echo ARCHIVED; }
codex_run(){ echo 'NONE: fixture' > .autopilot/TASK-libadmit.md; echo widened > .autopilot/task-packet.md; }
''' + code
        p = self.sh(code)
        self.assertNotIn('ARCHIVED', p.stdout)
        self.assertIn('STOPPED', p.stdout)

    def test_G072_all_exit_traps_preserve_unpublished_recovery(self):
        # Compose every actual registration in execution order, not just the first.
        traps = '\n'.join(line for line in read_prep(PREP).splitlines() if line.startswith('trap ') and line.endswith(' EXIT'))
        for newpr in ('', '81'):
            with self.subTest(newpr=newpr):
                p = self.sh('''
TASK_START_HEAD=$(git rev-parse HEAD)
newpr=PRVALUE
task_incident(){ echo "$*" >> "$S/recovery"; }
'''.replace('PRVALUE', newpr) + traps + '\nexit 0')
                self.assertEqual(p.returncode, 0, p.stderr)
                path = self.root / 'state/recovery'
                if newpr:
                    self.assertFalse(path.exists())
                else:
                    self.assertIn('task-exited-without-pr', path.read_text() if path.exists() else '')
                    path.unlink(missing_ok=True)
        self.assertIn('pg-stop', (self.root / 'state/events').read_text())

    def review(self, result):
        (self.root / 'tools/sup/launch_accounting.py').write_text('raise SystemExit(0)\n')
        return self.sh(function('c21_review') + '''
timeout(){
  local previous="" arg
  for arg in "$@"; do [ "$previous" != -o ] || printf '%s' "$REVIEW" > "$arg"; previous=$arg; done
  return 0
}
c21_review 7 "$(git rev-parse HEAD)"
''', REVIEW=result)

    def test_G082_incomplete_mixed_and_malformed_review_results_refuse(self):
        for result in ['NO FINDINGS\nREVIEW INCOMPLETE: could not read changed code\n',
                       'NO FINDINGS\nP1 | source:1 | defect | reproduce\n',
                       'P1 | source | defect | reproduce\n',
                       'P1 | source:1 | defect | reproduce\nCoverage unavailable\n',
                       'P1 | source:1 |  | reproduce\n']:
            with self.subTest(result=result):
                self.assertNotEqual(self.review(result).returncode, 0)

    def test_G082_complete_no_findings_and_complete_finding_records_pass(self):
        for result in ['NO FINDINGS\n',
                       'P1 | source:1 | defect | run fixture\nP2 | scripts/a.test.mjs:5 | second defect | run fixture two\n']:
            with self.subTest(result=result):
                p = self.review(result)
                self.assertEqual(p.returncode, 0, p.stderr)

    def verdict_dispatch(self, verdict, output, tool_output):
        (self.repo / '.autopilot/round-verdict.json').write_text(json.dumps(dict(verdict=verdict, paths=[], reason='fixture')))
        (self.root / 'work/fix.out').write_text(output)
        (self.root / 'work/fix.out.log').write_text(tool_output)
        body = section('    _verdict=$(fix_verdict .autopilot/round-verdict.json)', '\n    break\n    done')
        return self.sh(function('fix_verdict') + '''
CODEX_LOG_OFFSET=0; LA_TC=TASK; _admission_retry=0
nochange_has_repair(){ return 0; }
nochange_main_defect(){ return 1; }
fix_escalate(){ echo "ESCALATED $*"; exit 0; }
'''+body+'\necho ACCEPTED')

    def test_G087_changed_verdict_ignores_unrelated_test_transcript(self):
        p = self.verdict_dispatch('CHANGED', 'Implemented fixture\n', 'STATE: BLOCKED (expected negative-test output)\n')
        self.assertIn('ACCEPTED', p.stdout, p.stderr)
        self.assertNotIn('ESCALATED', p.stdout)

    def test_G087_terminal_verdict_remains_authoritative_and_conflicts_refuse(self):
        p = self.verdict_dispatch('AUTHORITY', 'Need owner decision\n', '')
        self.assertIn('ESCALATED AUTHORITY', p.stdout)
        p = self.verdict_dispatch('CHANGED', 'STATE: BLOCKED missing scope\n', '')
        self.assertIn('ESCALATED', p.stdout)

    def test_G017_admission_retry_requires_a_verified_source_baseline(self):
        (self.root/'work/libadmit-frozen.md').write_text('NONE: initial\n')
        p = self.verdict_dispatch('LIBRARY_ADMISSION_MISSING', 'Need a new API\n', '')
        self.assertIn('ESCALATED ADMISSION_RETRY_DIRTY', p.stdout)


if __name__ == '__main__':
    unittest.main()
