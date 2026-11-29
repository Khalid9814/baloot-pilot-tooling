"""Dry-run receipt publication with a completed launcher and immutable packet bytes."""
from sup.tests.packet_receipt_fixture import write_receipt, install_helpers
import json
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]

class PacketTests(unittest.TestCase):
    def run_dryrun(self, verdict=None, rc=0, mutate=False, configured_roots=False):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); (p/'pilot/sup').mkdir(parents=True); (p/'pilot/rules').mkdir(); install_helpers(p/'pilot/sup')
            shutil.copytree(ROOT/'sup/repair_lifecycle',p/'pilot/sup/repair_lifecycle',dirs_exist_ok=True)
            (p/'pilot/rules/library-docs.md').write_text('fixture policy')
            for helper in ('preparation_stage.py','pr_lifecycle.py','task_terminal.py','task_custody.py','claim_identity.py',
                           'packet_dryrun_verdict.py','packet_fields.py','packet_scope.py','nochange_preflight.py'):
                (p/'pilot/sup'/helper).write_bytes((ROOT/'sup'/helper).read_bytes())
            (p/'pilot/sup/packet-hash.sh').write_bytes((ROOT/'sup/packet-hash.sh').read_bytes())
            (p/'packet').write_text('# PRIORITY TASK\nEXPECTED_FILES: src/a.ts\n')
            (p/'pilot/sup/isolate.py').write_text('''import os,sys
from pathlib import Path
prompt=sys.stdin.read()
if os.environ['MUTATE']=='1': Path(os.environ['PACKET']).write_text('changed packet')
Path(sys.argv[sys.argv.index('-o')+1]).write_text(os.environ['VERDICT'])
sys.exit(int(os.environ['TOOL_RC']))
''')
            (p/'bin').mkdir()
            (p/'bin/git').write_text('#!/bin/bash\nif [[ "$*" == *"rev-parse"* ]]; then printf "%040d\\n" 1; fi\nexit 0\n')
            (p/'bin/gh').write_text('#!/bin/bash\nexit 0\n')
            for f in (p/'bin').iterdir(): f.chmod(0o755)
            script=(ROOT/'sup/packet-dryrun.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(p/'pilot')).replace('/home/khalid/work/baloot-platform',str(p/'base'))
            if configured_roots: script=(ROOT/'sup/packet-dryrun.sh').read_text()
            (p/'dryrun.sh').write_text(script)
            if verdict is None: verdict=json.dumps(dict(version=2,complete=True,blockers=[],findings=[],notes=['checked']))
            env=dict(os.environ,PATH=str(p/'bin')+':'+os.environ['PATH'],VERDICT=verdict,TOOL_RC=str(rc),MUTATE=str(int(mutate)),PACKET=str(p/'packet'))
            state=p/'pilot/baloot-state'
            # selftest.sh exports its own state root. This fixture must select
            # its private root even when exercising the default pilot paths.
            env['BALOOT_STATE']=str(state)
            if configured_roots:
                state=p/'producer-state'
                env.update(PILOT_ROOT=str(p/'pilot'), PILOT_REPO=str(p/'base'), BALOOT_STATE=str(state))
            r=subprocess.run(['bash',str(p/'dryrun.sh'),str(p/'packet')],env=env,text=True,capture_output=True,timeout=10)
            receipts=list((state/'packet-ok').glob('*'))
            return r, [f.read_text() for f in receipts]

    def test_f050_tool_failure_cannot_mint_receipt(self):
        r,receipts=self.run_dryrun(rc=9)
        self.assertNotEqual(r.returncode,0,r.stdout+r.stderr); self.assertFalse(receipts)

    def test_f050_verdict_is_exact_unique_first_line(self):
        # Former first-line tokens remain refusals under the stricter JSON contract.
        for token in ('SCOPE_OK_BUT_SCOPE_GAPS','SCOPE_OK\nSCOPE_GAPS','SCOPE_OK\nSCOPE_OK',' SCOPE_OK','SCOPE_OK extra'):
            with self.subTest(token=token):
                r,receipts=self.run_dryrun(token)
                self.assertNotEqual(r.returncode,0,r.stdout+r.stderr); self.assertFalse(receipts)
        r,receipts=self.run_dryrun()
        self.assertEqual(r.returncode,0,r.stdout+r.stderr); self.assertEqual(len(receipts),1)

    def test_producer_roots_keep_strict_receipts_in_configured_state(self):
        r,receipts=self.run_dryrun(configured_roots=True)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertEqual(len(receipts),1)
        for options in ({'rc':9}, {'mutate':True}, {'verdict':'SCOPE_OK extra'}):
            with self.subTest(options=options):
                r,receipts=self.run_dryrun(configured_roots=True,**options)
                self.assertNotEqual(r.returncode,0,r.stdout+r.stderr)
                self.assertFalse(receipts)

    def test_f051_dryrun_does_not_admit_packet_changed_during_review(self):
        r,receipts=self.run_dryrun(mutate=True)
        self.assertNotEqual(r.returncode,0,r.stdout+r.stderr); self.assertFalse(receipts)

if __name__=='__main__': unittest.main()
