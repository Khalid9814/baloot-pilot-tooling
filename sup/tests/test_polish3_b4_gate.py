"""Real shell policy and exact-base dependency probes."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from sup.tests import owner_fixture
from sup.tests.test_audit8_b4_gate import source_gate

ROOT=Path(__file__).resolve().parents[2]

class Gate(unittest.TestCase):
    def test_G030_policy_must_be_present_regular_readable_valid_and_current(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'state').mkdir();(p/'task.md').write_text('TASK_CODE: SAFE-1\n')
            env=dict(os.environ,**owner_fixture.write(p));env['BALOOT_OWNER_LEDGER']=env['LEDGER']
            policy=p/'state/no-light-gate-codes'
            def check():return subprocess.run(['bash','-c',source_gate()+f'\nD={ROOT}; W={p}; S={p}/state; gate_light_authorized ""'],env=env,capture_output=True,text=True).returncode
            self.assertNotEqual(check(),0,'missing exclusion policy must deny light gate')
            for contents,expected in [('',0),('SERVER-SPLIT\n',0),('SAFE\n',1),('SAFE-1\n',1),('bad policy *\n',1),('SERVER-SPLIT\nSERVER-SPLIT\n',1)]:
                policy.write_text(contents);self.assertEqual(check(),expected,contents)
            policy.write_text('');policy.chmod(0)
            self.assertNotEqual(check(),0);policy.chmod(0o600);policy.unlink()
            policy.mkdir();self.assertNotEqual(check(),0);policy.rmdir()
            target=p/'target';target.write_text('');policy.symlink_to(target)
            self.assertNotEqual(check(),0)

    def test_G027_dependency_upgrade_is_not_preexisting_and_true_base_failure_is(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);repo=p/'repo';repo.mkdir();run=p/'run';run.mkdir();tools=p/'tools';tools.mkdir()
            def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],text=True).strip()
            git('init','-q');git('config','user.email','test@example.invalid');git('config','user.name','test')
            (repo/'scripts').mkdir()
            (repo/'package.json').write_text(json.dumps({'scripts':{
                'generate:game-protocol':'node setup.cjs generate',
                'build:rule-engine':'node setup.cjs rule-engine',
                'build:game-protocol':'node setup.cjs game-protocol'}}))
            (repo/'setup.cjs').write_text("require('fs').appendFileSync(process.env.B4_SETUP_LOG,JSON.stringify([process.cwd(),process.argv[2]])+'\\n');\n")
            # A deterministic offline installer materializes dependency bytes from
            # each checkout's committed lock. Its path matches production nm-cache.
            (tools/'nm-cache.sh').write_text('set -eu\ncd "$1"\nmkdir -p node_modules/toy\npython3 - <<\'INSTALL\'\nimport json\nfrom pathlib import Path\nv=json.loads(Path("package-lock.json").read_text())["toy"]\nPath("node_modules/toy/index.js").write_text("module.exports="+str(v)+";\\n")\nINSTALL\n')
            spec='scripts/check.test.cjs'
            (repo/spec).write_text("const {test}=require('node:test');const a=require('node:assert/strict');test('dependency assertion',()=>a.equal(require('toy'),2));\n")
            def compare(base):
                head=subprocess.run(['node','--test','--test-reporter=tap',spec],cwd=repo,capture_output=True,text=True)
                (run/'head.tap').write_text(head.stdout);self.assertEqual(head.returncode,1)
                code=source_gate()+f'\nW={run}; D={tools}; gate_pinned_on_base {base} {spec} {run}/head.tap'
                log=p/'setup.log';log.write_text('')
                result=subprocess.run(['bash','-c',code],cwd=repo,env=dict(os.environ,B4_SETUP_LOG=str(log)),capture_output=True,text=True)
                setup=[json.loads(line) for line in log.read_text().splitlines()]
                self.assertEqual([phase for _,phase in setup],['generate','rule-engine','game-protocol']*2)
                self.assertEqual(len({cwd for cwd,_ in setup}),2)
                return result
            (repo/'package-lock.json').write_text(json.dumps({'toy':2}));git('add','.');git('commit','-qm','base')
            base=git('rev-parse','HEAD')
            (repo/'package-lock.json').write_text(json.dumps({'toy':1}));git('add','.');git('commit','-qm','upgrade')
            subprocess.run(['bash',str(tools/'nm-cache.sh'),str(repo)],check=True)
            r=compare(base);self.assertNotEqual(r.returncode,0,r.stdout+r.stderr)
            unchanged=git('rev-parse','HEAD');r=compare(unchanged)
            self.assertEqual(r.returncode,0,r.stdout+r.stderr)

if __name__=='__main__':unittest.main()
