"""Round-four batch-one regressions; unittest discovery is the existing consumer."""
import json
import os
from pathlib import Path
import subprocess
import unittest

from sup.tests.test_polish3_b1_prep import Prep as Fixture, ROOT, function, section
from sup.tests.c2_fixture_runtime import effective
from sup.tests.test_polish3_b1_owner import Grants as GrantFixture


class Grants(GrantFixture):
    def test_G011_chained_cancellation_revokes_action_despite_wording(self):
        q=f'Squash published history for owner/repo #7 head={self.head}?'
        self.evidence([q, 'Cancel the previous squash authorization for owner/repo #7?'])
        self.grant('squash', head=self.head)
        p=self.run_grant('squash')
        self.assertNotEqual(p.returncode,0,p.stdout+p.stderr)
        self.assertFalse((self.root/'state/owner-grants').exists())

    def test_G011_ambiguous_same_pr_directive_and_explicit_other_repo(self):
        question=f'Squash published history for owner/repo #7 head={self.head}?'
        self.evidence([question,'Cancel the previous authorization for #7?'])
        self.grant('squash',head=self.head)
        self.assertNotEqual(self.run_grant('squash').returncode,0)
        self.evidence([question,'Cancel the previous authorization for other/repo #7?'])
        self.grant('squash',head=self.head)
        self.assertEqual(self.run_grant('squash').returncode,0)

    def test_G011_unrelated_action_does_not_revoke_squash(self):
        self.evidence([f'Squash published history for owner/repo #7 head={self.head}?',
                       'Cancel the previous squash authorization for owner/repo #8?'])
        self.grant('squash',head=self.head)
        self.assertEqual(self.run_grant('squash').returncode,0)

    def test_G061_full_checkpoint_and_triage_honor_continuation(self):
        self.evidence(['Continue repairs for owner/repo #7 after checkpoint=5 for 3 additional rounds?'])
        self.grant('continue',checkpoint=5,allowance=3)
        (self.root/'state/selftriage-7').write_text('3')
        code=function('owner_grant')+'\ncnt=5; _infra_only=""; _gfresh=""\n'+section('  _lim=$(cat "$S/fix-round-limit"','\nfi\nadopt=""')+'\necho WRITER'
        p=self.sh(code,BALOOT_OWNER_LEDGER=str(self.root/'state/ledger'),OWNER_CHAIN=str(self.root/'state/chain'))
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertIn('WRITER',p.stdout)
        self.assertFalse((self.root/'state/ESCALATE-7').exists())


class Prep(Fixture):
    def test_G063_selection_failure_persists_only_valid_additive_observation(self):
        q=self.root/'state/priority-queue';q.mkdir()
        packet=q/'task.md';original='TASK_CODE: TASK\nBASE_BRANCH: main\nWORK_BRANCH: codex/task\n'
        packet.write_text(original)
        (self.root/'tools/sup/queue_readiness.py').write_text('raise SystemExit(0)\n')
        (self.root/'tools/sup/queue-gate.sh').write_text('echo "GATE-MERGED: 123" >> "$1"; exit 1\n')
        code='\n'.join(function(n) for n in ('packet_admit','packet_branches','packet_observation'))+'\npacket_admit "$S/priority-queue/task.md"'
        self.assertNotEqual(self.sh(code).returncode,0)
        self.assertIn('GATE-MERGED: 123',effective(packet,self.root/'state'))
        packet.write_text(original)
        (self.root/'tools/sup/queue-gate.sh').write_text('echo "GATE-MERGED: 123" >> "$1"; echo forged >> "$1"; exit 1\n')
        self.assertNotEqual(self.sh(code).returncode,0)
        self.assertEqual(packet.read_text(),original)

    def test_G063_concurrent_observations_never_overwrite_a_changed_packet(self):
        import concurrent.futures
        import hashlib
        import shlex
        q=self.root/'state/priority-queue';q.mkdir()
        packet=q/'task.md';original='TASK_CODE: TASK\nEXPECTED_FILES: [source]\n'
        packet.write_text(original)
        checksum=hashlib.sha256(original.encode()).hexdigest()+'  '+str(packet)
        def observe(gate):
            code=function('packet_observation')+'\npacket_observation '+shlex.quote(str(packet))+' '+shlex.quote(checksum)+' '+str(gate)
            return self.sh(code).returncode
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(observe,(123,456)))
        self.assertEqual(sorted(results),[0,1])
        final=effective(packet,self.root/'state')
        self.assertIn('TASK_CODE: TASK',final)
        self.assertIn('EXPECTED_FILES: [source]',final)
        self.assertEqual(final.count('GATE-MERGED:'),1)

    def test_G069_exit_capture_and_published_positive(self):
        code='\n'.join(function(n) for n in ('capture_existing_exit','task_incident'))+'''
FIX_START_HEAD=$(git rev-parse HEAD); FIX_REPO=$PWD
echo repaired >> source; git commit -qam repair
echo untracked > useful.txt
capture_existing_exit
'''
        clean='\n'.join(function(n) for n in ('capture_existing_exit','task_incident'))+'\nFIX_START_HEAD=$(git rev-parse HEAD); FIX_REPO=$PWD; capture_existing_exit'
        self.assertEqual(self.sh(clean).returncode,0)
        self.assertFalse(list((self.root/'state').glob('task-incident-slot*')))
        p=self.sh(code)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(len(list((self.root/'state').glob('task-incident-slot*'))),1)

    def test_G058_real_rollout_boundary_and_modern_missing_archive(self):
        (self.root/'archive/by-pr').mkdir(parents=True)
        code='\n'.join(function(n) for n in ('la_get','la_load_pr'))+'''
LA_ARCH="$CASE/archive"
gh(){ echo "$CREATED"; }
la_load_pr 7
'''
        p=self.sh(code,CREATED='2026-11-10T10:00:00Z')
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertTrue((self.root/'work/admission-legacy-7').exists())
        (self.root/'work/admission-legacy-7').unlink()
        self.assertNotEqual(self.sh(code,CREATED='2026-11-10T22:39:34Z').returncode,0)
        self.assertFalse((self.root/'work/admission-legacy-7').exists())

    def test_G012_exact_packet_branches_and_malformed_refusal(self):
        packet=self.repo/'.autopilot/task-packet.md'
        packet.write_text('TASK_CODE: TASK\nBASE_BRANCH: release/test\nWORK_BRANCH: codex/agreed-task\n')
        code=function('packet_branches')+'\npacket_branches .autopilot/task-packet.md'
        p=self.sh(code)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.strip(),'release/test codex/agreed-task')
        for bad in ('WORK_BRANCH: main','WORK_BRANCH:','WORK_BRANCH: -evil','WORK_BRANCH: codex/a\nWORK_BRANCH: codex/b'):
            packet.write_text('BASE_BRANCH: main\n'+bad+'\n')
            self.assertNotEqual(self.sh(code).returncode,0)

    def test_G012_real_checkout_and_pr_creation_use_the_agreed_pair(self):
        packet=self.repo/'.autopilot/task-packet.md'
        packet.write_text('TASK_CODE: TASK\nBASE_BRANCH: release/test\nWORK_BRANCH: codex/agreed-task\n')
        self.git('update-ref','refs/remotes/origin/release/test','HEAD')
        (self.repo/'.autopilot/pr-title.txt').write_text('fix: task')
        (self.repo/'.autopilot/pr-body.md').write_text('body')
        checkout=section('_branch_packet=${PRIO_FILE:', '\nsetup_tree || bail "new task tree setup failed"')
        create=section('url=""\nfor try in 1 2 3;', '\nif [ -z "$url" ]; then')
        from sup.tests import repair_creation_fixture
        provider_env=repair_creation_fixture.install(self.root,self.root/'state',repo=self.repo)
        code='\n'.join(function(n) for n in ('task_lease','packet_branches','repair_create_pr','repair_creation_ready'))+'''
D="$ACTUAL_PILOT_ROOT"; R=Khalid9814/baloot-platform
export BALOOT_STATE="$S" BALOOT_HOST=khalidWorks BALOOT2_SHADOW=0
TASK_LEASE_RECORD=$(task_lease reserve khalidWorks $$ < .autopilot/task-packet.md) || exit 1
git(){ if [ "$1" = fetch ]; then printf '%s\\n' "$@" > "$W/fetched"; else command git "$@"; fi; }
gh(){
  if [ "$2" = list ]; then printf '%s\\n' "$@" > "$W/looked-up"; return 0; fi
  command gh "$@"
}
bail(){ echo "$*" >&2; exit 1; }
PRIO_FILE=""; PRIO_LABEL=""
'''+checkout+'''
TASK_LEASE_RECORD=$(cat "$S/task-leases/TASK.json") || exit 1
_create_fixture() {
'''+create+'''
repair_creation_ready "${url##*/}"
}
_create_fixture || { cat "$W/pr-create.err" >&2; exit 1; }
'''
        p=self.sh(code,ACTUAL_PILOT_ROOT=str(ROOT),**provider_env)
        self.assertEqual(p.returncode,0,p.stderr)
        calls=[row for row in repair_creation_fixture.calls(self.root) if row[:2]==['pr','create']]
        self.assertEqual(len(calls),1,p.stdout+p.stderr)
        (self.root/'work/created').write_text('\n'.join(calls[0])+'\n')
        lifecycle=json.loads((self.root/'state/pr-lifecycle-7.json').read_bytes())
        self.assertEqual((lifecycle['rounds']['baseline'],lifecycle['rounds']['attempts']),(0,[]))
        self.assertEqual(self.git('branch','--show-current'),'codex/agreed-task')
        self.assertIn('--head',(self.root/'work/looked-up').read_text().splitlines())
        args=(self.root/'work/created').read_text().splitlines()
        self.assertEqual(args[args.index('--base')+1],'release/test')
        packet.write_text('TASK_CODE: OLDER-TASK\n')
        p=self.sh(function('packet_branches')+'\npacket_branches .autopilot/task-packet.md')
        self.assertEqual(p.stdout.strip(),'main codex/older-task')

    def test_G062_repaired_final_head_reuses_successful_gate(self):
        code='\n'.join(function(n) for n in ('prep_gate_and_fix','publication_gate','local_gate','nochange_snapshot_tree'))+'''
setup_tree(){ echo setup > "$W/setup-tree"; }
record_gate_pass(){ :; }
prep_local_gate(){ echo gate >> "$W/gates"; }
gate_and_fix(){ echo repaired >> source; git add source; git commit -qm repair; local_gate; }
prep_gate_and_fix && publication_gate
'''
        p=self.sh(code)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual((self.root/'work/gates').read_text().splitlines(),['gate'])
        # A changed policy must still cause a new real gate.
        (self.root/'tools/gate.sh').write_text('new gate policy')
        self.assertEqual(self.sh(code.replace('prep_gate_and_fix && ','')).returncode,0)
        self.assertEqual(len((self.root/'work/gates').read_text().splitlines()),2)

    def test_G062_regate_installs_exact_publication_receipt(self):
        code='\n'.join(function(n) for n in ('nochange_regate','publication_gate','local_gate','nochange_snapshot_tree'))+'''
setup_tree(){ echo setup > "$W/setup-tree"; }
record_gate_pass(){ :; }; mark_prepared(){ :; }; gate_failed(){ return 1; }
prep_local_gate(){ echo gate >> "$W/gates"; }
nochange_regate 7 && publication_gate
'''
        p=self.sh(code)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual((self.root/'work/gates').read_text().splitlines(),['gate'])

    def test_G069_terminal_existing_pr_capture_keeps_all_repair_bytes(self):
        code='\n'.join(function(n) for n in ('fix_escalate','task_incident'))+'''
FIX_START_HEAD=$(git rev-parse HEAD)
echo committed >> source; git commit -qam repair
echo unstaged >> source
echo staged > staged.txt; git add staged.txt
echo worktree-only >> staged.txt
echo untracked > useful.txt
fix_escalate ADMISSION_RETRY_DIRTY 'retain repair'
'''
        p=self.sh(code)
        self.assertEqual(p.returncode,0,p.stderr)
        incidents=list((self.root/'state').glob('task-incident-slot*'))
        self.assertEqual(len(incidents),1,p.stdout+p.stderr)
        self.assertIn('unstaged',(incidents[0]/'work.patch').read_text())
        self.assertIn('+staged',(incidents[0]/'index.patch').read_text())
        self.assertNotIn('worktree-only',(incidents[0]/'index.patch').read_text())
        self.assertIn('worktree-only',(incidents[0]/'work.patch').read_text())
        self.assertTrue((incidents[0]/'history.bundle').exists())
        import tarfile
        with tarfile.open(incidents[0]/'untracked.tar') as t:self.assertIn('useful.txt',t.getnames())

    def test_G070_publication_infra_never_launches_author_repair(self):
        code='\n'.join(function(n) for n in ('author_selfcheck','author_selfcheck_once'))+'''
publication_gate(){ echo 'INFRA heavy lock timeout'; return 2; }
gate_only_infra(){ return 0; }
codex_run(){ echo WRITER >> "$W/writers"; }
author_selfcheck 7
'''
        p=self.sh(code)
        self.assertNotEqual(p.returncode,0)
        self.assertFalse((self.root/'work/writers').exists())
        self.assertFalse((self.root/'work/selfcheck-repair-used').exists())
        self.assertFalse((self.root/'state/evidence-7.md').exists())

    def test_G070_author_defect_still_gets_its_one_repair(self):
        code=function('author_selfcheck')+'''
author_selfcheck_once(){ if [ -f "$W/first" ]; then return 0; fi; touch "$W/first"; return 1; }
codex_run(){ echo WRITER >> "$W/writers"; }
claim_fence(){ :; }
lease_publish(){ "$@"; }
author_selfcheck 7
'''
        p=self.sh(code)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual((self.root/'work/writers').read_text().splitlines(),['WRITER'])
        self.assertTrue((self.root/'work/selfcheck-repair-used').exists())

    def test_G070_author_check_timeout_is_infrastructure(self):
        code=function('author_selfcheck_once')+'''
publication_gate(){ return 0; }
author_selfcheck_key(){ echo fixed-key; }
python3(){ :; } # Assembly succeeds; this probe exercises the author-check timeout.
timeout(){ return 124; }
author_selfcheck_once packet body admission
'''
        self.assertEqual(self.sh(code).returncode,2)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(cls(name) for cls in (Prep,Grants)
        for name in cls.__dict__ if name.startswith('test_G'))
