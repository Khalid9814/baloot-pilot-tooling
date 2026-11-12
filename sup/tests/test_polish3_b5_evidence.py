"""Pinned historical inventory and real accounted transport with stub GitHub."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sup import plan_audit as audit
from sup import plan_evidence as evidence


class History(unittest.TestCase):
    def test_g122_historical_closure_survives_new_current_helpers_but_rejects_injection(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);repo=root/'tooling';(repo/'sup').mkdir(parents=True)
            sources={'plan_audit.py':b'import old_helper\n', 'plan_receipt.py':b'pass\n',
                     'owner-ledger-chain.py':b'pass\n','ledger-approval-check.sh':b'exit 0\n','old_helper.py':b'pass\n'}
            for name,raw in sources.items():(repo/'sup'/name).write_bytes(raw)
            def git(*args):return subprocess.run(['git','-C',str(repo),*args],check=True,capture_output=True,text=True).stdout.strip()
            git('init','-q');git('add','.');git('-c','user.name=fixture','-c','user.email=f@example.test','commit','-qm','historical')
            commit=git('rev-parse','HEAD')
            code=root/'snapshot/code';code.mkdir(parents=True)
            entries=[]
            for name,raw in sources.items():
                (code/name).write_bytes(raw);entries.append(dict(file=name,sha256=hashlib.sha256(raw).hexdigest()))
            a=dict(code=entries,pilot_commit=commit)
            run=subprocess.run
            def pinned(args,**kwargs):
                args=[x.replace('--git-dir=/home/khalid/work/ap3-tooling.git','--git-dir='+str(repo/'.git')) for x in args]
                return run(args,**kwargs)
            with patch.object(audit.subprocess,'run',side_effect=pinned),patch.object(audit,'CODE',audit.CODE+['new_current_helper.py']):
                self.assertTrue(audit.code_valid(root/'snapshot',a))
                (code/'injected.py').write_text('raise RuntimeError("must never execute")')
                self.assertFalse(audit.code_valid(root/'snapshot',a));(code/'injected.py').unlink()
                old=entries.pop();self.assertFalse(audit.code_valid(root/'snapshot',a));entries.append(old)
                (code/'old_helper.py').write_bytes(b'changed')
                self.assertFalse(audit.code_valid(root/'snapshot',a))


class Transport(unittest.TestCase):
    def test_g123_reads_accounted_fresh_and_budgeted_with_preserved_snapshot_bytes(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);binary=root/'bin';binary.mkdir();sup=root/'sup';sup.mkdir()
            log=root/'calls.log';calls=root/'native.log'
            wrapper=(evidence.SUP/'ghwrap.sh').read_text().replace('/home/khalid/work/baloot-autopilot3/baloot-state/gh-calls.log',str(log))
            wrapper=wrapper.replace('/tmp/ghcache-$(id -u)',str(root/'cache'))
            (sup/'ghwrap.sh').write_text(wrapper)
            gh=binary/'gh';gh.write_text('''#!/usr/bin/env python3
import json,os,sys
from pathlib import Path
with Path(os.environ['NATIVE']).open('a') as f:f.write(' '.join(sys.argv[1:])+'\\n')
if os.environ.get('FAIL')=='1':raise SystemExit(7)
print(json.dumps({'commit':{'sha':os.environ['SHA']}} if 'branches/main' in sys.argv[2] else {'number':7}))
''');gh.chmod(0o755)
            provider=evidence.Provider.__new__(evidence.Provider)
            provider.inputs={};provider.memo={};provider.api_budget=4;provider.state=root;provider.merged=[]
            env=dict(PATH=str(binary)+':'+os.environ['PATH'],NATIVE=str(calls),SHA='a'*40,HOME=str(root))
            with patch.object(evidence,'SUP',sup),patch.dict(os.environ,env):
                self.assertEqual(provider.api('pulls/7')['number'],7)
                self.assertEqual(len(log.read_text().splitlines()),1)
                self.assertEqual(json.loads(provider.inputs['github:pulls/7']),{'number':7})
                self.assertEqual(provider.api_budget,3)
                provider.api('pulls/7')  # one observation snapshot is memoized
                self.assertEqual(len(calls.read_text().splitlines()),1)
                # A new main read must always bypass host and provider caches.
                self.assertEqual(provider.api('branches/main',fresh=True)['commit']['sha'],'a'*40)
                with patch.dict(os.environ,SHA='b'*40):
                    self.assertEqual(provider.api('branches/main',fresh=True)['commit']['sha'],'b'*40)
                self.assertEqual(len(log.read_text().splitlines()),3)
                with patch.dict(os.environ,FAIL='1'):
                    with self.assertRaisesRegex(ValueError,'unreadable'):provider.api('pulls/8')
                self.assertNotIn('github:pulls/8',provider.inputs)
                self.assertEqual(len(log.read_text().splitlines()),4)
                with self.assertRaisesRegex(ValueError,'budget'):provider.api('pulls/9')
                self.assertEqual(len(calls.read_text().splitlines()),4)

    def test_g123_merged_main_read_uses_same_accounting_boundary(self):
        provider=evidence.Provider.__new__(evidence.Provider);provider.api=lambda *a,**kw: (_ for _ in ()).throw(ValueError('transport sentinel'))
        with patch.object(evidence.subprocess,'run',side_effect=AssertionError('raw gh bypass')):
            with self.assertRaisesRegex(ValueError,'transport sentinel'):provider.all_merged()

    def test_g123_missing_transport_cannot_fall_back_to_inherited_function(self):
        provider=evidence.Provider.__new__(evidence.Provider);provider.inputs={};provider.memo={};provider.api_budget=1
        with tempfile.TemporaryDirectory() as td,patch.object(evidence,'SUP',Path(td)), \
             patch.dict(os.environ,{'BASH_FUNC__gh_call%%':'() { echo \'{"number":7}\'; }'}):
            with self.assertRaisesRegex(ValueError,'unreadable'):provider.api('pulls/7')
        self.assertEqual(provider.inputs,{})
