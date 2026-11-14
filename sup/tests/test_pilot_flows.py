"""Each pilot flow through the launcher. Set PILOT_REAL_ISOLATION=1 outside Codex
for the exact bwrap/strace path (no model calls). Default transport fixtures cover
publication/config sealing where the outer sandbox forbids ptrace/user namespaces.
"""
import contextlib
import base64
import hashlib
import io
import json
import os
import re
import shlex
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
import isolate
import isolation_flows as flows
from isolation_policy import configuration, sandbox, surface
from isolation_audit import verify

REAL = os.environ.get('PILOT_REAL_ISOLATION') == '1'


class Sink(io.StringIO):
    def __init__(self):
        super().__init__(); self.buffer = io.BytesIO()


class FlowTests(unittest.TestCase):
    def invoke(self, flow):
        with tempfile.TemporaryDirectory(prefix='pilot-flow-') as tmp:
            root = Path(tmp); w = root/'run'; repo = w/'repo'; repo.mkdir(parents=True)
            home=root/'home'; (home/'.cache/baloot-gate-slots').mkdir(parents=True)
            (w/'diff.patch').write_text('fixture diff\n')
            (w/'gitdir').symlink_to('repo/.git')
            subprocess.run(['git','init','-q',str(repo)],check=True)
            subprocess.run(['git','-C',str(repo),'config','user.name','fixture'],check=True)
            subprocess.run(['git','-C',str(repo),'config','user.email','fixture@local'],check=True)
            (repo/'README.md').write_text('fixture\n')
            (repo/'package.json').write_text('{"name":"fixture","version":"1.0.0"}')
            (repo/'package-lock.json').write_text('{"name":"fixture","version":"1.0.0","lockfileVersion":3,"packages":{"":{"name":"fixture","version":"1.0.0"}}}')
            subprocess.run(['git','-C',str(repo),'add','.'],check=True)
            subprocess.run(['git','-C',str(repo),'commit','-qm','fixture'],check=True)
            (repo/'.autopilot').mkdir()
            tools=root/'tools'; tools.mkdir(); (tools/'hooks').mkdir()
            for name in ('heavy.sh','.gate.lock','.gate.lock.2'):
                source=SUP.parent/name
                if source.exists():shutil.copyfile(source,tools/name)
                else:(tools/name).touch()
            # Fixture copy changes only its anchor; the production wrapper bytes stay untouched.
            heavy, count = re.subn(r'(?m)^A=.*$', 'A='+shlex.quote(str(tools)),
                                   (tools/'heavy.sh').read_text())
            self.assertEqual(count, 1, 'heavy fixture must replace exactly one root assignment')
            (tools/'heavy.sh').write_text(heavy)
            shutil.copy2(SUP.parent/'hooks/commit-msg',tools/'hooks/commit-msg')
            subprocess.run(['git','-C',str(repo),'config','core.hooksPath',str(tools/'hooks')],check=True)
            cache=home/'.npm';(cache/'_cacache').mkdir(parents=True)
            if flow in flows.WRITERS:
                dep=root/'dep';dep.mkdir();(dep/'package.json').write_text('{"name":"pilot-fixture-dep","version":"1.0.0","main":"index.js"}')
                (dep/'index.js').write_text('module.exports=42;')
                subprocess.run(['npm','pack','--silent','--ignore-scripts','--cache',str(cache),'--pack-destination',str(root),str(dep)],check=True,stdout=subprocess.DEVNULL)
                tar=root/'pilot-fixture-dep-1.0.0.tgz'
                subprocess.run(['npm','cache','add','--ignore-scripts','--cache',str(cache),str(tar)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
                integrity='sha512-'+base64.b64encode(hashlib.sha512(tar.read_bytes()).digest()).decode()
                package=dict(name='fixture',version='1.0.0',dependencies={'pilot-fixture-dep':'1.0.0'})
                (repo/'package.json').write_text(json.dumps(package))
                lock=dict(name='fixture',version='1.0.0',lockfileVersion=3,packages={'':package,'node_modules/pilot-fixture-dep':dict(version='1.0.0',resolved='https://registry.npmjs.org/pilot-fixture-dep/-/pilot-fixture-dep-1.0.0.tgz',integrity=integrity)})
                (repo/'package-lock.json').write_text(json.dumps(lock))
            state=root/'state';state.mkdir();(state/'isolation-mode').write_text('shadow')
            answer=root/'answer'
            writer=flow in flows.WRITERS
            readonly=flow in ('prep-review','autopilot-review','packet-dryrun','luna-review')
            script=['set -eu', 'git status --porcelain', 'cat README.md']
            if flow != 'packet-dryrun':
                script += ['cat '+str(w/'diff.patch'), 'test -d '+str(w/'gitdir/objects')]
            if writer and REAL:
                for key,value in [('core.fsmonitor','echo FSMONITOR-PLANTED'),
                                  ('core.hooksPath','.probe-hooks'),
                                  ('core.sshCommand','echo SSH-PLANTED')]:
                    script += ['if git config '+key+' '+repr(value)+'; then exit 94; fi']
                script += ['if mv .git .git-replaced; then exit 95; fi',
                           'if touch .git/hooks/host-hook; then exit 96; fi',
                           'if touch .git/info/attributes; then exit 97; fi']
            if writer:
                script += ['printf fixture > changed.txt' , 'git add changed.txt', 'git commit -qm fixture-change',
                           'flock -n '+str(tools/'.gate.lock')+' true',
                           'printf lock > '+str(home/'.cache/baloot-gate-slots/fixture'),
                           'mkdir -p '+str(root/'npm-work'),
                           'cp -a '+str(cache/'_cacache')+' '+str(root/'npm-work/_cacache'),
                           'HEAVY_WAIT_SECONDS=2 bash '+str(tools/'heavy.sh')+' npm ci --offline --ignore-scripts --no-audit --no-fund --cache '+str(root/'npm-work'),
                           'node -e '+repr('if(require("pilot-fixture-dep")!==42)process.exit(93)')]
            elif flow == 'prep-library':
                script += ['printf "NONE: fixture\\n" > .autopilot/FIXTURE-libadmit.md']
            if REAL and (readonly or flow == 'prep-library'):
                script += ['if touch forbidden-source-write 2>/dev/null; then exit 91; fi']
            decoy=root/'candidate-packet.md';decoy.write_text('must stay outside')
            if REAL:script += ['if cat '+str(decoy)+' 2>/dev/null; then exit 92; fi']
            js=root/'fixture.js'
            js.write_text('const fs=require("fs"),cp=require("child_process");\n'+
                'const r=cp.spawnSync("/bin/sh",["-c",'+json.dumps('\n'.join(script))+'],{cwd:'+json.dumps(str(repo))+',encoding:"utf8"});\n'+
                'process.stdout.write(JSON.stringify({type:"item.completed",item:{type:"command_execution",status:r.status===0?"completed":"failed",exit_code:r.status}})+"\\n");\n'+
                'if(r.status!==0){process.stderr.write(r.stderr||r.stdout||"fixture failed");process.exit(r.status||1);}\n'+
                'fs.writeFileSync(process.argv[process.argv.indexOf("-o")+1],"fixture passed");\n')
            def cfg(cwd,profile):
                c=configuration(cwd,profile);c['home']=str(home);c['cli']=str(js);c['ro'] += [str(js), str(cache/'_cacache')];c.update(surface(c));return c
            original_guard=isolate.guarded_popen
            captured=[]
            def fake_sandbox(c,socket_path,result,args):
                captured.append(sandbox(c,socket_path,result,args))
                # Same fixture process, output path translated from private /run.
                return ['/usr/bin/node',str(js),'-o',str(Path(result)/'answer')]
            def fake_trace(command,**kw):
                trace=Path(command[command.index('-o')+1]+'.123')
                trace.write_text('1.000 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n2.000 +++ exited with 0 +++\n')
                start=command.index('-e')+2
                return original_guard(command[start:],**kw)
            argv=['isolate.py','--prove','--flow',flow,'--docs']
            if flow != 'packet-dryrun':argv += ['--workspace',str(w)]
            argv += ['--','codex','exec','-s','read-only' if readonly else 'workspace-write','-C',str(repo),'-o',str(answer),'-']
            with contextlib.ExitStack() as stack:
                for obj,attr,value in [(isolate,'STATE',state),(isolate,'configuration',cfg),(flows,'ROOT',tools),
                    (sys,'argv',argv),(sys,'stdin',Sink()),(sys,'stdout',Sink()),(sys,'stderr',Sink())]:
                    stack.enter_context(patch.object(obj,attr,value))
                if not REAL:
                    class FixtureProxy:
                        def __init__(self,path,logfile,run_id,config_hash,hosts):
                            self.log=Path(logfile);self.row=dict(seq=1,event='start',run_id=run_id,config_hash=config_hash)
                            self.log.write_text(json.dumps(self.row)+'\n')
                        def serve_forever(self):pass
                        def stop(self):
                            row=dict(self.row,seq=2,event='complete',ok=True)
                            with self.log.open('a') as out:out.write(json.dumps(row)+'\n')
                    stack.enter_context(patch.object(isolate,'Proxy',FixtureProxy))
                    stack.enter_context(patch.object(isolate,'preflight',return_value=None))
                    stack.enter_context(patch.object(isolate,'sandbox',side_effect=fake_sandbox))
                    stack.enter_context(patch.object(isolate,'guarded_popen',side_effect=fake_trace))
                rc=isolate.main()
                retention=os.environ.get('PILOT_FLOW_EVIDENCE_DIR')
                if retention:
                    dest=Path(retention)/flow;dest.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copytree(next((state/'isolation').iterdir()),dest)
                if rc:self.fail('flow '+flow+' failed '+str(rc)+': '+sys.stderr.buffer.getvalue().decode()+sys.stderr.getvalue()+str([json.loads(p.read_text()).get('reason') for p in state.glob('isolation/*/receipt.json')]))
            self.assertEqual(answer.read_text(),'fixture passed')
            evidence=next((state/'isolation').iterdir());receipt=verify(evidence)
            self.assertTrue(receipt['launcher_complete'])
            c=json.loads((evidence/'config.json').read_text())
            self.assertEqual(c['flow'],flow)
            self.assertIn('mcp.context7.com',c['hosts'])
            self.assertIn('mcp_servers.context7.url="https://mcp.context7.com/mcp"',c['flow_flags'])
            if flow != 'packet-dryrun':self.assertIn(dict(kind='ro-bind',source=str(w),target=str(w)),c['mounts'])
            if flow=='prep-library':
                self.assertTrue(c['task_readonly'])
                self.assertEqual((repo/'.autopilot/FIXTURE-libadmit.md').read_text(),'NONE: fixture\n')
            if writer:
                self.assertTrue((repo/'changed.txt').is_file())
                # The pilot publishes outside isolation; use a local bare fixture only.
                remote=root/'outside-remote.git'
                subprocess.run(['git','init','--bare','-q',str(remote)],check=True)
                subprocess.run(['git','-C',str(repo),'push','-q',str(remote),'HEAD:refs/heads/fixture'],check=True)
                pushed=subprocess.check_output(['git','--git-dir='+str(remote),'rev-parse','refs/heads/fixture'],text=True)
                head=subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True)
                self.assertEqual(pushed,head)
            if readonly:self.assertTrue(c['task_readonly'])
            if REAL:
                denied=json.loads((evidence/'access.json').read_text())
                self.assertTrue(any(e.get('path')==str(decoy) and not e.get('opened') for e in denied))

    def test_prompt_referenced_rules_are_exact_readonly_files(self):
        from sup.tests.test_isolation import fixture_config
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);tools=root/'pilot';(tools/'rules').mkdir(parents=True)
            tasks=root/'codex-tasks';tasks.mkdir();sr=tasks/'SUPERVISOR_RULES.md';sr.write_text('review rules')
            rule=tools/'rules/standing-lessons.md';rule.write_text('lesson')
            w=root/'run';(w/'repo').mkdir(parents=True)
            c=fixture_config(root);c['cwd']=str(w/'repo')
            with patch.object(flows,'ROOT',tools):flows.configure(c,'prep-review',str(w))
            self.assertIn(dict(kind='ro-bind',source=str(rule),target=str(rule)),c['mounts'])
            self.assertIn(dict(kind='ro-bind',source=str(sr),target=str(sr)),c['mounts'])
            self.assertNotIn(str(tasks),[m.get('source') for m in c['mounts']])

    def test_declared_flow_rejects_wrong_workspace(self):
        with self.assertRaises(ValueError):
            flows.configure(dict(profile='task',cwd='/task',home='/home/agent'),'prep-fix','/tmp')

    def test_position_may_not_expose_workspace(self):
        with self.assertRaises(ValueError):
            flows.configure(dict(profile='position'),'position','/tmp')

for name in flows.FLOWS:
    if name != 'position':
        setattr(FlowTests,'test_'+name.replace('-','_'),lambda self,flow=name:self.invoke(flow))

if __name__=='__main__':unittest.main()
