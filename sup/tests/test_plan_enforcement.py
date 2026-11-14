#!/usr/bin/env python3
"""Master-plan enforcement cases a-h (positive + negative) and fail-closed behaviour. No network:
plans, open/merged PR lists, claims, queue packets, completions and overlapcheck are injected; git cases
use throw-away local repositories. Run: python3 -m unittest -v sup/tests/test_plan_enforcement.py"""
from sup.tests.packet_receipt_fixture import write_receipt
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

SUP = Path(__file__).resolve().parents[1]


def load(name, file):
    loader = importlib.machinery.SourceFileLoader(name, str(SUP / file))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


PN = load('plan_next', 'plan-next.py')
# Qualification fixtures pin the checkout under test, never an installed pilot.
PN.RECEIPT_FILES = [SUP.parent / path.relative_to(PN.PILOT) for path in PN.RECEIPT_FILES]
PN.PILOT = SUP.parent
RG = load('plan_regate', 'plan-regate-check.py')
BASE = 'a' * 40
OWNER_URL = 'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-6772156567'
GATEWAY = 'apps/api/src/game/game.gateway.ts'


def sl(sid, order, kind='PR', **kw):
    s = dict(slice_id=sid, order=order, kind=kind, status='TODO', title=f'{sid} title',
             objective=f'objective of {sid}', expected_files=[f'src/{sid.lower()}.ts', 'docs/x.md'],
             packet_state='TO_WRITE', depends_on=[], depends_on_resolved=[])
    s.update(kw)
    return s


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.state = self.root / 'baloot-state'
        for d in ('claims', 'priority-queue', 'dedicated-queue', 'packet-ok', 'plan-packets'):
            (self.state / d).mkdir(parents=True)
        self.open_prs, self.merged, self.merged_numbers = [], [], set()
        self.merges = {BASE: 3}
        self.overlap_calls, self.overlap_rc = [], (0, 'RESULT: CLEAR (open PRs + recent packets checked)')

    def tearDown(self):
        self.tmp.cleanup()

    def env(self):
        def overlap(sid, paths):
            self.overlap_calls.append((sid, list(paths)))
            return self.overlap_rc
        return PN.Env(self.state, PN.norm_open(self.open_prs), self.merged, lambda n: n in self.merged_numbers,
                      lambda b: self.merges.get(b), self.phash, overlap)

    @staticmethod
    def phash(p):
        r = subprocess.run(['bash', str(SUP / 'packet-hash.sh'), str(p)], capture_output=True, text=True)
        return r.stdout.strip()

    def packet(self, s, path=None, receipt=True, ef=None, objective=None, base=BASE, extra=''):
        path = path or self.state / 'plan-packets' / f'{s["slice_id"]}.md'
        files = ef if ef is not None else s['expected_files']
        path.write_text(f'# PRIORITY TASK - {s["slice_id"]}\nTASK_CODE: {s["slice_id"]}\n'+
                        ''.join(key+': '+value+'\n' for key,value in PN.pilot_branches(s['slice_id']).items())+
                        f'OBJECTIVE: {objective if objective is not None else s["objective"]}\n'
                        f'EXPECTED_FILES: {", ".join(files)}\nMEASURED_BASE: {base}\n{extra}SAFETY_CHECK: only EXPECTED_FILES\n')
        if receipt:
            write_receipt(self.state,path,self.phash(path))
        return path

    def run_plan(self, slices, records=()):
        return PN.evaluate(dict(generated='2026-11-10', slices=slices), list(records), self.env())

    def tsv(self, lines, ids):
        f = self.root / 'plan-completions.tsv'
        f.write_text('\n'.join('\t'.join(c) for c in lines) + '\n')
        return PN.load_records(f, ids)

    def reason(self, out, sid):
        return next((x['reason'] for x in out['skipped'] if x['slice_id'] == sid), None)


from sup.tests.support.remaining.enforcement_admission import EnforcementAdmissionMethods


class CaseA_PacketAdmission(EnforcementAdmissionMethods, Base):
    _test_api = __import__('sys').modules[__name__]


from sup.tests.support.remaining.enforcement_dependencies import EnforcementDependenciesMethods


class CaseB_Dependencies(EnforcementDependenciesMethods, Base):
    _test_api = __import__('sys').modules[__name__]
    def plan(self):
        return [sl('P', 1, status='OPEN_PR'), sl('C', 2, 'CHECK'), sl('O', 3, 'OWNER'),
                sl('T', 4, packet_state='EXISTING', depends_on=['P', 'C', 'O', 'EXT:QX', 'merged:#1711'])]

    def done_records(self, ids):
        return self.tsv([['C', '2026-11-10', 'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-1', 'supervisor', 'COMPLETION', 'census: 0 generated'],
                         ['O', '2026-11-10', OWNER_URL, 'supervisor']], ids)

    def setUp(self):
        super().setUp()
        self.merged = [(1800, 'feat(P): x (P)'), (1801, 'ci: queue (QX)')]
        self.merged_numbers = {1711}

    def ids(self, p):
        return {x['slice_id'] for x in p}


class CaseC_Overlap(Base):
    def test_i_no_overlap_admitted_and_self_task_passed(self):
        s = sl('S1', 1, packet_state='EXISTING', expected_files=['src/a.ts', 'scripts/file-size-budget.baseline.json'],
               rebase_files=['scripts/file-size-budget.baseline.json'])
        self.packet(s)
        self.assertEqual(self.run_plan([s])['result'], 'ADMIT')
        self.assertEqual(self.overlap_calls, [('S1', ['src/a.ts'])])  # registry rebase file excluded

    def test_ii_open_pr_holder_refused(self):
        s = sl('S1', 1, packet_state='EXISTING')
        self.packet(s)
        self.overlap_rc = (3, 'CONFLICT src/s1.ts  <-  open PR #1700 (other)\nRESULT: CONFLICT')
        out = self.run_plan([s])
        self.assertEqual(out['result'], 'NONE')
        self.assertIn('open PR #1700', self.reason(out, 'S1'))

    def test_ii_queued_task_holder_refused(self):
        s = sl('S1', 1, packet_state='EXISTING')
        self.packet(s)
        (self.state / 'priority-queue' / '04-other.md').write_text(
            '# PRIORITY TASK\nTASK_CODE: OTHER-1\nEXPECTED_FILES: src/s1.ts\nBASE_BRANCH: main\n')
        out = self.run_plan([s])
        self.assertIn('queued task OTHER-1', self.reason(out, 'S1'))
        self.assertEqual(self.overlap_calls, [])

    def test_ii_open_queue_scope_is_quarantined_until_exact_repair(self):
        s = sl('S1', 1, packet_state='EXISTING', expected_files=['scripts/m/a.mjs'])
        self.packet(s)
        (self.state / 'dedicated-queue' / '09-x.md').write_text(
            'TASK_CODE: X\nEXPECTED_FILES: new files under scripts/m/, scripts/y.mjs.\nISSUE: 1\n')
        out=self.run_plan([s])
        self.assertEqual(out['result'],'ADMIT')
        self.assertEqual(out['quarantined_queue'][0]['status'],'QUARANTINED')
        packet=self.state/'dedicated-queue/09-x.md'
        packet.write_text('TASK_CODE: X\nEXPECTED_FILES: ["scripts/m/a.mjs"]\n')
        self.assertIn('queued task X', self.reason(self.run_plan([s]), 'S1'))
        alert=next(self.state.glob('ALERTS-queue-packet-*.json'))
        self.assertEqual(json.loads(alert.read_text())['status'],'RESOLVED')

    def test_iii_own_queue_packet_admitted(self):
        s = sl('S1', 1, packet_state='EXISTING', packet_source='baloot-state/priority-queue/07-s1.md', status='QUEUED')
        self.packet(s, path=self.state / 'priority-queue' / '07-s1.md')
        self.assertEqual(self.run_plan([s])['result'], 'ADMIT')
        self.assertEqual(self.overlap_calls[0][0], 'S1')

    def test_overlap_tool_error_fails_closed(self):
        s = sl('S1', 1, packet_state='EXISTING')
        self.packet(s)
        self.overlap_rc = (2, 'ERROR overlap observation unavailable')
        with self.assertRaises(PN.Fatal):
            self.run_plan([s])


class CaseD_MergeSlot(Base):
    def test_single_slot(self):
        self.assertEqual(RG.slot(self.state, 10)[0], 0)
        (self.state / 'current').write_text('10 /tmp/w\n')
        self.assertEqual(RG.slot(self.state, 10)[0], 0)
        self.assertEqual(RG.slot(self.state, 11)[0], 12)
        self.assertEqual(RG.main(['--slot', '11', '--state', str(self.state)]), 12)

    def test_out_of_slot_merge_marks_touched_prs(self):
        repo, pa, pb = two_pr_repo(self.root)
        sh(repo, 'git', 'checkout', '-q', 'main')
        commit(repo, 'a.txt', 'owner change\n')  # merged by another route (github-ci-only task / owner)
        sh(repo, 'git', 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        prs = [dict(number=1, headRefOid=pa), dict(number=2, headRefOid=pb), dict(number=3, headRefOid='d' * 40)]
        listed = RG.all_open(repo, self.state, prs, self.root / 'marks')
        self.assertEqual({x['pr']: x['verdict'] for x in listed}, {1: 'REGATE', 3: 'UNKNOWN'})
        self.assertTrue((self.root / 'marks' / 'regate-1').exists())
        self.assertFalse((self.root / 'marks' / 'regate-2').exists())


class CaseE_AnyDiffRegate(Base):
    def test_main_changed_pr_path_requires_regate(self):
        repo, pa, _ = two_pr_repo(self.root)
        sh(repo, 'git', 'checkout', '-q', 'main')
        commit(repo, 'a.txt', 'main edit\n')
        sh(repo, 'git', 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        out, rc = RG.check(repo, self.state, 1, pa)
        self.assertEqual((rc, out['verdict'], out['overlap']), (10, 'REGATE', ['a.txt']))

    def test_unrelated_change_then_main_merged_needs_fresh_evidence(self):
        repo, pa, _ = two_pr_repo(self.root)
        sh(repo, 'git', 'checkout', '-q', 'main')
        commit(repo, 'unrelated.txt', 'x\n')
        sh(repo, 'git', 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        out, rc = RG.check(repo, self.state, 1, pa)
        self.assertEqual((rc, out['verdict']), (0, 'OK'))
        sh(repo, 'git', 'checkout', '-q', 'pa')
        sh(repo, 'git', 'merge', '-q', '--no-edit', 'main')
        new = sh(repo, 'git', 'rev-parse', 'HEAD')
        out, rc = RG.check(repo, self.state, 1, new, evidence_sha=pa)
        self.assertEqual((rc, out['verdict']), (11, 'FRESH_EVIDENCE_REQUIRED'))
        self.assertEqual(RG.check(repo, self.state, 1, new, evidence_sha=new)[1], 0)

    def test_gatepass_reference_since_last_gate(self):
        repo, pa, _ = two_pr_repo(self.root)
        sh(repo, 'git', 'checkout', '-q', 'main')
        commit(repo, 'a.txt', 'main edit before gate\n')
        gated_main = sh(repo, 'git', 'rev-parse', 'HEAD')
        sh(repo, 'git', 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        (self.state / f'gatepass-1-{pa}-{gated_main}').touch()  # gate ran on (pa, this main)
        out, rc = RG.check(repo, self.state, 1, pa)
        self.assertEqual((rc, out['reference_source']), (0, 'gatepass'))
        commit(repo, 'a.txt', 'main edit after gate\n')
        sh(repo, 'git', 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.assertEqual(RG.check(repo, self.state, 1, pa)[1], 10)

    def test_missing_head_fails_closed(self):
        repo, _, _ = two_pr_repo(self.root)
        self.assertEqual(RG.main(['1', '--repo', str(repo), '--state', str(self.state), '--head', 'e' * 40]), 2)


class CaseF_LockFiles(Base):
    def lock_plan(self):
        return [sl('L1', 1, status='OPEN_PR', lock_files=[GATEWAY]),
                sl('L2', 2, packet_state='EXISTING', lock_files=[GATEWAY])]

    def test_lock_held_by_open_pr_then_released_on_merge_or_close(self):
        p = self.lock_plan()
        self.packet(p[1])
        self.open_prs = [dict(number=1720, title='feat (L1)', headRefName='codex/l1', files=[GATEWAY])]
        r = self.reason(self.run_plan(p), 'L2')
        self.assertIn('lock held', r)
        self.assertIn('open PR #1720', r)
        self.open_prs = []  # merged or closed
        self.assertEqual(self.run_plan(p)['result'], 'ADMIT')

    def test_lock_acquired_at_admission_by_claim(self):
        p = [sl('L1', 1, packet_state='EXISTING', lock_files=[GATEWAY]), sl('L2', 2, packet_state='EXISTING', lock_files=[GATEWAY])]
        self.packet(p[1])
        (self.state / 'claims' / 'slot3').write_text('slot 3 2026-11-10T17:00:00Z: L1: L1 title\n')
        out = self.run_plan(p)
        self.assertEqual(self.reason(out, 'L1'), 'claimed by a slot')
        self.assertIn('claimed slice L1', self.reason(out, 'L2'))

    def test_stale_claim_releases_lock(self):
        p = [sl('L1', 1, packet_state='EXISTING', lock_files=[GATEWAY]), sl('L2', 2, packet_state='EXISTING', lock_files=[GATEWAY])]
        self.packet(p[0]); self.packet(p[1])
        c = self.state / 'claims' / 'slot3'
        c.write_text('slot 3: L1: L1 title\n')
        old = time.time() - 7 * 3600
        os.utime(c, (old, old))
        out = self.run_plan(p)
        self.assertEqual(out['result'], 'ADMIT')
        self.assertTrue(out['lock_recovery'])

    def test_two_holders_ambiguous_refuse_and_report(self):
        p = self.lock_plan() + [sl('L3', 3, packet_state='EXISTING', lock_files=[GATEWAY])]
        self.packet(p[1]); self.packet(p[2])
        self.open_prs = [dict(number=1, title='a', files=[GATEWAY]), dict(number=2, title='b', files=[GATEWAY])]
        out = self.run_plan(p)
        self.assertEqual(out['result'], 'NONE')
        self.assertTrue(out['lock_violations'])
        self.assertIn('lock held', self.reason(out, 'L2'))
        self.assertIn('lock held', self.reason(out, 'L3'))

    def test_truncated_file_list_holds_every_lock(self):
        p = self.lock_plan()
        self.packet(p[1])
        self.open_prs = [dict(number=9, title='big', files=[f'f{i}.ts' for i in range(100)])]
        self.assertIn('truncated', self.reason(self.run_plan(p), 'L2'))


class CaseG_Receipt(Base):
    def setUp(self):
        super().setUp()
        # db89728 also clears revoked override diagnostics on receipt refusal.
        from unittest.mock import patch
        pilot=patch.object(PN,'PILOT',self.root);pilot.start();self.addCleanup(pilot.stop)

    def receipt(self, files, status='FINAL', reviewer='Claude agent (Sonnet), session X', tamper=False):
        lines = [f'STATUS: {status}', 'PILOT_COMMIT: 0123abcd']
        lines += [f'PILOT_FILE_SHA256: {"0" * 64 if tamper else PN.sha256_file(f)} {f}' for f in files]
        lines += [f'CASE_{c}: PASS evidence/case-{c}.log' for c in PN.CASES]
        lines.append(f'INDEPENDENT_REVIEWER: {reviewer}')
        r = self.root / 'receipt.md'
        r.write_text('\n'.join(lines) + '\n')
        return r

    def test_valid_receipt_allows_verified(self):
        f = self.root / 'tool.py'
        f.write_text('x')
        plan = dict(enforcement_status='VERIFIED', authority=dict(status='APPROVED by owner'), slices=[])
        receipt=self.receipt([f])
        self.assertEqual(PN.verify_receipt(receipt,[f]),[])
        self.assertTrue(PN.executable_problems(plan,receipt,[f]),'legacy inspection must not grant execution')

    def test_draft_placeholder_or_stale_hash_refused(self):
        f = self.root / 'tool.py'
        f.write_text('x')
        plan = dict(enforcement_status='VERIFIED', authority=dict(status='APPROVED'), slices=[])
        self.assertTrue(PN.executable_problems(plan, self.receipt([f], status='DRAFT'), [f]))
        self.assertTrue(PN.executable_problems(plan, self.receipt([f], reviewer='<PLACEHOLDER>'), [f]))
        self.assertTrue(PN.executable_problems(plan, self.receipt([f], tamper=True), [f]))
        self.assertTrue(PN.executable_problems(plan, self.root / 'missing.md', [f]))

    def test_not_verified_or_not_approved_not_executable(self):
        f = self.root / 'tool.py'
        f.write_text('x')
        r = self.receipt([f])
        self.assertTrue(PN.executable_problems(dict(enforcement_status='PENDING_PILOT_CHANGE', authority=dict(status='APPROVED')), r, [f]))
        self.assertTrue(PN.executable_problems(dict(enforcement_status='VERIFIED', authority=dict(status='PENDING')), r, [f]))


    def test_modern_receipt_binds_real_owner_chain_and_exact_source(self):
        from sup.tests.plan_receipt_fixture import Qualification
        f=self.root/'tool.py';f.write_text('x')
        plan=dict(enforcement_status='VERIFIED',authority=dict(status='APPROVED fixture'),slices=[])
        q=Qualification(self.root/'qualification',json.dumps(plan).encode(),files=[f])
        receipt=q.write()
        with q.activate(PN):
            self.assertEqual(PN.executable_problems(q.plan,receipt,[f]),[])
            changed=dict(q.plan,slices=[dict(slice_id='UNAPPROVED')],_source_sha256='0'*64)
            self.assertTrue(PN.executable_problems(changed,receipt,[f]))
            for mutation in ('draft','reviewer','inventory'):
                document=json.loads(json.dumps(q.document))
                if mutation=='draft':document['status']='DRAFT'
                elif mutation=='reviewer':document['parts'][0]['reviews'][0]['reviewer']['instance']=''
                else:document['files'][str(f)]='0'*64
                q.write(document=document)
                with self.subTest(mutation=mutation):self.assertTrue(PN.executable_problems(q.plan,receipt,[f]))
            q.write();q.checkpoint.unlink()
            self.assertTrue(PN.executable_problems(q.plan,receipt,[f]))


class CaseH_GeneratedSlices(Base):
    def test_generated_slice_needs_owner_mini_replan_approval(self):
        p = [sl('CENSUS', 1, 'CHECK', status='DONE'), sl('GEN-1', 2, packet_state='EXISTING', generated_by='CENSUS')]
        self.packet(p[1])
        ids = {'CENSUS', 'GEN-1'}
        self.assertIn('MINI-REPLAN-APPROVED', self.reason(self.run_plan(p), 'GEN-1'))
        recs = self.tsv([['CENSUS', '2026-11-10', 'agent wrote it', 'sup', 'MINI-REPLAN-APPROVED']], ids)
        self.assertIn('MINI-REPLAN-APPROVED', self.reason(self.run_plan(p, recs), 'GEN-1'))
        recs = self.tsv([['CENSUS', '2026-11-10', OWNER_URL, 'sup', 'MINI-REPLAN-APPROVED']], ids)
        self.assertEqual(self.run_plan(p, recs)['result'], 'ADMIT')


class OwnerGateAndKinds(Base):
    def test_owner_gate_unmet_skipped_then_met(self):
        s = sl('G1', 1, packet_state='EXISTING', owner_gate='.github diff: owner approves')
        self.packet(s)
        self.assertIn('owner_gate unmet', self.reason(self.run_plan([s]), 'G1'))
        bad = self.tsv([['G1', '2026-11-10', 'https://x.org/agent-note', 'sup', 'OWNER-GATE-MET']], {'G1'})
        self.assertIn('owner_gate unmet', self.reason(self.run_plan([s], bad), 'G1'))
        good = self.tsv([['G1', '2026-11-10', OWNER_URL, 'sup', 'OWNER-GATE-MET']], {'G1'})
        self.assertEqual(self.run_plan([s], good)['result'], 'ADMIT')

    def test_owner_and_check_items_never_admitted(self):
        out = self.run_plan([sl('O1', 1, 'OWNER'), sl('C1', 2, 'CHECK')])
        self.assertEqual(out['result'], 'NONE')
        self.assertEqual([x['slice_id'] for x in out['waiting_for_owner']], ['O1'])
        self.assertEqual([x['slice_id'] for x in out['checks_ready']], ['C1'])

    def test_open_or_claimed_slice_skipped(self):
        s = sl('S1', 1, packet_state='EXISTING')
        self.packet(s)
        self.open_prs = [dict(number=5, title='feat (S1)', files=[])]
        self.assertIn('open as PR #5', self.reason(self.run_plan([s]), 'S1'))
        self.open_prs = []
        (self.state / 'priority-task.inflight-slot2-11101700.md').write_text('TASK_CODE: S1\n')
        self.assertEqual(self.reason(self.run_plan([s]), 'S1'), 'claimed by a slot')

    def test_first_eligible_by_order(self):
        a, b = sl('A', 2, packet_state='EXISTING'), sl('B', 1, packet_state='EXISTING')
        self.packet(a); self.packet(b)
        self.assertEqual(self.run_plan([a, b])['slice']['slice_id'], 'B')


class FailClosed(Base):
    def test_malformed_completions_line(self):
        f = self.root / 'c.tsv'
        f.write_text('S1\t2026-11-10\tonly-three-columns\n')
        with self.assertRaises(PN.Fatal):
            PN.load_records(f, {'S1'})

    def test_unknown_slice_or_kind_or_date_in_completions(self):
        for cols in (['ZZ', '2026-11-10', 'e', 'w'], ['S1', '2026-11-10', 'e', 'w', 'WHATEVER'], ['S1', 'yesterday', 'e', 'w']):
            f = self.root / 'c.tsv'
            f.write_text('\t'.join(cols) + '\n')
            with self.assertRaises(PN.Fatal):
                PN.load_records(f, {'S1'})

    def test_bad_plan(self):
        f = self.root / 'p.json'
        for slices in ([dict(slice_id='A', order=1, kind='PR'), dict(slice_id='A', order=2, kind='PR')],
                       [dict(slice_id='A', order=1, kind='XX')], []):
            f.write_text(json.dumps(dict(slices=slices)))
            with self.assertRaises(PN.Fatal):
                PN.load_plan(f)
        f.write_text('{not json')
        with self.assertRaises(PN.Fatal):
            PN.load_plan(f)

    def test_unknown_dependency_and_bad_packet_state(self):
        s = sl('S1', 1, packet_state='EXISTING', depends_on=['NOPE'])
        self.packet(s)
        self.assertIn("unknown dependency 'NOPE'", self.reason(self.run_plan([s]), 'S1'))
        self.assertEqual(self.run_plan([sl('S2', 1, packet_state=None)])['packet_requests'][0]['request'], 'PLAN_FIX')

    def test_open_list_possibly_truncated(self):
        with self.assertRaises(PN.Fatal):
            PN.norm_open([dict(number=i, title='t', files=[]) for i in range(200)])

    def test_stale_snapshot_refused(self):
        f = self.root / 'prs.json'
        f.write_text('[]')
        old = time.time() - 600
        os.utime(f, (old, old))
        with self.assertRaises(PN.Fatal):
            PN.snapshot(f)

    def test_packet_hash_requires_authenticated_pilot_metadata(self):
        f, g = self.root / 'p.md', self.root / 'q.md'
        f.write_text('# x\nGATE-MERGED: 1\nTASK_CODE: A\nREQUEUED: y\n')
        g.write_text('# x\nTASK_CODE: A\n')
        self.assertNotEqual(self.phash(f), self.phash(g))


# ---------------------------------------------------------------- git helpers
def sh(repo, *cmd):
    env = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
    return subprocess.run(cmd, cwd=repo, check=True, capture_output=True, text=True, env=env).stdout.strip()


def git_repo(path):
    path.mkdir(parents=True)
    sh(path, 'git', 'init', '-q', '-b', 'main')
    commit(path, 'README.md', 'base\n')
    return path


def commit(repo, name, text):
    (Path(repo) / name).write_text(text)
    sh(repo, 'git', 'add', name)
    sh(repo, 'git', 'commit', '-q', '-m', f'edit {name}')


def two_pr_repo(root):
    repo = git_repo(root / 'repo')
    commit(repo, 'a.txt', 'a\n')
    commit(repo, 'b.txt', 'b\n')
    sh(repo, 'git', 'update-ref', 'refs/remotes/origin/main', 'HEAD')
    sh(repo, 'git', 'checkout', '-q', '-b', 'pa')
    commit(repo, 'a.txt', 'pr a\n')
    pa = sh(repo, 'git', 'rev-parse', 'HEAD')
    sh(repo, 'git', 'checkout', '-q', 'main')
    sh(repo, 'git', 'checkout', '-q', '-b', 'pb')
    commit(repo, 'b.txt', 'pr b\n')
    pb = sh(repo, 'git', 'rev-parse', 'HEAD')
    sh(repo, 'git', 'checkout', '-q', 'main')
    return repo, pa, pb


if __name__ == '__main__':
    unittest.main()
