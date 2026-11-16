"""Scenario: completion methods; dependencies resolve through the public entry."""


class CompletionMethods:
    def merge_record(self):
        import merge_record
        from plan_next_parts import pr_binding
        from plan_locks import Locks
        from sup.tests.task_close_fixture import install_transport
        install_transport(self)
        # Retain the actual admission, current published head and owned lock
        # through production binders; none of these records grants Completion.
        body=self.repo/'.autopilot/pr-body.md'
        pr_binding.prepare_body(self.state,'S1',self.packet,body)
        self.command(['gh','pr','edit','7','--body-file',body])
        remote=self._scenario_api.json.loads(self.command(['gh','pr','view','7',
            '--json','number,state,headRefOid,headRefName,baseRefName,body']).stdout)
        pr_binding.bind(self.state,'S1',self.packet,7,remote,self.head,'codex/s1','main')
        self.close_locks=self.args.plan.parent/'locks'
        locks=Locks(self.close_locks,self._scenario_api.time.time(),[],lambda _:'OPEN',
                    lambda _:True,state=self.state)
        locks.acquire('S1',['docs/x.md'])
        owned=[row for _,row in locks.records() if row['slice_id']=='S1']
        # Fixture-only canonical setup: capture the production lock rows under
        # the actual claim mutex. Immutable custody APIs remain unchanged.
        from task_close import records as close_records
        with close_records.locked(self.state):
            current=close_records.current(self.state,'S1',self.lease['generation'])
            close_records.save(self.state/'task-leases/S1.json',dict(current,lock_rows=owned,
                lock_directory=str(self.close_locks)))
        locks.bind('S1',7,state=self.state,task_generation=self.lease['generation'],
                   packet_sha256=self._scenario_api.sha(self.packet.read_bytes()),expected_rows=owned)
        foreign=locks.acquire('OTHER',['docs/foreign.md'])[0]
        self.close_foreign=(foreign,foreign.read_bytes())
        self.artifact(self.state/'plan-pr-agreements/7.json',*self.close_locks.glob('*.json'))
        # The caller supplies a fixture plan, rather than the fixed live v53
        # installation. Writer and subsequent Completion checks remain real.
        merge_record.write_record(self.state,7,self.head,self.repo,self.args.plan)
        self._scenario_api.require('MERGE_RECORD:' in self.db()['pr']['body'],'record was not read back into PR body')
        record=self.state/'merge-records'/f'7-{self.head}.json'
        self._scenario_api.require(self._scenario_api.json.loads(record.read_text())['agreement']['sha256']==self._scenario_api.sha((self.producer.agreements/'S1/agreement.md').read_bytes()),'merge record dropped upstream agreement')
        self.artifact(record,record.with_suffix('.published.json'))

    def merge_slot(self):
        import merge_enforcement
        from task_close import accounting
        engine=self.engine()
        self._scenario_api.require(engine.merge_ready(7),'real modern-task merge_ready refused: '+str(engine.problems))
        merge_enforcement.candidate(self.repo,self.state,7)
        source=self._scenario_api.read_baloot(self._scenario_api.TREE/'baloot.sh')
        def shell_function(name):
            start=source.index(name+'() {');return source[start:source.index('\n}\n',start)+3]
        lease=self._scenario_api.json.loads((self.state/'task-leases/S1.json').read_text())
        self.slot_accounting=accounting.admit(self.state,7,lease['run'],
            'Khalid9814/baloot-platform','codex/s1',self.head)
        self._scenario_api.require(self.slot_accounting['status']=='ok',self.slot_accounting)
        accounting.marker(self.state,7,self.slot_accounting['generation'],'reviewed',self.head)
        # The external GitHub squash boundary executes real local Git.
        self.git('checkout','-q','main');self.git('merge','--squash','codex/s1');self.git('commit','-qm','fixture squash (S1)');self.merge_sha=self.git('rev-parse','HEAD');self.git('checkout','-q','codex/s1')
        data=self.db();data['merge_sha']=self.merge_sha;self.save_db(data)
        start=source.index('  if (\n    flock -x 7',source.index('# Final guard refreshes'))
        end=source.index('\n    log "PR #$pr merge requested"',start)
        code=shell_function('slot_accounting')+'\n'+shell_function('slot_merge_intent')+'\n'+shell_function('slot_merge_record')+'''
slot_merge_reconcile(){ return 91; }
pr=7; GATE_SHA="$E2E_HEAD"
'''+source[start:end]+'\nelse exit 92; fi\n'
        self.shell(code,env=dict(E2E_HEAD=self.head,SLOT_GENERATION=self.slot_accounting['generation']))
        self.git('push','-q','origin','main');self.git('fetch','-q','origin','main')
        self._scenario_api.require(self.db()['merges']==1 and self.db()['pr']['merged'],'merge publication missing')
        self._scenario_api.require((self.state/'slot-merged-heads').read_text().split()==[self.merge_sha,'7',self.head],'journal head/merge mismatch')
        self._scenario_api.require(not (self.state/'slot-merge-intent-7.json').exists(),'intent not closed')
        self.artifact(self.state/'slot-merged-heads',self.work/'merge-response.json',self.root/'github.json')

    def postmerge(self):
        # The creator remains alive and holds SH on its run. Logical terminal
        # close must drain publishers without requiring creator/run retirement.
        from resource_lifetime import lease,retire
        row=self._scenario_api.json.loads((self.state/'task-leases/S1.json').read_text())
        creator=dict(row['identity']);run=self._scenario_api.Path(row['run'])
        self._scenario_api.require(creator['pid']==self._scenario_api.os.getpid(),'creator fixture identity changed')
        self._scenario_api.os.kill(creator['pid'],0)
        self.stack.enter_context(lease(run,owner=True))
        # A real queued, Task GO capable PR claimant may still be idle when
        # terminal observation arrives. Preserve its exact before generation.
        claim=self.command(['bash',self._scenario_api.TREE/'sup/claim.sh',
            'claim-task-repair-v2',7,'khalidWorks',creator['pid']])
        claim_generation=claim.stdout.strip()
        self._scenario_api.require(len(claim_generation)==32,'actual terminal claim did not return a generation')
        claim_directory=self.state/'claimlock-7'
        capability=self._scenario_api.json.loads((claim_directory/'task-protocol.json').read_text())
        self._scenario_api.require(capability['task']['generation']==row['generation'] and
            capability['claim']['generation']==claim_generation,'actual PR capability differs from Task generation')
        self.artifact(*sorted(path for path in claim_directory.iterdir() if path.is_file()))
        arguments=['--plan',self.args.plan,'--completions',self.args.completions,'--locks',self.close_locks]
        result=self.command(['python3',self._scenario_api.TREE/'sup/task_custody.py',
            'close-pr',self.state,7,self.repo,*arguments])
        observed=self._scenario_api.json.loads(result.stdout)
        self._scenario_api.require(observed['status']=='closed','terminal lease did not close')
        self._scenario_api.require(observed['terminal']=='merged' and observed['completion']['done'],observed)
        self._scenario_api.require(observed['count']==1,'merged goal was not counted exactly once')
        closed=self._scenario_api.json.loads((self.state/'task-leases/S1.json').read_text())
        self._scenario_api.require(closed['terminal']=='merged' and closed['phase']=='released','lease terminal differs')
        self._scenario_api.require(closed['identity']==creator and closed['generation']==row['generation'],'terminal close rewrote creator/generation')
        self._scenario_api.require(closed['terminal_event']==observed['event_id'],'terminal event binding differs')
        self._scenario_api.require(not (self.state/'task-leases/S1.md').exists(),'owned task projection survived')
        self._scenario_api.require(not (self.close_locks/self._scenario_api.sha(b'docs/x.md')).with_suffix('.json').exists(),'owned shared lock survived')
        foreign,raw=self.close_foreign
        self._scenario_api.require(foreign.read_bytes()==raw,'terminal close changed foreign lock')
        self._scenario_api.require(not retire(run,lambda _:True,require_owner=True) and run.is_dir(),'logical close retired a live run')
        counter=(self.state/'merged').read_bytes()
        replay=self.command(['python3',self._scenario_api.TREE/'sup/task_custody.py',
            'close-pr',self.state,7,self.repo,*arguments])
        repeated=self._scenario_api.json.loads(replay.stdout)
        self._scenario_api.require(repeated['event_id']==observed['event_id'] and repeated['count']==1,'terminal replay changed accounting identity')
        swept=self.command(['python3',self._scenario_api.TREE/'sup/task_custody.py',
            'close-sweep',self.state,self.repo,*arguments])
        sweep=self._scenario_api.json.loads(swept.stdout)
        self._scenario_api.require(isinstance(sweep['results'],list) and (self.state/'merged').read_bytes()==counter,'production sweep recounted merge')
        self._scenario_api.os.kill(creator['pid'],0)
        # Retain the actual terminal transaction and channel import records.
        # Their existence and bindings are checked before artifact publication.
        event_path=self.state/'.task-close/events'/(observed['event_id']+'.json')
        journal_path=self.state/'.task-close/journals'/(observed['event_id']+'.json')
        event=self._scenario_api.json.loads(event_path.read_text())
        journal=self._scenario_api.json.loads(journal_path.read_text())
        self._scenario_api.require(event['task_before']['identity']==creator and
            event['identity']['generation']==row['generation'],'terminal event lost living creator binding')
        self._scenario_api.require(journal['phase']=='closed' and journal['event_id']==event['id'],
            'terminal journal did not reach durable closed phase')
        claim_path=self.state/'.task-close/claim-retirements'/(event['id']+'.json')
        claim_retirement=self._scenario_api.json.loads(claim_path.read_text())
        from repair_lifecycle.records import digest
        self._scenario_api.require(claim_retirement['schema']=='task-pr-claim-retirement/v1' and
            claim_retirement['phase']=='done' and not claim_directory.exists(),
            'actual Task GO capable PR claim did not retire')
        self._scenario_api.require(event['claim_before']['generation']==claim_generation and
            claim_retirement['event_id']==event['id'] and
            claim_retirement['event_sha256']==digest(event) and
            claim_retirement['before_sha256']==digest(event['claim_before']),
            'claim retirement receipt lost exact before generation/event binding')
        self._scenario_api.require(journal['drain']['schema']=='task-publisher-drain/v1' and
            journal['drain']['generation']==row['generation'] and journal['drain']['receipts'],
            'terminal journal lacks actual Task publisher drain')
        run_records=sorted((self.state/'.task-close/run-custody').glob('*.json'))
        self._scenario_api.require(run_records,'actual Task GO retained no local run custody')
        for path in run_records:
            proof=self._scenario_api.json.loads(path.read_text())
            self._scenario_api.require(proof['schema']=='task-run-custody/v2' and
                proof['scope']=='local-only' and proof['generation']==row['generation'] and
                proof['run']==str(run),'Task GO run custody differs from actual owned run')
        slot_path=self.state/'.task-close/slots'/(self.slot_accounting['generation']+'.json')
        slot=self._scenario_api.json.loads(slot_path.read_text())
        self._scenario_api.require(slot['phase']=='retired' and
            not any((self.state/name).exists() for name in ('current','fix','reviewed')),
            'owned slot markers did not retire')
        accounting_path=self.state/'.task-close/accounting.json'
        ledger=self._scenario_api.json.loads(accounting_path.read_text())
        physical=observed['accounting']['physical_id']
        self._scenario_api.require(ledger['baseline']==0 and len(ledger['merges'])==1 and
            ledger['merges'][physical]['event_id']==event['id'],'accounting ledger did not retain one physical merge')
        notification_path=self.state/'.task-close/notifications'/(physical+'.json')
        notification=self._scenario_api.json.loads(notification_path.read_text())
        delivery=self.state/'watchdog/delivery'
        import_path=delivery/'imports'/(notification['source']+'.done')
        imported=self._scenario_api.json.loads(import_path.read_text())
        self._scenario_api.require(imported['source']==notification['source'] and
            len(imported['events'])==1,'terminal notification import receipt differs')
        channel_paths=[]
        for identifier in imported['events']:
            retained=delivery/'events'/identifier
            if not retained.exists():retained=delivery/'history'/identifier
            channel_paths.extend(path for path in retained.rglob('*') if path.is_file())
        self._scenario_api.require(channel_paths,'terminal notification event was not retained')
        self.artifact(event_path,journal_path,claim_path,slot_path,accounting_path,notification_path,import_path,
            *channel_paths,*sorted((self.state/'.task-close/merge-intents').glob('*.json')),
            self.state/'choose-task-terminal-needed')
        self.artifact(*run_records)
        model_custody=self.root/'models-custody.jsonl'
        models=[self._scenario_api.json.loads(line) for line in model_custody.read_text().splitlines()]
        self._scenario_api.require(models and all(not value['source_locator_present'] and
            not value['source_directory_fds'] for value in models),'controller source custody leaked to a model')
        self.artifact(model_custody)
        report=self.work/'task-close-observations.json'
        report.write_text(self._scenario_api.json.dumps(dict(close=observed,replay=repeated,sweep=sweep),indent=2))
        self.penv.merged_titles=[(7,'docs: fixture work (S1)')];self.penv.merged_number=lambda n:n==7
        engine=self.engine(merged=True)
        self._scenario_api.require(engine.done('S1'),'strict postmerge completion refused: '+str(engine.problems))
        self.penv.completion=engine
        self.plan['execution_policy']['completion_records']=True
        out=self._scenario_api.PN.evaluate(self.plan,[],self.penv)
        self._scenario_api.require(out.get('slice_id')=='NEXT' or out.get('slice',{}).get('slice_id')=='NEXT',out)
        self._scenario_api.require(any(r['slice_id']=='NEXT' for r in out['packet_requests']),'dependent next slice not released')
        self.artifact(self.state/'task-leases/S1.json')
        self.artifact(report,self.state/'merged',foreign)

    def owner(self):
        # Existing fixture supplies a synthetic owner chain and Telegram wire
        # transport. Run its canonical-question -> tap -> real prep verifier
        # assertion, retaining the exact application/echo receipts.
        from sup.tests.test_owner_telegram import Telegram
        t=Telegram();t.setUp();self.stack.callback(t.doCleanups)
        t.test_scope_applies_through_real_prep_verifier_before_unhold()
        self.artifact(t.state/'owner-scope-1726',t.state/'owner-telegram.audit.jsonl',t.root/'chain.tsv.checkpoint.json')
        continued=Telegram();continued.setUp();self.stack.callback(continued.doCleanups)
        continued.test_continue_canonical_accept_uses_real_verifier_and_central_lifecycle()
        self.artifact(continued.state/'owner-continue-1726',continued.state/'pr-lifecycle-1726.json',continued.state/'owner-telegram.audit.jsonl')
