"""Real post-create writer accounting, without paid writers or fabricated authority."""
import hashlib
import json
import shlex
import unittest
from sup.tests import initial_writer_fixture as f
from sup.tests import initial_disposition_fixture as disposition
from sup.tests import repair_creation_fixture as creation
from sup.tests import repair_credit_fixture as credit


class InitialWriterAccounting(unittest.TestCase):
    def setUp(self):self.case=f.install(self)

    def attempt(self):
        row=f.ledger(self.case)
        self.assertEqual(row['rounds']['baseline'],0)
        self.assertEqual(len(row['rounds']['attempts']),1)
        self.assertEqual(row['rounds']['credits'],[])
        self.assertEqual((self.case.state/'fixcount-7').read_text(),'1\n')
        self.assertEqual(len([r for r in creation.calls(self.case.root) if r[:2]==['pr','create']]),1)
        return row['rounds']['attempts'][0]

    def completion_before_release(self,status):
        c=self.case;attempt=self.attempt()
        self.assertEqual(attempt['completion']['status'],status)
        self.assertEqual(attempt['completion']['head'],c.git('rev-parse','HEAD'))
        claim_identity=json.loads((c.run/'completion-identity.json').read_text())
        self.assertEqual(claim_identity,attempt['reservation']['lease']['identity'])
        self.assertEqual((c.run/'completion-generation').read_text().strip(),attempt['reservation']['lease']['generation'])
        before=json.loads((c.run/'before-complete.json').read_text())
        after=json.loads((c.run/'after-complete.json').read_text())
        self.assertIsNone(before['rounds']['attempts'][0]['completion'])
        self.assertEqual(after['rounds']['attempts'][0],attempt)
        self.assertFalse((c.state/'claimlock-7').exists())
        self.assertFalse((c.state/'publication-7.json').exists())
        return attempt

    def test_actual_selfcheck_writer_charged_then_strict_unpublished_body_fence_holds(self):
        c=self.case;guidance=b'exact postcreate guidance\r\n'
        (c.state/'guidance-7.md').write_bytes(guidance)
        result=f.publish(c)
        self.assertNotEqual(result.returncode,0,result.stderr)
        self.assertNotEqual(c.row()['status'],'bound')
        self.assertIn('publication head superseded',result.stderr)
        attempt=self.completion_before_release('completed')
        self.assertEqual([s['flow'] for s in attempt['steps']],['prep-fix'])
        raw=(c.run/'writer-stdin').read_bytes()
        self.assertIn(guidance,raw)
        self.assertEqual(attempt['reservation']['guidance_sha256'],hashlib.sha256(guidance).hexdigest())
        self.assertEqual(attempt['steps'][0]['prompt_sha256'],hashlib.sha256(raw).hexdigest())
        launched=json.loads((c.run/'at-launch.json').read_text())
        self.assertIsNone(launched['attempt']['completion'])
        self.assertEqual(launched['generation'],attempt['reservation']['lease']['generation'])
        provider=json.loads((c.root/'provider-pr.json').read_text())
        self.assertNotEqual(provider['head']['sha'],c.git('rev-parse','HEAD'))
        self.assertEqual(provider['head']['sha'],c.git('rev-parse','origin/codex/s1'))
        self.assertEqual(provider['body'],(c.run/'remote-body').read_text())
        mutations=[r['args'] for r in disposition.calls(c) if r['args'][:2]==['pr','edit']]
        self.assertFalse(any('--body-file' in args or disposition.adds_label(args,'autopilot:prepared') for args in mutations))
        self.assertTrue(any('autopilot:needs-fix' in args for args in mutations))
        self.assertEqual((c.run/'private-writer-calls').read_text(),'prep-fix\n')
        self.assertEqual((c.run/'outer-accounting-context').read_text(),
            'caller-token|outer-attempt|999|17|outer-uncertain|outer-guidance|outer-capture|outer-repo|unset\n')

    def test_metadata_only_handoff_has_no_reservation_or_completion(self):
        c=self.case;result=f.publish(c,'metadata')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(f.ledger(c)['rounds']['attempts'],[])
        self.assertFalse((c.run/'before-complete.json').exists())
        self.assertFalse((c.run/'private-writer-calls').exists())
        self.assertFalse((c.state/'claimlock-7').exists())

    def test_genuine_review_block_on_exact_published_head_keeps_needs_fix_handoff(self):
        c=self.case;result=f.publish(c,'block')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(c.row()['status'],'bound')
        self.assertEqual(f.ledger(c)['rounds']['attempts'],[])
        self.assertFalse((c.run/'private-writer-calls').exists())
        rows=disposition.calls(c)
        self.assertTrue(any('autopilot:needs-fix' in row['args'] for row in rows))
        self.assertFalse(any(disposition.adds_label(row['args'],'autopilot:prepared') for row in rows))
        self.assertEqual(json.loads((c.root/'provider-pr.json').read_text())['head']['sha'],c.git('rev-parse','HEAD'))
        self.assertFalse((c.state/'claimlock-7').exists())

    def test_review_and_library_phase_are_not_repair_writer_rounds(self):
        for mode in ('library','review'):
            with self.subTest(mode=mode):
                c=f.install(self);result=f.publish(c,mode)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual(f.ledger(c)['rounds']['attempts'],[])
                self.assertEqual((c.run/'private-writer-calls').read_text(),'prep-'+mode+'\n')
                self.assertFalse((c.run/'before-complete.json').exists())
                self.assertFalse((c.state/'claimlock-7').exists())

    def test_precreate_actual_writer_remains_outside_pr_repair_accounting(self):
        c=self.case;c.env.update(WRITER_CASE='writer',WRITER_PRECREATE='1')
        script='W='+shlex.quote(str(c.run))+r'''
fixpr="";adopt="";CLAIM_GENERATION="";MODEL=unused
printf 'initial task implementation\n' > "$W/prompt"
ISOLATION_FLOW=prep-implementation codex_run "$W/repo" "$W/prompt" "$W/output"
'''
        result=c.shell(script)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual((c.run/'private-writer-calls').read_text(),'prep-implementation\n')
        self.assertFalse((c.state/'pr-lifecycle-7.json').exists())
        self.assertFalse((c.state/'claimlock-7').exists())
        self.assertFalse((c.run/'at-launch.json').exists())

    def test_codex_exit_with_known_failed_receipt_completes_before_exact_release(self):
        c=self.case;result=f.publish(c,'failed',exit_trap=True)
        self.assertEqual(result.returncode,0,result.stderr) # historical codex_run incident exit code
        self.assertIn('model-incomplete-rc-7',(c.run/'writer-incidents').read_text())
        self.completion_before_release('completed')
        self.assertFalse((c.run/'outer-accounting-context').exists())
        self.assertNotEqual(c.row()['status'],'bound')
        self.assertFalse(any(disposition.adds_label(r['args'],'autopilot:prepared') for r in disposition.calls(c)))

    def test_codex_timeout_exit_retains_charged_interrupted_effect(self):
        c=self.case;result=f.publish(c,'unknown',exit_trap=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('model-incomplete-rc-124',(c.run/'writer-incidents').read_text())
        attempt=self.completion_before_release('interrupted')
        before=f.ledger(c)['rounds'];credit.install(c.root)
        proof,sha=credit.credit_proof(c.root,[attempt['id']])
        denied=credit.credit(c.root,proof,sha)
        self.assertNotEqual(denied.returncode,0,denied.stdout+denied.stderr)
        self.assertIn('unresolved repair attempt cannot be credited',denied.stderr)
        self.assertEqual(f.ledger(c)['rounds'],before)
        self.assertFalse((c.run/'outer-accounting-context').exists())
        self.assertFalse((c.run/'private-writer-evidence/receipt.json').exists())

    def test_sigkill_after_real_step_leaves_unknown_charge_and_original_stale_claim(self):
        c=self.case;result=f.publish(c,'killed',exit_trap=True)
        self.assertEqual(result.returncode,-9,result.stderr)
        attempt=self.attempt();self.assertIsNone(attempt['completion'])
        self.assertEqual(len(attempt['steps']),1)
        claim=c.state/'claimlock-7'
        self.assertEqual((claim/'generation').read_text().strip(),attempt['reservation']['lease']['generation'])
        self.assertEqual(json.loads((claim/'identity.json').read_text()),attempt['reservation']['lease']['identity'])
        self.assertFalse((c.run/'before-complete.json').exists())
        self.assertFalse((c.run/'outer-accounting-context').exists())

    def test_completion_rpc_refusal_does_not_erase_charge_or_claim_success(self):
        c=self.case;result=f.publish(c,'completion-denied')
        self.assertNotEqual(result.returncode,0,result.stderr)
        self.assertIn('stale central repair lease',result.stderr)
        self.assertIn('completion unresolved',result.stderr)
        self.assertIsNone(self.attempt()['completion'])
        self.assertFalse((c.state/'claimlock-7').exists())
        self.assertFalse((c.run/'after-complete.json').exists())
        self.assertNotEqual(c.row()['status'],'bound')

    def test_late_guidance_change_refuses_before_writer_without_consuming_round(self):
        c=self.case;(c.state/'guidance-7.md').write_text('old delivered guidance\n')
        result=f.publish(c,'guidance-changed',exit_trap=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('delivered supervisor guidance differs',result.stderr)
        self.assertEqual(f.ledger(c)['rounds']['attempts'],[])
        self.assertFalse((c.run/'private-writer-calls').exists())
        self.assertFalse((c.run/'before-complete.json').exists())
        self.assertFalse((c.state/'claimlock-7').exists())

    def test_existing_step_replay_cannot_launch_private_writer_twice(self):
        c=self.case
        c.functions+=r'''
prereview(){
 printf 'same writer prompt\n' > "$W/replay-prompt"
 ISOLATION_FLOW=prep-fix codex_run "$W/repo" "$W/replay-prompt" "$W/replay-output"
 REPAIR_STEP=0
 ISOLATION_FLOW=prep-fix codex_run "$W/repo" "$W/replay-prompt" "$W/replay-output"
 echo forbidden-second-launch-return > "$W/replay-returned"
}
'''
        result=f.publish(c,'replay',exit_trap=True)
        self.assertEqual(result.returncode,0,result.stderr)
        attempt=self.completion_before_release('completed')
        self.assertEqual(len(attempt['steps']),1)
        self.assertEqual((c.run/'private-writer-calls').read_text(),'prep-fix\n')
        self.assertIn('repair-accounting-before-writer',(c.run/'writer-incidents').read_text())
        self.assertFalse((c.run/'replay-returned').exists())
