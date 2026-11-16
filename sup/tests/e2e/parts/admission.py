"""Scenario: admission methods; dependencies resolve through the public entry."""


class AdmissionMethods:
    def legacy_scope(self):
        from packet_scope import parse_expected
        raw='TASK_CODE: LEGACY\n**EXPECTED_FILES:** ["docs/unrelated.md"]\n'
        path=self.state/'dedicated-queue/legacy.md';path.parent.mkdir();path.write_text(raw)
        try:
            paths,bad=parse_expected(raw.splitlines())
            chosen=self._scenario_api.PN.evaluate(self.plan,[],self.penv)
            evidence=self.work/'legacy-chooser.json';evidence.write_text(self._scenario_api.json.dumps(chosen,indent=2))
            self.artifact(path,evidence)
            self._scenario_api.require(paths==['docs/unrelated.md'] and not bad and chosen['result']=='ADMIT',chosen)
            path.write_text('TASK_CODE: LEGACY\n**EXPECTED_FILES:** docs/unrelated.md or another file\n')
            malformed=self._scenario_api.PN.evaluate(self.plan,[],self.penv)
            self._scenario_api.require(malformed['result']=='ADMIT' and malformed['quarantined_queue'],malformed)
            self._scenario_api.require(list(self.state.glob('ALERTS-queue-packet-*.json')),'missing packet quarantine alert')
            path.write_text('TASK_CODE: LEGACY\nEXPECTED_FILES: '+self._scenario_api.json.dumps(self.slice['expected_files'])+'\n')
            overlapping=self._scenario_api.PN.evaluate(self.plan,[],self.penv)
            self._scenario_api.require(overlapping['result']!='ADMIT' and 'queued task LEGACY' in self._scenario_api.json.dumps(overlapping),overlapping)
        finally:
            # Explicit fixture migration/removal, never a waived unknown scope.
            path.unlink()

    def queue_receipt(self):
        # Real shell, readiness and chooser consume the same production receipt.
        pilot=self.root/'queue-pilot';pilot.mkdir();(pilot/'sup').symlink_to(self._scenario_api.TREE/'sup')
        (pilot/'baloot-state').symlink_to(self.state)
        overlap=self.work/'overlap-transport/overlapcheck.py';overlap.parent.mkdir()
        overlap.write_text('print("RESULT: CLEAR (complete fixture census)")\n')
        script=(self._scenario_api.TREE/'sup/queue-gate.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(pilot)).replace('/home/khalid/work/baloot-platform',str(self.repo)).replace('/home/khalid/work/codex-tasks/devtools/overlapcheck.py',str(overlap))
        gate=self.work/'queue-gate.sh';gate.write_text(script)
        path=self.state/'packet-ok'/self.digest;raw=path.read_bytes();row=self._scenario_api.json.loads(raw)
        observations=[]
        variants={'multiline':self._scenario_api.json.dumps(row,indent=2),'empty':'','malformed':'{} trailing',
                  'wrong-hash':self._scenario_api.json.dumps(dict(row,packet_sha256='0'*64)),
                  'wrong-base':self._scenario_api.json.dumps(dict(row,base='0'*40)),
                  'incomplete':self._scenario_api.json.dumps(dict(row,complete=False)),
                  'stale-report':self._scenario_api.json.dumps(dict(row,report_sha256='0'*64)),
                  'override-without-proof':self._scenario_api.json.dumps(dict(row,report=None,report_sha256=None))}
        try:
            for variant,body in variants.items():
                path.write_text(body)
                with self._scenario_api.patch.dict(self._scenario_api.os.environ,CODEX_TASKS_DEVTOOLS=str(overlap.parent),PILOT_REPO=str(self.repo)):
                    facts=self._scenario_api.queue_readiness.observe(self.packet,self.state)
                shell=self.command(['bash',gate,self.packet],check=False)
                chosen=self._scenario_api.PN.evaluate(self.plan,[],self.penv)
                good=variant=='multiline'
                self._scenario_api.require(facts['ready']==good,(variant,facts))
                self._scenario_api.require(shell.returncode==(0 if good else 1),(variant,shell.stdout,shell.stderr))
                self._scenario_api.require((chosen['result']=='ADMIT')==good,(variant,chosen))
                observations.append(dict(variant=variant,readiness=facts,shell_rc=shell.returncode,chooser=chosen['result']))
        finally:path.write_bytes(raw)
        # Retry receipts bind original bytes; all scheduling checks see effective
        # fields. Assert the actual shell->receipt process boundary as well.
        from packet_retry import envelope
        from plan_inputs import quarantine_alerts
        original=self.packet.read_bytes()
        retry=self.state/'priority-queue/retry.md';retry.parent.mkdir(exist_ok=True)
        candidate=original.splitlines(keepends=True)
        candidate.insert(1,b'REQUEUED: 1\n')
        retry.write_bytes(envelope(self.state,b''.join(candidate),original))
        checker=self.work/'receipt-boundary.py'
        checker.write_text('import hashlib,runpy,sys\nfrom pathlib import Path\n'
            'sys.path.insert(0,'+repr(str(self._scenario_api.TREE/'sup'))+')\n'
            'assert hashlib.sha256(Path(sys.argv[4]).read_bytes()).hexdigest()==sys.argv[3], "receipt must consume original bytes"\n'
            'runpy.run_path('+repr(str(self._scenario_api.TREE/'sup/packet_receipt.py'))+',run_name="__main__")\n')
        retry_gate=self.work/'retry-gate.sh'
        retry_gate.write_text(script.replace('"$D/sup/packet_receipt.py"',str(checker)))
        with self._scenario_api.patch.dict(self._scenario_api.os.environ,CODEX_TASKS_DEVTOOLS=str(overlap.parent),PILOT_REPO=str(self.repo)):
            self._scenario_api.require(self._scenario_api.queue_readiness.observe(retry,self.state)['ready'],'retry readiness held')
        result=self.command(['bash',retry_gate,retry],check=False)
        self._scenario_api.require(result.returncode==0,(result.stdout,result.stderr))
        retry.unlink()
        invalid=b'TASK_CODE: BAD\nEXPECTED_FILES: choose a file\n'
        retry.write_bytes(envelope(self.state,invalid.splitlines(keepends=True)[0]+b'REQUEUED: 1\n'+b''.join(invalid.splitlines(keepends=True)[1:]),invalid))
        before=set(self.state.glob('ALERTS-queue-packet-*.json'))
        for _ in range(2):
            result=self.command(['bash',gate,retry],check=False)
            self._scenario_api.require(result.returncode==1,'malformed retry ran')
        alerts=set(self.state.glob('ALERTS-queue-packet-*.json'))-before
        self._scenario_api.require(len(alerts)==1,'retry alert identity changed with temp path')
        alert=alerts.pop();self._scenario_api.require(self._scenario_api.json.loads(alert.read_text())['packet']=='priority-queue/retry.md','retry alert lost source identity')
        retry.unlink();self._scenario_api.PN.evaluate(self.plan,[],self.penv)
        self._scenario_api.require(self._scenario_api.json.loads(alert.read_text())['status']=='RESOLVED','removed retry alert stayed active')
        self._scenario_api.require(not quarantine_alerts(self.state),'queue alert still active')
        self.artifact(retry_gate,checker,alert)
        observation=self.work/'queue-consumers.json';observation.write_text(self._scenario_api.json.dumps(observations,indent=2))
        self.artifact(self.packet,path,observation)

    def admit(self):
        chosen=self._scenario_api.PN.evaluate(self.plan,[],self.penv)
        self._scenario_api.require(chosen['result']=='ADMIT',chosen)
        self._scenario_api.PN.publish_admission(self.work,chosen['slice'],self.penv)
        self._scenario_api.require((self.work/'task-packet.md').read_bytes()==self.packet.read_bytes(),'packet changed in handoff')
        self._scenario_api.require((self.work/'chosen-item.txt').read_text().splitlines()[0]=='S1','wrong chosen identity')
        self.lease=self._scenario_api.task_custody.reserve_task(self.state,self.packet.read_text(),'khalidWorks',self._scenario_api.os.getpid())
        self.artifact(self.work/'task-packet.md',self.work/'chosen-item.txt',self.state/'task-leases/S1.json',self.state/'plan-admissions.jsonl')

    def sync(self):
        from sup.tests.sync_landing_smoke import smoke
        smoke(self._scenario_api.TREE,self._scenario_api.Path(self._scenario_api.os.environ['PILOT_TEST_TOOLS_ROOT']),self.root/'sync-bootstrap')
        self.artifact(self.root/'sync-bootstrap/sync-smoke.json')
        import decision_inventory
        # These exact authoritative bytes cross a transport stub; reconciliation
        # remains the production consumer, including absence/deletion semantics.
        snapshot=decision_inventory.snapshot(self.state)
        raw=self._scenario_api.json.dumps(snapshot)
        decision_inventory.reconcile(self.worker,self._scenario_api.json.loads(raw))
        source=self.state/'task-leases/S1.json'
        replica=self.worker/'task-leases/S1.json'
        # Task custody is not a decision-inventory member; worker receives it via
        # the state-generation archive in the real deployment. Retain transport
        # bytes explicitly for the two-host exclusivity check below.
        self._scenario_api.shutil.copytree(self.state/'task-leases',self.worker/'task-leases',dirs_exist_ok=True)
        self._scenario_api.require(replica.read_bytes()==source.read_bytes(),'two-host lease handoff differs')
        try:self._scenario_api.task_custody.reserve(self.worker,self.packet.read_text(),'sknana',self._scenario_api.os.getpid())
        except ValueError:pass
        else:raise AssertionError('worker duplicated task custody')
        self.artifact(source,replica)
