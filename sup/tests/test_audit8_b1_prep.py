"""Execute prep's real shell functions/dispatch fragments in private fixtures only."""
from sup.tests.support.prep_source import read_prep
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
PREP = Path(os.environ.get('AUDIT8_B1_PREP', ROOT / 'prep.sh'))


def section(start, end):
    source = read_prep(PREP)
    return source[source.index(start):source.index(end, source.index(start))]


def function(name):
    source = read_prep(PREP)
    start = source.index(name + '() {')
    from sup.tests.c2_fixture_runtime import prefix
    return prefix(name,source)+source[start:source.index('\n}', start) + 2]


class PrepFixture(unittest.TestCase):
    actual_claim = False
    external_publication = False
    initial_accounting = True

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'state').mkdir()
        from sup import decision_inventory
        (self.root / 'state/decision-inventory.json').write_text(
            json.dumps(decision_inventory.snapshot(self.root / 'state'))
        )
        (self.root / 'state/counter-projections').mkdir()
        from sup import decision_inventory
        (self.root / 'state/decision-inventory.json').write_text(
            json.dumps(decision_inventory.snapshot(self.root / 'state'))
        )
        (self.root / '.autopilot').mkdir()
        self.git('init', '-q')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'user.name', 'fixture')
        (self.root / '.git/info/exclude').write_text('.autopilot/\nstate/\nlibadmit*\nfix*\nprompt\nbin/\n')
        (self.root / 'source').write_text('original\n')
        self.git('add', 'source')
        self.git('commit', '-qm', 'initial')
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.git('update-ref', 'refs/remotes/origin/work', 'HEAD')

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.root, check=True,
                              capture_output=True, text=True).stdout.strip()

    def shell(self, code, *, extra=''):
        env = dict(os.environ, CASE=str(self.root), PILOT=str(ROOT))
        if self.external_publication:
            env['PATH']=str(self.root/'bin')+os.pathsep+os.environ['PATH']
        setup = '''
set -uo pipefail
cd "$CASE"
W=$CASE; S=$CASE/state; D=$PILOT; SLOT=1; R=Khalid9814/baloot-platform
export BALOOT_STATE="$S" BALOOT_HOST=khalidWorks BALOOT2_SHADOW=0
fixpr=42; adopt=""; newpr=""; pr=42; br=work; cnt=1
log() { echo "$*" >> "$S/events"; }
gh() { echo "gh $*" >> "$S/events"; case "$*" in *"--json title,body,headRefName"*) printf '[]';; esac; }
mirror_esc() { :; }; wake_sup() { :; }
claim_fence() { :; }
lease_publish() { "$@"; }
writer_admission_before() { :; }; writer_admission_after() { :; }
'''
        if self.initial_accounting:
            if self.actual_claim:
                from sup.tests.gate_checkpoint_fixture import shell_initialize
            else:
                from sup.tests.repair_round_fixture import shell_initialize
            setup += shell_initialize(42)
        else:
            setup += 'CLAIM_GENERATION=""\n'
        setup += (ROOT/'sup/prep/claims.sh').read_text()
        return subprocess.run(['bash', '-c', setup + extra + '\n' + code],
                              env=env, capture_output=True, text=True, timeout=25)

    def events(self):
        path = self.root / 'state/events'
        return path.read_text() if path.exists() else ''


class RepairAccounting(PrepFixture):
    actual_claim = True

    def test_F064_owner_stop_survives_terminal_verdict(self):
        (self.root / 'state/evidence-42.md').write_text('original assertion\n')
        proc = self.shell(function('fix_escalate') + '\nfix_escalate AUTHORITY detail', extra='''
nochange_verdict_round() { echo '42 nochange-owner evidence' > "$S/ESCALATE-42"; }
''')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('nochange-owner', (self.root / 'state/ESCALATE-42').read_text())
        self.assertIn('detail', (self.root / 'state/repair-notes-42.md').read_text())
        self.assertEqual((self.root / 'state/evidence-42.md').read_text(), 'original assertion\n')

    def test_F063_empty_commit_is_no_real_change(self):
        self.git('commit', '--allow-empty', '-qm', 'empty')
        helpers = function('nochange_snapshot_tree') + '\n' + function('nochange_has_repair') if 'nochange_has_repair() {' in read_prep(PREP) else ''
        proc = self.shell(function('nochange_verdict_round') + '\nnochange_verdict_round 42 work scope', extra='''
nochange_record_round() { echo counted >> "$S/events"; }
REPAIR_TREE=$(git rev-parse origin/work^{tree})
''' + helpers)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('counted', self.events())

    def test_F063_staged_repair_is_preserved_as_real_work(self):
        (self.root / 'source').write_text('real fix\n')
        self.git('add', 'source')
        proc = self.shell(function('nochange_verdict_round') + '\nnochange_verdict_round 42 work scope', extra='''
nochange_record_round() { echo counted >> "$S/events"; }
REPAIR_TREE=$(git rev-parse origin/work^{tree})
''' + (function('nochange_snapshot_tree') + '\n' + function('nochange_has_repair') if 'nochange_has_repair() {' in read_prep(PREP) else ''))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn('counted', self.events())

    def test_F058_unverified_main_verdict_retains_repair_evidence(self):
        (self.root / 'state/evidence-42.md').write_text('AssertionError real defect\n')
        flow = section('    case "$_verdict" in', '    if [ -n "$_legacy" ]')
        proc = self.shell(flow + '\necho continued >> "$S/events"', extra='''
_verdict=MAIN_DEFECT; _detail='writer says main'; _legacy=""
nochange_main_defect() { return 1; }
nochange_has_repair() { return 1; }
nochange_verdict_round() { :; }
fix_escalate() { echo "escalate $*" >> "$S/events"; }
''')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn('checks-infra', (self.root / 'state/evidence-42.md').read_text())
        self.assertIn('escalate', self.events())

    def test_F058_stale_claim_cannot_replace_current_failure(self):
        (self.root / 'state/evidence-42.md').write_text('current head assertion\n')
        flow = section('    case "$_verdict" in', '    if [ -n "$_legacy" ]')
        proc = self.shell(flow, extra='''
_verdict=STALE; _detail='writer claims stale'
nochange_main_defect() { echo 'must not classify from prose' >> "$S/events"; return 0; }
nochange_has_repair() { return 1; }
fix_escalate() { echo "escalate $*" >> "$S/events"; }
''')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('unverified STALE', self.events())
        self.assertEqual((self.root / 'state/evidence-42.md').read_text(), 'current head assertion\n')

    def test_F059_same_evidence_regates_are_bounded(self):
        (self.root / '.autopilot/fix-evidence.md').write_text('persistent failure')
        (self.root / 'state/nochange-sig-42').write_text('sig\n')
        body = section('  if [ -n "$reason" ]; then', '  paths=$(python3')
        code = 'bounded() {\nlocal reason=same-evidence pr=42 sig branch=work lifecycle_state\n_evidence_head=$(git rev-parse HEAD) || exit 92\nsig=$(python3 \"$D/sup/nochange_preflight.py\" signature .autopilot/fix-evidence.md --head \"$_evidence_head\") || exit 93\nlifecycle_state=$(lifecycle state 42)\n' + body + '\n}\n'
        proc = self.shell(code + 'bounded; echo regate-rc:$? >> \"$S/events\"; bounded; echo regate-rc:$? >> \"$S/events\"; bounded', extra='''
nochange_record_round() { :; }
''')
        self.assertIn('ESCALATE-42', '\n'.join(str(p) for p in (self.root / 'state').iterdir()))
        self.assertNotEqual(proc.returncode, 2, proc.stderr)
        from sup.tests.gate_checkpoint_fixture import checkpoint_receipt
        row,checkpoint=checkpoint_receipt(self.root,42)
        self.assertEqual(checkpoint['source']['kind'],'regate')
        self.assertTrue(row['stopped'])
        self.assertEqual(row['rounds']['attempts'],[])
        self.assertIn('regate-rc:2',self.events())
        self.assertIn('regate-rc:1',self.events())


class WriterCompletion(PrepFixture):
    def test_F056_nonzero_session_cannot_complete(self):
        # The launcher stub writes a plausible partial result and a session banner.
        bindir = self.root / 'bin'
        bindir.mkdir()
        for name in ('timeout', 'nice'):
            shift = 'shift' if name == 'timeout' else 'shift 2'
            (bindir / name).write_text(f'#!/bin/bash\n{shift}; exec "$@"\n')
            (bindir / name).chmod(0o755)
        (bindir / 'python3').write_text('''#!/bin/bash
if [[ "$*" == *isolate.py* ]]; then
  echo 'session id: partial'; echo partial > "$W/partial.out"; exit 124
fi
exec /usr/bin/python3 "$@"
''')
        (bindir / 'python3').chmod(0o755)
        (self.root / 'prompt').write_text('task')
        proc = self.shell(function('codex_run') + '''
codex_run "$W" "$W/prompt" "$W/partial.out"
echo accepted >> "$S/events"
''', extra='''
export W; MODEL=fixture; EFFORT=medium; DOCS_FLAGS=()
PATH="$CASE/bin:$PATH"
''')
        self.assertNotIn('accepted', self.events(), proc.stderr)
        self.assertTrue((self.root / 'partial.out').exists())

    def test_F066_dependency_request_stops_before_archive_and_writer(self):
        (self.root / 'state/evidence-42.md').write_text('original\n')
        flow = section('    LA_NEW=""; _admission_retry=0', '    [ -n "$LA_TC" ] && [ -s "$W/libadmit-frozen.md" ]')
        proc = self.shell(function('fix_verdict') + '\n' + flow, extra='''
LA_REL=x; LA_SHA=abc; CODEX_RUN_RC=0; CODEX_LOG_OFFSET=0
la_get() { if [[ "$1" == by-pr/* ]]; then echo task; else echo original; fi; }
la_archive() { echo ARCHIVED >> "$S/events"; }
fix_escalate() { echo "STOP $*" >> "$S/events"; }
codex_run() {
  if [ "$ISOLATION_FLOW" = prep-library ]; then
    echo 'STATE: DEPENDENCY_REQUEST package@1' >> .autopilot/task-libadmit.md
  else echo WRITER >> "$S/events"; fi
}
''')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('DEPENDENCY_REQUEST', self.events())
        self.assertNotIn('ARCHIVED', self.events())
        self.assertNotIn('WRITER', self.events())


class AuthoritativeRefresh(PrepFixture):
    # These metadata-only snapshots predate repair-account adoption. Do not
    # manufacture a local account that the actual central source lacks.
    initial_accounting = False

    def refresh(self, *, fail=False, newer=False, stale=False, receipt='real', stale_receipt=False):
        source = read_prep(PREP)
        if 'refresh_claim_state() {' not in source:
            self.fail('missing checked consistent authoritative refresh')
        central_root=self.root/'central-root'
        remote = central_root/'baloot-state'
        remote.mkdir(parents=True,exist_ok=True)
        # The central snapshot executes its real imported projection contract.
        import shutil
        remote_sup=central_root/'sup';remote_sup.mkdir(exist_ok=True)
        for name in ('claim_snapshot.py','decision_inventory.py','pr_lifecycle.py','state_generation.py'): shutil.copy2(ROOT/'sup'/name,remote_sup/name)
        shutil.copytree(ROOT/'sup/repair_projection',remote_sup/'repair_projection',dirs_exist_ok=True)
        shutil.copytree(ROOT/'sup/state_generation_parts',remote_sup/'state_generation_parts',dirs_exist_ok=True)
        shutil.copytree(ROOT/'sup/repair_lifecycle',remote_sup/'repair_lifecycle',dirs_exist_ok=True)
        (remote / 'evidence-42.md').write_text('authoritative\n')
        (remote / 'repair-notes-42.md').write_text('unsealed diagnostic\n')
        from sup import decision_inventory; (remote / 'decision-inventory.json').write_text(json.dumps(decision_inventory.snapshot_locked(remote)))
        (self.root / 'state/evidence-42.md').write_text('old local\n')
        os.utime(self.root / 'state/evidence-42.md', (1, 1))
        if newer:
            os.utime(self.root / 'state/evidence-42.md', (4_000_000_000, 4_000_000_000))
        return self.shell(function('refresh_claim_state') + '\nrefresh_claim_state 42', extra='''
BALOOT_HOST=sknana; CLAIM_GENERATION=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
KW_S=$CASE/central-root/baloot-state; KW_SSH=transport
transport() { TRANSPORT; if [ "$SEED_RECEIPT" = yes ]; then python3 - "$S" <<'PYSEED'
import glob,json,sys
from pathlib import Path
r=Path(sys.argv[1]);snap=json.load(open(glob.glob(str(r/'.claim-snapshot-42.*'))[0]));base=json.load(open(glob.glob(str(r/'.claim-baseline-42.*'))[0]))
json.dump(dict(pr='42',generation='a'*32,central_revision=snap['sha256'],baseline_revision=base['revision'],installed_revision='b'*64),open(r/'.claim-refresh-receipt-42.json','w'))
PYSEED
fi; }
claim_fence() { if [ "$STALE" = yes ]; then echo 'claim no longer held' >&2; return 1; fi; }
python3() {
  if [[ "${1:-}" == */claim_snapshot.py && "${2:-}" == install-if-current && "$RECEIPT_MODE" != real ]]; then
    if [ "$RECEIPT_MODE" != missing ]; then command python3 - "$3" "$6" "$7" "$S/.claim-refresh-receipt-42.json" "$RECEIPT_MODE" <<'PYRECEIPT'
import json,sys
snapshot=json.load(open(sys.argv[1]));baseline=json.load(open(sys.argv[2]));mode=sys.argv[5]
row=dict(pr='42',generation=sys.argv[3],central_revision=snapshot['sha256'],baseline_revision=baseline['revision'],installed_revision='a'*64)
if mode=='wrong':row['generation']='0'*32
elif mode=='central':row['central_revision']='0'*64
elif mode=='baseline':row['baseline_revision']='0'*64
elif mode=='hex':row['installed_revision']='z'*64
json.dump(row,open(sys.argv[4],'w'))
PYRECEIPT
    fi
    return 0
  fi
  command python3 "$@"
}
'''.replace('TRANSPORT', 'return 1' if fail else 'bash -c "$1"') +
             f'\nSTALE={"yes" if stale else "no"}; RECEIPT_MODE={receipt}; SEED_RECEIPT={"yes" if stale_receipt else "no"}')

    def test_F038_transport_failure_preserves_local_state_and_blocks_writer(self):
        proc = self.refresh(fail=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual((self.root / 'state/evidence-42.md').read_text(), 'old local\n')

    def test_F038_complete_snapshot_replaces_old_and_removes_absent_state(self):
        (self.root / 'state/owner-continue-42').write_text('stale decision\n')
        proc = self.refresh()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((self.root / 'state/evidence-42.md').read_text(), 'authoritative\n')
        self.assertEqual((self.root / 'state/repair-notes-42.md').read_text(), 'unsealed diagnostic\n')
        self.assertFalse((self.root / 'state/owner-continue-42').exists())
        self.assertFalse((self.root / 'state/pr-lifecycle-42.json').exists())

    def test_F038_future_mtime_accepts_central_and_preserves_losing_local_evidence(self):
        proc = self.refresh(newer=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((self.root / 'state/evidence-42.md').read_text(), 'authoritative\n')
        backups=list((self.root/'state/.state-conflicts').rglob('*.json'))
        self.assertTrue(any(b'b2xkIGxvY2Fs' in path.read_bytes() for path in backups))

    def test_F038_stale_claimant_refuses_before_install(self):
        proc = self.refresh(stale=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('claim no longer held', proc.stderr)
        self.assertEqual((self.root / 'state/evidence-42.md').read_text(), 'old local\n')
        self.assertFalse((self.root / 'state/.claim-refresh-receipt-42.json').exists())

    def test_F038_stale_correct_generation_receipt_is_removed_before_no_write(self):
        proc=self.refresh(receipt='missing',stale_receipt=True)
        self.assertNotEqual(proc.returncode,0)
        self.assertIn('claim refresh receipt missing',proc.stderr)

    def test_F038_success_requires_matching_durable_receipt(self):
        for mode, message in (('missing','claim refresh receipt missing'),
                              ('wrong','claim refresh receipt generation mismatch'),
                              ('central','claim refresh receipt mismatch'),
                              ('baseline','claim refresh receipt mismatch'),
                              ('hex','claim refresh receipt mismatch')):
            with self.subTest(mode=mode):
                proc = self.refresh(receipt=mode)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn(message, proc.stderr)
                self.assertFalse(list((self.root/'state').glob('.claim-baseline-42.*')))

    def test_F038_malformed_direct_pr_refuses_without_state_mutation(self):
        from sup.tests.support.prep_source import read_prep
        self.assertIn('refresh_claim_state() {', read_prep(PREP))
        before={p.name:p.read_bytes() for p in (self.root/'state').iterdir() if p.is_file()}
        proc=self.shell(function('refresh_claim_state')+'\nrefresh_claim_state invalid',extra='''BALOOT_HOST=sknana; transport(){ touch "$CASE/transport-called"; return 0; }
python3(){ if [[ "${1:-}" == */claim_snapshot.py && "${2:-}" == baseline ]]; then echo '{}'; return 0; fi; command python3 "$@"; }''')
        self.assertNotEqual(proc.returncode,0)
        after={p.name:p.read_bytes() for p in (self.root/'state').iterdir() if p.is_file()}
        self.assertEqual(before,after)
        self.assertFalse((self.root/'transport-called').exists())
        self.assertFalse(list((self.root/'state').glob('.claim-snapshot-*')))


class Publication(PrepFixture):
    actual_claim = True
    external_publication = True

    def setUp(self):
        super().setUp()
        from sup.tests.gate_checkpoint_fixture import publication_transport
        publication_transport(self.root)

    def push_setup(self, *, gate_rc=0, repair=False, mismatch=False):
        local = self.git('rev-parse', 'HEAD')
        remote=self.root/'publication.git'
        subprocess.run(['git','init','--bare','-q',str(remote)],check=True,capture_output=True)
        self.git('remote','add','origin',str(remote))
        self.git('branch','-m','work')
        self.git('push','-q','origin','HEAD:work')
        return '''
gate=0; LOG=$S/events
setup_tree() { :; }
author_selfcheck() {
REPAIR
return 0
}
local_gate() {
  echo "gate $(git rev-parse HEAD)" >> "$S/events"
  printf '### fixture gate\\n' > "$W/gate.log"
  [ GATERC = 0 ] || printf '### FAILED: fixture gate\\n' >> "$W/gate.log"
  printf '### took 0s\\n' >> "$W/gate.log"
  return GATERC
}
record_gate_pass() { echo archived >> "$S/events"; }

gh() { if [[ "$*" == *isDraft* ]]; then echo true; elif [ MISMATCH = 1 ]; then echo "REMOTE"; else command git rev-parse HEAD; fi; }
'''.replace('MISMATCH','1' if mismatch else '0').replace('GATERC', str(gate_rc)).replace('REMOTE', 'f' * 40 if mismatch else local).replace('REPAIR', '''
  if [ ! -e "$S/repaired" ]; then
    echo fix > source; command git add source; command git commit -qm repair; touch "$S/repaired"
  fi
''' if repair else ':')

    def publication_functions(self):
        source = read_prep(PREP)
        summary=(ROOT/'gate-summary.sh').read_text()
        support=[]
        for name in ('gate_summary','gate_only_infra'):
            start=summary.index(name+'() {');end=summary.index('\n}',start)+2
            support.append(summary[start:end])
        return '\n'.join([*support,*(function(name) for name in ('publication_gate', 'published_head_matches', 'ensure_draft', 'gpush')
                         if name + '() {' in source)])

    def test_F069_red_gate_cannot_push(self):
        proc = self.shell(self.publication_functions() + '\ngpush origin HEAD:work', extra=self.push_setup(gate_rc=1))
        self.assertNotEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn('push ', self.events())
        self.assertIn('gate ',self.events())
        self.assertIn('final local gate failed',self.events())

    def test_F070_selfcheck_repair_is_gated_before_push(self):
        proc = self.shell(self.publication_functions() + '\ngpush origin HEAD:work', extra=self.push_setup(repair=True))
        events = self.events().splitlines()
        gate_lines = [line for line in events if line.startswith('gate ')]
        push_lines = [line for line in events if line.startswith('push ')]
        self.assertEqual(proc.returncode,0,proc.stderr)
        self.assertTrue(gate_lines, (proc.stderr, events))
        self.assertTrue(push_lines, events)
        self.assertEqual(gate_lines[-1][5:], push_lines[-1][5:])
        self.assertLess(events.index(gate_lines[-1]), events.index(push_lines[-1]))

    def test_F071_remote_head_mismatch_rejects_handoff(self):
        proc = self.shell(self.publication_functions() + '\ngpush origin HEAD:work', extra=self.push_setup(mismatch=True))
        self.assertNotEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('gate ',self.events())
        self.assertIn('push ',self.events())
        self.assertIn('PR #42 head differs',self.events())
        self.assertTrue((self.root/'state/gh-executable.jsonl').is_file())

    def test_F070_F071_successful_final_head_reaches_real_bare_remote(self):
        remote = self.root / 'remote.git'
        subprocess.run(['git', 'init', '--bare', '-q', str(remote)], check=True)
        self.git('remote', 'add', 'origin', str(remote))
        self.git('branch', '-m', 'work')
        self.git('push','-q','origin','HEAD:work')
        proc = self.shell(self.publication_functions() + '\ngpush -q origin HEAD:work', extra='''
setup_tree() { :; }; ensure_draft() { return 0; }
local_gate() { echo "gate $(git rev-parse HEAD)" >> "$S/events"; }
record_gate_pass() { :; }
author_selfcheck() { echo 'complete repair' > source; git add source; git commit -qm repair; }
gh() { if [[ "$*" == *isDraft* ]]; then echo true; else git rev-parse HEAD; fi; }
''')
        self.assertEqual(proc.returncode, 0, (proc.stderr, proc.stdout, self.events()))
        remote_head = subprocess.check_output(['git', '--git-dir', str(remote), 'rev-parse', 'refs/heads/work'], text=True).strip()
        self.assertEqual(remote_head, self.git('rev-parse', 'HEAD'))
        self.assertIn('gate ' + remote_head, self.events())

    def test_F070_existing_gate_pass_is_reused_until_head_changes(self):
        source = read_prep(PREP)
        if 'prep_gate_and_fix() {' not in source:
            self.fail('no exact-head reuse of the completed preparation gate')
        proc = self.shell(function('prep_gate_and_fix') + '\n' + function('publication_gate') + '''
prep_gate_and_fix || exit 1
publication_gate || exit 2
git commit --allow-empty -qm new-head
publication_gate || exit 3
''', extra='''
setup_tree() { :; }; record_gate_pass() { :; }
gate_and_fix() { echo original-gate >> "$S/events"; }
local_gate() { echo final-gate >> "$S/events"; }
''')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.events().splitlines(), ['original-gate', 'final-gate'])

    def test_F034_draft_failure_blocks_preparation(self):
        source = read_prep(PREP)
        if 'ensure_draft() {' not in source:
            self.fail('no checked draft transition before repair/adoption')
        proc = self.shell(function('ensure_draft') + '\nensure_draft 42', extra='''
gh() { if [[ "$*" == *isDraft* ]]; then echo false; else return 1; fi; }
''')
        self.assertNotEqual(proc.returncode, 0)


class TreeSetup(PrepFixture):
    def test_F033_provisions_selected_tree_and_refreshes_after_integration(self):
        source = read_prep(PREP)
        if 'setup_tree() {' not in source:
            self.fail('dependency provisioning still precedes branch selection')
        (self.root / 'package-lock.json').write_text('lock one\n')
        (self.root / 'apps/api').mkdir(parents=True)
        self.git('add', 'package-lock.json')
        self.git('commit', '-qm', 'PR dependency change')
        first = self.git('rev-parse', 'HEAD')
        (self.root/'bin').mkdir(exist_ok=True)
        for tool,kind in [('bash','install'),('npm','migrate')]:
            fake=self.root/'bin'/tool
            fake.write_text('#!/bin/bash\necho "'+kind+' $(git rev-parse HEAD)" >> "$CASE/state/events"\n');fake.chmod(0o755)
        proc = self.shell(function('setup_tree') + '''
(setup_tree) || exit 1
unset DATABASE_URL BALOOT_LOCAL_PG_PORT
setup_tree || exit 1
[ "$DATABASE_URL" = 'postgresql://baloot_ci:baloot_ci@127.0.0.1:56410/baloot_tmp_prep1?schema=public' ] || exit 2
echo 'lock two' > package-lock.json
git add package-lock.json; git commit -qm integration
setup_tree || exit 1
''', extra='''
export PATH="$CASE/bin:$PATH"
W=$CASE; mkdir -p "$W/repo"; W=$CASE/run; mkdir -p "$W"; ln -s "$CASE" "$W/repo"
bash() { echo "install $(git rev-parse HEAD)" >> "$S/events"; }
pg_start() { export BALOOT_LOCAL_PG_PORT=56410; return 0; }
pg_stop() { :; }
npm() { echo "migrate $(git rev-parse HEAD)" >> "$S/events"; }
bail() { exit 1; }
''')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        migrations = [line for line in self.events().splitlines() if line.startswith('migrate ')]
        self.assertEqual(migrations, ['migrate ' + first, 'migrate ' + self.git('rev-parse', 'HEAD')])

    def test_F040_remote_reads_do_not_hold_host_selection_mutex(self):
        source = read_prep(PREP)
        self.assertNotIn('\nflock 8\n', source)
        self.assertIn('timeout 60 ssh', source)


class QueueDispatch(PrepFixture):
    def test_F043_taken_packets_do_not_overwrite(self):
        line = next(line.strip() for line in read_prep(PREP).splitlines()
                    if line.strip().startswith('PRIO_TAKEN='))
        proc = self.shell('''
for SLOT in 1 2; do
  PRIO_FILE=$S/input-$SLOT.md; echo "task $SLOT" > "$PRIO_FILE"
''' + line + '\ndone\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        packets = list((self.root / 'state').glob('priority-task.taken-*'))
        self.assertEqual(len(packets), 2)
        self.assertEqual({p.read_text() for p in packets}, {'task 1\n', 'task 2\n'})

    def test_F041_direct_packet_requires_final_admission(self):
        flow = section('elif [ -s "$S/priority-task.md" ]; then', '\nelse\n  # Roadmap admission')
        (self.root / 'state/priority-task.md').write_text('# PRIORITY TASK\nTASK_CODE: fixture\n')
        proc = self.shell('if false; then :\n' + flow + '\nfi\n', extra='''
QUEUE_SLOT=6; DED=""; DED_PRIO=""
packet_admit() { echo checked >> "$S/events"; return 1; }
''')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('checked', self.events())
        self.assertTrue((self.root / 'state/priority-task.md').exists())
        self.assertFalse(list((self.root / 'state').glob('*inflight*')))

    def test_F042_dedication_and_prerequisite_are_both_checked(self):
        source = read_prep(PREP)
        if 'packet_admit() {' not in source:
            self.fail('dedicated dispatch lacks common prerequisite admission')
        (self.root / 'packet').write_text('TASK_CODE: OTHER-1\nGATE-A1-DONE: A1-9\n')
        proc = self.shell(function('packet_admit') + '\npacket_admit "$W/packet" FAMILY-', extra='''
gh() { echo MERGED; }; git() { return 1; }
''')
        self.assertNotEqual(proc.returncode, 0)
        (self.root / 'packet').write_text('TASK_CODE: FAMILY-1\nGATE-A1-DONE: A1-9\n')
        proc = self.shell(function('packet_admit') + '\npacket_admit "$W/packet" FAMILY-', extra='''
gh() { echo MERGED; }; git() { return 1; }
''')
        self.assertNotEqual(proc.returncode, 0)

    def test_F045_dedicated_requeues_keep_origin(self):
        source = read_prep(PREP)
        for line in source.splitlines():
            if any(token in line for token in ('/00-cap-wait-', '/90-archwait-', '/00-compat-wait-')):
                self.assertNotIn('$S/priority-queue/', line)

    def test_F046_requeue_is_complete_at_atomic_publication(self):
        source = read_prep(PREP)
        if 'queue_publish() {' not in source:
            self.fail('requeue publication is not atomic')
        dest = self.root / 'state/dedicated-queue/packet.md'
        dest.parent.mkdir()
        proc = self.shell(function('queue_publish') + '''
printf 'task\\nPREVIOUS-ATTEMPT-PATCH: exact.patch\\n' | queue_publish "$S/dedicated-queue/packet.md"
''')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(dest.read_text(), 'task\nPREVIOUS-ATTEMPT-PATCH: exact.patch\n')
        self.assertNotIn('$(ls -t "$S"/priority-queue/00-requeued-', source)

    def test_F046_push_failure_targets_exact_dedicated_packet(self):
        (self.root / 'packet.md').write_text('# Priority task\nTASK_CODE: FAMILY-1\n')
        (self.root / 'state/dedicated-slot-7').write_text('FAMILY-\n')
        flow = section('if [ "$push_ok" != 1 ]; then', '# Lesson 209: the PR body repeats')
        # This production fragment now returns from the publisher helper.
        proc = self.shell(function('rq_dir') + '\n' + function('queue_publish') + '\npublish_attempt() {\n' + flow + '\n}\npublish_attempt\n', extra='''
push_ok=0; PRIO_TAKEN=$W/packet.md
''')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        queued = list((self.root / 'state/dedicated-queue').glob('*.md'))
        self.assertEqual(len(queued), 1)
        from sup.tests.c2_fixture_runtime import effective
        patch_line = [line for line in effective(queued[0],self.root/'state').splitlines() if line.startswith('PREVIOUS-ATTEMPT-PATCH: ')]
        self.assertEqual(len(patch_line), 1)
        self.assertTrue(Path(patch_line[0].split(': ', 1)[1]).exists())
        self.assertFalse(list((self.root / 'state/priority-queue').glob('*.md')))

    def test_F041_reserved_packet_is_checked_and_returned_on_failure(self):
        if 'packet_reserve() {' not in read_prep(PREP):
            self.fail('no final byte-bound reservation')
        (self.root / 'packet.md').write_text('exact admitted bytes\n')
        proc = self.shell(function('queue_publish') + '\n' + function('packet_reserve') + '\npacket_reserve "$W/packet.md"', extra='''
D=$CASE/tools; mkdir -p "$D"
packet_admit() { echo changed > "$1"; return 1; }
''')
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual((self.root / 'packet.md').read_text(), 'exact admitted bytes\n')
        self.assertFalse(list((self.root / 'state').glob('*inflight*')))


if __name__ == '__main__':
    unittest.main()
