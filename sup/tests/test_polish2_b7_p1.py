"""Focused, disposable regression probes for batch 7's P1 boundaries."""
from sup.tests.packet_receipt_fixture import write_receipt, install_helpers
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
from sup.tests.owner_fixture import write as owner_fixture
import nochange_preflight as scope
import plan_pr


def relocated(name, root):
    text = (ROOT / name).read_text()
    return text.replace('/home/khalid/work/baloot-autopilot3', str(root))


def executable(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/bash\n' + body + '\n')
    path.chmod(0o755)


class P1(unittest.TestCase):
    def test_G015_hash_failure_and_nonregular_receipts_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root/'sup').mkdir(); install_helpers(root/'sup'); (root/'baloot-state/packet-ok').mkdir(parents=True)
            packet = root/'packet'; packet.write_text('TASK_CODE: X\nEXPECTED_FILES: ["scripts/x.py"]\n')
            script = root/'queue'; script.write_text(relocated('sup/queue-gate.sh', root).replace('/home/khalid/work/baloot-platform',str(root)).replace('/home/khalid/work/codex-tasks/devtools/overlapcheck.py',str(root/'overlap.py')))
            (root/'sup/nochange_preflight.py').write_text((ROOT/'sup/nochange_preflight.py').read_text())
            (root/'overlap.py').write_text('print("RESULT: CLEAR")')
            executable(root/'sup/packet-hash.sh', 'exit 7')
            (root/'sup/verifier-slice-check.py').write_text('print("OK")')
            result = subprocess.run(['bash', str(script), str(packet)], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b'hash', result.stdout + result.stderr)
            for digest in ('', 'x', 'a'*64):
                executable(root/'sup/packet-hash.sh', 'printf "%s\\n" "'+digest+'"')
                (root/'baloot-state/packet-ok'/('a'*64)).mkdir(exist_ok=True)
                result = subprocess.run(['bash', str(script), str(packet)], capture_output=True)
                self.assertNotEqual(result.returncode, 0)
            receipt=root/'baloot-state/packet-ok'/('a'*64);receipt.rmdir()
            for text in ('', 'garbage\n', '2026-11-12T01:00:00Z dry run SCOPE_OK\nextra\n'):
                receipt.write_text(text)
                self.assertNotEqual(subprocess.run(['bash',str(script),str(packet)],capture_output=True).returncode,0)
            write_receipt(root/'baloot-state',packet,'a'*64)
            self.assertEqual(subprocess.run(['bash',str(script),str(packet)],capture_output=True).returncode,0)
            receipt.rename(root/'saved');receipt.symlink_to(root/'saved')
            self.assertNotEqual(subprocess.run(['bash',str(script),str(packet)],capture_output=True).returncode,0)

    def test_G018_actual_scope_is_exact_and_proposals_do_not_authorize(self):
        self.assertEqual(scope.outside(['config.ts'], ['apps/api/config.ts'], ''), ['config.ts'])
        self.assertEqual(scope.outside(['scripts/new.mjs'], ['scripts/old.mjs'],
            'Potential scope addition scripts/new.mjs requires an owner decision.'), ['scripts/new.mjs'])
        self.assertEqual(scope.outside(['apps/api/config.ts'], ['apps/api/config.ts'], ''), [])
        self.assertEqual(scope.outside(['apps/api/config.ts'], ['apps/**'], ''), ['apps/api/config.ts'])

    def test_G036_failed_provenance_never_reports_OK(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/'state').mkdir(); (root/'bin').mkdir()
            executable(root/'bin/git', 'case "$*" in *rev-parse*|*merge-base*|*patch-id*) printf "%040d\\n" 1;; diff*) echo patch;; esac\nexit 0')
            executable(root/'bin/gh', 'exit 0')
            executable(root/'bin/python3', 'exit 7')
            script=root/'review.sh';script.write_text((ROOT/'sup/review.sh').read_text().replace(
                'A=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)', 'A='+str(ROOT)))
            env=dict(os.environ,PATH=str(root/'bin')+':'+os.environ['PATH'], REVIEW_STATE=str(root/'state'),REVIEW_REPO=str(root),TMPDIR=str(root))
            result=subprocess.run(['bash',str(script),'7'],env=env,capture_output=True,text=True)
            self.assertNotIn('OK   proven bindings kept',result.stdout)
            self.assertIn('FAIL provchk',result.stdout)

    def test_G040_multiline_later_refusal_supersedes(self):
        h='a'*40;d='b'*64;stamp='2026-11-12T01:00:00Z'
        approval=f'- {stamp} OWNER chat GITHUB-APPROVAL pr=#7 head={h} diff={d} Question: «Approve .github change #7 head={h[:12]} diff={d[:12]}?» Answer verbatim: «yes»\n'
        refusal=f'- 2026-11-12T02:00:00Z OWNER chat GITHUB-APPROVAL pr=#7 head={h} diff={d} Question: «Revoke?» Answer verbatim: «no\nstop this change»\n'
        with tempfile.TemporaryDirectory() as tmp:
            env=dict(os.environ,**owner_fixture(tmp, approval+refusal))
            result=subprocess.run(['bash',str(ROOT/'sup/ledger-approval-check.sh'),'7',h,d,stamp],env=env,capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn('superseded',result.stderr)
            env.update(owner_fixture(tmp,approval))
            result=subprocess.run(['bash',str(ROOT/'sup/ledger-approval-check.sh'),'7',h,d,stamp],env=env,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_G047_missing_or_malformed_authoritative_scope_refused(self):
        pr=dict(number=7,title='(EXT)',body='',head=dict(sha='a'*40,ref='ext'),merged_at='now',merge_commit_sha='b'*40)
        provider=Mock();provider.on_main.return_value=True;provider.changed_files.return_value=['outside.ts'];provider.packet_paths.return_value=[]
        engine=Mock(provider=provider)
        # A permissive downstream chain must never rescue unknown scope.
        from unittest.mock import patch
        with patch.object(plan_pr,'merge_record',return_value=dict(slice_id='EXT', objective=None, agreement='yes')), patch.object(plan_pr,'independent',return_value=True), patch.object(plan_pr,'gate_pass',return_value=True):
            for expected in ([], ['../outside.ts'], ['*.ts'], 'outside.ts'):
                self.assertFalse(plan_pr.complete(pr,dict(slice_id='EXT',expected_files=expected),engine,ext=True))


if __name__=='__main__': unittest.main()
