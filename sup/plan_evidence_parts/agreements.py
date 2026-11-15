"""Provider: agreements methods; dependencies resolve through the public entry."""


class AgreementsMethods:
    def pure_split(self, s, *, _module_context):
        from scope_production.partitions import proposal
        try:r=proposal(self,s)
        except ValueError:return False
        parent=next((x for x in self.plan['slices'] if x['slice_id']==r['parent']),None)
        if not parent or r.get('objective')!=parent['objective'] or not r.get('supervisor_receipt'):return False
        from agreement_producer_parts.generated_lineage import parent_scope
        parent_scope(self,parent)
        children=r['children']
        if s not in children or any(x.get('objective')!=parent['objective'] for x in children):return False
        # Pure subdivision changes identity, order and file allocation only.
        # Preserve every other parent field, including future authorization fields;
        # a relaxation requires the reviewed, owner-approved mini-replan path.
        varying={'slice_id','order','expected_files','title','size','split_children'}
        for child in children:
            if 'split_children' in child or set(child)-set(parent)-varying:return False
            if any(child.get(k)!=v for k,v in parent.items() if k not in varying):return False
        from plan_scope import effective_expected_files
        scopes=[effective_expected_files(x,getattr(self,'owner',None)) for x in [parent,*children]]
        if any(x['error'] or not x['expected_files'] for x in scopes):return False
        if set().union(*(set(x['expected_files']) for x in scopes[1:]))!=set(scopes[0]['expected_files']):return False
        reference=r['supervisor_receipt']
        if not isinstance(reference,dict) or not _module_context['re'].fullmatch(r'https://github.com/'+_module_context['REPO']+r'/issues/1527#issuecomment-[0-9]+',reference.get('url','')):return False
        raw=self.read(reference['url'])
        if _module_context['sha'](raw)!=reference.get('sha256'):return False
        receipt=_module_context['json'].loads(raw)
        return (receipt.get('kind')=='PURE_SPLIT' and receipt.get('author',{}).get('role')=='supervisor' and receipt.get('parent')==r['parent'] and receipt.get('children')==children and
                receipt.get('objective')==parent['objective'] and {a.get('agent') for a in receipt.get('assents',[]) if a.get('assent')=='AGREE'}=={'Claude','Codex'})

    def postmerge_attempted(self, n, *, _module_context):
        path=self.state/f'postmerge-heavy-{n}.attempt.json'
        raw=self.file(path,missing=b'')
        if not raw:return False
        r=_module_context['json'].loads(raw);pr=self.pr(n)
        return (r.get('pr')==n and r.get('head')==pr['merge_commit_sha'] and r.get('ran') is True and
                type(r.get('exit_code'))==int and r['exit_code']!=0 and _module_context['sha'](self.archive(r['archive']))==r['sha256'])

    def ruleset_proof(self, a, *, _module_context):
        before=a.get('before',{});after=a.get('after',{})
        contexts=after.get('required_contexts',[])
        return (a.get('ruleset_id')==18533694 and bool(before) and
                {'classifier','game-protocol-contract-index'}<=set(contexts) and
                a.get('checks') and all(c.get('head')==a.get('head') and c.get('conclusion')=='success' and c.get('run_id') for c in a['checks']) and
                {'classifier','game-protocol-contract-index'}<={c.get('context') for c in a['checks']})

    def resolve_citation(self, c, audited, *, _module_context):
        kind=c.get('kind')
        if kind=='pr':
            pr=self.pr(c['number']);return bool(pr.get('merged_at') and
                self.git('merge-base','--is-ancestor',pr['merge_commit_sha'],audited).returncode==0)
        if kind=='commit':
            return bool(_module_context['HEX40'].fullmatch(c.get('sha','')) and self.git('merge-base','--is-ancestor',c['sha'],audited).returncode==0)
        if kind=='file':
            path=c.get('path','')
            if path.startswith('/') or '..' in path.split('/'):return False
            r=self.git('show',audited+':'+path);return r.returncode==0 and _module_context['sha'](r.stdout.encode())==c.get('sha256')
        if kind=='run':
            r=self.api('actions/runs/'+str(c['id']));return (r.get('head_sha')==c.get('head') and
                r.get('conclusion')=='success' and bool(_module_context['HEX40'].fullmatch(r.get('head_sha',''))) and
                self.git('merge-base','--is-ancestor',r['head_sha'],audited).returncode==0)
        return False

    def audit_binding(self, release, *, _module_context):
        from plan_audit import binding,expected_identity
        r=self.git('show',release+':docs/release/FINAL_AUDIT_LR130.md')
        if r.returncode:raise ValueError('audit report missing')
        records=[_module_context['json'].loads(m[1]) for m in _module_context['re'].finditer(r'^AUDIT_BINDING: (\{.*\})$',r.stdout,_module_context['re'].M)]
        if not records:raise ValueError('CLEAN report has no artifact/receipt binding')
        report=records[-1]
        a=_module_context['json'].loads(self.read(report['artifact']['url']));receipt=_module_context['json'].loads(self.read(report['receipt']['url']))
        invalid_raw=self.file(self.state/'audit-binding-invalid',missing=b'')
        if invalid_raw:
            invalid=_module_context['json'].loads(invalid_raw)
            if not isinstance(invalid,dict) or self.git('merge-base','--is-ancestor',invalid['main'],a['audited_sha']).returncode:
                raise ValueError('outside merge voided binding; a new re-audit is required')
        return binding(self,release,report,a,receipt,_module_context['TASKS']/'audit'/a['run_id'],self.plan['execution_policy']['audit_scope'],expected_audit=expected_identity(self.plan))

    def verify_agreement(self, reference, code, pr, *, _module_context):
        if isinstance(reference,dict) and reference.get('kind')=='owner-admission-head-passes-v1':
            from merge_author import verify_agreement,validate_record
            from plan_pr import merge_record
            record=merge_record(pr,self)
            validate_record(self,record,pr)
            return verify_agreement(self,reference,code,pr)
        if not isinstance(reference,dict) or not {'url','sha256'}<=reference.keys():return False
        raw=self.read(reference['url'])
        if _module_context['sha'](raw)!=reference['sha256']:return False
        if not pr.get('pre_plan') and code in {s['slice_id'] for s in self.plan['slices']}:
            callback=getattr(self,'agreement_check',None) or self.check_agreement
            s=next(s for s in self.plan['slices'] if s['slice_id']==code)
            path=self.state/'plan-packets'/f'{code}.md'
            bases=_module_context['re'].findall(r'^MEASURED_BASE: ([0-9a-f]{40})$',self.file(path).decode(),_module_context['re'].M)
            if len(bases)!=1:return False
            result=callback(s,path,bases[0])
            if not isinstance(result,dict) or result.get('agreement_sha256')!=_module_context['sha'](raw):return False
            from merge_producer import validate_authored
            from plan_pr import merge_record
            record=merge_record(pr,self)
            validate_authored(record,pr)
            if set(record['author_assessment'].get('scope',[]))!=set(self.changed_files(pr['number'])):return False
            for ref in record['decisions']:
                decision=self.published(ref)
                if (decision.get('kind')!='pilot-merge-decision' or decision.get('pr')!=pr['number'] or
                    decision.get('slice_id')!=code or decision.get('objective')!=s['objective']):return False
        return True

    def lock_decision(self, row, *, _module_context):
        path=self.state/'lock-decisions'/(_module_context['sha'](row['path'].encode())+'.json')
        if not path.exists():return False
        ref=_module_context['json'].loads(self.file(path));url=ref['evidence_url']
        if not _module_context['re'].fullmatch(r'https://github.com/'+_module_context['REPO']+r'/issues/1527#issuecomment-[0-9]+',url):return False
        raw=self.read(url)
        if _module_context['sha'](raw)!=ref['evidence_sha256']:return False
        decision=_module_context['json'].loads(raw)
        valid=(decision.get('kind')=='LOCK_SUPERSEDED' and decision.get('path')==row['path'] and
               decision.get('holder')==row['slice_id'] and decision.get('pr')==row['pr'] and
               decision.get('author',{}).get('role')=='supervisor' and decision.get('successor') and decision.get('successor_regates') is True)
        return bool(valid)

    def agreement_directory(self, *, _module_context):
        path=_module_context['Path'](getattr(self,'agreements',_module_context['TASKS']/'packet-agreements'))
        self.inputs['agreement-root']=str(path).encode();return path

    def task_document(self, source, digest, *, _module_context):
        from agreement_sources import read_tasks
        raw=read_tasks(source,digest)
        self.inputs['task-source:'+source]=raw
        return raw

    def check_agreement(self, s, path, base, *, _module_context):
        from plan_agreement import check
        return check(self,s,path,base)

    def amendment_proposals(self, *, _module_context):
        paths=sorted((self.state/'plan-amendments').glob('*.json'))
        self.inputs['amendment-inventory']=_module_context['json'].dumps([str(p) for p in paths]).encode()
        return [_module_context['json'].loads(self.file(p)) for p in paths]

    def queue_inventory(self, *, _module_context):
        paths=[*self.state.glob('priority-task.taken-*.md'),*self.state.glob('priority-task.inflight-*.md')]
        if (self.state/'priority-task.md').exists():paths.append(self.state/'priority-task.md')
        for directory in ('priority-queue','dedicated-queue'):paths+=list((self.state/directory).glob('*.md'))
        self.inputs['queue-inventory']=_module_context['json'].dumps([str(p) for p in paths]).encode()
        return paths

    def split_proposals(self, *, _module_context):
        paths=sorted((self.state/'plan-splits').glob('*.json'))
        self.inputs['split-inventory']=_module_context['json'].dumps([str(p) for p in paths]).encode()
        from scope_production.partitions import selected
        return selected(self,[_module_context['json'].loads(self.file(p)) for p in paths])

    def scope_proposals(self, *, _module_context):
        paths=sorted((self.state/'plan-scopes').glob('*.json'))
        self.inputs['scope-inventory']=_module_context['json'].dumps([str(p) for p in paths]).encode()
        from plan_scope_resolution import scope_records
        return scope_records(paths,self.file)

    def review_packet_inventory(self, *, _module_context):
        paths=[*self.queue_inventory(),*sorted((self.state/'plan-packets').glob('*.md')),*sorted(self.state.glob('guidance-used-*.md')),*sorted((self.state/'review-output-blocks').glob('*.json'))]
        self.inputs['review-packet-inventory']=_module_context['json'].dumps([str(p) for p in paths]).encode()
        return paths
