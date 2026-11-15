#!/usr/bin/env python3
"""Chooser CLI and the actual prep queue/roadmap dispatch, entirely offline."""
from sup.tests.support.prep_source import read_prep
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch
import unittest

from sup.tests.test_plan_enforcement import Base, PN, SUP


class SliceOutput(Base):
    def setUp(self):
        super().setUp()
        self.plan = json.loads((SUP / 'tests/fixtures/plan-selection.json').read_text())
        self.plan_path = self.root / 'plan.json'
        self.receipt = self.root / 'receipt.md'
        self.handoff = self.root / '.autopilot'
        self.handoff.mkdir()
        self.approve_fixture_source()

    def save(self):
        self.plan_path.write_text(json.dumps(self.plan))

    def approve_fixture_source(self):
        from sup.tests.plan_receipt_fixture import Qualification,ROOT
        # Approval is pinned now, never rebuilt by receipt_ok after mutation.
        legacy=[ROOT/Path(p).relative_to(PN.PILOT) for p in PN.RECEIPT_FILES]
        source=json.dumps(self.plan).encode()
        qualification=Qualification(self.root/('qualification-'+str(len(list(self.root.glob('qualification-*'))))),source,legacy=legacy)
        context=qualification.activate(PN);context.__enter__();self.addCleanup(context.__exit__,None,None,None)
        self.qualification=qualification

    def receipt_ok(self):
        self.qualification.write(self.receipt)

    def choose(self, env=None):
        self.save()
        stdout, stderr = io.StringIO(), io.StringIO()
        # F190: durable chooser actions must be published into fixture state.
        with patch.object(PN, 'real_env', return_value=env or self.env()) as live, redirect_stdout(stdout), redirect_stderr(stderr):
            rc = PN.main(['choose', '--slice-id', '--plan', str(self.plan_path), '--receipt', str(self.receipt),
                          '--state', str(self.state), '--completions', str(self.root / 'completions.tsv'), '--handoff-dir', str(self.handoff),
                          '--ledger', str(self.qualification.tasks/'claude-ledger.md'),
                          '--chain', str(self.qualification.tasks/'owner-answers.chain.tsv')])
        return rc, stdout.getvalue(), stderr.getvalue(), live

    def test_fractional_orders_sort_numerically(self):
        self.plan['slices'][0]['order']=1.25
        self.plan['slices'][1]['order']=1.125
        self.approve_fixture_source()  # Explicit independent approved numeric-order fixture.
        self.receipt_ok();self.packet(self.plan['slices'][1])
        rc,out,err,_=self.choose()
        self.assertEqual((rc,out),(0,'S2\n'),err)

    def test_invalid_or_duplicate_numeric_orders_refuse(self):
        for value in (True,'1.1',float('nan'),float('inf'),float('-inf'),2.0):
            self.plan['slices'][0]['order']=value;self.save()
            with self.subTest(value=value),self.assertRaises(PN.Fatal):PN.load_plan(self.plan_path)

    def test_not_verified_is_no_task_before_live_inputs(self):
        self.plan['enforcement_status'] = 'PENDING_PILOT_CHANGE'
        self.receipt_ok()
        rc, out, err, live = self.choose()
        self.assertEqual((rc, out), (4, 'NO_TASK\n'))
        self.assertIn('not VERIFIED', err)
        live.assert_not_called()
        self.assertEqual(list(self.handoff.iterdir()), [])

    def test_missing_receipt_is_no_task_before_live_inputs(self):
        rc, out, err, live = self.choose()
        self.assertEqual((rc, out), (4, 'NO_TASK\n'))
        self.assertIn('receipt unreadable', err)
        live.assert_not_called()

    def test_positive_fixture_selects_first_eligible_and_copies_exact_packet(self):
        self.receipt_ok()
        packet = self.packet(self.plan['slices'][1])
        rc, out, err, live = self.choose()
        self.assertEqual((rc, out), (0, 'S2\n'), err)
        self.assertEqual((self.handoff / 'chosen-item.txt').read_text().splitlines()[0], 'S2')
        self.assertEqual((self.handoff / 'task-packet.md').read_bytes(), packet.read_bytes())
        live.assert_called_once()

    def test_plan_mutation_after_receipt_does_not_reapprove_itself(self):
        self.receipt_ok()
        self.plan['slices'][1]['expected_files']=['src/unapproved.ts']
        rc,out,err,live=self.choose()
        self.assertEqual((rc,out),(4,'NO_TASK\n'))
        self.assertIn('plan bytes differ',err)
        live.assert_not_called()

    def test_missing_packet_has_no_fallback(self):
        self.receipt_ok()
        rc, out, err, _ = self.choose()
        self.assertEqual((rc, out), (1, 'NO_TASK\n'))
        self.assertEqual(list(self.handoff.iterdir()), [])

    def test_unapproved_authority_is_no_task(self):
        self.receipt_ok()
        self.plan['authority']['status'] = 'PENDING'
        rc, out, _, live = self.choose()
        self.assertEqual((rc, out), (4, 'NO_TASK\n'))
        live.assert_not_called()

    def test_unreadable_or_malformed_plan_cli(self):
        self.plan_path.write_text('{')
        # The real CLI publishes durable errors. Its subprocess may write only
        # under this fixture, even if a later regression drops --state again.
        guard = self.root / 'sitecustomize.py'
        guard.write_text("""import os, sys
from pathlib import Path
root = Path(os.environ['PLAN_TEST_WRITE_ROOT']).resolve()
def inside(path):
    if isinstance(path, int): return
    p = Path(os.fsdecode(path)).resolve()
    if p != root and root not in p.parents:
        raise PermissionError('chooser test write outside fixture: ' + str(p))
def audit(event, args):
    if event == 'open':
        mode, flags = args[1:3]
        if (isinstance(mode, str) and any(c in mode for c in 'wax+')) or (isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)):
            inside(args[0])
    elif event in ('os.mkdir', 'os.remove', 'os.rmdir', 'os.chmod'):
        inside(args[0])
    elif event in ('os.rename', 'os.link', 'os.symlink'):
        inside(args[0]); inside(args[1])
sys.addaudithook(audit)
""")
        env = dict(os.environ, PLAN_TEST_WRITE_ROOT=str(self.root),
                   PYTHONPATH=str(self.root), PYTHONDONTWRITEBYTECODE='1')
        command = ['python3', '-B', str(SUP / 'plan-next.py'), '--slice-id', '--plan', str(self.plan_path),
                   '--state', str(self.state)]
        for missing in (False, True):
            if missing:
                self.plan_path.unlink()
            result = subprocess.run(command, capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual((result.returncode, result.stdout), (2, 'NO_TASK\n'), result.stderr)
            action = json.loads((self.state / 'plan-next-action.json').read_text())
            self.assertEqual(action['severity'], 'CRIT')
            self.assertEqual(action['details']['result'], 'ERROR')

    def test_revoked_pilot_dryrun_receipt_refuses_handoff(self):
        self.receipt_ok();packet=self.packet(self.plan['slices'][1]);env=self.env()
        original=env.packet_hash;calls=[]
        def revoke(path):
            calls.append(path)
            result=original(path)
            if len(calls)>1:(self.state/'packet-ok'/result).unlink(missing_ok=True)
            return result
        env.packet_hash=revoke
        rc,out,err,_=self.choose(env)
        self.assertEqual((rc,out),(2,'NO_TASK\n'));self.assertIn('dry-run receipt missing',err)
        self.assertEqual(list(self.handoff.iterdir()),[])

    def test_changed_packet_refuses_handoff(self):
        self.receipt_ok()
        self.packet(self.plan['slices'][1])
        env = self.env()
        original = env.packet_hash
        calls = []
        def changing(path):
            calls.append(path)
            if len(calls) > 1:
                return 'f' * 64
            return original(path)
        env.packet_hash = changing
        rc, out, err, _ = self.choose(env)
        self.assertEqual((rc, out), (2, 'NO_TASK\n'))
        self.assertIn('packet changed', err)
        self.assertEqual(list(self.handoff.iterdir()), [])


class PrepDispatch(Base):
    def dispatch(self, mode='NO_TASK', dedicated=False, priority=False, rc=0):
        pilot = self.root / 'pilot'
        (pilot / 'sup').mkdir(parents=True)
        work = self.root / 'work'
        (work / 'repo/.autopilot').mkdir(parents=True)
        for name in ('chosen-item.txt', 'task-packet.md', 'NO_TASK.md'):
            (work / 'repo/.autopilot' / name).write_text('STALE\n')
        source = read_prep((SUP.parent / 'prep.sh'))
        start = source.index('PRIO_FILE=""\n# Supervisor 2026-11-07')
        end = source.index('\nif [ -e .autopilot/NO_TASK.md ]', start)
        # F041/F043: execute the real reservation/admission helper too.
        helper_start=source.index('packet_reserve() {')
        helper_end=source.index('\n}',helper_start)+2
        # audit11 b1-ledger G012: handoff calls the real packet branch validator.
        branch_start=source.index('packet_branches() {')
        branch_end=source.index('\n}',branch_start)+2
        from sup.tests.test_polish3_b1_prep import function as helper
        from sup.tests.c2_fixture_runtime import install
        install(pilot/'sup')
        block = helper('task_lease')+'\n'+source[branch_start:branch_end] + '\npacket_admit() { return 0; }\n' + source[helper_start:helper_end] + '\n' + source[start:end]
        fake = pilot / 'sup/plan-next.py'
        fake.write_text('import os, pathlib, sys\n'
                        'pathlib.Path(os.environ["TRACE"]).touch()\n'
                        'mode=os.environ["MODE"]\n'
                        'if mode == "S2":\n'
                        ' pathlib.Path(".autopilot/chosen-item.txt").write_text("S2\\nscope\\n")\n'
                        ' pathlib.Path(".autopilot/task-packet.md").write_text("TASK_CODE: S2\\n")\n'
                        'print(mode)\n'
                        'sys.exit(int(os.environ["RC"]))\n')
        queue = self.state / 'priority-task.md'
        ded = self.state / 'dedicated.md'
        if priority:
            queue.write_text('# PRIORITY TASK fixture\nTASK_CODE: FIXTURE\n')
        if dedicated:
            ded.write_text('# DEDICATED TASK fixture\nTASK_CODE: DEDICATED-FIXTURE\n')
        env = dict(os.environ, D=str(pilot), S=str(self.state), W=str(work), SLOT='6',
                   DED_PRIO=str(ded) if dedicated else '', BALOOT_HOST='khalidWorks',
                   TRACE=str(self.root / 'called'), MODE=mode, RC=str(rc))
        result = subprocess.run(['bash', '-c', 'set -uo pipefail\nlog() { :; }\n' + block + '\nprintf "CONTINUED\\n"\n'],
                                cwd=work / 'repo', env=env, capture_output=True, text=True)
        return result, work / 'repo/.autopilot', self.root / 'called'

    def test_priority_queue_bypasses_plan(self):
        result, handoff, trace = self.dispatch(priority=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(trace.exists())
        self.assertEqual((handoff / 'chosen-item.txt').read_text().splitlines()[0], '# PRIORITY TASK fixture')
        self.assertTrue(list(self.state.glob('priority-task.inflight-slot6-*.md')))

    def test_dedicated_queue_bypasses_plan(self):
        result, handoff, trace = self.dispatch(dedicated=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(trace.exists())
        self.assertEqual((handoff / 'chosen-item.txt').read_text().splitlines()[0], '# DEDICATED TASK fixture')

    def test_roadmap_no_task_stops_before_implementation(self):
        result, handoff, trace = self.dispatch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(trace.exists())
        self.assertFalse((handoff / 'chosen-item.txt').exists())
        self.assertTrue((handoff / 'NO_TASK.md').exists())
        self.assertNotIn('CONTINUED', result.stdout)

    def test_roadmap_positive_continues_with_selected_id(self):
        result, handoff, trace = self.dispatch(mode='S2')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(trace.exists())
        self.assertFalse((handoff / 'NO_TASK.md').exists())
        self.assertEqual((handoff / 'chosen-item.txt').read_text().splitlines()[0], 'S2')
        self.assertIn('CONTINUED', result.stdout)

    def test_failed_selector_cannot_admit_even_if_it_prints_an_id(self):
        result, handoff, _ = self.dispatch(mode='S2', rc=2)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((handoff / 'NO_TASK.md').exists())
        self.assertNotIn('CONTINUED', result.stdout)

    def test_unknown_selector_output_stops(self):
        result, handoff, _ = self.dispatch(mode='UNKNOWN OUTPUT\nS2')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((handoff / 'NO_TASK.md').exists())
        self.assertNotIn('CONTINUED', result.stdout)


if __name__ == '__main__':
    unittest.main()
