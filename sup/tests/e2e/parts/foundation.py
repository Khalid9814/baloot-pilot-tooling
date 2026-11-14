"""Scenario: foundation methods; dependencies resolve through the public entry."""


class FoundationMethods:
    def foundation(self):
        for family in (self._scenario_api.socket.AF_INET,self._scenario_api.socket.AF_INET6,self._scenario_api.socket.AF_UNIX):
            try:sock=self._scenario_api.socket.socket(family)
            except PermissionError:pass
            else:sock.close();raise AssertionError('kernel egress filter missing')
        for d in ('docs','docs/agents','scripts'): (self.repo/d).mkdir(parents=True,exist_ok=True)
        self.inputs=self._scenario_api.AgreementInputs();self.inputs.setUp();self.stack.callback(self.inputs.doCleanups)
        for name,body in self.inputs.files.items():
            target=self.repo/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(body)
        (self.repo/'docs/x.md').write_text('base\n')
        (self.repo/'scripts/file-size.py').write_text('from pathlib import Path\nassert len(Path("docs/x.md").read_text().splitlines()) < 600\n')
        (self.repo/'package.json').write_text(self._scenario_api.json.dumps({'scripts':{'verify:file-size':'python3 scripts/file-size.py'}}))
        self.command(['git','init','--bare','-q','-b','main',self.root/'origin.git'])
        self.git('init','-q','-b','main');self.git('config','user.name','E2E fixture');self.git('config','user.email','fixture@example.invalid')
        (self.repo/'.git/info/exclude').write_text('.autopilot/\n')
        self.git('add','.');self.git('commit','-qm','fixture base');self.git('remote','add','origin',str(self.root/'origin.git'));self.git('push','-q','origin','main')
        self.base=self.git('rev-parse','HEAD')
        self.producer=self._scenario_api.ProducerTests();self.producer.setUp();self.stack.callback(self.producer.doCleanups)
        p=self.producer;p.p.state=self.state;p.p.base=self.base;p.state=self.state
        p.p.agreements=self.tasks/'packet-agreements';p.agreements=p.p.agreements
        f=p.fixture;f.inputs['base']=self.base
        for agent in ('Codex','Claude'):
            cfgpath=f.d/(agent.lower()+'-isolation/config.json');cfg=self._scenario_api.json.loads(cfgpath.read_text());cfg['position']['base']=self.base;cfgpath.write_text(self._scenario_api.json.dumps(cfg));f.reseal(agent)
        self.slice=p.slice
        self.next=dict(self.slice,slice_id='NEXT',order=2,title='Dependent task',objective='objective of NEXT',expected_files=['docs/next.md'],depends_on=['S1'],depends_on_resolved=['S1'])
        self.plan=dict(version='v53',generated='2026-11-13',execution_policy={'packet_agreement':True},slices=[self.slice,self.next])
        self.inputs.row.update(self.slice);self.inputs.plan['slices']=[self.inputs.row];self.inputs.base=self.base;self.inputs.save_plan()
        self.inputs.files={name:(self.repo/name).read_text() for name in self.inputs.files}
        self.args=self._scenario_api.SimpleNamespace(root=self._scenario_api.TREE,state=self.state,repo=self.repo,plan=self.inputs.root/'master-plan.json',
            completions=self.tasks/'completions.tsv',evidence_dir=self.inputs.root/'agreement-inputs',agreements=p.agreements,ledger=self.tasks/'ledger',chain=self.tasks/'chain')
        self.args.plan.write_text(self._scenario_api.json.dumps(self.plan));self.args.ledger.write_text('synthetic authority\n');self.args.chain.write_text('synthetic transport fixture\n')
        self.penv=self._scenario_api.PN.Env(self.state,[],[],lambda n:False,lambda base:0 if base==self.base else None,
             lambda path:self.command(['bash',self._scenario_api.TREE/'sup/packet-hash.sh',path]).stdout.strip(),lambda sid,paths:(0,'RESULT: CLEAR (complete fixture census)'))
        self.penv.agreement=lambda s,packet,base:p.p.validate(p.agreements/s['slice_id'],s,packet)
        data=dict(created=False,merges=0,comments={},files=[dict(filename='docs/x.md')],required=[dict(context='quality',integration_id=7)],runs=[],jobs=[],checks=[],merge_sha='')
        data['pr']=dict(number=7,state='open',title='',body='',created_at='2026-11-13T00:00:00Z',user=dict(login='fixture'),head=dict(sha=self.base,ref='codex/s1',repo=dict(full_name='Khalid9814/baloot-platform')),base=dict(ref='main',sha=self.base,repo=dict(full_name='Khalid9814/baloot-platform')))
        self.save_db(data)
        self.env['FIXTURE_ORIGIN']=str(self.root/'origin.git')
        shim=self.bin/'git'
        shim.write_text('''#!/bin/bash
original=("$@"); while [ "${1:-}" = -c ] || [ "${1:-}" = -C ]; do shift 2; done
if [ "$*" = "remote get-url origin" ]; then echo https://github.com/Khalid9814/baloot-platform.git
elif [ "${1:-}" = fetch ]; then exec /usr/bin/git -c "url.$FIXTURE_ORIGIN.insteadOf=https://github.com/Khalid9814/baloot-platform.git" "${original[@]}"
else exec /usr/bin/git "${original[@]}"; fi
''');shim.chmod(0o755)
        self.artifact(self.args.plan,self.repo/'AGENTS.md',self.root/'github.json')
