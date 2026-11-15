"""Owner grants reuse the real chained-owner verifier in private state."""
from sup.tests.support.prep_source import read_prep
import json
import os
from pathlib import Path
import subprocess
import unittest

from sup.tests.test_polish3_b1_prep import ROOT, PREP, Prep, function, section
from sup.tests import test_owner_ledger_chain as fixtures


class Grants(Prep):
    def setUp(self):
        super().setUp()
        for source in ('plan_owner.py', 'plan_records.py', 'plan_branches.py', 'pr_lifecycle.py', 'owner-ledger-chain.py', 'owner_channel.py'):
            (self.root/'tools/sup'/source).unlink(missing_ok=True)
            (self.root/'tools/sup'/source).symlink_to(ROOT/'sup'/source)
        (self.root/'state/fixcount-7').write_text('5\n')
        self.head = self.git('rev-parse', 'HEAD')

    def evidence(self, questions, answers=None):
        fixture = fixtures.OwnerChain()
        fixture.setUp()
        answers = answers or ['yes'] * len(questions)
        ledger = fixture.ledger + ''.join(
            f'- 2026-11-12T00:00:{i:02}Z OWNER chat ACTION Question: «{q}» Answer verbatim: «{a}»\n'
            for i, (q, a) in enumerate(zip(questions, answers)))
        (self.root/'state/ledger').write_text(ledger)
        rows=fixtures.CHAIN.inventory(ledger, fixture.plan)
        (self.root/'state/chain').write_text(fixtures.CHAIN.encode(rows))
        fixtures.CHAIN.record_checkpoint(self.root/'state/chain.checkpoint.json',rows[-1][3],
            'chat:offline-owner-grant-fixture')

    def grant(self, operation, **fields):
        data = dict(repo='owner/repo', pr=7, operation=operation, evidence_url='ledger:2026-11-12T00:00:00Z', **fields)
        (self.root/'state'/('squash-7' if operation == 'squash' else 'owner-continue-7')).write_text(json.dumps(data))

    def run_grant(self, operation, binding=None, **env):
        return self.sh(function('owner_grant') + f'\nowner_grant {operation} 7 "{binding or self.head}" 5',
                       BALOOT_OWNER_LEDGER=str(self.root/'state/ledger'),
                       OWNER_CHAIN=str(self.root/'state/chain'), **env)

    def test_G018_exact_current_owner_squash_is_consumed_once_centrally(self):
        self.evidence([f'Squash published history for owner/repo #7 head={self.head}?'])
        self.grant('squash', head=self.head)
        p = self.run_grant('squash')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), self.head)
        self.grant('squash', head=self.head)  # A stale host replays its synced marker.
        self.assertNotEqual(self.run_grant('squash').returncode, 0)
        self.assertEqual(len(list((self.root/'state/owner-grants').glob('squash-*.json'))), 1)

    def test_G018_bare_wrong_head_wrong_repo_and_revoked_grants_refuse(self):
        question = f'Squash published history for owner/repo #7 head={self.head}?'
        self.evidence([question])
        path = self.root/'state/squash-7'
        path.write_text('please squash\n')
        self.assertNotEqual(self.run_grant('squash').returncode, 0)
        self.grant('squash', head='f'*40)
        self.assertNotEqual(self.run_grant('squash').returncode, 0)
        self.grant('squash', head=self.head)
        data = json.loads(path.read_text()); data['repo'] = 'fork/repo'; path.write_text(json.dumps(data))
        self.assertNotEqual(self.run_grant('squash').returncode, 0)
        self.grant('squash', head=self.head)
        self.evidence([question, question], ['yes', 'no'])
        self.assertNotEqual(self.run_grant('squash').returncode, 0)
        self.assertFalse((self.root/'state/owner-grants').exists())

    def test_G018_concurrent_consumers_get_only_one_squash_authorization(self):
        self.evidence([f'Squash published history for owner/repo #7 head={self.head}?'])
        self.grant('squash', head=self.head)
        p = self.sh(function('owner_grant')+'''
(owner_grant squash 7 "$(git rev-parse HEAD)" 1 > "$W/first"; echo $? > "$W/first.rc") &
first=$!
(owner_grant squash 7 "$(git rev-parse HEAD)" 1 > "$W/second"; echo $? > "$W/second.rc") &
second=$!
wait "$first"; wait "$second"
''', BALOOT_OWNER_LEDGER=str(self.root/'state/ledger'), OWNER_CHAIN=str(self.root/'state/chain'))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(sorted(int((self.root/'work'/name).read_text()) for name in ('first.rc', 'second.rc')), [0, 1])

    def test_G018_remote_host_consumes_the_central_record_and_cannot_replay_local_state(self):
        self.evidence([f'Squash published history for owner/repo #7 head={self.head}?'])
        self.grant('squash', head=self.head)
        central = self.root/'central'; central.mkdir()
        (central/'squash-7').write_bytes((self.root/'state/squash-7').read_bytes())
        code = function('owner_grant')+'''
KW_S="$CASE/central"; KW_SSH=transport
transport(){ "$@"; }
owner_grant squash 7 "$(git rev-parse HEAD)" 1
'''
        env = dict(BALOOT_HOST='sknana', BALOOT_OWNER_LEDGER=str(self.root/'state/ledger'), OWNER_CHAIN=str(self.root/'state/chain'))
        self.assertEqual(self.sh(code, **env).returncode, 0)
        self.assertTrue((self.root/'state/squash-7').exists())
        self.assertFalse((self.root/'state/owner-grants').exists())
        self.assertEqual(len(list((central/'owner-grants').glob('squash-*.json'))), 1)
        self.assertNotEqual(self.sh(code, **env).returncode, 0)

    def test_G018_unverified_marker_cannot_reach_the_actual_history_rewrite(self):
        self.evidence(['Coffee?'])
        (self.root/'state/squash-7').write_text('unbound\n')
        code = section('  sq=""\n  if [ -e "$S/squash-$fixpr" ]; then', '\n  [ "$gate" = 0 ] || { gate_failed "$fixpr"; exit 0; }')
        p = self.sh(function('owner_grant')+'''
gate=0; sq=""
fix_escalate(){ echo "ESCALATED $*"; exit 0; }
premerge_main(){ return 0; }; prep_gate_and_fix(){ return 0; }
git(){ case "$1" in reset|commit) echo DESTRUCTIVE >> "$S/actions" ;; *) command git "$@" ;; esac; }
'''+code, BALOOT_OWNER_LEDGER=str(self.root/'state/ledger'), OWNER_CHAIN=str(self.root/'state/chain'))
        self.assertNotIn('DESTRUCTIVE', (self.root/'state/actions').read_text() if (self.root/'state/actions').exists() else '')
        self.assertIn('ESCALATED', p.stdout)

    def test_G019_bound_allowance_is_idempotent_and_stops_at_the_ceiling(self):
        q = 'Continue repairs for owner/repo #7 after checkpoint=5 for 3 additional rounds?'
        self.evidence([q]); self.grant('continue', checkpoint=5, allowance=3)
        p = self.run_grant('continue', '5')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), '8')
        (self.root/'state/fixcount-7').write_text('7\n')
        self.assertEqual(self.run_grant('continue', '7').stdout.strip(), '8')
        (self.root/'state/fixcount-7').write_text('8\n')
        self.assertEqual(self.run_grant('continue', '8').stdout.strip(), '8')
        self.assertEqual(len(list((self.root/'state/owner-grants').glob('continue-*.json'))), 1)

    def test_G019_numeric_garbage_excessive_and_wrong_checkpoint_never_extend(self):
        self.evidence(['Continue repairs for owner/repo #7 after checkpoint=5 for 3 additional rounds?'])
        for text in ['1000000000', '$(touch sentinel)', '-1', '{}']:
            (self.root/'state/owner-continue-7').write_text(text)
            self.assertNotEqual(self.run_grant('continue', '5').returncode, 0)
        for checkpoint, allowance in [(4, 3), (5, 999), (5, True), (True, 3)]:
            self.grant('continue', checkpoint=checkpoint, allowance=allowance)
            self.assertNotEqual(self.run_grant('continue', '5').returncode, 0)
        self.assertFalse((self.repo/'sentinel').exists())

    def test_G019_live_checkpoint_allows_granted_rounds_then_stops(self):
        repo='Khalid9814/baloot-platform'
        self.evidence([f'Continue repairs for {repo} #7 after checkpoint=5 for 3 additional rounds?'])
        self.grant('continue', checkpoint=5, allowance=3)
        marker=self.root/'state/owner-continue-7'
        record=json.loads(marker.read_text());record['repo']=repo;marker.write_text(json.dumps(record))
        env=dict(BALOOT_OWNER_LEDGER=str(self.root/'state/ledger'),OWNER_CHAIN=str(self.root/'state/chain'))
        self.assertEqual(self.sh(function('owner_grant')+f'\nR={repo}; owner_grant continue 7 5 5',**env).returncode,0)
        (self.root/'state/fix-round-limit').write_text('5\n')
        (self.root/'state/fixcount-7').write_text('7\n')
        (self.root/'state/evidence-7.md').write_text('unchanged checkpoint evidence\n')
        (self.root/'work/checkpoint-writer.md').write_text('third authorized writer\n')
        body = section('  _lim=$(cat "$S/fix-round-limit"', '  # Lesson 91')
        from sup.tests.repair_round_fixture import shell_initialize
        initialize=shell_initialize(7).replace('sys.path.insert(0,sys.argv[1])',
                                               f'sys.path.insert(0,{str(ROOT)!r})')
        for count in (7, 8):
            # Adopt the exact existing grant anchor at seven. The first
            # admitted writer below creates the real eighth charged attempt.
            code=(ROOT/'sup/prep/claims.sh').read_text()+'\n'+initialize+'\n'+function('owner_grant')
            code+=f'\nR={repo}; cnt={count}; _infra_only=""; _evidence_head={self.head}\n'+body+'\necho WRITER\n'
            if count==7:
                code+='FIX_REPO="$PWD"; REPAIR_GUIDANCE_SHA=-; ISOLATION_FLOW=prep-fix\nrepair_writer_reserve "$PWD" "$W/checkpoint-writer.md" || exit 91\nREPAIR_WRITER_UNCERTAIN=0 repair_round_complete 0 || exit 92\n'
            p=self.sh(code,**env)
            if count==7:
                self.assertEqual(p.returncode,0,p.stdout+p.stderr)
                row=json.loads((self.root/'state/pr-lifecycle-7.json').read_text())
                self.assertEqual(len(row['rounds']['attempts']),1)
                attempt=row['rounds']['attempts'][0]
                self.assertEqual(attempt['completion'],dict(attempt=attempt['id'],status='completed',head=self.head))
            self.assertEqual('WRITER' in p.stdout, count == 7, p.stdout+p.stderr)
            self.assertEqual((self.root/'state/fixcount-7').read_text(),'8\n')

    def test_G019_actual_checkpoint_does_not_trust_numeric_markers(self):
        (self.root/'state/owner-continue-7').write_text('1000000000\n')
        (self.root/'state/fix-round-limit').write_text('5\n')
        body = section('  _oc=$(cat "$S/owner-continue-$fixpr"', '  # Lesson 91') if '  _oc=$(cat "$S/owner-continue-$fixpr"' in read_prep(PREP) else section('  _lim=$(cat "$S/fix-round-limit"', '  # Lesson 91')
        from sup.tests.repair_round_fixture import shell_initialize
        initialize=shell_initialize(7).replace('sys.path.insert(0,sys.argv[1])',
                                               f'sys.path.insert(0,{str(ROOT)!r})')
        (self.root/'state/evidence-7.md').write_text('numeric marker cannot authorize writer\n')
        p = self.sh((ROOT/'sup/prep/claims.sh').read_text()+'\n'+initialize+'\n'+function('owner_grant')+f'''
cnt=5; _infra_only=""; _evidence_head={self.head}
'''+body+'\necho WRITER', BALOOT_OWNER_LEDGER=str(self.root/'state/ledger'), OWNER_CHAIN=str(self.root/'state/chain'))
        self.assertNotIn('WRITER', p.stdout)
        self.assertIn('split-checkpoint', (self.root/'state/ESCALATE-7').read_text())


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(Grants(name) for name in loader.getTestCaseNames(Grants) if name.startswith(('test_G018_', 'test_G019_')))


if __name__ == '__main__':
    unittest.main()
