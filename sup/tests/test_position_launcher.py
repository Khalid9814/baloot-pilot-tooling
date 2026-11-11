"""Position launch fixture using real input validation and publication. Optional
PILOT_REAL_ISOLATION=1 retains the production OS boundary; default transport is
synthetic because this author sandbox forbids ptrace/network socket creation."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
import isolate
from isolation_policy import configuration,sandbox,surface
from isolation_audit import verify
from sup.tests.test_pilot_flows import Sink

class PositionLauncherTests(unittest.TestCase):
    def test_pilot_replaces_model_time_before_answer_hash(self):
        from packet_agreement import document
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'answer';p.write_text('```json\n{"author":"Codex","time":"fabricated"}\n```\nbody\n')
            before=hashlib.sha256(p.read_bytes()).hexdigest()
            isolate.stamp_position_time(p,dict(position_time='2026-11-11T13:30:00Z'))
            meta,body=document(p)
            self.assertEqual(meta['time'],'2026-11-11T13:30:00Z');self.assertEqual(body,'body\n')
            self.assertNotEqual(before,hashlib.sha256(p.read_bytes()).hexdigest())

    def test_fresh_readonly_position_uses_inputs_only_and_publishes_bound_result(self):
        real=os.environ.get('PILOT_REAL_ISOLATION')=='1'
        with tempfile.TemporaryDirectory(prefix='position-launch-') as tmp:
            root=Path(tmp);work=root/'position';repo=work/'repo';repo.mkdir(parents=True)
            for args in (['init','-q'],['config','user.name','fixture'],['config','user.email','fixture@local']):
                subprocess.run(['git','-C',str(repo),*args],check=True)
            (repo/'README.md').write_text('clean repo')
            subprocess.run(['git','-C',str(repo),'add','.'],check=True)
            subprocess.run(['git','-C',str(repo),'commit','-qm','base'],check=True)
            base=subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()
            (work/'inputs.md').write_text('shared owner intent only\n')
            ih=hashlib.sha256((work/'inputs.md').read_bytes()).hexdigest()
            state=root/'state';state.mkdir();(state/'isolation-mode').write_text('shadow')
            decoy=root/'candidate-packet.md';decoy.write_text('forbidden candidate')
            answer=root/'answer';js=root/'position-fixture.js'
            script='set -eu; cat inputs.md repo/README.md; git -C repo status --porcelain; '
            if real:script+='if touch forbidden-write 2>/dev/null; then exit 91; fi; if cat '+str(decoy)+' 2>/dev/null; then exit 92; fi; '
            js.write_text('const fs=require("fs"),cp=require("child_process");\n'+
                'const input=fs.readFileSync(0,"utf8"); if(!input.includes("shared owner intent only")||input.includes("forbidden candidate"))process.exit(93);\n'+
                'const r=cp.spawnSync("/bin/sh",["-c",'+json.dumps(script)+'],{cwd:'+json.dumps(str(work))+'});if(r.status!==0)process.exit(r.status||1);\n'+
                'process.stdout.write(JSON.stringify({type:"item.completed",item:{type:"command_execution",exit_code:0,status:"completed"}})+"\\n");\n'+
                'fs.writeFileSync(process.argv[process.argv.indexOf("-o")+1],"fixture position");')
            def cfg(cwd,profile):
                c=configuration(cwd,profile);c['cli']=str(js);c['ro'].append(str(js));c.update(surface(c));return c
            def fake_sandbox(c,sock,result,args):
                sandbox(c,sock,result,args)
                return ['/usr/bin/node',str(js),'-o',str(Path(result)/'answer')]
            guard=isolate.guarded_popen
            def fake_trace(command,**kw):
                Path(command[command.index('-o')+1]+'.123').write_text('1.000 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n2.000 +++ exited with 0 +++\n')
                return guard(command[command.index('trace=open,openat,openat2,connect,clone,clone3,fork,vfork')+1:],**kw)
            class FixtureProxy:
                def __init__(self,path,logfile,run_id,config_hash,hosts):
                    self.path=Path(logfile);self.row=dict(seq=1,event='start',run_id=run_id,config_hash=config_hash);self.path.write_text(json.dumps(self.row)+'\n')
                def serve_forever(self):pass
                def stop(self):
                    with self.path.open('a') as out:out.write(json.dumps(dict(self.row,seq=2,event='complete',ok=True))+'\n')
            argv=['isolate.py','--profile','position','--flow','position','--docs','--base',base,'--inputs-sha256',ih,'--','codex','exec','-m','fixture','-s','read-only','-C',str(work),'-o',str(answer),'-']
            with contextlib.ExitStack() as stack:
                for obj,name,value in [(isolate,'STATE',state),(isolate,'configuration',cfg),(sys,'argv',argv),
                                        (sys,'stdin',Sink()),(sys,'stdout',Sink()),(sys,'stderr',Sink())]:
                    stack.enter_context(patch.object(obj,name,value))
                if not real:
                    stack.enter_context(patch.object(isolate,'preflight',return_value=None));stack.enter_context(patch.object(isolate,'sandbox',side_effect=fake_sandbox))
                    stack.enter_context(patch.object(isolate,'Proxy',FixtureProxy));stack.enter_context(patch.object(isolate,'guarded_popen',side_effect=fake_trace))
                rc=isolate.main()
                self.assertEqual(rc,0,sys.stderr.getvalue()+sys.stderr.buffer.getvalue().decode())
            evidence=next((state/'isolation').iterdir());receipt=verify(evidence)
            self.assertEqual(receipt['mode'],'prove');self.assertEqual((state/'isolation-mode').read_text(),'shadow')
            self.assertEqual(answer.read_text(),'fixture position')
            self.assertEqual((evidence/'answer.sha256').read_text().strip(),hashlib.sha256(answer.read_bytes()).hexdigest())
            c=json.loads((evidence/'config.json').read_text());self.assertEqual(c['position'],dict(base=base,inputs_sha256=ih));self.assertEqual(c['extra_mounts'],[])
            self.assertNotIn('api.github.com',c['hosts'])
            if os.environ.get('PILOT_FLOW_EVIDENCE_DIR'):
                import shutil
                shutil.copytree(evidence,Path(os.environ['PILOT_FLOW_EVIDENCE_DIR'])/'position')

if __name__=='__main__':unittest.main()
