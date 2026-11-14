"""Scenario: completion methods; dependencies resolve through the public entry."""


class CompletionMethods:
    def merge_record(self):
        import merge_record
        # The caller supplies a fixture plan, rather than the fixed live v53
        # installation. Writer and subsequent Completion checks remain real.
        merge_record.write_record(self.state,7,self.head,self.repo,self.args.plan)
        self._scenario_api.require('MERGE_RECORD:' in self.db()['pr']['body'],'record was not read back into PR body')
        record=self.state/'merge-records'/f'7-{self.head}.json'
        self._scenario_api.require(self._scenario_api.json.loads(record.read_text())['agreement']['sha256']==self._scenario_api.sha((self.producer.agreements/'S1/agreement.md').read_bytes()),'merge record dropped upstream agreement')
        self.artifact(record,record.with_suffix('.published.json'))

    def merge_slot(self):
        import merge_enforcement
        engine=self.engine()
        self._scenario_api.require(engine.merge_ready(7),'real modern-task merge_ready refused: '+str(engine.problems))
        merge_enforcement.candidate(self.repo,self.state,7)
        source=self._scenario_api.read_baloot(self._scenario_api.TREE/'baloot.sh')
        def shell_function(name):
            start=source.index(name+'() {');return source[start:source.index('\n}\n',start)+3]
        # The external GitHub squash boundary executes real local Git.
        self.git('checkout','-q','main');self.git('merge','--squash','codex/s1');self.git('commit','-qm','fixture squash (S1)');self.merge_sha=self.git('rev-parse','HEAD');self.git('checkout','-q','codex/s1')
        data=self.db();data['merge_sha']=self.merge_sha;self.save_db(data)
        start=source.index('  if (\n    flock -x 7',source.index('# Final guard refreshes'))
        end=source.index('\n    log "PR #$pr merge requested"',start)
        code=shell_function('slot_merge_intent')+'\n'+shell_function('slot_merge_record')+'''
slot_merge_reconcile(){ return 91; }
pr=7; GATE_SHA="$E2E_HEAD"
'''+source[start:end]+'\nelse exit 92; fi\n'
        self.shell(code,env=dict(E2E_HEAD=self.head))
        self.git('push','-q','origin','main');self.git('fetch','-q','origin','main')
        self._scenario_api.require(self.db()['merges']==1 and self.db()['pr']['merged'],'merge publication missing')
        self._scenario_api.require((self.state/'slot-merged-heads').read_text().split()==[self.merge_sha,'7',self.head],'journal head/merge mismatch')
        self._scenario_api.require(not (self.state/'slot-merge-intent-7.json').exists(),'intent not closed')
        self.artifact(self.state/'slot-merged-heads',self.work/'merge-response.json',self.root/'github.json')

    def postmerge(self):
        # The real custody reconciliation consumes the fake authoritative closed
        # PR. Simulate a dead prior worker, retaining its exact generation.
        from claim_identity import dead
        row=self._scenario_api.json.loads((self.state/'task-leases/S1.json').read_text())
        row['identity']['pid']=2147483647
        (self.state/'task-leases/S1.json').write_text(self._scenario_api.json.dumps(row))
        self._scenario_api.require(self._scenario_api.task_custody.reconcile(self.state,'S1',lambda _:None),'terminal lease did not close')
        closed=self._scenario_api.json.loads((self.state/'task-leases/S1.json').read_text())
        self._scenario_api.require(closed['terminal']=='merged' and closed['phase']=='released','lease terminal differs')
        self.penv.merged_titles=[(7,'docs: fixture work (S1)')];self.penv.merged_number=lambda n:n==7
        engine=self.engine(merged=True)
        self._scenario_api.require(engine.done('S1'),'strict postmerge completion refused: '+str(engine.problems))
        self.penv.completion=engine
        self.plan['execution_policy']['completion_records']=True
        out=self._scenario_api.PN.evaluate(self.plan,[],self.penv)
        self._scenario_api.require(out.get('slice_id')=='NEXT' or out.get('slice',{}).get('slice_id')=='NEXT',out)
        self._scenario_api.require(any(r['slice_id']=='NEXT' for r in out['packet_requests']),'dependent next slice not released')
        self.artifact(self.state/'task-leases/S1.json')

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
