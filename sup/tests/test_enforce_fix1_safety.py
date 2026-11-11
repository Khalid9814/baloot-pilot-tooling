"""Writer boundaries never select live state implicitly."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
SUP=Path(__file__).resolve().parents[1]

class ExplicitState(unittest.TestCase):
    def test_record_cli_requires_state_before_reading_log(self):
        with tempfile.TemporaryDirectory() as d:
            r=subprocess.run([sys.executable,str(SUP/'record-gate-pass.py'),'--head','a'*40,'--branch','topic','--mode','heavy','--log',d+'/absent'],capture_output=True,text=True)
            self.assertEqual(r.returncode,2)
            self.assertIn('--state',r.stderr)
            self.assertEqual(list(Path(d).iterdir()),[])

    def test_actual_gate_function_passes_explicit_state(self):
        text=(SUP.parent/'gate.sh').read_text();start=text.index('record_gate_pass() {');end=text.index('\ngate_and_fix()',start)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);stub=root/'python3'
            stub.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$CAPTURE"\n');stub.chmod(0o755)
            script='git() { echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa; }\n'+text[start:end]+'\nD="$1"; S="$2"; W="$2"; record_gate_pass'
            r=subprocess.run(['bash','-c',script,'_',str(SUP.parent),d],env=dict(os.environ,PATH=d+':'+os.environ['PATH'],CAPTURE=d+'/args'),capture_output=True)
            self.assertEqual(r.returncode,0)
            args=(root/'args').read_text().splitlines()
            self.assertIn('--state',args)
            self.assertEqual(args[args.index('--state')+1],d)
