"""Provider: history methods; dependencies resolve through the public entry."""


class HistoryMethods:
    def pr(self, n, *, _module_context):
        p=dict(self.api('pulls/'+str(n)))
        # A TASK_CODE review is allowed for pre-plan/queue work; later plan PRs name the objective.
        p['pre_plan']=bool(p.get('created_at') and p['created_at']<'2026-11-11T08:05:41Z')
        if not hasattr(self,'known_prs'):self.known_prs={}
        self.known_prs[n]=p
        return p

    def changed_files(self, n, *, _module_context):return [f['filename'] for f in self.api(f'pulls/{n}/files?per_page=100',pages=True)]

    def on_main(self, head, *, _module_context):return self.git('merge-base','--is-ancestor',head,'origin/main').returncode==0

    def up_to_date(self, head, *, _module_context):return self.git('merge-base','--is-ancestor','origin/main',head).returncode==0

    def before_base(self, head, *, _module_context):return self.git('merge-base','--is-ancestor',head,self.plan['base']).returncode==0

    def first_parent(self, head, *, _module_context):return head in self.git('rev-list','--first-parent','origin/main').stdout.splitlines()

    def reverted(self, n, *, _module_context):
        return any(_module_context['re'].search(r'(?im)^Reverts(?::)? (?:Khalid9814/baloot-platform)?#'+str(n)+r'(?:$|\s|\.)',(p.get('body') or '')) for p in self.merged)

    def ci_green(self, head, *, _module_context):
        key='checks:'+head
        if key not in self.memo:
            r=_module_context['subprocess'].run(['bash',str(_module_context['SUP']/'checks-judge.sh'),head],capture_output=True,timeout=120)
            if r.returncode:raise ValueError('exact-head checks unreadable')
            self.inputs[key]=r.stdout
            required=self.api('rules/branches/main')
            contexts=[x for rule in required if rule.get('type')=='required_status_checks' for x in rule['parameters']['required_status_checks']]
            numbers={p['number'] for p in [*self.merged,*self.open_prs,*getattr(self,'known_prs',{}).values()] if (p.get('head',{}).get('sha') or p.get('headRefOid'))==head}
            if len(numbers)!=1:raise ValueError('CI evidence has no unique PR identity')
            self.memo[key]=_module_context['required_green'](r.stdout.decode(),contexts,state=self.state,head=head,pr=numbers.pop(),
                                           read=lambda path:self.file(path,missing=b''))
        return self.memo[key]

    def current_check_contract(self, pr, record, code, *, _module_context):
        from historical_checks import verify
        frozen=verify(record.get('required_check_contract'),pr,code)
        rules=self.api('rules/branches/main')
        live=[x for rule in rules if rule.get('type')=='required_status_checks' for x in rule['parameters']['required_status_checks']]
        if sorted(_module_context['json'].dumps(x,sort_keys=True) for x in live)!=sorted(_module_context['json'].dumps(x,sort_keys=True) for x in frozen):return False
        ci=_module_context['json'].loads(self.file(self.state/f"ci-contract-{pr['number']}-{pr['head']['sha']}.json"))
        return ci.get('task_required_contexts')==record['required_check_contract']['task_required_contexts']

    def historical_ci_green(self, pr, record, code, *, _module_context):
        from historical_checks import verify
        required=verify(record.get('required_check_contract'),pr,code)
        head=pr['head']['sha'];key='checks:'+head
        if key not in self.inputs:
            result=_module_context['subprocess'].run(['bash',str(_module_context['SUP']/'checks-judge.sh'),head],capture_output=True,timeout=120)
            if result.returncode:raise ValueError('historical exact-head checks unreadable')
            self.inputs[key]=result.stdout
        ci=_module_context['json'].loads(self.file(self.state/f"ci-contract-{pr['number']}-{head}.json"))
        if ci.get('task_required_contexts')!=record['required_check_contract']['task_required_contexts']:raise ValueError('historical task contract changed')
        return _module_context['required_green'](self.inputs[key].decode(),required,state=self.state,head=head,pr=pr['number'],read=lambda path:self.file(path,missing=b''))

    def independent_head(self, pr, *, _module_context):
        text=self.api(f'issues/{pr["number"]}/comments?per_page=100',pages=True)
        # Include the exact local collector bytes in the snapshot inventory.
        self.file(self.state/'sup-reviewed',missing=b'')
        return _module_context['review_pass'](self.state,pr['number'],pr['head']['sha'],text,self.file(self.state/'sup-reviewed',missing=b'').decode(),
                           api=self.api,read=self.review_file,packet_inventory=self.review_packet_inventory)

    def github_diff(self, pr, *, _module_context):
        base=pr.get('base',{}).get('sha')
        if not _module_context['HEX40'].fullmatch(base or ''):raise ValueError('PR base SHA missing')
        r=self.git('diff','--no-ext-diff','--no-textconv','--full-index',base+'...'+pr['head']['sha'],'--','.github')
        if r.returncode or not r.stdout:raise ValueError('exact github diff unavailable/empty')
        return _module_context['sha'](r.stdout.encode())
