import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from sup.tests.owner_fixture import write
SUP=Path(__file__).resolve().parents[1]
H='a'*40;D='b'*64;TS='2026-11-11T23:59:59Z'
LINE=f'- {TS} OWNER chat GITHUB-APPROVAL pr=#4242 head={H} diff={D} Question: «توافق #4242 head={H[:12]} diff={D[:12]}؟» Answer verbatim: «نعم»'

class ChainBoundary(unittest.TestCase):
    def check(self,env):
        return subprocess.run(['bash',str(SUP/'ledger-approval-check.sh'),'4242',H,D,TS],env=dict(os.environ,**env),capture_output=True).returncode
    def test_forged_line_without_chain_row_refused(self):
        with tempfile.TemporaryDirectory() as d:
            env=write(d,LINE,chained=False)
            self.assertNotEqual(self.check(env),0)
    def test_valid_chain_then_broken_or_missing_chain_refused(self):
        with tempfile.TemporaryDirectory() as d:
            env=write(d,LINE);self.assertEqual(self.check(env),0)
            p=Path(env['OWNER_CHAIN']);p.write_text(p.read_text().replace('0a544b9f','1a544b9f'))
            self.assertNotEqual(self.check(env),0)
            p.unlink();self.assertNotEqual(self.check(env),0)
