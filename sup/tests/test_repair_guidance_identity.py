"""Hosted actual guidance capture and central two-host consumption identity."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import unittest
from sup.tests.repair_round_fixture import RoundFixture, load, rounds

SUP=Path(__file__).resolve().parents[1]


class Guidance(RoundFixture,unittest.TestCase):
    def capture(self, *, update=None, changed_capture=False):
        work=self.state/'work';work.mkdir(exist_ok=True)
        active=self.state/'guidance-7.md';active.write_bytes(b'old exact guidance\r\n')
        script='source '+shlex.quote(str(SUP/'prep/guidance.sh'))+'\n'
        script+='source '+shlex.quote(str(SUP/'prep/claims.sh'))+'\n'
        script+='standing_guidance 7 "$W/delivered.md" || exit 1\n'
        if update is not None:script+='printf %s '+shlex.quote(update)+' > "$S/guidance-7.md"\n'
        if changed_capture:script+='printf forged > "$REPAIR_GUIDANCE_CAPTURE"\n'
        script+='printf prompt > "$W/input"\nrepair_guidance_append "$W/input" || exit 2\n'
        script+='printf "%s\\n" "$REPAIR_GUIDANCE_SHA" > "$W/digest"\n'
        result=subprocess.run(['bash','-c',script],env=dict(os.environ,D=str(SUP.parent),S=str(self.state),W=str(work),fixpr='7',ISOLATION_FLOW='prep-fix'),capture_output=True,text=True)
        return result,work

    def test_late_central_update_is_not_marked_consumed_by_stale_worker_snapshot(self):
        self.adopt();self.claim('sknana',240)
        result,work=self.capture(update='new guidance that has not reached worker')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn(b'old exact guidance\r\n',(work/'input').read_bytes())
        self.assertNotIn(b'new guidance',(work/'input').read_bytes())
        delivered=(work/'digest').read_text().strip()
        self.assertEqual(delivered,hashlib.sha256(b'old exact guidance\r\n').hexdigest())
        with self.assertRaisesRegex(ValueError,'delivered supervisor guidance'):
            self.rpc('round-reserve',head='a'*40,inputs_sha256=hashlib.sha256((work/'input').read_bytes()).hexdigest(),guidance_sha256=delivered)
        self.assertEqual(self.charged(),0)
        self.assertTrue(rounds.guidance_pending(self.state,7,load(self.state,7)))

    def test_exact_delivered_capture_consumes_content_independent_of_mtime(self):
        self.adopt();result,work=self.capture();self.assertEqual(result.returncode,0,result.stderr)
        delivered=(work/'digest').read_text().strip();path=self.state/'guidance-7.md'
        os.utime(path,(1,1))
        row=self.rpc('round-reserve',head='a'*40,inputs_sha256=hashlib.sha256((work/'input').read_bytes()).hexdigest(),guidance_sha256=delivered)
        attempt=row['round_receipt']['attempt']
        self.assertTrue(self.rpc('round-step',attempt=attempt,ordinal=1,head='a'*40,prompt_sha256='b'*64,flow='prep-fix',guidance_sha256=delivered)['round_receipt']['launch'])
        os.utime(path,(2000000000,2000000000))
        self.assertFalse(rounds.guidance_pending(self.state,7,load(self.state,7)))
        self.assertEqual(self.charged(),1)
        path.write_text('changed after reservation')
        with self.assertRaisesRegex(ValueError,'changed after repair reservation'):
            self.rpc('round-step',attempt=attempt,ordinal=2,head='a'*40,prompt_sha256='c'*64,flow='prep-fix',guidance_sha256=delivered)
        self.assertEqual(len(load(self.state,7)['rounds']['attempts'][0]['steps']),1)
        self.assertEqual(self.charged(),1)
        self.assertTrue(rounds.guidance_pending(self.state,7,load(self.state,7)))

    def test_capture_substitution_is_rejected_before_prompt_delivery(self):
        result,work=self.capture(changed_capture=True)
        self.assertEqual(result.returncode,2)
        self.assertIn('captured delivered guidance changed',result.stderr)
        self.assertEqual((work/'input').read_bytes(),b'prompt')

    def test_worker_projection_does_not_recreate_authorized_or_replace_foreign_incident(self):
        work=self.state/'work';work.mkdir()
        stub=self.state/'nochange_preflight.py';stub.write_text("print('a'*64)\n")
        tools=self.state/'tools/sup';tools.mkdir(parents=True);(tools/'nochange_preflight.py').write_bytes(stub.read_bytes())
        receipt=dict(stopped=False,round_receipt=dict(outcome='same-authorized-checkpoint',checkpoint=dict(marker='old marker\n')))
        script='source '+shlex.quote(str(SUP/'prep/claims.sh'))+'\n'
        script+='repair_rpc(){ printf %s "$RECEIPT"; }\n_evidence_head='+('a'*40)+'\nrepair_checkpoint 7 round-limit unused\n'
        env=dict(os.environ,D=str(tools.parent),S=str(self.state),W=str(work),BALOOT_HOST='sknana',RECEIPT=json.dumps(receipt))
        first=subprocess.run(['bash','-c',script],env=env,capture_output=True,text=True)
        self.assertEqual(first.returncode,0,first.stderr)
        marker=self.state/'ESCALATE-7';self.assertFalse(marker.exists())
        marker.write_bytes(b'foreign new incident\n')
        second=subprocess.run(['bash','-c',script],env=env,capture_output=True,text=True)
        self.assertEqual(second.returncode,0,second.stderr)
        self.assertEqual(marker.read_bytes(),b'foreign new incident\n')

    def test_actual_writer_stdin_keeps_sealed_inode_when_rpc_replaces_old_pathname(self):
        import re
        self.adopt();work=self.state/'work';work.mkdir()
        (work/'repo').mkdir();(work/'prompt').write_text('actual writer prompt\n')
        (self.state/'guidance-7.md').write_text('exact guidance delivered\n')
        source=(SUP/'prep/writer-admission.sh').read_text()
        codex=re.search(r'^codex_run\(\) \{.*?^\}',source,re.M|re.S)[0]
        script='source '+shlex.quote(str(SUP/'prep/claims.sh'))+'\nsource '+shlex.quote(str(SUP/'prep/guidance.sh'))+'\n'+codex+'\n'
        script+='''
writer_admission_before(){ :; }; writer_admission_after(){ :; }
git(){ printf '%s\n' AHEAD; }
log(){ :; }; task_incident(){ echo incident >&2; }
repair_rpc(){
  local result rc
  result=$(python3 - "$D/sup" "$S" "$FIXTURE_LEASE" "$@" <<'PYACTUALRPC'
import json,sys
sys.path.insert(0,sys.argv[1])
from pr_lifecycle import transact
op=sys.argv[4];pr=int(sys.argv[5]);payload=dict(part.split('=',1) for part in sys.argv[6:])
if 'ordinal' in payload:payload['ordinal']=int(payload['ordinal'])
print(json.dumps(transact(sys.argv[2],pr,op,lease=json.loads(sys.argv[3]),signature=json.dumps(payload).encode().hex())))
PYACTUALRPC
);rc=$?
  if [ "$1" = round-step ]; then printf 'replaced after the central reservation\n' > "$_input"; fi
  printf '%s\n' "$result";return "$rc"
}
timeout(){
  cat > "$S/actual-stdin"
  printf 'completed fixture output\n' > "$W/output"
  printf 'session id: controlled-consumer\n'
}
standing_guidance 7 "$W/repo/guidance.md" || exit 90
codex_run "$W/repo" "$W/prompt" "$W/output"
'''.replace('AHEAD','a'*40)
        env=dict(os.environ,D=str(SUP.parent),S=str(self.state),W=str(work),fixpr='7',ISOLATION_FLOW='prep-fix',MODEL='never-used',FIXTURE_LEASE=json.dumps(self.lease))
        result=subprocess.run(['bash','-c',script],env=env,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        delivered=(self.state/'actual-stdin').read_bytes()
        self.assertIn(b'actual writer prompt\n',delivered)
        self.assertIn(b'exact guidance delivered\n',delivered)
        self.assertNotIn(b'replaced after the central reservation',delivered)
        attempt=load(self.state,7)['rounds']['attempts'][0]
        self.assertEqual(hashlib.sha256(delivered).hexdigest(),attempt['reservation']['inputs']['inputs_sha256'])
        self.assertEqual(attempt['steps'][0]['prompt_sha256'],hashlib.sha256(delivered).hexdigest())
        replacements=list(work.glob('.writer-input.*'))
        self.assertEqual(len(replacements),1)
        self.assertEqual(replacements[0].read_bytes(),b'replaced after the central reservation\n')
        self.assertEqual(self.charged(),1)
