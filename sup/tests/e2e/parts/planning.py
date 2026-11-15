"""Scenario: planning methods; dependencies resolve through the public entry."""


class PlanningMethods:
    def plan_next(self):
        self.chooser=self._scenario_api.PN.evaluate(self.plan,[],self.penv)
        self._scenario_api.require(self.chooser['result']=='PACKET_REQUEST',self.chooser)
        self._scenario_api.require(self.chooser['packet_requests'][0]['slice_id']=='S1' and self.chooser['packet_requests'][0]['request']=='WRITE',self.chooser)
        self._scenario_api.PN.publish_action(self.state,self.plan,self.chooser)
        self._scenario_api.require(not (self.work/'chosen-item.txt').exists(),'premature handoff')
        self.artifact(self.state/'plan-next-action.json')

    def remedy(self):
        p=self.producer
        self.out=None
        # Resume an actual legacy generated manifest, rather than an empty dir.
        self.inputs.generate(output_dir=self.args.evidence_dir)
        manifest=self.args.evidence_dir/'S1.json';legacy=self._scenario_api.json.loads(manifest.read_text())
        legacy['scope_constraints'].remove(self._scenario_api.sources.acceptance_constraint())
        legacy['open_questions']=['S1: what measurable acceptance or cited primary source establishes completion of objective '+self._scenario_api.json.dumps(self.slice['objective'])+'?']
        manifest.write_text(self._scenario_api.json.dumps(legacy));old_manifest=manifest.read_bytes()
        def child(command,env,fd,root,sid,timeout):
            self._scenario_api.require(sid=='S1','remedy changed identity')
            if 'agreement_inputs.py' in command[1]:
                def real_git(repo,*args):return self._scenario_api.subprocess.check_output(['git','-C',str(repo),*args])
                with self._scenario_api.patch.object(self._scenario_api.ai,'git',real_git):
                    result=self._scenario_api.ai.generate(sid,tasks=self.inputs.root,repo=self.repo,base=self.base,output_dir=self.args.evidence_dir,state=self.state,owner=self.inputs.owner)
                self._scenario_api.require(result['status']=='created',result)
                return 0
            self._scenario_api.require('agreement-producer.py' in command[1],'unexpected remedy child')
            self._scenario_api.require(any(self._scenario_api.json.loads(path.read_text())['status']=='running' for path in (self.state/'plan-remedy-attempts').glob('*.json')),'missing running reservation')
            p.evidence=self._scenario_api.json.loads((self.args.evidence_dir/'S1.json').read_text());p.p.owner_source=self.inputs.owner.block;p.p.primary_source=self.inputs.primary
            p.debate_launcher(converge=2,adopt=True)
            launch=p.p.launch
            def model(directory,agent):
                launch(directory,agent)
                # A completed position may open a lock whose FD is already
                # unlinked when strace resolves it. Exercise actual sealing and
                # every later position/debate replay with that valid syntax.
                from isolation_audit import access_events,seal
                ev=directory/(agent.lower()+'-isolation')
                trace=ev/'trace.123'
                trace.write_text(trace.read_text().replace('2.000 +++',
                    '1.500 openat(AT_FDCWD, "/run/lock", O_RDONLY) = 7</run/lock>(deleted)\n2.000 +++'))
                cfg=self._scenario_api.json.loads((ev/'config.json').read_text());receipt=self._scenario_api.json.loads((ev/'receipt.json').read_text())
                events,complete=access_events(ev,cfg,'prove');self._scenario_api.require(complete,'deleted-FD position incomplete')
                (ev/'access.json').write_text(self._scenario_api.json.dumps(events))
                seal(ev,cfg,receipt['run_id'],'prove',0,complete)
                response=directory/(agent.lower()+'-position.md')
                result=self.command([agent.lower(),'fixture-position'],env=dict(self.env,E2E_MODEL_RESPONSE=str(response)))
                self._scenario_api.require(result.stdout==response.read_text(),'model response transport differs')
            p.p.launch=model;p.p.dry_run=self.dry_run
            # Execute the actual CLI parser/eligibility/production/install path.
            # Only chooser process transport and external model/GitHub callbacks
            # are adapted; the chooser result itself comes from real evaluate().
            spec=self._scenario_api.importlib.util.spec_from_file_location('e2e_producer_cli',self._scenario_api.TREE/'sup/agreement-producer.py')
            cli=self._scenario_api.importlib.util.module_from_spec(spec);spec.loader.exec_module(cli)
            real_run=self._scenario_api.subprocess.run
            def transport(cmd,*args,**kwargs):
                if cmd==['e2e-chooser']:
                    return self._scenario_api.subprocess.CompletedProcess(cmd,0,self._scenario_api.json.dumps(self._scenario_api.PN.evaluate(self.plan,[],self.penv)),'')
                return real_run(cmd,*args,**kwargs)
            interrupted=set()
            def external(cmd,payload=None,**kwargs):
                mode=cmd[0]
                if mode=='e2e-position':
                    model(self._scenario_api.Path(cmd[cmd.index('--directory')+1]),cmd[cmd.index('--agent')+1]);return ''
                if mode=='e2e-review' and payload['agent']=='Claude' and not interrupted:
                    interrupted.add('assent');raise OSError('injected transient review failure')
                if mode=='e2e-review':return self._scenario_api.json.dumps(p.p.review(self._scenario_api.Path(payload['directory']),payload['agent'],self._scenario_api.Path(payload['packet'])))
                if mode=='e2e-publish':p.p.publish(self._scenario_api.Path(payload['directory']),payload['metadata']);return ''
                if mode=='e2e-comment':return self._scenario_api.json.dumps(p.posted[payload['comment_id']])
                if mode=='e2e-dry-run':self.dry_run(self._scenario_api.Path(cmd[-1]));return ''
                raise AssertionError(cmd)
            arguments=[*command[1:],'--config',str(self.work/'no-config')]
            for flag in ('plan-next','position','review','publish','comment','dry-run'):
                arguments+=['--'+flag+'-command-json',self._scenario_api.json.dumps(['e2e-chooser' if flag=='plan-next' else 'e2e-'+flag])]
            output=self._scenario_api.io.StringIO()
            with self._scenario_api.patch.object(self._scenario_api.sys,'argv',arguments),self._scenario_api.patch.object(cli,'Owner',return_value=self.inputs.owner),self._scenario_api.patch.object(cli,'run',external),self._scenario_api.patch.object(self._scenario_api.subprocess,'run',transport),self._scenario_api.redirect_stdout(output):
                self._scenario_api.require(cli.main()==1,'missing injected review failure')
                output.seek(0);output.truncate()
                self._scenario_api.require(cli.main()==0,output.getvalue())
                self._scenario_api.require(len(p.launched)==4 and p.reviewed==['Codex','Claude'],'partial finalization relaunched completed work')
            self.out=self._scenario_api.json.loads(output.getvalue())[0];self._scenario_api.require(self.out['status']=='agreed',self.out)
            data=self.db()
            for cid,comment in p.posted.items():
                url='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-'+str(cid)
                data['comments'][url]=dict(comment,id=cid,html_url=url,created_at='2026-11-11T00:00:00Z',updated_at='2026-11-11T00:00:00Z',user=dict(login='fixture'))
            self.save_db(data)
            return 0
        self.stack.enter_context(self._scenario_api.patch.object(self._scenario_api.sources,'TASKS',self.inputs.root))
        with self._scenario_api.patch('plan_overlays.load_effective',return_value=self.plan),self._scenario_api.patch('plan_owner.Owner',return_value=self.inputs.owner),self._scenario_api.patch.object(self._scenario_api.plan_remedy,'load_allowed',return_value=True),self._scenario_api.patch('agreement_producer_parts.remedy_pressure.recovery_capacity',return_value=True),self._scenario_api.patch.object(self._scenario_api.plan_remedy,'run_child',child):
            self._scenario_api.require(self._scenario_api.plan_remedy.tick(self.chooser,self.args)==0,'remedy failed')
        self._scenario_api.require(self.out is not None,'remedy never reached debate')
        self._scenario_api.require(self._scenario_api.sources.acceptance_constraint() in self._scenario_api.json.loads(manifest.read_text())['scope_constraints'],'legacy policy not refreshed')
        self._scenario_api.require((self.args.evidence_dir/'.history/S1'/(self._scenario_api.sha(old_manifest)+'.json')).read_bytes()==old_manifest,'legacy bytes not retained')
        records=list((self.state/'plan-remedy-attempts').glob('*.json'))
        self._scenario_api.require(records and all(self._scenario_api.json.loads(f.read_text())['status']=='succeeded' for f in records),'unsealed attempt')
        self.artifact(*records)
