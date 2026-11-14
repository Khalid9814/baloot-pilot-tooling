"""Provider: authority methods; dependencies resolve through the public entry."""


class AuthorityMethods:
    def queue_tasks(self):
        from queue_registry import tasks
        return tasks(self)

    def packet_scopes(self,code,expected_digest=None,packet_raw=None):
        from packet_scope import parse_expected
        candidates=[self.state/'plan-packets'/f'{code}.md',*self.queue_inventory()] if packet_raw is None else []
        scopes=[]
        raws=(self.file(path,missing=b'') for path in dict.fromkeys(candidates)) if packet_raw is None else [packet_raw]
        for raw in raws:
            if expected_digest is not None and self._evidence_api.sha(raw)!=expected_digest:continue
            text=raw.decode()
            codes=self._evidence_api.re.findall(r'^TASK_CODE:[ \t]*(.*?)$',text,self._evidence_api.re.M)
            if code not in codes:continue
            if codes!=[code]:raise ValueError('ambiguous retained packet identity')
            # A registered historical packet with no canonical scope retains
            # empty scope and can never borrow an unpinned completion fallback.
            if packet_raw is not None and not self._evidence_api.re.search(r'^EXPECTED_FILES:',text,self._evidence_api.re.M):continue
            paths,bad=parse_expected(text.splitlines())
            if not paths or bad:raise ValueError('invalid retained packet scope: '+str(bad))
            scopes.append((paths,self._evidence_api.sha(raw)))
        if scopes and any(set(p)!=set(scopes[0][0]) for p,_ in scopes):
            raise ValueError('conflicting retained packet scopes')
        return scopes

    def packet_paths(self,code,packet_raw=None):
        scopes=self.packet_scopes(code,packet_raw=packet_raw)
        return scopes[0][0] if scopes else []

    def allowed_answers(self,sid):
        # Branch-specific owners remain closed to other arbitrary words.
        from plan_owner import BRANCH_ANSWERS
        return set(BRANCH_ANSWERS.get(sid,{}).values())

    def owner_gate(self,sid,row,intended_pr=None):
        raw=self.read(row['evidence_url'])
        if self._evidence_api.sha(raw)!=row['evidence_sha256']:return False
        r=self._evidence_api.json.loads(raw);pr=self.pr(r['pr'])
        from plan_pr import identifies
        item=next((s for s in self.plan['slices'] if s['slice_id']==sid and s['kind']=='OWNER'),None)
        targets={s['slice_id'] for s in self.plan['slices'] if s.get('owner_gate_item')==sid}
        if not targets:targets={sid.removeprefix('OWN-GH-')}
        if not item or not sid.startswith('OWN-GH-') or sum(identifies(pr,t,True,pr.get('task_marker')) for t in targets)!=1:return False
        numbers={s['pr'] for s in self.plan['slices'] if s['slice_id'] in targets and s.get('pr')}
        if item.get('pr'):numbers.add(item['pr'])
        if numbers and numbers!={r['pr']}:return False
        if intended_pr is not None and r['pr']!=intended_pr:return False
        return r.get('head')==pr['head']['sha'] and r.get('diff')==self.github_diff(pr) and self.owner.exact('GITHUB-APPROVAL',r['pr'],r['head'],r['diff'],r['ledger'])

    def owner_merge_gate(self,sid,row):
        # Completion only: no --merge parser is invoked before the owner's merge.
        block=self.owner.block(row['evidence_url'],row['evidence_sha256']);m=self._evidence_api.re.search(r' pr=#([0-9]+) head=([0-9a-f]{40}) Question:',block)
        if not m:return False
        pr=self.pr(int(m[1]))
        from plan_pr import identifies
        item=next((s for s in self.plan['slices'] if s['slice_id']==sid and s['kind']=='OWNER'),None)
        if not item or not sid.startswith('OWN-MERGE-'):return False
        targets={t for t,k in item.get('dependency_kinds',{}).items() if k=='READY_FOR_OWNER_MERGE'}
        if not targets:targets={sid.removeprefix('OWN-MERGE-')}
        if sum(identifies(pr,t,True,pr.get('task_marker')) for t in targets)!=1:return False
        numbers={s['pr'] for s in self.plan['slices'] if s['slice_id'] in targets and s.get('pr')}
        if item.get('pr'):numbers.add(item['pr'])
        if numbers and numbers!={pr['number']}:return False
        return bool(pr.get('merged_at') and pr['head']['sha']==m[2] and self.first_parent(pr['merge_commit_sha']) and
                    self.owner.exact('MERGE-APPROVAL',int(m[1]),m[2],None,row['evidence_url']))
