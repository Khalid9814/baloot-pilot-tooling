"""Canonical packet boundaries through the actual queue gate, offline."""
from sup.tests.packet_receipt_fixture import write_receipt, install_helpers
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]


class QueueScope(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); (self.root/'sup').mkdir(); install_helpers(self.root/'sup')
        (self.root/'baloot-state/packet-ok').mkdir(parents=True)
        for name in ('packet-hash.sh','verifier-slice-check.py','nochange_preflight.py'):
            shutil.copyfile(ROOT/'sup'/name,self.root/'sup'/name)
        overlap=self.root/'overlap.py'
        overlap.write_text('import sys\nfrom pathlib import Path\nPath('+repr(str(self.root/'args'))+').write_text("\\n".join(sys.argv[1:]))\nprint("RESULT: CLEAR")\n')
        source=(ROOT/'sup/queue-gate.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(self.root)).replace('/home/khalid/work/baloot-platform',str(self.root)).replace('/home/khalid/work/codex-tasks/devtools/overlapcheck.py',str(overlap))
        self.script=self.root/'queue.sh'; self.script.write_text(source)

    def gate(self, scope):
        packet=self.root/'packet.md'
        packet.write_text('# PRIORITY TASK\nTASK_CODE: SAFE\n'+scope+'\n')
        r=subprocess.run(['bash',str(self.root/'sup/packet-hash.sh'),str(packet)],capture_output=True,text=True,check=True)
        write_receipt(self.root/'baloot-state',packet,r.stdout.strip())
        (self.root/'args').unlink(missing_ok=True)
        return subprocess.run(['bash',str(self.script),str(packet)],capture_output=True,text=True,timeout=10)

    def test_G077_json_then_markdown_and_plain_multiline_fields_allow(self):
        for scope in ('EXPECTED_FILES: ["src/a.py", "src/b.py"]\n\n## Required properties\nOrdinary prose.',
                      'EXPECTED_FILES:\n- `src/a.py`\n- `src/b.py`\n\nSAFETY_CHECK:\nordinary multiline\nfield details',
                      'EXPECTED_FILES: [\n "src/a.py",\n "src/b.py"\n]\n\n## Required properties\nDetails'):
            with self.subTest(scope=scope):
                r=self.gate(scope)
                self.assertEqual(r.returncode,0,r.stdout+r.stderr)
                self.assertEqual((self.root/'args').read_text().splitlines(),['--self-task','SAFE','src/a.py','src/b.py'])

    def test_G077_duplicate_scope_and_ambiguous_json_refuse_before_overlap(self):
        for scope in ('EXPECTED_FILES: ["src/a.py"]\n\n## Details\nEXPECTED_FILES: ["src/b.py"]',
                      'EXPECTED_FILES: ["src/a.py"] trailing unscoped data\n## Details',
                      'EXPECTED_FILES: ["src/a.py", "src/a.py"]\n## Details',
                      'EXPECTED_FILES: ["../escape.py"]\n## Details'):
            with self.subTest(scope=scope):
                r=self.gate(scope)
                self.assertEqual(r.returncode,1,r.stderr)
                self.assertIn('packet scope unavailable',r.stdout)
                self.assertFalse((self.root/'args').exists())


if __name__=='__main__': unittest.main()
