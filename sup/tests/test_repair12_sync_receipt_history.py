"""Durable sync failure resolution is attempt-bound and watchdog-only."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sync_result


def chained(rows):
    previous=''
    for row in rows:
        row['previous']=previous
        row['supersedes']=row.get('supersedes',[])
        row['chain_sha256']=hashlib.sha256(json.dumps(row,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        previous=row['chain_sha256']
    return dict(version=1,rows=rows)


class SyncReceiptHistory(unittest.TestCase):
    def test_invalid_object_history_and_corrupt_worker_seed_legacy_failure(self):
        from sup.tests.test_audit8_b3_watchdog import Watchdog
        for status in ('failed','deferred'):
            with self.subTest(status=status):
                f=Watchdog();f.setUp()
                try:
                    original=dict(status=status,attempt=f'broken-{status}',reason='known failure',
                                  pr='7',requested_revision='a'*64,
                                  history={'version':1,'rows':[{'attempt':'tampered'}]})
                    receipt=f.state/'sync-result.json'
                    receipt.write_text(json.dumps(original))
                    (f.state/sync_result.HISTORY).write_text('{corrupt')

                    unrelated=dict(version=1,attempt=f'unrelated-{status}',status='ok',reason='')
                    sync_result._append_history(f.state,unrelated,8,'b'*64)
                    receipt.write_text(json.dumps(unrelated))
                    rows,failures=sync_result.embedded_history(unrelated)
                    self.assertEqual(rows[0]['kind'],'legacy')
                    self.assertEqual(failures[0]['attempt'],original['attempt'])
                    self.assertEqual(f.run_watchdog()['alerts']['sync-mismatch'][0],'CRIT')

                    recovery=dict(version=1,attempt=f'recovery-{status}',status='ok',reason='')
                    sync_result._append_history(f.state,recovery,7,'a'*64)
                    receipt.write_text(json.dumps(recovery))
                    self.assertEqual(sync_result.receipt_history(f.state)[1],[])
                    self.assertNotIn('sync-mismatch',f.run_watchdog()['alerts'])
                finally:
                    f.doCleanups()

    def test_historyless_legacy_failures_survive_unrelated_pr_and_clear_on_matching_recovery(self):
        from sup.tests.test_audit8_b3_watchdog import Watchdog
        for status in ('failed','deferred'):
            with self.subTest(status=status):
                f=Watchdog();f.setUp()
                try:
                    legacy=dict(status=status,attempt=f'legacy-{status}',reason='legacy failure',
                                pr='7',requested_revision='a'*64)
                    receipt=f.state/'sync-result.json'
                    receipt.write_text(json.dumps(legacy))
                    unrelated=dict(version=1,attempt=f'unrelated-{status}',status='ok',reason='')
                    sync_result._append_history(f.state,unrelated,8,'b'*64)
                    receipt.write_text(json.dumps(unrelated))
                    self.assertEqual(sync_result.embedded_history(unrelated)[1][0]['attempt'],legacy['attempt'])
                    self.assertEqual(f.run_watchdog()['alerts']['sync-mismatch'][0],'CRIT')

                    recovery=dict(version=1,attempt=f'recovery-{status}',status='ok',reason='')
                    sync_result._append_history(f.state,recovery,7,'a'*64)
                    receipt.write_text(json.dumps(recovery))
                    self.assertEqual(sync_result.receipt_history(f.state)[1],[])
                    self.assertNotIn('sync-mismatch',f.run_watchdog()['alerts'])
                finally:
                    f.doCleanups()

    def test_unscoped_historyless_legacy_failure_requires_full_periodic_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)
            legacy=dict(status='failed',attempt='legacy-periodic',reason='old periodic failure')
            (state/'sync-result.json').write_text(json.dumps(legacy))
            unrelated=dict(version=1,attempt='unrelated-pr',status='ok',reason='')
            sync_result._append_history(state,unrelated,7,'a'*64)
            self.assertEqual([r['attempt'] for r in sync_result.receipt_history(state)[1]],['legacy-periodic'])
            light=dict(version=1,attempt='periodic-light',status='ok',reason='')
            sync_result._append_history(state,light,None,None)
            self.assertEqual([r['attempt'] for r in sync_result.receipt_history(state)[1]],['legacy-periodic'])
            full=dict(version=1,attempt='periodic-full',status='ok',reason='',pr_revisions={},
                      converged=True,deferred_names=[],unresolved_prs=[],state_revision='b'*64)
            sync_result._append_history(state,full,None,None)
            self.assertEqual(sync_result.receipt_history(state)[1],[])

    def test_historyless_legacy_in_overflow_keeps_coverage_requirement_after_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)
            legacy=dict(status='failed',attempt='legacy-periodic',reason='unknown old failure')
            (state/'sync-result.json').write_text(json.dumps(legacy))
            latest=None
            for i in range(50):
                latest=dict(version=1,attempt=f'other-failure-{i}',status='failed',reason='phase failed')
                sync_result._append_history(state,latest,None,None)
            (state/'sync-result.json').write_text(json.dumps(latest))
            overflow=[row for row in sync_result.embedded_history(latest)[1] if row.get('kind')=='overflow']
            self.assertEqual(len(overflow),1)
            identity=next(item for item in overflow[0]['omitted_failures'] if item['attempt']=='legacy-periodic')
            self.assertEqual(identity['kind'],'legacy','overflow must retain the resolver classification')

            (state/sync_result.HISTORY).write_text('{corrupt')
            expected_quarantine=dict(version=1,attempt='held-periodic',status='expected-quarantine',reason='')
            sync_result._append_history(state,expected_quarantine,None,None)
            open_overflow=[row for row in sync_result.embedded_history(expected_quarantine)[1]
                           if row.get('kind')=='overflow']
            self.assertEqual(len(open_overflow),1)
            self.assertIn('legacy-periodic',{item['attempt'] for item in open_overflow[0]['omitted_failures']})

            full=dict(version=1,attempt='full-coverage',status='ok',reason='',pr_revisions={},
                      converged=True,deferred_names=[],unresolved_prs=[],state_revision='b'*64)
            sync_result._append_history(state,full,None,None)
            self.assertFalse(any(row.get('kind')=='overflow' for row in sync_result.receipt_history(state)[1]))

    def test_pr_scoped_legacy_in_overflow_requires_exact_pr_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)
            legacy=dict(status='failed',attempt='legacy-pr',reason='old exact failure',pr='7',
                        requested_revision='a'*64)
            (state/'sync-result.json').write_text(json.dumps(legacy))
            latest=None
            for i in range(50):
                latest=dict(version=1,attempt=f'other-failure-{i}',status='failed',reason='phase failed')
                sync_result._append_history(state,latest,None,None)
            (state/'sync-result.json').write_text(json.dumps(latest))
            (state/sync_result.HISTORY).write_text('{corrupt')

            periodic=dict(version=1,attempt='periodic',status='ok',reason='')
            sync_result._append_history(state,periodic,None,None)
            wrong=dict(version=1,attempt='wrong-pr',status='ok',reason='')
            sync_result._append_history(state,wrong,8,'a'*64)
            wrong_revision=dict(version=1,attempt='wrong-revision',status='ok',reason='')
            sync_result._append_history(state,wrong_revision,7,'b'*64)
            self.assertIn('legacy-pr',{item['attempt'] for row in sync_result.receipt_history(state)[1]
                                       if row.get('kind')=='overflow' for item in row['omitted_failures']})

            exact=dict(version=1,attempt='exact-pr',status='ok',reason='')
            sync_result._append_history(state,exact,7,'a'*64)
            self.assertNotIn('legacy-pr',{item['attempt'] for row in sync_result.receipt_history(state)[1]
                                          if row.get('kind')=='overflow' for item in row['omitted_failures']})

    def test_valid_empty_worker_history_falls_back_to_current_legacy_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)
            current=dict(status='failed',attempt='legacy-current',reason='failure without history')
            (state/'sync-result.json').write_text(json.dumps(current))
            (state/sync_result.HISTORY).write_text(json.dumps(dict(version=1,rows=[])))
            rows,unresolved=sync_result.receipt_history(state,current)
            self.assertEqual([row['attempt'] for row in rows],['legacy-current'])
            self.assertEqual([row['attempt'] for row in unresolved],['legacy-current'])

    def test_non_dict_omitted_failure_identity_is_value_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)
            value=chained([dict(attempt='overflow',kind='overflow',status='failed',pr=None,
                                requested_revision=None,omitted_failures=['not-an-identity'])])
            (state/sync_result.HISTORY).write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError,'omitted failure identity'):
                sync_result.receipt_history(state)

    def test_legacy_overflow_needs_full_periodic_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)
            legacy=chained([dict(attempt='old-overflow',kind='overflow',status='failed',pr=None,requested_revision=None)])
            (state/'sync-result.json').write_text(json.dumps(dict(history=legacy)))
            (state/sync_result.HISTORY).write_text('{corrupt')
            periodic=dict(version=1,attempt='periodic-light',status='ok',reason='')
            sync_result._append_history(state,periodic,None,None)
            self.assertTrue(any(row.get('kind')=='overflow' for row in sync_result.embedded_history(periodic)[1]))
            full=dict(version=1,attempt='periodic-full',status='ok',reason='',pr_revisions={},
                      converged=True,deferred_names=[],unresolved_prs=[],state_revision='b'*64)
            sync_result._append_history(state,full,None,None)
            self.assertFalse(any(row.get('kind')=='overflow' for row in sync_result.receipt_history(state)[1]))

    def test_oversized_identity_set_requires_full_coverage(self):
        failures=[dict(attempt=f'failed-{i}',status='failed',pr=str(i+1),requested_revision=None) for i in range(180)]
        embedded=sync_result._embedded_history(sync_result._seal(failures),failures)
        overflow=embedded['rows'][0]
        self.assertTrue(overflow['coverage_required'])
        self.assertEqual(overflow['omitted_failures'],[])
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)
            (state/'sync-result.json').write_text(json.dumps(dict(history=embedded)))
            (state/sync_result.HISTORY).write_text('{corrupt')
            light=dict(version=1,attempt='periodic-light',status='ok',reason='')
            sync_result._append_history(state,light,None,None)
            self.assertTrue(any(row.get('kind')=='overflow' for row in sync_result.embedded_history(light)[1]))
            full=dict(version=1,attempt='periodic-full',status='ok',reason='',pr_revisions={},
                      converged=True,deferred_names=[],unresolved_prs=[],state_revision='b'*64)
            sync_result._append_history(state,full,None,None)
            self.assertFalse(any(row.get('kind')=='overflow' for row in sync_result.receipt_history(state)[1]))

    def test_generic_success_does_not_resolve_exact_pr_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)
            failed=dict(version=1,attempt='failed-1',status='failed',pr='7',requested_revision='a'*64,reason='phase failed')
            sync_result._append_history(state,failed,7,'a'*64)
            success=dict(version=1,attempt='generic-2',status='ok')
            sync_result._append_history(state,success,None,None)
            _,unresolved=sync_result.receipt_history(state)
            self.assertEqual([row['attempt'] for row in unresolved],['failed-1'])

    def test_exact_success_resolves_only_matching_pr_and_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)
            failed=dict(version=1,attempt='failed-1',status='failed',pr='7',requested_revision='a'*64,reason='phase failed')
            sync_result._append_history(state,failed,7,'a'*64)
            success=dict(version=1,attempt='success-2',status='ok')
            sync_result._append_history(state,success,7,'b'*64)
            self.assertEqual(len(sync_result.receipt_history(state)[1]),1)
            success=dict(version=1,attempt='success-3',status='ok')
            sync_result._append_history(state,success,7,'a'*64)
            self.assertEqual(sync_result.receipt_history(state)[1],[])

    def test_corrupt_chain_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp);value=chained([dict(attempt='x',status='ok',reason='')])
            (state/sync_result.HISTORY).write_text(json.dumps(value))
            self.assertEqual(len(sync_result.receipt_history(state)[0]),1)
            value['rows'][0]['reason']='tampered'
            (state/sync_result.HISTORY).write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError,'digest'):
                sync_result.receipt_history(state)

    def test_watchdog_does_not_resurrect_old_output_after_verified_resolution(self):
        from sup.tests.test_audit8_b3_watchdog import Watchdog
        f=Watchdog();f.setUp()
        try:
            history=chained([dict(attempt='failed-1',status='failed',reason='old failure',pr=None,requested_revision=None),
                             dict(attempt='success-2',status='ok',reason='',pr=None,requested_revision=None,supersedes=['failed-1'])])
            result=dict(attempt='success-2',status='ok',observed=__import__('time').time(),code_generation='a'*64,
                        state_revision='b'*64,pr_revisions={},history=history)
            (f.state/'sync-result.json').write_text(json.dumps(result))
            commands=f.root/'commands';commands.mkdir()
            (commands/'ancient.out').write_text('SYNC-MISMATCH')
            alerts=f.run_watchdog()['alerts']
            self.assertNotIn('sync-mismatch',alerts)
        finally:f.doCleanups()

    def test_missing_history_is_observation_warning_not_recovery(self):
        from sup.tests.test_audit8_b3_watchdog import Watchdog
        f=Watchdog();f.setUp()
        try:
            (f.state/'sync-result.json').write_text(json.dumps(dict(version=1,status='ok',attempt='legacy')))
            alerts=f.run_watchdog()['alerts']
            self.assertIn('sync-observation',alerts)
            self.assertNotIn('sync-mismatch',alerts)
        finally:f.doCleanups()


if __name__=='__main__':unittest.main()
