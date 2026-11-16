"""Hosted actual gate/preflight consumers must honor the verified checkpoint outcome."""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import unittest
from unittest.mock import patch
from sup.tests.repair_round_fixture import RoundFixture, load, transact
from sup.tests import test_repair_continuation_contract as continuation_fixture
from nochange_preflight import signature

SUP=Path(__file__).resolve().parents[1]


def function(path,name):
    return re.search(r'^'+re.escape(name)+r'\(\) \{.*?^\}',path.read_text(),re.M|re.S)[0]


class Callers(RoundFixture,unittest.TestCase):
    def grant_checkpoint(self,kind,text):
        self.adopt(2)
        self.rpc('checkpoint',kind=kind,inputs_sha256=signature(text,'a'*40))
        env,identity=continuation_fixture.Continuation.grant(self)
        with patch.dict(os.environ,env):transact(self.state,7,'continue',grant=identity)
        (self.state/'ESCALATE-7').rename(self.state/'ESCALATE-7.handled-telegram-1')
        return env

    def prelude(self):
        return 'source '+shlex.quote(str(SUP/'prep/claims.sh'))+'''
log(){ :; }; mirror_esc(){ :; }
git(){ printf '%s\n' AHEAD; }
gh(){ printf '%s\n' "$*" >> "$S/github-effects"; }
repair_rpc(){
  python3 - "$D/sup" "$S" "$FIXTURE_LEASE" "$@" <<'PYACTUALCHECKPOINT'
import json,sys
sys.path.insert(0,sys.argv[1])
from pr_lifecycle import transact
payload=dict(p.split('=',1) for p in sys.argv[6:])
print(json.dumps(transact(sys.argv[2],int(sys.argv[5]),sys.argv[4],lease=json.loads(sys.argv[3]),signature=json.dumps(payload).encode().hex())))
PYACTUALCHECKPOINT
}
'''.replace('AHEAD','a'*40)

    def shell(self,script,env):
        work=self.state/'work';work.mkdir(exist_ok=True)
        return subprocess.run(['bash','-c',self.prelude()+script],cwd=work,
            env=dict(os.environ,D=str(SUP.parent),S=str(self.state),W=str(work),R='Khalid9814/baloot-platform',BALOOT_HOST='khalidWorks',FIXTURE_LEASE=json.dumps(self.lease),_evidence_head='a'*40,**env),capture_output=True,text=True)

    def test_actual_size_gate_retry_reuses_grant_and_returns_to_repair_without_escalation(self):
        work=self.state/'work';work.mkdir()
        transcript='### FAILED: pr-size\nsize exceeds current bound\n';(work/'gate.log').write_text(transcript)
        expected='# Why PR #7 left the queue (split-checkpoint: pr-size)\n'+transcript
        env=self.grant_checkpoint('size',expected)
        script=function(SUP.parent/'gate-summary.sh','gate_failed')+'''
gate_summary(){ cat "$1"; }; gate_only_infra(){ return 1; }
gate_failed 7
'''
        result=self.shell(script,env)
        self.assertEqual(result.returncode,0,result.stderr)
        effects=(self.state/'github-effects').read_text()
        self.assertNotIn('--add-label autopilot:escalated',effects)
        self.assertIn('--remove-label autopilot:escalated',effects)
        self.assertIn('--add-label autopilot:needs-fix',effects)
        self.assertFalse((self.state/'ESCALATE-7').exists())
        row=load(self.state,7);self.assertFalse(row['stopped'])
        self.assertEqual(len(row['checkpoints']),1);self.assertEqual(self.charged(),2)
        self.assertTrue((self.state/'evidence-7.md.identity.json').exists())

    def test_actual_regate_retry_continues_scope_validation_without_ask_or_added_charge(self):
        work=self.state/'work';(work/'.autopilot').mkdir(parents=True)
        text='HEAD: '+('b'*40)+'\nunchanged evidence\n'
        (work/'.autopilot/fix-evidence.md').write_text(text)
        (work/'.autopilot/task-packet.md').write_text('EXPECTED_FILES: ["source.py"]\n')
        env=self.grant_checkpoint('regate',text)
        sig=signature(text,'a'*40)
        with patch.dict(os.environ,env):transact(self.state,7,'regate',signature=sig,lease=self.lease)
        # A real evidence-only regate observation triggers the repeated branch;
        # no synthetic observation grants authority or charges a writer.
        observed=json.dumps(load(self.state,7))
        script=function(SUP/'prep/repair-rounds.sh','nochange_prelaunch')+'''
claim_fence(){ :; }; nochange_main_defect(){ return 1; }
lifecycle(){
  if [ "$1" = state ]; then printf '%s' "$PREFLIGHT_OBSERVATION"
  else printf '%s\n' "$*" >> "$S/forbidden-retry"; return 1; fi
}
nochange_prelaunch 7 work
'''
        result=self.shell(script,dict(env,PREFLIGHT_OBSERVATION=observed))
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertFalse((self.state/'forbidden-retry').exists())
        self.assertFalse((self.state/'github-effects').exists())
        self.assertFalse((self.state/'ESCALATE-7').exists())
        self.assertEqual(self.charged(),2)
        self.assertFalse(load(self.state,7)['stopped'])
