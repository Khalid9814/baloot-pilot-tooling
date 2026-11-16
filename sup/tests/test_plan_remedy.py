"""Focused prep remedy regressions; all commands and state are isolated."""
import argparse
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from sup.tests.support.prep_source import read_prep
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agreement_inputs
import plan_remedy as R
import plan_overlays
import plan_owner
import governor_snapshot

# These names are part of the fixture API consumed through RemedyTests._test_api.
_test_fixture_exports = (fcntl, agreement_inputs)

ORIGINAL_LOAD_ALLOWED = R.load_allowed
from agreement_producer_parts.remedy_pressure import recovery_capacity as ORIGINAL_RECOVERY_CAPACITY


from sup.tests.support.remaining.remedy_generation import RemedyGenerationMethods
from sup.tests.support.remaining.remedy_agreement import RemedyAgreementMethods
from sup.tests.support.remaining.remedy_recovery import RemedyRecoveryMethods


class RemedyTests(RemedyGenerationMethods, RemedyAgreementMethods, RemedyRecoveryMethods, unittest.TestCase):
    _test_api = __import__('sys').modules[__name__]
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.a = argparse.Namespace(root=root, state=root/'state', repo=root/'repo',
                                    plan=root/'plan.json', completions=root/'completions.tsv',
                                    evidence_dir=root/'inputs', agreements=root/'agreements',
                                    ledger=root/'ledger', chain=root/'chain')
        self.a.state.mkdir(); self.a.evidence_dir.mkdir()
        (root/'sup').mkdir()
        for name in R.AGREEMENT_TOOLING:
            (root/'sup'/name).write_text('# isolated tooling fixture\n')
        self.a.ledger.write_text('owner'); self.a.chain.write_text('chain')
        self.base = 'a'*40
        self.slices = [dict(slice_id='X'+str(n), order=n, title='Title '+str(n),
                            objective='Approved objective '+str(n), expected_files=['src/f.py'],
                            kind='PR', status='TODO', packet_state='TO_WRITE') for n in (1, 2, 3)]
        self.scope = dict(expected_files=['src/f.py'], evidence_url=None, error=None)
        self.report = dict(result='PACKET_REQUEST', slice_id='X1', packet_requests=[])
        self.stack = ExitStack(); self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, {'BALOOT_HOST': 'khalidWorks'}))
        self.load = self.stack.enter_context(patch.object(R, 'load_allowed', return_value=True))
        self.capacity = self.stack.enter_context(patch('agreement_producer_parts.remedy_pressure.recovery_capacity', return_value=True))
        self.stack.enter_context(patch.object(plan_overlays, 'load_effective', return_value=dict(slices=self.slices)))
        self.owner = self.stack.enter_context(patch.object(plan_owner, 'Owner')).return_value
        self.stack.enter_context(patch.object(R, 'effective_expected_files', return_value=self.scope))
        self.stack.enter_context(patch.object(R.subprocess, 'check_output', return_value=self.base+'\n'))
        self.real_child = R.run_child
        self.child = self.stack.enter_context(patch.object(R, 'run_child', return_value=0))

    def request(self, remedy, n=1, raw=None, missing=False):
        path = self.a.state/'plan-packets'/f'X{n}.md'
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(raw if raw is not None else b'TASK_CODE: X1\nAPPROACH: agent choice\n')
        if missing:
            path.unlink()
        row = dict(slice_id='X'+str(n), request=remedy, packet=str(path), why='test')
        self.report['packet_requests'].append(row)
        return path

    def run_tick(self):
        return R.tick(self.report, self.a)

    def logs(self):
        return (self.a.root/'baloot-log.txt').read_text()

    def evidence(self, n=1):
        evidence = dict(owner_instructions=['source'], primary_evidence=['base'],
                        scope_constraints=['constraint'], open_questions=[])
        (self.a.evidence_dir/f'X{n}.json').write_text(json.dumps(evidence))
        return evidence

    def previous(self, status, signature):
        directory = self.a.agreements/'.rounds'/'X1'
        directory.mkdir(parents=True, exist_ok=True)
        (directory/'last.json').write_text(json.dumps(dict(status=status, signature=signature)))


class BoundaryTests(unittest.TestCase):
    def test_parser_consumes_only_this_calls_full_packet_request_result(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'stderr'
            path.write_text('warning\nplan-next: '+json.dumps(dict(result='PACKET_REQUEST', packet_requests=[]))+'\n')
            self.assertEqual(R.report_from_prep(path)['result'], 'PACKET_REQUEST')
            for result in ('ERROR', 'NONE', 'NOT_EXECUTABLE'):
                path.write_text('plan-next: '+json.dumps(dict(result=result))+'\n')
                self.assertEqual(R.report_from_prep(path), {})

    def test_lock_metadata_heartbeat_and_lifetime_including_inherited_child(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            with R.reservation(state, 'X') as fd:
                row = json.loads((state/'plan-remedy.lock').read_text())
                self.assertEqual(row['pid'], os.getpid()); self.assertEqual(row['slice_id'], 'X')
                self.assertLess(abs(row['heartbeat']-time.time()), 2)
                with R.reservation(state, 'other') as second:
                    self.assertIsNone(second)
                child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], pass_fds=(fd,))
            try:
                with R.reservation(state, 'other-host') as second:
                    self.assertIsNone(second)  # orphan child still fences a new host/tick
            finally:
                child.terminate(); child.wait(timeout=5)
            with R.reservation(state, 'next') as next_fd:
                self.assertIsNotNone(next_fd)

    def test_governor_snapshot_and_live_load_threshold(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(os, 'getloadavg', side_effect=AssertionError('governor owns load math')):
            state = Path(directory)
            for level in ('green', 'yellow', 'red'):
                with self.subTest(level=level), patch.object(governor_snapshot, 'decision', return_value=dict(level=level)):
                    self.assertEqual(R.load_allowed(state, 'DRY_RUN', 'X'), level != 'red')
                    for remedy in ('AGREEMENT', 'REWRITE', 'AMEND'):
                        self.assertEqual(R.load_allowed(state, remedy, 'X'), level == 'green')
            with patch.object(R.time, 'time', return_value=time.time()+2*R.STARVATION_SECONDS):
                with patch.object(governor_snapshot, 'decision', return_value=dict(level='red')):
                    self.assertFalse(R.load_allowed(state, 'AGREEMENT', 'X'))
                with patch.object(governor_snapshot, 'decision', return_value=dict(level='yellow')):
                    self.assertTrue(R.load_allowed(state, 'AGREEMENT', 'X'))
            # The actual API maps missing/stale observations to red.
            self.assertFalse(R.load_allowed(state, 'DRY_RUN', 'X'))

    def test_heartbeat_advances_while_reservation_is_held(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(R, 'HEARTBEAT_SECONDS', 0.01):
            state = Path(directory)
            with R.reservation(state, 'X'):
                first = json.loads((state/'plan-remedy.lock').read_text())['heartbeat']
                deadline = time.monotonic()+2
                advanced = False
                while time.monotonic() < deadline:
                    time.sleep(0.005)
                    try:
                        latest = json.loads((state/'plan-remedy.lock').read_text())
                    except json.JSONDecodeError:
                        continue  # metadata is advisory; flock is authoritative
                    if latest['heartbeat'] > first:
                        advanced = True
                        break
                self.assertTrue(advanced)

    def test_timeout_kills_child_and_releases_lock_after_reaping(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with R.reservation(root, 'X') as fd:
                with self.assertRaises(subprocess.TimeoutExpired):
                    R.run_child([sys.executable, '-c', 'import time; time.sleep(30)'],
                                dict(os.environ), fd, root, 'X', 0.05)
            with R.reservation(root, 'next') as fd:
                self.assertIsNotNone(fd)

    def test_child_output_is_attributed_and_nonzero_rc_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with R.reservation(root, 'X') as fd:
                rc = R.run_child([sys.executable, '-c', 'print("stub result"); raise SystemExit(2)'],
                                 dict(os.environ), fd, root, 'X', 5)
            self.assertEqual(rc, 2)
            log=(root/'baloot-log.txt').read_text()
            self.assertIn('[plan-remedy] X: child diagnostic failure',log)
            self.assertIn('preview: stub result',log)

    def test_actual_child_log_is_bounded_and_full_output_is_digest_retained(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);state=root/'state';state.mkdir()
            with R.reservation(state,'X') as fd:
                rc=R.run_child([sys.executable,'-c',
                    'import sys; [print("trace-"+str(i)) for i in range(5000)]; print("FATAL stable reason"); sys.exit(2)'],
                    dict(os.environ),fd,root,'X',5,state=state)
            self.assertEqual(rc,2)
            operational=(root/'baloot-log.txt').read_text()
            self.assertLess(len(operational),10000)
            self.assertIn('FATAL stable reason',operational)
            import re
            match=re.search(r'details=(plan-remedy-child-output/[0-9a-f]{64}\.log)',operational)
            self.assertIsNotNone(match)
            retained=state/match.group(1)
            raw=retained.read_bytes()
            self.assertIn(b'trace-4999\nFATAL stable reason\n',raw)
            import hashlib
            self.assertEqual(hashlib.sha256(raw).hexdigest(),retained.stem)

    def test_prep_hook_uses_private_report_after_roadmap_unlock(self):
        prep = read_prep((Path(__file__).resolve().parents[2]/'prep.sh'))
        branch = prep.split('  PLAN_NEXT=$(nice -n 15 python3', 1)[1].split('\nfi\n', 1)[0]
        self.assertIn('sup/plan_remedy.py', branch)
        self.assertIn('--report "$W/plan-next-action.json"', branch)
        self.assertIn('--selection "$PLAN_NEXT" --chooser-rc "$_plan_next_rc"', branch)
        self.assertLess(branch.index('flock -u 7; exec 7>&-'), branch.index('sup/plan_remedy.py'))

    def test_durable_report_is_bound_to_this_chooser_selection_and_rc(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'action.json'
            report = dict(result='ADMIT', slice=dict(slice_id='LATER'), packet_requests=[dict(slice_id='EARLIER')])
            path.write_text(json.dumps(dict(details=report)))
            self.assertEqual(R.report_from_prep(path, 'LATER', 0), report)
            for selected, rc in [('OTHER', 0), ('NO_TASK', 1), ('LATER', 2), ('LATER', 137)]:
                self.assertEqual(R.report_from_prep(path, selected, rc), {})
            report.update(result='PACKET_REQUEST')
            path.write_text(json.dumps(dict(details=report)))
            self.assertEqual(R.report_from_prep(path, 'NO_TASK', 1), report)
            self.assertEqual(R.report_from_prep(path, 'NO_TASK', 2), {})


if __name__ == '__main__':
    unittest.main()
