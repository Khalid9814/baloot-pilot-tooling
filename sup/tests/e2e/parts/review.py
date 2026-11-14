"""Scenario: review methods; dependencies resolve through the public entry."""


class ReviewMethods:
    def review(self):
        data=self.db();pr=data['pr']
        person=lambda agent,instance:dict(agent=agent,model=agent+'-fixture',instance=instance)
        value=dict(pr=7,head=self.head,slice_id='S1',objective=self.slice['objective'],finding_sha256='c'*64,
                   author=person('Codex','author'),author_assessment=dict(complete=True,head=self.head,assessment_text='Author verified exact packet scope, errors and tests.',authored_by='fixture',scope=['docs/x.md']),decisions=[])
        def post(obj,cid):
            url='https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-'+str(cid)
            raw=self._scenario_api.json.dumps(obj);data['comments'][url]=dict(id=cid,html_url=url,issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/7',created_at='2026-11-11T00:00:00Z',updated_at='2026-11-11T00:00:00Z',user=dict(login='fixture'),body=raw)
            return dict(published_url=url,published_sha256=self._scenario_api.sha(raw.encode()),comment_id=cid,updated_at='2026-11-11T00:00:00Z')
        for cid,agent in ((101,'Claude'),(102,'Codex')):
            ref=post(dict(kind='pilot-merge-decision',pr=7,slice_id='S1',objective=self.slice['objective'],head=self.head,verdict='PASS',model=agent),cid);value['decisions'].append(dict(ref,model=agent))
        value['independent_review']=post(dict(head=self.head,slice_id='S1',objective=self.slice['objective'],sha256='c'*64,outcome='PASS',reviewer=person('Claude','reviewer')),103)
        # Bind the exact upstream agreement bytes as published source evidence.
        upstream=(self.producer.agreements/'S1/agreement.md').read_text()
        value['agreement']=dict(url=self._scenario_api.pa.document(self.producer.agreements/'S1/agreement.md')[0]['posted_comment_url'],sha256=self._scenario_api.sha(upstream.encode()))
        pr['body']+='\nMERGE_ASSESSMENT: '+self._scenario_api.json.dumps(value)+'\n'
        from sup.tests import review_fixture
        c=dict(id=18,created_at='2026-11-11T00:00:00Z',updated_at='2026-11-11T00:00:00Z',body='Claude review PASS at head '+self.head)
        def api(endpoint,pages=False):
            if endpoint=='pulls/7':return pr
            if endpoint.startswith('pulls/7/comments'):return []
            if endpoint.startswith('issues/7/comments'):return list(data['comments'].values())+[c]
            if endpoint.startswith('issues/comments/'):
                return next(row for row in data['comments'].values() if str(row['id'])==endpoint.split('/')[-1])
            raise ValueError(endpoint)
        review_fixture.install(self.state,c,7,self.head,metadata=pr,api=api,context='CI (pull_request) / quality')
        data['comments'][c['html_url']]=c
        (self.state/'sup-reviewed').write_text(f'7 {self.head} patch {c["html_url"]} 18 {c["updated_at"]}\n')
        self.save_db(data)
        self.artifact(self.root/'github.json',self.state/'sup-reviewed',self.state/'review-publications/18.json')

    def ci(self):
        data=self.db();stamp='2026-11-11T00:00:00Z'
        from sup.tests import ci_fixture
        ci_fixture.install(self.state,self.head,context='CI (pull_request) / quality')
        data['runs']=[dict(id=1,workflow_id=10,event='pull_request',created_at=stamp,status='completed',conclusion='success',name='CI',html_url='https://fixture.invalid/run/1',run_attempt=1)]
        names=['quality']+['large-output-'+str(i) for i in range(2300)]
        data['checks']=[dict(id=100+i,name=n,status='completed',conclusion='success',app=dict(id=7,slug='github-actions'),head_sha=self.head,check_suite=dict(id=30,head_sha=self.head),output=dict(summary='padding '*100)) for i,n in enumerate(names)]
        data['jobs']=[dict(id=100+i,name=n,run_id=1,run_attempt=1,status='completed',conclusion='success',html_url='https://fixture.invalid/job/'+str(i),check_run_url='https://fixture.invalid/check/'+str(100+i),started_at=stamp,completed_at=stamp,steps=[dict(name='Run focused tests',status='completed',conclusion='success',started_at=stamp)]) for i,n in enumerate(names)]
        self.save_db(data)
        self.command(['gh','pr','ready','7'])
        result=self.command(['bash',self._scenario_api.TREE/'sup/checks-judge.sh',self.head])
        self.checks=self.work/'checks-current.tsv';self.checks.write_text(result.stdout)
        self._scenario_api.require(len(self._scenario_api.json.dumps(data['checks']))>200000 and self.checks.stat().st_size>1048576,'transport fixture below regression boundary')
        from merge_slot import required_green
        self._scenario_api.require(required_green(result.stdout,data['required'],state=self.state,head=self.head,pr=7),'object/app-bound CI rejected')
        wrong=[dict(context='quality',integration_id=999)]
        self._scenario_api.require(not required_green(result.stdout,wrong,state=self.state,head=self.head,pr=7),'wrong app authorized')
        self.artifact(self.checks,self.state/f'ci-contract-7-{self.head}.json',self.state/f'ready-head-7-{self.head}.json')

    def slot_objects(self):
        source=self._scenario_api.read_baloot(self._scenario_api.TREE/'baloot.sh');start=source.index('slot_checks() {');end=source.index('\n}\n',start)+3
        code=source[start:end]+'\npr=7; slot_checks "$E2E_HEAD" "$E2E_REQUIRED"\n'
        data=self.db();saved=self._scenario_api.json.loads(self._scenario_api.json.dumps(data))
        variants=[['quality'],[dict(context='quality')],[dict(context='quality',integration_id=None)],saved['required']]
        try:
            for required in variants:
                self.save_db(dict(saved,required=required))
                result=self.shell(code,env=dict(E2E_HEAD=self.head,E2E_REQUIRED=self._scenario_api.json.dumps(required)),check=False)
                self._scenario_api.require(result.returncode==0 and result.stdout.strip().endswith('true'),result.stderr+result.stdout)
            for variant in ('wrong-app','red','pending','malformed','bad-required'):
                row=self._scenario_api.json.loads(self._scenario_api.json.dumps(saved));required=row['required']
                if variant=='wrong-app':required=[dict(context='quality',integration_id=999)]
                elif variant=='red':row['jobs'][0]['conclusion']='failure'
                elif variant=='pending':row['runs'][0]['status']='in_progress'
                elif variant=='malformed':row['checks']='truncated'
                else:required=[dict(context='quality',integration_id=True)]
                self.save_db(row)
                result=self.shell(code,env=dict(E2E_HEAD=self.head,E2E_REQUIRED=self._scenario_api.json.dumps(required),BALOOT_CHECKS_CACHE=str(self.root/('slot-cache-'+variant))),check=False)
                if variant in ('malformed','bad-required'):self._scenario_api.require(result.returncode==2,(variant,result.stdout,result.stderr))
                else:self._scenario_api.require(result.returncode==0 and result.stdout.strip().endswith('false'),(variant,result.stdout,result.stderr))
        finally:self.save_db(saved)
        self.artifact(self.work/'checks-current.tsv')

    def transport_consumers(self):
        # Execute the unchanged assertions from selftest, at sizes beyond both
        # execve's single-argument limit and a pipe buffer. The historical REST
        # stub is strict and separate from the task's mutable GitHub database.
        text=(self._scenario_api.TREE/'sup/selftest.sh').read_text()
        start=text.index('out=$(bash "$A/sup/checks-judge.sh" 6ee310')
        end=text.index('# 3. review verdict',start)
        script='set -uo pipefail\nA="$PILOT_TREE"; R=fixture/repo; fail=0\nok(){ :; }; bad(){ echo "$*" >&2; fail=$((fail+1)); }\n'+text[start:end]+'\n[ "$fail" = 0 ]\n'
        env=dict(self.env,PATH=str(self._scenario_api.TREE/'sup/tests/e2e/bin')+':'+self.env['PATH'],E2E_CHECK_COUNT='2300',BALOOT_CHECKS_CACHE=str(self.root/'historical-cache'))
        self.command(['bash','-c',script],env=env)
        data=self.db();saved=self._scenario_api.json.loads(self._scenario_api.json.dumps(data))
        from merge_slot import required_green
        try:
            for variant in ('red','pending','malformed','command-failure'):
                row=self._scenario_api.json.loads(self._scenario_api.json.dumps(saved))
                if variant=='red':row['jobs'][0]['conclusion']='failure'
                elif variant=='pending':row['runs'][0]['status']='in_progress'
                elif variant=='malformed':row['checks']='truncated'
                self.save_db(row)
                env=dict(self.env,BALOOT_CHECKS_CACHE=str(self.root/('negative-cache-'+variant)),E2E_FAIL_ENDPOINT='check-runs' if variant=='command-failure' else '')
                result=self.command(['bash',self._scenario_api.TREE/'sup/checks-judge.sh',self.head],env=env,check=False)
                if variant in ('malformed','command-failure'):self._scenario_api.require(result.returncode==2,variant+' became green')
                else:self._scenario_api.require(result.returncode==0 and not required_green(result.stdout,row['required'],state=self.state,head=self.head,pr=7),variant+' authorized a merge')
        finally:self.save_db(saved)
        self.artifact(self.checks,self.root/'gh.jsonl')
