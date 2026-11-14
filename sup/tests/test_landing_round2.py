"""Historical live attestations must not select or authorize candidate results."""
import json
import os
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch

from sup.tests import test_landing as fixture

land=fixture.land
SUP=fixture.SUP


class PrivateLanding(unittest.TestCase):
    setUp=fixture.Landing.setUp
    cleanup=fixture.Landing.cleanup
    git=fixture.Landing.git
    commit=fixture.Landing.commit


class PolicyTransition(PrivateLanding):
    def historical(self):
        policy=self.stage/'baloot-autopilot3/sup/tests/e2e/expected-failures.json'
        policy.parent.mkdir(parents=True);policy.write_text(json.dumps(land.BOOTSTRAP_EXPECTED))
        row=fixture.receipt(self.stage)
        for seam in row['e2e']['seams']:
            if seam['name'] in land.BOOTSTRAP_EXPECTED:
                seam.update(status='EXPECTED_FAIL',finding=land.BOOTSTRAP_EXPECTED[seam['name']])
        row['checks'][1]['report_sha256']=land.digest(land.encoded(row['e2e']))
        land.activate(self.stage,row,self.deployment,self.tree,self.base,self.base,sync_queue=self.sync)
        live=self.root/'live';live.symlink_to(self.deployment/'current/baloot-autopilot3')
        return live

    def test_old_active_receipt_uses_its_packaged_policy_and_candidate_cannot_restore_removed_seam(self):
        live=self.historical()
        active=land.verify_active(self.deployment,self.base,live)
        self.assertEqual(active,(self.deployment/'current').resolve())
        policy=self.tree/'sup/tests/e2e/expected-failures.json';policy.parent.mkdir(parents=True)
        policy.write_text(json.dumps({'writer-frozen-admission':'A6-03'}));self.commit()
        narrow=self.git('rev-parse','HEAD')
        self.assertEqual(land.expected_policy(self.tree,self.base),{'writer-frozen-admission':'A6-03'})
        with self.assertRaisesRegex(ValueError,'unauthorized EXPECTED_FAIL: legacy-queue-scope'):
            land.validate_report(json.loads((self.deployment/'receipts'/(active.name+'.json')).read_text())['e2e'],
                                 land.expected_policy(self.tree,self.base))
        policy.write_text(json.dumps(land.BOOTSTRAP_EXPECTED))
        with self.assertRaisesRegex(ValueError,'list grew'):
            land.expected_policy(self.tree,narrow)
        # Historical allowance cannot legitimize tampered active policy bytes.
        packaged=active/'baloot-autopilot3/sup/tests/e2e/expected-failures.json'
        packaged.chmod(0o644);packaged.write_text('{}')
        with self.assertRaisesRegex(ValueError,'uncommitted or unverified'):
            land.verify_active(self.deployment,self.base,live)

    def test_unbound_expected_failure_and_unreviewed_policy_refuse(self):
        for policy in ({'unknown':None},{'legacy-queue-scope':'wrong-finding'},[]):
            with self.subTest(policy=policy),self.assertRaisesRegex(ValueError,'unreviewed'):
                land.checked_policy(policy)
        row=fixture.report()
        row['seams'][0]['status']='EXPECTED_FAIL'
        with self.assertRaisesRegex(ValueError,'unauthorized EXPECTED_FAIL'):
            land.validate_report(row,{})

    def test_prequalification_refusal_retains_reason_and_phase(self):
        live=self.historical()
        (self.tree/'dirty').write_text('uncommitted')
        evidence=self.root/'evidence'
        rc=land.main([str(self.tree),'--dry-run','--deployment',str(self.deployment),
                      '--live',str(live),'--evidence',str(evidence)])
        self.assertEqual(rc,1)
        row=json.loads((evidence/'landing-status.json').read_text())
        self.assertEqual((row['status'],row['phase']),('refused','preflight'))
        self.assertIn('dirty',row['reason'])
        self.assertFalse((evidence/'selftest.log').exists())


class CandidateQualification(PrivateLanding):
    def gates(self,*,defect=False,foreign=False,selftest_rc=0):
        pilot=self.stage/'baloot-autopilot3';sup=pilot/'sup'
        for name in ('test-isolated.sh','test-network-filter.py','landed_entry.py'):
            shutil.copy2(SUP/name,sup/name)
        e2e=sup/'tests/e2e';e2e.mkdir(parents=True)
        shutil.copy2(SUP/'tests/e2e/run.sh',e2e/'run.sh')
        # Real fence and sandbox/runner; inert gate bodies distinguish candidate
        # bytes from live bytes without launching another entire nested selftest.
        (sup/'probe.py').write_text('from landed_entry import fence\nfence(__file__)\nprint("CANDIDATE-BYTES",flush=True)\n')
        (sup/'selftest.sh').write_text('''set -eu
if [ -z "${PILOT_TEST_ROOT:-}" ]; then
 exec bash "$PILOT_TREE/sup/test-isolated.sh" bash "$PILOT_TREE/sup/selftest.sh"
fi
python3 -B "$PILOT_TREE/sup/probe.py"
exit '''+str(selftest_rc)+'\n')
        row=fixture.report(self.stage)
        if defect:
            for seam in row['seams']:
                if seam['name']=='legacy-queue-scope':seam.update(status='EXPECTED_FAIL',finding='A6-01')
        if foreign:row['candidate']=str(self.root/'live')
        (e2e/'run.py').write_text('import json,os,runpy,sys\nfrom pathlib import Path\nsys.path.insert(0,str(Path(os.environ["PILOT_TREE"])/"sup"))\n'
            'runpy.run_path(str(Path(os.environ["PILOT_TREE"])/"sup/probe.py"))\n'
            'Path(os.environ["PILOT_TEST_ROOT"],"e2e-report.json").write_text('+repr(json.dumps(row))+')\n')
        live=self.root/'live';(live/'sup').mkdir(parents=True)
        (live/'sup/probe.py').write_text('raise SystemExit("LIVE-BYTES")\n')
        return live

    def qualify(self):
        # Companion validation is independent of the runner-selection regression;
        # production sandbox, fence, E2E shell and subprocess execution are real.
        evidence=self.root/'evidence'
        with patch.object(land,'check_companions'),patch.dict(os.environ,{
            'PILOT_TREE':str(self.root/'live'),'PILOT_TEST_ROOT':str(self.root/'live'),
            'PYTHONPATH':str(self.root/'live/sup'),'PYTHONHOME':'/missing-python-home'}):
            return land.qualify(self.stage,evidence,{'writer-frozen-admission':'A6-03'},source_root=self.tree,trusted_base=self.base)

    def test_real_gate_boundary_executes_candidate_even_with_live_environment(self):
        self.gates()
        row=self.qualify()
        self.assertEqual([r['rc'] for r in row['checks']],[0,0])
        for name in ('selftest','e2e'):
            text=(self.root/'evidence'/(name+'.log')).read_text()
            self.assertIn('CANDIDATE-BYTES',text);self.assertNotIn('LIVE-BYTES',text)
        self.assertEqual(len(list((self.root/'evidence/private/runs').iterdir())),2)

    def test_candidate_defect_refuses_and_retains_both_logs_and_full_report(self):
        self.gates(defect=True)
        with self.assertRaisesRegex(ValueError,'unauthorized EXPECTED_FAIL: legacy-queue-scope'):self.qualify()
        evidence=self.root/'evidence'
        self.assertEqual([r['rc'] for r in json.loads((evidence/'checks.json').read_text())],[0,0])
        self.assertIn('EXPECTED_FAIL',(evidence/'private/e2e-report.json').read_text())
        for name in ('selftest','e2e'):self.assertIn('CANDIDATE-BYTES',(evidence/(name+'.log')).read_text())
        self.assertEqual(len(list((evidence/'private/runs').iterdir())),2)

    def test_foreign_fresh_report_refuses(self):
        self.gates(foreign=True)
        with self.assertRaisesRegex(ValueError,'candidate differs'):self.qualify()
        self.assertTrue((self.root/'evidence/private/e2e-report.json').is_file())

    def test_failed_selftest_retains_private_log_and_check_rc(self):
        self.gates(selftest_rc=37)
        with self.assertRaisesRegex(ValueError,'selftest failed rc=37'):self.qualify()
        evidence=self.root/'evidence'
        self.assertEqual(json.loads((evidence/'checks.json').read_text())[0]['rc'],37)
        self.assertIn('CANDIDATE-BYTES',(evidence/'selftest.log').read_text())
        self.assertEqual(len(list((evidence/'private/runs').iterdir())),1)
