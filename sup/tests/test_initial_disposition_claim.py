"""Actual offline create/release/reacquire/checkpoint and prepared handoff paths."""
import json
import shutil
import shlex
import unittest
from pathlib import Path
from sup.tests import initial_disposition_fixture as f
from sup.tests import repair_creation_fixture as creation
from sup.tests import repair_credit_fixture as credit
from sup.tests.test_polish3_b1_prep import function


class InitialDisposition(unittest.TestCase):
    def setUp(self):self.case=f.install(self)

    def ledger(self):return json.loads((self.case.state/'pr-lifecycle-7.json').read_text())

    def unchanged_accounting(self):
        c=self.case;row=self.ledger()
        prior=json.loads((c.run/'pre-disposition-lifecycle.json').read_bytes())
        self.assertEqual(row['rounds'],prior['rounds'])
        self.assertEqual((row['rounds']['baseline'],row['rounds']['attempts']),(0,[]))
        receipt=next((c.state/'pr-creations').glob('*.json'))
        self.assertEqual(receipt.read_bytes(),(c.run/'pre-disposition-creation.json').read_bytes())
        self.assertEqual(len([x for x in creation.calls(c.root) if x[:2]==['pr','create']]),1)
        self.assertTrue((c.run/'bootstrap-released').exists())
        self.assertEqual((c.run/'restored-context').read_text(),'caller-token|||unset\n')
        self.assertNotIn('codex',(c.run/'executors').read_text().splitlines())

    def test_real_create_releases_bootstrap_then_real_prepared_publication_owns_new_lease(self):
        c=self.case;result=f.publish(c)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(c.row()['status'],'bound')
        self.assertEqual((c.run/'review-adapter').read_text(),'reviewed\n')
        rows=f.calls(c);mutations=[r for r in rows if r['args'][:2] in (['pr','edit'],['pr','comment'])]
        self.assertEqual(len(mutations),2)
        self.assertIn('autopilot:prepared',mutations[0]['args'])
        self.assertEqual(mutations[1]['args'][-2:],['--body','@codex review'])
        for row in mutations:
            self.assertTrue(row['publication_exists'])
            self.assertTrue(row['lifecycle_locked'])
            self.assertTrue(row['publication_identity_live'])
            self.assertEqual(row['generation'],(c.run/'handoff-generation').read_text().strip())
            self.assertEqual(row['protocol']['lease']['generation'],row['generation'])
            self.assertEqual(row['protocol']['lease']['identity']['pid'],row['identity']['pid'])
        original=json.loads((c.run/'pre-disposition-lifecycle.json').read_bytes())
        self.assertNotEqual(mutations[0]['generation'],original['rounds']['adoption']['lease']['generation'])
        self.assertFalse((c.state/'claimlock-7').exists())
        self.assertFalse((c.state/'publication-7.json').exists())
        self.unchanged_accounting()

    def test_library_admission_before_scoped_context_keeps_real_prepared_handoff(self):
        c=self.case;c.admission_job();result=f.publish(c)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        body=(c.run/'comment').read_text()
        self.assertIn('- ordering: PROVEN:',body)
        self.assertIn(c.values['LA_ARCH'],body)
        self.assertEqual((c.run/'comment-posts').read_text().splitlines(),['post'])
        self.assertTrue(any('autopilot:prepared' in row['args'] for row in f.calls(c)))
        self.assertFalse((c.state/'claimlock-7').exists())
        self.unchanged_accounting()

    def test_late_size_checkpoint_is_real_zero_round_disposition_not_prepared(self):
        c=self.case;result=f.publish(c,'size')
        self.assertNotEqual(result.returncode,0) # retained job is pending, not prepared
        self.assertIn('(rc=0)',c.row()['last_error'])
        row=self.ledger();checkpoint=next(x for x in row['checkpoints'] if x['id']==row['checkpoint'])
        self.assertTrue(row['stopped']);self.assertEqual(checkpoint['count'],0)
        self.assertEqual(checkpoint['source']['kind'],'size')
        self.assertEqual((c.state/'ESCALATE-7').read_text(),checkpoint['marker'])
        self.assertTrue(any('autopilot:escalated' in x['args'] for x in f.calls(c)))
        self.assertFalse(any(f.adds_label(x['args'],'autopilot:prepared') for x in f.calls(c)))
        self.assertFalse((c.run/'review-adapter').exists())
        self.assertFalse((c.state/'claimlock-7').exists())
        self.unchanged_accounting()

    def test_first_gate_failure_still_never_creates_or_claims_pr(self):
        c=self.case;c.env['DISPOSITION_FAULT']='normal';result=c.publish(fault='gate')
        self.assertNotEqual(result.returncode,0)
        self.assertFalse((c.run/'bootstrap-released').exists())
        self.assertFalse((c.state/'claimlock-7').exists())
        self.assertFalse((c.state/'pr-lifecycle-7.json').exists())
        self.assertEqual(creation.calls(c.root),[])
        self.assertEqual(f.calls(c),[])
        self.assertIn('gate',c.row()['last_error'])

    def test_foreign_live_claim_is_not_reused_or_released_and_no_handoff_occurs(self):
        c=self.case;result=f.publish(c,'busy')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('(rc=1)',c.row()['last_error'])
        actual={p.name:p.read_bytes() for p in (c.state/'claimlock-7').iterdir()}
        before={p.name:p.read_bytes() for p in (c.run/'foreign-claim').iterdir()}
        self.assertEqual(actual,before)
        self.assertEqual(f.calls(c),[])
        self.assertFalse((c.run/'review-adapter').exists())
        self.unchanged_accounting()

    def test_wrong_generation_checkpoint_is_rejected_and_scoped_claim_released(self):
        c=self.case;result=f.publish(c,'generation')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('(rc=1)',c.row()['last_error'])
        self.assertIn('stale central repair lease',result.stderr)
        self.assertFalse((c.state/'ESCALATE-7').exists())
        self.assertFalse(self.ledger().get('checkpoints'))
        self.assertEqual(f.calls(c),[])
        self.assertFalse((c.state/'claimlock-7').exists())
        self.unchanged_accounting()

    def test_failed_escalation_label_preserves_checkpoint_and_propagates_failure(self):
        c=self.case;result=f.publish(c,'label')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('(rc=1)',c.row()['last_error'])
        self.assertTrue(self.ledger()['stopped'])
        self.assertTrue((c.state/'ESCALATE-7').exists())
        self.assertTrue(any('autopilot:escalated' in x['args'] for x in f.calls(c)))
        self.assertNotIn('escalated for a split',result.stderr)
        self.assertFalse((c.state/'claimlock-7').exists())
        self.unchanged_accounting()

    def test_uncertain_release_does_not_report_success_or_erase_recoverable_claim(self):
        c=self.case;result=f.publish(c,'release')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('(rc=1)',c.row()['last_error'])
        self.assertEqual(c.row()['status'],'pending')
        self.assertTrue((c.run/'release-uncertain').exists())
        self.assertEqual((c.state/'claimlock-7/generation').read_bytes(),(c.run/'handoff-generation').read_bytes())
        self.assertEqual((c.state/'claimlock-7/identity.json').read_bytes(),(c.run/'handoff-identity.json').read_bytes())
        self.assertTrue(any('autopilot:prepared' in x['args'] for x in f.calls(c)))
        self.unchanged_accounting()

    def test_raw_checkpoint_without_claim_fails_before_marker_or_label(self):
        c=self.case;result=f.publish(c);self.assertEqual(result.returncode,0,result.stderr)
        before=(c.state/'pr-lifecycle-7.json').read_bytes();calls=f.calls(c)
        script='W='+shlex.quote(str(c.run))+r'''
export DISPOSITION_STAGE=1
CLAIM_GENERATION=""
printf '### FAILED: pr-size\nfixture size limit\n' > "$W/gate.log"
gate_failed 7
'''
        result=c.shell(script)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('claim',result.stderr.lower())
        self.assertFalse((c.state/'ESCALATE-7').exists())
        self.assertEqual((c.state/'pr-lifecycle-7.json').read_bytes(),before)
        self.assertEqual(f.calls(c),calls)

    def test_ordinary_repair_checkpoint_retains_existing_lease_without_reacquisition(self):
        c=self.case;result=f.publish(c);self.assertEqual(result.returncode,0,result.stderr)
        script='W='+shlex.quote(str(c.run))+r'''
export DISPOSITION_STAGE=1
claim_pr 7 || exit 90
fixpr=7; adopt=""
printf '%s\n' "$CLAIM_GENERATION" > "$W/ordinary-generation"
printf '### FAILED: pr-size\nfixture size limit\n' > "$W/gate.log"
gate_failed 7 || exit 91
cmp "$S/claimlock-7/generation" "$W/ordinary-generation" || exit 92
command bash "$D/sup/claim.sh" release 7 khalidWorks $$ "$CLAIM_GENERATION"
'''
        result=c.shell(script)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertTrue(self.ledger()['stopped'])
        self.assertFalse((c.state/'claimlock-7').exists())
        self.assertEqual(self.ledger()['rounds']['attempts'],[])

    def test_existing_reviewed_adoption_does_not_leave_a_fixture_claim_to_reuse(self):
        c=self.case;c.adopt_existing()
        self.assertFalse((c.state/'claimlock-7').exists())
        (c.run/'created').touch();(c.run/'remote-body').write_text('(S1) retained remote prose')
        # This fixture's adopted-existing route has no create receipt and uses
        # its original model adapter; the production disposition still claims.
        c.functions=c.functions.split('\n'+f.SHELL,1)[0]
        c.functions+='\n'+function('release_pr')+'\n'
        c.prelude=c.prelude.replace('fixture_initial_gh(){','gh(){').replace('fixture_initial_python(){','python3(){')
        result=c.publish()
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(c.row()['status'],'bound')
        self.assertFalse((c.state/'claimlock-7').exists())
        self.assertEqual(self.ledger()['rounds']['attempts'],[])

    def test_remote_size_projection_uses_central_lease_and_never_local_grant(self):
        c=self.case;result=f.publish(c);self.assertEqual(result.returncode,0,result.stderr)
        credit.install(c.root);worker=c.root/'worker-state';worker.mkdir()
        source=Path(__file__).resolve().parents[2]/'sup'
        (c.root/'sup'/'claim_snapshot.py').symlink_to(source/'claim_snapshot.py')
        (c.root/'sup'/'decision_inventory.py').symlink_to(source/'decision_inventory.py')
        shutil.copytree(source/'claim_outcomes',c.root/'sup'/'claim_outcomes')
        ssh=c.root/'fixture-ssh';ssh.write_text('#!/bin/sh\nexport BALOOT_STATE="$KW_S"\nexec bash -c "$1"\n');ssh.chmod(0o755)
        c.env.update(KW_S=str(c.state),KW_SSH=str(ssh),DISPOSITION_FAULT='size')
        script='W='+shlex.quote(str(c.run))+'\nS='+shlex.quote(str(worker))+r'''
export DISPOSITION_STAGE=1 BALOOT_HOST=sknana
CLAIM_GENERATION=caller-token; fixpr=""; adopt=""
printf '### FAILED: pr-size\nfixture size limit\n' > "$W/gate.log"
initial_pr_disposition 7 1
rc=$?
printf '%s\n' "$CLAIM_GENERATION|${_initial_disposition_pr-unset}" > "$W/remote-restored"
exit "$rc"
'''
        result=c.shell(script)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual((worker/'ESCALATE-7').read_bytes(),(c.state/'ESCALATE-7').read_bytes())
        self.assertEqual((c.run/'remote-restored').read_text(),'caller-token|unset\n')
        last=[x for x in f.calls(c) if 'autopilot:escalated' in x['args']][-1]
        self.assertEqual(last['protocol']['lease']['host'],'sknana')
        self.assertEqual(last['protocol']['lease']['identity']['pid'],last['identity']['pid'])
        self.assertEqual(last['protocol']['lease']['identity']['boot'],last['identity']['boot'])
        self.assertEqual(last['protocol']['lease']['identity']['created'],last['identity']['created'])
        self.assertEqual(self.ledger()['rounds']['attempts'],[])
        self.assertFalse((c.state/'claimlock-7').exists())
        self.assertFalse((worker/'claimlock-7').exists())
        self.assertFalse((worker/'pr-lifecycle-7.json').exists())

    def test_stopped_checkpoint_cannot_be_reclaimed_without_owner_disposition(self):
        c=self.case;first=f.publish(c,'size')
        self.assertNotEqual(first.returncode,0)
        before=(c.state/'pr-lifecycle-7.json').read_bytes()
        marker=(c.state/'ESCALATE-7').read_bytes();calls=f.calls(c)
        script='W='+shlex.quote(str(c.run))+r'''
export DISPOSITION_STAGE=1
CLAIM_GENERATION=caller-token
initial_pr_disposition 7 1
rc=$?
printf '%s\n' "$CLAIM_GENERATION" > "$W/stopped-restored"
exit "$rc"
'''
        result=c.shell(script)
        self.assertNotEqual(result.returncode,0)
        self.assertEqual((c.state/'pr-lifecycle-7.json').read_bytes(),before)
        self.assertEqual((c.state/'ESCALATE-7').read_bytes(),marker)
        self.assertEqual(f.calls(c),calls)
        self.assertEqual((c.run/'stopped-restored').read_text(),'caller-token\n')
        self.assertFalse((c.state/'claimlock-7').exists())

    def test_failed_required_prepared_label_does_not_request_review_or_complete_job(self):
        c=self.case;result=f.publish(c,'prepared-label')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('(rc=1)',c.row()['last_error'])
        self.assertEqual(c.row()['status'],'pending')
        attempts=[x for x in f.calls(c) if x['args'][:2]==['pr','edit']]
        self.assertEqual(len(attempts),1)
        self.assertIn('autopilot:prepared',attempts[0]['args'])
        self.assertTrue(attempts[0]['publication_exists'])
        self.assertTrue(attempts[0]['lifecycle_locked'])
        self.assertTrue(attempts[0]['publication_identity_live'])
        self.assertFalse(any(x['args'][:2]==['pr','comment'] for x in f.calls(c)))
        self.assertFalse(list(c.state.glob('botreq-*')))
        self.assertFalse((c.state/'claimlock-7').exists())
        self.assertFalse((c.state/'publication-7.json').exists())
        self.unchanged_accounting()

    def test_generation_change_after_head_fence_is_refused_by_actual_prepared_publisher(self):
        c=self.case;result=f.publish(c,'prepared-generation')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('stale central repair lease',result.stderr)
        self.assertIn('(rc=1)',c.row()['last_error'])
        self.assertEqual(c.row()['status'],'pending')
        self.assertTrue(any(x['args'][:2]==['pr','view'] for x in f.calls(c)))
        self.assertFalse(any(x['args'][:2] in (['pr','edit'],['pr','comment']) for x in f.calls(c)))
        self.assertEqual((c.state/'claimlock-7/generation').read_text(),'f'*32+'\n')
        self.assertNotEqual((c.run/'handoff-generation').read_text(),'f'*32+'\n')
        self.assertFalse((c.state/'publication-7.json').exists())
        self.unchanged_accounting()
