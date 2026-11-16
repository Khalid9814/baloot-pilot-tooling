"""Scenario: execution methods; dependencies resolve through the public entry."""


class ExecutionMethods:
    def phase_a(self):
        from sup.tests.task_close_fixture import prepare_scenario_run
        prepare_scenario_run(self)
        self.git('checkout','-qb','codex/s1')
        (self.repo/'.autopilot').mkdir()
        self._scenario_api.shutil.copy2(self.work/'task-packet.md',self.repo/'.autopilot/task-packet.md')
        self.admission=self.repo/'.autopilot/S1-libadmit.md'
        self.admission.write_text('LIBRARY_ADMISSION: fixture documents | Python@3.12 | pathlib.Path | installed docs | docs/x.md\n')
        (self.root/'archive/S1').mkdir(parents=True)
        self._scenario_api.shutil.copy2(self.admission,self.root/'archive/S1/latest.md')
        (self.work/'writer.md').write_text('Implement the approved documentation change.\n')
        response=self.work/'phase-a-response.json'
        response.write_text(self._scenario_api.json.dumps(dict(verdict='ADMITTED',paths=[],admission_sha256=self._scenario_api.sha(self.admission.read_bytes()),reason='Existing admission covers the writer')))
        code='\n'.join(self._scenario_api.function(n) for n in ('task_effect','task_fence','lease_publish','claim_fence','phase_a_identity','la_get','writer_admission_before','writer_admission_recover','writer_admission_after'))+'''
codex_run(){ task_effect "" writer codex fixture-phase-a > "$3"; }
writer_admission_before "$PILOT_REPO" "$W/writer.md"
writer_admission_after
'''
        self.shell(code,env=dict(E2E_MODEL_RESPONSE=str(response),
            TASK_LEASE_RECORD=(self.state/'task-leases/S1.json').read_text(),SLOT='1'))
        receipt=self._scenario_api.json.loads((self.work/'writer-admission.out').read_text())
        self._scenario_api.require(receipt['admission_sha256']==self._scenario_api.sha(self.admission.read_bytes()) and not (self.repo/'.autopilot/round-verdict.json').exists(),'phase A wrote repair verdict or lost archive binding')
        self.artifact(self.admission,self.work/'writer-admission.out',self.work/'libadmit-frozen.md')

    def writer(self):
        response=self.work/'writer-response.json'
        response.write_text(self._scenario_api.json.dumps(dict(verdict='CHANGED',paths=['docs/x.md'],reason='Implemented the approved fixture documentation')))
        # The scheduled external model response still comes through the actual
        # Task publisher child/GO boundary; no paid model process is invoked.
        self.shell(self._scenario_api.function('task_effect')+'\ntask_effect "" writer codex fixture-writer\n',
            env=dict(E2E_MODEL_RESPONSE=str(response),TASK_LEASE_RECORD=(self.state/'task-leases/S1.json').read_text()))
        (self.repo/'docs/x.md').write_text('base\nApproved fixture documentation.\n')
        self._scenario_api.shutil.copy2(response,self.repo/'.autopilot/round-verdict.json')
        (self.repo/'.autopilot/pr-title.txt').write_text('docs: fixture work (S1)\n')
        (self.repo/'.autopilot/pr-body.md').write_text('(S1)\n'+self.admission.read_text())
        self.git('add','docs/x.md');self.git('commit','-qm','docs: implement fixture (S1)')
        self.head=self.git('rev-parse','HEAD')
        code=self._scenario_api.function('writer_admission_after')+'\nwriter_admission_after\n'+self._scenario_api.function('fix_verdict')+'\nfix_verdict .autopilot/round-verdict.json\n'
        result=self.shell(code)
        self._scenario_api.require(result.stdout.strip()=='CHANGED','real verdict consumer did not classify writer')
        self.artifact(self.repo/'.autopilot/round-verdict.json',self.repo/'.autopilot/pr-body.md')

    def frozen_body(self):
        # Known repair path: actual writer's proposed replacement body omits
        # frozen entries. Feed it to the production deterministic consumer.
        # This historical body-consumer seam does not qualify publisher fencing.
        # Actual Task GO is exercised by push/create and terminal drain below.
        bad=self.repo/'.autopilot/pr-body-update.md';bad.write_text('(S1)\n')
        current=self.repo/'.autopilot/pr-body-current.md';current.write_text('(S1)\n'+self.admission.read_text())
        used=self.work/'selfcheck-repair-used';used.touch()
        code='\n'.join(self._scenario_api.function(n) for n in ('nochange_snapshot_tree','author_selfcheck_key','author_selfcheck_once','author_selfcheck'))+'''
publication_gate(){ python3 scripts/file-size.py; }
claim_fence(){ [ -f "$S/task-leases/S1.json" ]; }
lease_publish(){ "$@"; }
author_selfcheck 7
'''
        try:
            result=self.shell(code,check=False)
            log=self.work/'selfcheck.log'
            self.artifact(bad,self.admission,log)
            if result.returncode and 'LIBRARY_ADMISSION missing or not repeated' in log.read_text():
                raise self._scenario_api.ExpectedDefect('real prep replacement-body handoff omits frozen admission and refuses after the spent repair opportunity')
            self._scenario_api.require(result.returncode==0,result.stdout+result.stderr)
            self._scenario_api.require(self.admission.read_text().strip() in bad.read_text(),'successful handoff lost frozen entries')
        finally:
            bad.unlink(missing_ok=True);current.unlink(missing_ok=True);used.unlink(missing_ok=True)

    def local_gate(self):
        body=self.repo/'.autopilot/pr-body.md'
        self.command(['python3',self._scenario_api.TREE/'sup/author_selfcheck.py',self.repo,self.packet,body,self.admission,self.work/'absent-guidance'])
        result=self.command(['python3','scripts/file-size.py'])
        log=self.work/'gate.log';log.write_text('python3 scripts/file-size.py rc=0\n'+result.stdout)
        # The tiny gate command is the external executor boundary. Its complete
        # manifest is validated by record-gate-pass before any publication.
        from sup.tests.gate_manifest_fixture import write as gate_manifest
        gate_manifest(log,self.head)
        self.command(['python3',self._scenario_api.TREE/'sup/record-gate-pass.py','--state',self.state,'--head',self.head,'--branch','codex/s1','--log',log,'--mode','heavy'])
        self.artifact(log,self._scenario_api.Path(str(log)+'.manifest.json'),self.state/'heavy-gate-pass.tsv')

    def push(self):
        # Use prep's actual guarded push function. Only app-sized gate execution
        # and remote observation are injected, with the exact current SHA.
        from sup.tests.task_close_fixture import install_transport
        install_transport(self)
        functions='\n'.join(self._scenario_api.function(n) for n in ('task_effect','task_fence','lease_publish','claim_fence','publication_gate','published_head_matches','ensure_draft','gpush'))
        code=functions+'''
fixpr=""; adopt=""; newpr=""; br=codex/s1; TASK_BASE_BRANCH=main
setup_tree(){ return 0; }
author_selfcheck(){ python3 "$D/sup/author_selfcheck.py" "$PILOT_REPO" "$W/task-packet.md" .autopilot/pr-body.md .autopilot/S1-libadmit.md "$W/absent-guidance"; }
local_gate(){ python3 scripts/file-size.py; }
record_gate_pass(){ return 0; }
gpush -q -u origin HEAD
'''
        custody=(self.state/'task-leases/S1.json').read_text()
        self.shell(code,env=dict(TASK_LEASE_RECORD=custody,SLOT='1'))
        remote=self.command(['git','--git-dir',self.root/'origin.git','rev-parse','refs/heads/codex/s1']).stdout.strip()
        self._scenario_api.require(remote==self.head,'guarded push published a different head')
        publications=list((self.state/'task-publications'/self.lease['generation']).glob('*.json'))
        self._scenario_api.require(any(self._scenario_api.json.loads(path.read_text()).get('kind')=='publish' and
            self._scenario_api.json.loads(path.read_text()).get('phase')=='completed' for path in publications),
            'guarded initial push did not retain actual Task publisher completion')
        self._scenario_api.require(any(self._scenario_api.json.loads(path.read_text()).get('kind')=='writer' and
            self._scenario_api.json.loads(path.read_text()).get('phase')=='completed' for path in publications),
            'scheduled writer did not retain actual Task publisher completion')
        record=self.work/'published-head';record.write_text(remote+'\n');self.artifact(record)
        self.artifact(*publications)

    def pr_create(self):
        provider=self.replay_provider;provider.open_prs=[];provider.merged=[]
        from sup.tests.plan_receipt_fixture import Qualification
        approved=dict(self.plan,enforcement_status='VERIFIED',authority=dict(status='APPROVED fixture'))
        q=Qualification(self.root/'recovery-qualification',self._scenario_api.json.dumps(approved).encode())
        receipt=q.write(q.tasks/'plan-enforcement-receipt.md')
        # Substitute immutable fixture authority and external transports. The
        # real executable/receipt/owner-chain verifiers now run during recovery.
        with q.activate(self._scenario_api.ap.chooser()),self._scenario_api.patch.object(self._scenario_api.Provider,'__init__',lambda obj,*args:obj.__dict__.update(provider.__dict__)),self._scenario_api.patch('plan_overlays.load_effective',return_value=q.plan):
            self._scenario_api.task_custody.initial_authority(self.state,self.repo,dict(task_code='S1',values=dict(TASK_WORK_BRANCH='codex/s1')))
            run=self._scenario_api.Path(self.lease['run'])
            values={k:'' for k in self._scenario_api.task_custody.INITIAL_FIELDS}
            values.update(W=str(run),SLOT='1',PLAN_NEXT='S1',TASK_BASE_BRANCH='main',TASK_WORK_BRANCH='codex/s1',
                          TASK_LEASE_RECORD=self._scenario_api.json.dumps(self.lease),LA_EPOCH='1')
            job=self._scenario_api.task_custody.initial_save(self.state,values)
            (job.parent/'00-corrupt.json').write_text('{broken')
            resumed=self._scenario_api.task_custody.initial_next(self.state,1)
            self._scenario_api.require(str(run) in resumed and 'LA_EPOCH=1' in resumed,'corrupt job prevented exact recovery of valid job')
            self.artifact(job,self.state/'ESCALATE-initial-00-corrupt.json')
            receipt.write_text('{}')
            try:self._scenario_api.task_custody.initial_authority(self.state,self.repo,dict(task_code='S1',values=dict(TASK_WORK_BRANCH='codex/s1')))
            except ValueError as error:self._scenario_api.require('plan no longer executable' in str(error),'wrong executability refusal')
            else:raise AssertionError('recovery accepted invalid enforcement receipt')
            q.write(receipt)
            blocked=dict(self.slice,owner_gate=True,owner_gate_item='OWNER-PENDING')
            plan=dict(q.plan,slices=[blocked,dict(slice_id='OWNER-PENDING',kind='OWNER',order=2)])
            with self._scenario_api.patch('plan_overlays.load_effective',return_value=plan):
                try:self._scenario_api.task_custody.initial_authority(self.state,self.repo,dict(task_code='S1'))
                except ValueError as error:self._scenario_api.require('owner_gate_item' in str(error),'wrong recovery refusal')
                else:raise AssertionError('recovery skipped pending owner authority')
        # Resume the exact retained checkout observed above. Later create,
        # merge and terminal observation now share the canonical Task run.
        self.repo=run/'repo';self.args.repo=self.repo
        self.replay_provider.repo=self.repo
        self.admission=self.repo/'.autopilot/S1-libadmit.md'
        self.env['PILOT_REPO']=str(self.repo)
        from sup.tests.task_close_fixture import install_transport
        install_transport(self)
        canonical=self._scenario_api.json.loads((self.state/'task-leases/S1.json').read_text())
        self._scenario_api.require(self.repo==self._scenario_api.Path(canonical['run'])/'repo' and
            self.git('rev-parse','HEAD')==self.head,'resumed Task checkout/head differs')
        self._scenario_api.require((self.repo/'.autopilot/task-packet.md').read_bytes()==self.packet.read_bytes(),
            'resumed Task checkout changed admitted packet')
        self.artifact(receipt,q.tasks/'owner-answers.chain.tsv',q.checkpoint)
        source=self._scenario_api.read_prep((self._scenario_api.TREE/'prep.sh'))
        start=source.index('url=""\nfor try in 1 2 3; do')
        end=source.index('\nnewpr=${url##*/};',start)
        # Execute the entire production creation/reconciliation loop.
        functions='\n'.join(self._scenario_api.function(n) for n in
            ('task_effect','task_fence','lease_publish','claim_fence',
             'initial_pr_matches','repair_create_pr','repair_creation_ready'))
        # Keep the actual living Task holder and generation from the preceding
        # custody seam. Python creation transport uses the executable GH adapter,
        # actual claim protocol and retained creation receipt in this private S.
        context='\nTASK_BASE_BRANCH=main; PRIO_LABEL=""; PLAN_NEXT=S1; SLOT=1\nTASK_LEASE_RECORD=$(cat "$S/task-leases/S1.json")\n'
        code=functions+context+'\n_create_fixture() {\n'+source[start:end]+'''

printf '%s\\n' "$url" > "$W/pr-url"
}
_create_fixture || { cat "$W/pr-create.err" >&2; exit 1; }
'''
        result=self.shell(code,env=dict(BALOOT_HOST='khalidWorks'))
        lifecycle=self._scenario_api.json.loads((self.state/'pr-lifecycle-7.json').read_text())
        self._scenario_api.require(lifecycle['rounds']['baseline']==0 and lifecycle['rounds']['attempts']==[],
                                   'fresh creation accounting was not initialized exactly once')
        created=[row for row in map(self._scenario_api.json.loads,(self.root/'gh.jsonl').read_text().splitlines())
                 if row[:2]==['pr','create']]
        self._scenario_api.require(len(created)==1,'creation did not perform exactly one actual provider POST')

        data=self.db();pr=data['pr']
        self._scenario_api.require(data['created'] and pr['head']['sha']==self.head and pr['head']['ref']=='codex/s1','PR binding differs')
        self._scenario_api.require(pr['draft'] and set(pr['labels'])=={'autopilot','autopilot:preparing'} and '(S1)' in pr['body'],'PR handoff differs')
        publications=list((self.state/'task-publications'/self.lease['generation']).glob('*.json'))
        self._scenario_api.require(any(self._scenario_api.json.loads(path.read_text()).get('kind')=='create' and
            self._scenario_api.json.loads(path.read_text()).get('phase')=='completed' for path in publications),
            'initial PR creation did not retain actual Task publisher completion')
        self._scenario_api.task_custody.update(self.state,'S1',self.lease['generation'],pr=7,phase='bound')
        # Hand the real local-gate transcript through the primary evidence
        # producer/consumer contract, rather than inventing a preparation row.
        from primary_evidence import collection,seal,verify
        evidence=self.state/'evidence-7.md';self._scenario_api.shutil.copy2(self.work/'gate.log',evidence)
        collection(evidence,7,self.head,'begin');seal(evidence,7,self.head,self.work.name)
        self._scenario_api.require(verify(evidence,7,self.head),'prep evidence is not producer/head bound')
        collection(evidence,7,self.head,'done')
        self.artifact(self.root/'github.json',self.work/'pr-url',self.state/'task-leases/S1.json',evidence,self._scenario_api.Path(str(evidence)+'.identity.json'),self.state/'primary-evidence-collection-7.json')
        self.artifact(*publications)
