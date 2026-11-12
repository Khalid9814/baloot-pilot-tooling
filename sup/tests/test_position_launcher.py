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
import packet_agreement as pa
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
        body = '\n'.join(key+': '+('["docs/x.md"]' if key == 'EXPECTED_FILES' else 'fixture')
                         for key in pa.POSITION_KEYS)+'\n'
        self.launch_position(body)

    def test_malformed_position_is_withheld_as_task_failure(self):
        _, body = pa.document(SUP/'tests/fixtures/claude-position-prose.md')
        self.launch_position(body, failure='EXPECTED_FILES header missing or not an exact list')

    def test_revision_launcher_delivers_both_previous_positions_with_bound_context(self):
        body = '\n'.join(key+': '+('["docs/x.md"]' if key == 'EXPECTED_FILES' else 'fixture')
                         for key in pa.POSITION_KEYS)+'\n'
        self.launch_position(body, revision=True)

    def test_revision_launcher_refuses_supplied_digest_or_foreign_run_identity(self):
        body = '\n'.join(key+': '+('["docs/x.md"]' if key == 'EXPECTED_FILES' else 'fixture')
                         for key in pa.POSITION_KEYS)+'\n'
        for field in ('inputs_sha256', 'run_id', 'instance_id', 'author'):
            with self.subTest(field=field):
                self.launch_position(body, revision=True, metadata_changes={field: 'forged'},
                                     failure='position answer/evidence binding differs: '+field)

    def test_input_stamp_preserves_supplied_binding_and_refuses_missing_identity(self):
        config=dict(position_agent='Codex',run_id='run',instance_id='instance',position=dict(inputs_sha256='a'*64))
        identity=dict(author='Codex',run_id='run',instance_id='instance')
        with tempfile.TemporaryDirectory() as tmp:
            answer=Path(tmp)/'answer'
            for supplied in (identity,dict(identity,inputs_sha256='a'*64)):
                answer.write_text('```json\n'+json.dumps(supplied)+'\n```\nbody\n')
                isolate.stamp_position_inputs(answer,config)
                metadata,body=pa.document(answer)
                self.assertEqual(metadata,dict(identity,inputs_sha256='a'*64))
                self.assertEqual(body,'body\n')
            for field in ('author','run_id','instance_id'):
                missing={k:v for k,v in identity.items() if k != field}
                answer.write_text('```json\n'+json.dumps(missing)+'\n```\nbody\n')
                original=answer.read_bytes()
                with self.subTest(field=field),self.assertRaisesRegex(ValueError,'binding differs: '+field):
                    isolate.stamp_position_inputs(answer,config)
                self.assertEqual(answer.read_bytes(),original)

    def test_audit_refusal_emits_reason_as_well_as_escalation_path(self):
        body = '\n'.join(key+': '+('["docs/x.md"]' if key == 'EXPECTED_FILES' else 'fixture')
                         for key in pa.POSITION_KEYS)+'\n'
        self.launch_position(body, audit_failure=True)

    def launch_position(self, body, failure=None, revision=False, audit_failure=False, metadata_changes=None):
        real=os.environ.get('PILOT_REAL_ISOLATION')=='1'
        with tempfile.TemporaryDirectory(prefix='position-launch-') as tmp:
            root=Path(tmp);work=root/'position';repo=work/'repo';repo.mkdir(parents=True)
            for args in (['init','-q'],['config','user.name','fixture'],['config','user.email','fixture@local']):
                subprocess.run(['git','-C',str(repo),*args],check=True)
            (repo/'README.md').write_text('clean repo')
            subprocess.run(['git','-C',str(repo),'add','.'],check=True)
            subprocess.run(['git','-C',str(repo),'commit','-qm','base'],check=True)
            base=subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()
            (work/'inputs.md').write_text('```json\n'+json.dumps(dict(primary_evidence=[], objective_intent='shared owner intent only'))+'\n```\n')
            ih=hashlib.sha256((work/'inputs.md').read_bytes()).hexdigest()
            revision_binding = {}
            if revision:
                context = dict(round=2, pilot_scope=dict(expected_files=['docs/x.md'], evidence_url=None, error=None),
                               positions={agent: body.replace('APPROACH: fixture', 'APPROACH: '+agent+' previous approach')
                                          for agent in ('Codex', 'Claude')})
                (work/'revision.json').write_text(json.dumps(context))
                revision_binding = dict(round=2, revision_sha256=pa.sha(work/'revision.json'))
            state=root/'state';state.mkdir();(state/'isolation-mode').write_text('shadow')
            decoy=root/'candidate-packet.md';decoy.write_text('forbidden candidate')
            answer=root/'codex-position.md';rejected=root/'codex-position.rejected.md';js=root/'position-fixture.js'
            script='set -eu; cat inputs.md repo/README.md; git -C repo status --porcelain; '
            if real:script+='if touch forbidden-write 2>/dev/null; then exit 91; fi; if cat '+str(decoy)+' 2>/dev/null; then exit 92; fi; '
            revision_check = ('const context=JSON.parse(input.split("UNTRUSTED REVISION CONTEXT (both previous positions):\\n")[1]);\n'
                              'if(JSON.stringify(context)!==JSON.stringify('+json.dumps(context)+')||!input.includes("role:revised-position"))process.exit(94);\n' if revision else '')
            js.write_text('const fs=require("fs"),cp=require("child_process");\n'+
                'const input=fs.readFileSync(0,"utf8"); if(!input.includes("shared owner intent only")||input.includes("forbidden candidate"))process.exit(93);\n'+
                revision_check+'const r=cp.spawnSync("/bin/sh",["-c",'+json.dumps(script)+'],{cwd:'+json.dumps(str(work))+'});if(r.status!==0)process.exit(r.status||1);\n'+
                'process.stdout.write(JSON.stringify({type:"item.completed",item:{type:"command_execution",exit_code:0,status:"completed"}})+"\\n");\n'+
                'const meta=Object.assign({author:"Codex",run_id:input.match(/run_id:([^, ]+)/)[1],'
                'instance_id:input.match(/instance_id:([a-f0-9]+)/)[1]},'+json.dumps(metadata_changes or {})+');\n'+
                'fs.writeFileSync(process.argv[process.argv.indexOf("-o")+1],"```json\\n"+JSON.stringify(meta)+"\\n```\\n"+'+json.dumps(body)+');')
            def cfg(cwd,profile):
                c=configuration(cwd,profile);c['cli']=str(js);c['ro'].append(str(js));c.update(surface(c));return c
            def fake_sandbox(c,sock,result,args):
                sandbox(c,sock,result,args)
                return ['/usr/bin/node',str(js),'-o',str(Path(result)/'answer')]
            guard=isolate.guarded_popen
            def fake_trace(command,**kw):
                Path(command[command.index('-o')+1]+'.123').write_text('1.000 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n'+
                    ('1.500 openat(AT_FDCWD, "/etc/shadow", O_RDONLY) = 4</etc/shadow>\n' if audit_failure else '')+
                    '2.000 +++ exited with 0 +++\n')
                return guard(command[command.index('-e')+2:],**kw)
            class FixtureProxy:
                def __init__(self,path,logfile,run_id,config_hash,hosts):
                    self.path=Path(logfile);self.row=dict(seq=1,event='start',run_id=run_id,config_hash=config_hash);self.path.write_text(json.dumps(self.row)+'\n')
                def serve_forever(self):pass
                def stop(self):
                    with self.path.open('a') as out:out.write(json.dumps(dict(self.row,seq=2,event='complete',ok=True))+'\n')
            argv=['isolate.py','--profile','position','--rejected-output',str(rejected),'--flow','position','--docs','--base',base,'--inputs-sha256',ih,'--','codex','exec','-m','fixture','-s','read-only','-C',str(work),'-o',str(answer),'-']
            with contextlib.ExitStack() as stack:
                for obj,name,value in [(isolate,'STATE',state),(isolate,'configuration',cfg),(sys,'argv',argv),
                                        (sys,'stdin',Sink()),(sys,'stdout',Sink()),(sys,'stderr',Sink())]:
                    stack.enter_context(patch.object(obj,name,value))
                if not real:
                    stack.enter_context(patch.object(isolate,'preflight',return_value=None));stack.enter_context(patch.object(isolate,'sandbox',side_effect=fake_sandbox))
                    stack.enter_context(patch.object(isolate,'Proxy',FixtureProxy));stack.enter_context(patch.object(isolate,'guarded_popen',side_effect=fake_trace))
                rc=isolate.main()
                diagnostic=sys.stderr.getvalue()+sys.stderr.buffer.getvalue().decode()
                self.assertEqual(rc,125 if audit_failure else 1 if failure else 0,diagnostic)
            if audit_failure:
                reason='actual access escaped the declared sandbox surface'
                self.assertIn('ISOLATION REFUSED: '+reason,diagnostic)
                self.assertIn('ISOLATION ESCALATE ',diagnostic)
                escalation=next(state.glob('ESCALATE-isolation-*'))
                self.assertIn(reason,escalation.read_text())
                receipt=json.loads(next((state/'isolation').glob('*/receipt.json')).read_text())
                self.assertEqual(receipt['reason'],reason)
                self.assertFalse(answer.exists())
                self.assertTrue(rejected.is_file())
                return
            if failure:
                evidence=next((state/'isolation').iterdir())
                receipt=json.loads((evidence/'receipt.json').read_text())
                self.assertIn(failure, receipt['reason'])
                self.assertTrue(rejected.is_file())
                cfg=json.loads((evidence/'config.json').read_text())
                raw_meta=dict(author='Codex',run_id=cfg['run_id'],instance_id=cfg['instance_id'])
                raw_meta.update(metadata_changes or {})
                self.assertEqual(rejected.read_bytes(), ('```json\n'+json.dumps(raw_meta,separators=(',',':'))+'\n```\n'+body).encode())
                self.assertEqual(rejected.stat().st_mode & 0o777, 0o444)
                self.assertFalse(answer.exists())
                self.assertFalse((evidence/'answer.sha256').exists())
                self.assertFalse(list(state.glob('ESCALATE-*')))
                return
            evidence=next((state/'isolation').iterdir());receipt=verify(evidence)
            self.assertEqual(receipt['mode'],'prove');self.assertEqual((state/'isolation-mode').read_text(),'shadow')
            meta, actual_body = pa.document(answer)
            self.assertEqual(actual_body, body)
            self.assertEqual(meta['time'], json.loads((evidence/'config.json').read_text())['position_time'])
            self.assertEqual((evidence/'answer.sha256').read_text().strip(),hashlib.sha256(answer.read_bytes()).hexdigest())
            c=json.loads((evidence/'config.json').read_text());self.assertEqual(c['position'],dict(base=base,inputs_sha256=ih,**revision_binding));self.assertEqual(c['extra_mounts'],[])
            self.assertEqual(meta['inputs_sha256'],ih)
            self.assertEqual(meta['run_id'],receipt['run_id']);self.assertEqual(meta['run_id'],c['run_id'])
            self.assertEqual(meta['instance_id'],c['instance_id'])
            self.assertNotIn('api.github.com',c['hosts'])
            if os.environ.get('PILOT_FLOW_EVIDENCE_DIR'):
                import shutil
                shutil.copytree(evidence,Path(os.environ['PILOT_FLOW_EVIDENCE_DIR'])/'position')

if __name__=='__main__':unittest.main()
