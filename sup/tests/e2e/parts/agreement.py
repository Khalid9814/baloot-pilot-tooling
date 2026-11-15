"""Scenario: agreement methods; dependencies resolve through the public entry."""


class AgreementMethods:
    def agreement_inputs(self):
        manifest=self.args.evidence_dir/'S1.json';raw=manifest.read_bytes()
        self._scenario_api.require(not self._scenario_api.json.loads(raw)['open_questions'],'unexpected unresolved authority')
        self.inputs.generate(output_dir=self.args.evidence_dir)
        self._scenario_api.require(manifest.read_bytes()==raw,'absent-only input changed')
        self.directory=self._scenario_api.Path(self.out['directory']);inputs=self._scenario_api.pa.document(self.directory/'inputs.md')[0]
        self._scenario_api.require(inputs['base']==self.base and inputs['objective_intent']==self.slice['objective'],'input binding differs')
        self.artifact(manifest,self.directory/'inputs.md',*self.directory.glob('evidence-*.md'))

    def debate(self):
        status_path=self.directory/'status.json'
        status=self._scenario_api.json.loads(status_path.read_text())
        self._scenario_api.require(status['slice_id']==self.slice['slice_id'] and status['status']==self.out['status']=='agreed',
                                   'retained debate status differs from CLI summary')
        self._scenario_api.require('rounds' not in self.out,'CLI summary republishes complete round inventories')
        self._scenario_api.require([r['status'] for r in status['rounds']]==['disagreed','agreed'],'not a two-round debate')
        positions=[]
        for agent in ('codex','claude'):
            path=self.directory/f'round-2/{agent}/{agent}-position.md';meta,body=self._scenario_api.pa.document(path)
            self._scenario_api.require(meta['field_decisions']['APPROACH']['action']=='ADOPT','missing ADOPT convergence')
            positions.append(path)
        self.artifact(status_path,self.directory/'round-1/codex-position.md',self.directory/'round-1/claude-position.md',*positions)

    def assent(self):
        self.packet=self.producer.p.packet_path(self.slice)
        self.digest=self.penv.packet_hash(self.packet)
        self.agreement=self.producer.p.validate(self.producer.agreements/'S1',self.slice,self.packet)
        self._scenario_api.require(self.agreement['packet_sha256']==self._scenario_api.sha(self.packet.read_bytes()),'assents bind different packet')
        self.artifact(self.packet,self.directory/'agreement.md',self.directory/'comparison.md',*self.directory.glob('*assent*'))

    def replay(self):
        p=self.producer
        provider=self._scenario_api.SimpleNamespace(inputs={},agreement_directory=lambda:p.agreements,
            file=lambda path,missing=None:self._scenario_api.Path(path).read_bytes() if self._scenario_api.Path(path).is_file() else missing,api=lambda path:p.posted[int(path.rsplit('/',1)[1])],
            owner=self.inputs.owner,task_document=lambda source,digest:self._scenario_api.sources.read_tasks(source,digest),git=lambda *args:self.command(['git',*args]))
        actual=self._scenario_api.plan_agreement.check(provider,self.slice,self.packet,self.base)
        self._scenario_api.require(actual==self.agreement,'sealed replay differs from producer')
        import integration_scope
        provider.state=self.state;provider.repo=self.repo
        provider.pr=lambda pr:dict(body='TASK_CODE: S1',title='Synthetic S1')
        provider.queue_inventory=lambda:[]
        with self._scenario_api.patch('plan_evidence.Provider',return_value=provider),self._scenario_api.patch('plan_overlays.load_effective',return_value=self.plan):
            self._scenario_api.require(integration_scope.scope(self.state,self.repo,7)==self.slice['expected_files'],
                    'integration adapter refused modern debate')
        self.replay_provider=provider
        self.artifact(self.packet,self.producer.agreements/'S1/agreement.md')

    def dry_run(self,packet):
        # Only the external OS/model launch is scheduled. The actual shell
        # producer does git checkout, census, classification and receipt writes.
        response=self.work/'scope-response.json';response.write_text(self._scenario_api.json.dumps(dict(version=2,complete=True,blockers=[],findings=[],notes=[])))
        timeout=self.bin/'timeout'
        timeout.write_text('''#!/usr/bin/python3
import os,subprocess,sys
args=sys.argv[1:]
if any(x.endswith('/isolate.py') for x in args):
 out=args[args.index('-o')+1]
 result=subprocess.run(['codex','fixture-dryrun'],capture_output=True,text=True)
 if result.returncode:sys.exit(result.returncode)
 open(out,'w').write(result.stdout);sys.exit(0)
os.execv('/usr/bin/timeout',['timeout',*args])
''');timeout.chmod(0o755)
        try:self.command(['bash',self._scenario_api.TREE/'sup/packet-dryrun.sh',packet],env=dict(self.env,E2E_MODEL_RESPONSE=str(response)))
        finally:timeout.unlink()

    def receipt(self):
        path=self.state/'packet-ok'/self.digest
        from packet_receipt import load
        row=load(self.state,self.digest,self.packet.read_text())
        self._scenario_api.require(row['report']['verdict']=='SCOPE_OK' and row['complete'],'producer receipt differs')
        self.artifact(path,self.state/'packet-dryrun'/self.digest)
