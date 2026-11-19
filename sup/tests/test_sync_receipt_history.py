"""Bounded worker receipt history and central watchdog contract."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'sup'))
import sync_result as sr


class History(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.state=Path(self.tmp.name)

    def append(self,attempt,status,pr=None,revision=None,reason=''):
        row=dict(version=1,attempt=attempt,status=status,reason=reason)
        sr._append_history(self.state,row,pr,revision)
        return row

    def test_shell_failure_argument_shapes_resolve_by_pr_and_periodic_identity(self):
        # cmdlink calls failed "$pr" (no revision); exact success passes PR + SHA.
        failure=self.append('worker-failed','failed',7,None,'phase failed')
        entry=sr.receipt_history(self.state)[0][-1]
        self.assertEqual((entry['pr'],entry['requested_revision']),('7',None))
        self.append('exact-success','ok',7,'a'*64)
        self.assertEqual(sr.receipt_history(self.state)[1],[])
        self.append('periodic-failed','failed',None,None,'periodic failed')
        self.append('other-pr-success','ok',8,'b'*64)
        self.assertEqual([r['attempt'] for r in sr.receipt_history(self.state)[1]],['periodic-failed'])
        self.append('periodic-success','ok',None,None)
        self.assertEqual(sr.receipt_history(self.state)[1],[])

    def test_revision_bearing_failure_requires_same_revision(self):
        self.append('failed','failed',7,'a'*64)
        self.append('wrong-revision','ok',7,'b'*64)
        self.assertEqual([r['attempt'] for r in sr.receipt_history(self.state)[1]],['failed'])
        self.append('same-revision','ok',7,'a'*64)
        self.assertEqual(sr.receipt_history(self.state)[1],[])

    def test_corrupt_worker_file_is_quarantined_and_failed_attempt_is_kept(self):
        (self.state/sr.HISTORY).write_text('{broken')
        self.append('failed','failed',7,None,'publication failed')
        self.assertTrue(list(self.state.glob(sr.HISTORY+'.corrupt.*')))
        self.assertEqual([r['attempt'] for r in sr.receipt_history(self.state)[1]],['failed'])

    def test_corrupt_current_receipt_does_not_block_ok_or_failed_publication_history(self):
        self.append('prior','ok')
        receipt=self.state/'sync-result.json';receipt.write_text('{broken')
        failed=self.append('failed-after-corruption','failed',reason='publish failed')
        self.assertTrue(list(self.state.glob('sync-result.json.corrupt.*')))
        self.assertEqual([r['attempt'] for r in sr.receipt_history(self.state)[0]],['prior','failed-after-corruption'])
        receipt.write_text('not-json')
        success=self.append('ok-after-corruption','ok')
        self.assertEqual([r['attempt'] for r in sr.receipt_history(self.state)[0]],['prior','failed-after-corruption','ok-after-corruption'])
        self.assertEqual(success['history']['rows'][-1]['attempt'],'ok-after-corruption')

    def test_invalid_embedded_history_on_ok_receipt_may_start_empty(self):
        current=dict(status='ok',attempt='latest-ok',history={'version':1,'rows':'invalid'})
        (self.state/'sync-result.json').write_text(json.dumps(current))
        success=dict(version=1,attempt='next-ok',status='ok',reason='')
        sr._append_history(self.state,success,None,None)
        self.assertEqual(sr.receipt_history(self.state)[1],[])

    def test_unreadable_receipt_is_conservatively_seeded(self):
        receipt=self.state/'sync-result.json';receipt.write_text('{broken')
        current=sr._read_current(self.state)
        rows,unresolved=sr._legacy_receipt_history(current)
        self.assertEqual(rows[0]['kind'],'legacy')
        self.assertEqual(rows[0]['status'],'failed')
        self.assertEqual(unresolved[0]['attempt'],'legacy-unreadable-receipt')

    def test_publish_recovers_from_corrupt_receipt_for_ok_and_failed_attempts(self):
        from unittest.mock import patch
        self.append('verified-worker-history','ok')
        record=dict(files={},revision='state-revision',authority={})
        with patch('state_generation.snapshot',return_value=record), patch.object(sr,'outstanding',return_value=([],{})):
            for status in ('ok','failed'):
                receipt=self.state/'sync-result.json';receipt.write_text('{corrupt')
                result=sr._publish_locked(self.state,status,'generation',reason='failure' if status=='failed' else '')
                self.assertEqual(result['status'],status)
                self.assertEqual(json.loads(receipt.read_text())['status'],status)
                rows,_=sr.receipt_history(self.state)
                self.assertEqual(rows[-1]['attempt'],result['attempt'])
        self.assertEqual(len(list(self.state.glob('sync-result.json.corrupt.*'))),2)

    def test_corrupt_embedded_chain_raises_instead_of_becoming_empty(self):
        value=sr._seal([dict(attempt='bad',status='failed',reason='x')])
        value['rows'][0]['reason']='tampered'
        with self.assertRaisesRegex(ValueError,'digest'):
            sr.embedded_history(dict(history=value))

    def test_history_and_embedded_receipt_growth_are_bounded(self):
        for i in range(65):self.append(f'ok-{i}','ok')
        disk=json.loads((self.state/sr.HISTORY).read_text())
        self.assertLessEqual(len(disk['rows']),sr.RESOLVED_HISTORY_LIMIT)
        latest=self.append('open-failure','failed',7,None,'phase failed')
        for i in range(65,130):self.append(f'ok-{i}','ok')
        rows,unresolved=sr.receipt_history(self.state)
        self.assertIn('open-failure',[r['attempt'] for r in unresolved])
        self.assertLessEqual(len(rows),sr.RESOLVED_HISTORY_LIMIT+1)
        # Published result keeps the unresolved row and latest row only.
        self.assertLessEqual(len(latest['history']['rows']),sr.EMBEDDED_HISTORY_LIMIT)

    def test_many_unresolved_failures_keep_full_worker_history_and_small_pushed_result(self):
        latest=None
        for i in range(80):
            latest=self.append(f'failure-{i}','failed',i+1,None,'x'*3000)
        rows,unresolved=sr.receipt_history(self.state)
        self.assertEqual(len(unresolved),80,'worker history must retain every unresolved failure')
        self.assertLessEqual(len(latest['history']['rows']),sr.EMBEDDED_HISTORY_LIMIT)
        self.assertTrue(any(r['attempt'].startswith('unresolved-overflow-') for r in latest['history']['rows']))
        self.assertLess(len(json.dumps(latest).encode()),64*1024,'SYNC-RESULT output must stay small')

    def test_history_save_fsyncs_file_and_directory(self):
        import pr_lifecycle
        real_fsync=os.fsync;seen=[]
        def observe(fd):
            seen.append(os.fstat(fd).st_mode)
            return real_fsync(fd)
        with patch.object(pr_lifecycle.os,'fsync',side_effect=observe):
            self.append('durable-failure','failed',7,None,'failed')
        import stat
        self.assertTrue(any(stat.S_ISREG(mode) for mode in seen),'history file was not fsynced')
        self.assertTrue(any(stat.S_ISDIR(mode) for mode in seen),'history directory was not fsynced')


class WatchdogHistory(unittest.TestCase):
    def setUp(self):
        from sup.tests.test_audit8_b3_watchdog import Watchdog
        self.fixture=Watchdog();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.state=self.fixture.state

    def receipt(self,status='failed'):
        row=dict(version=1,attempt='attempt-1',status=status,reason='phase failed',observed=time.time(),
                 code_generation='a'*64,state_revision='b'*64,pr_revisions={})
        sr._append_history(self.state,row,7,None)
        path=self.state/'sync-result.json';path.write_text(json.dumps(row))
        return row,path

    def test_watchdog_reports_critical_unresolved_failure(self):
        failed=dict(version=1,attempt='failed-1',status='failed',reason='phase failed')
        sr._append_history(self.state,failed,7,None)
        row=dict(version=1,attempt='success-2',status='ok',reason='',observed=time.time(),
                 code_generation='a'*64,state_revision='b'*64,pr_revisions={})
        sr._append_history(self.state,row,8,'b'*64)
        (self.state/'sync-result.json').write_text(json.dumps(row))
        self.assertEqual(self.fixture.run_watchdog()['alerts']['sync-mismatch'][0],'CRIT')

    def test_watchdog_warns_when_latest_history_attempt_differs(self):
        row,_=self.receipt();row['attempt']='different-attempt'
        (self.state/'sync-result.json').write_text(json.dumps(row))
        alerts=self.fixture.run_watchdog()['alerts']
        self.assertEqual(alerts['sync-observation'][0],'WARN')

    def test_corrupt_embedded_history_warns(self):
        row,_=self.receipt();row['history']['rows'][0]['reason']='tampered'
        (self.state/'sync-result.json').write_text(json.dumps(row))
        alerts=self.fixture.run_watchdog()['alerts']
        self.assertEqual(alerts['sync-observation'][0],'WARN')

    def test_non_object_embedded_history_warns(self):
        row,_=self.receipt();row['history']=[]
        (self.state/'sync-result.json').write_text(json.dumps(row))
        alerts=self.fixture.run_watchdog()['alerts']
        self.assertEqual(alerts['sync-observation'][0],'WARN')

    def test_historyless_legacy_failure_remains_critical(self):
        (self.state/'sync-result.json').write_text(json.dumps(dict(status='failed',attempt='legacy',reason='old worker')))
        alerts=self.fixture.run_watchdog()['alerts']
        self.assertEqual(alerts['sync-mismatch'][0],'CRIT')

    def test_historyless_legacy_deferred_remains_critical(self):
        (self.state/'sync-result.json').write_text(json.dumps(dict(status='deferred',attempt='legacy',reason='authority unresolved')))
        alerts=self.fixture.run_watchdog()['alerts']
        self.assertEqual(alerts['sync-mismatch'][0],'CRIT')

    def test_historyless_legacy_failure_stays_critical_after_unrelated_success(self):
        for status in ('failed','deferred'):
            with self.subTest(status=status):
                legacy=dict(status=status,attempt=f'legacy-{status}',reason='old failure',pr='7',
                            requested_revision='a'*64)
                (self.state/'sync-result.json').write_text(json.dumps(legacy))
                success=dict(version=1,attempt=f'success-{status}',status='ok',reason='')
                sr._append_history(self.state,success,8,'b'*64)
                (self.state/'sync-result.json').write_text(json.dumps(success))
                self.assertEqual(self.fixture.run_watchdog()['alerts']['sync-mismatch'][0],'CRIT')

    def test_central_stale_history_cannot_mask_pushed_failure(self):
        failed=dict(version=1,attempt='failed-1',status='failed',reason='phase failed')
        sr._append_history(self.state,failed,7,None)
        row=dict(version=1,attempt='success-2',status='ok',reason='',observed=time.time(),
                 code_generation='a'*64,state_revision='b'*64,pr_revisions={})
        sr._append_history(self.state,row,8,'b'*64)
        (self.state/'sync-result.json').write_text(json.dumps(row))
        stale=self.state/sr.HISTORY
        stale.write_text(json.dumps(dict(version=1,rows=[])))
        self.assertEqual(self.fixture.run_watchdog()['alerts']['sync-mismatch'][0],'CRIT')

    def test_overflow_survives_corrupt_history_and_periodic_success(self):
        def append(attempt,status,pr=None,revision=None):
            row=dict(version=1,attempt=attempt,status=status,reason='')
            sr._append_history(self.state,row,pr,revision)
            return row
        latest=None
        for i in range(60):
            latest=dict(version=1,attempt=f'pr-failure-{i}',status='failed',reason='phase failed')
            sr._append_history(self.state,latest,i+1,None)
        (self.state/'sync-result.json').write_text(json.dumps(latest))
        (self.state/sr.HISTORY).write_text('{corrupt')
        success=dict(version=1,attempt='periodic-success',status='ok',reason='')
        sr._append_history(self.state,success,None,None)
        (self.state/'sync-result.json').write_text(json.dumps(success))
        _,open_rows=sr.embedded_history(success)
        overflow=[row for row in open_rows if row.get('kind')=='overflow']
        self.assertEqual(len(overflow),1)
        self.assertIsNone(overflow[0]['pr'])
        self.assertEqual(len(overflow[0]['omitted_failures']),10)
        self.assertEqual({item['pr'] for item in overflow[0]['omitted_failures']},{str(i) for i in range(1,11)})
        # This PR was retained outside the summary, so its success cannot clear
        # the separate failures represented by overflow.
        other=append('unrelated-pr-success','ok',60,'b'*64)
        (self.state/'sync-result.json').write_text(json.dumps(other))
        overflow=[row for row in sr.embedded_history(other)[1] if row.get('kind')=='overflow']
        self.assertEqual(len(overflow),1)
        # A lone periodic success cannot resolve PR-scoped omitted identities.
        periodic=append('second-periodic-success','ok')
        (self.state/'sync-result.json').write_text(json.dumps(periodic))
        self.assertTrue(any(row.get('kind')=='overflow' for row in sr.embedded_history(periodic)[1]))
        self.assertEqual(self.fixture.run_watchdog()['alerts']['sync-mismatch'][0],'CRIT')
        # All 60 PRs succeeding resolves the represented identities and the
        # retained rows; further periodic successes keep the summary absent.
        for pr in range(1,61):
            current=append(f'pr-success-{pr}','ok',pr,'b'*64)
            (self.state/'sync-result.json').write_text(json.dumps(current))
        for i in range(3):
            current=append(f'periodic-after-resolution-{i}','ok')
            (self.state/'sync-result.json').write_text(json.dumps(current))
        _,open_rows=sr.embedded_history(current)
        self.assertEqual(open_rows,[])
        self.assertFalse(any(row.get('kind')=='overflow' for row in current['history']['rows']))

    def test_old_overflow_identity_without_kind_requires_full_coverage(self):
        legacy=sr._seal([dict(attempt='legacy-attempt',kind='overflow',status='failed',pr=None,
                              requested_revision=None,omitted_failures=[dict(
                                  attempt='old-identity',pr=None,requested_revision=None)],coverage_required=False)])
        (self.state/'sync-result.json').write_text(json.dumps(dict(history=legacy)))
        (self.state/sr.HISTORY).write_text('{corrupt')
        expected_quarantine=dict(version=1,attempt='held-periodic',status='expected-quarantine',reason='')
        sr._append_history(self.state,expected_quarantine,None,None)
        unresolved=sr.receipt_history(self.state)[1]
        self.assertIn('old-identity',{item['attempt'] for row in unresolved if row.get('kind')=='overflow'
                                     for item in row['omitted_failures']})

        full=dict(version=1,attempt='full-coverage',status='ok',reason='',pr_revisions={},
                  converged=True,deferred_names=[],unresolved_prs=[],state_revision='b'*64)
        sr._append_history(self.state,full,None,None)
        self.assertEqual(sr.receipt_history(self.state)[1],[])

    def test_noncorrupt_overflow_is_regenerated_from_worker_history(self):
        latest=None
        for i in range(60):
            latest=dict(version=1,attempt=f'pr-failure-{i}',status='failed',reason='phase failed')
            sr._append_history(self.state,latest,i+1,None)
        self.assertTrue(any(row.get('kind')=='overflow' for row in latest['history']['rows']))
        for pr in range(1,61):
            latest=dict(version=1,attempt=f'pr-success-{pr}',status='ok',reason='')
            sr._append_history(self.state,latest,pr,'b'*64)
        self.assertEqual(sr.receipt_history(self.state)[1],[])
        self.assertFalse(any(row.get('kind')=='overflow' for row in latest['history']['rows']))


if __name__=='__main__':unittest.main()
