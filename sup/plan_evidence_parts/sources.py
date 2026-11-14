"""Provider: sources methods; dependencies resolve through the public entry."""


class SourcesMethods:
    def git(self,*args):
        # Use the chooser/regate boundary, including its environment, replacement
        # and graft protection and local configuration inspection.
        r=self._evidence_api.subprocess.run([self._evidence_api.sys.executable,str(self._evidence_api.SUP/'pilot_git.py'),'-C',str(self.repo),*args],
                         capture_output=True,text=True,timeout=120)
        self.inputs['git:'+self._evidence_api.json.dumps(args)]=self._evidence_api.json.dumps(dict(returncode=r.returncode,stdout=r.stdout,stderr=r.stderr)).encode()
        return r

    def read(self,url):
        u=self._evidence_api.urlparse(url)
        if u.scheme!='https' or u.netloc!='github.com' or u.username or u.query:
            raise ValueError('evidence must be an exact repository GitHub URL')
        m=self._evidence_api.re.fullmatch('/'+self._evidence_api.REPO+r'/(?:issues|pull)/([1-9][0-9]*)',u.path)
        c=self._evidence_api.re.fullmatch(r'issuecomment-([0-9]+)',u.fragment)
        if m and c:
            record=self.api('issues/comments/'+c[1])
            if record.get('issue_url')!=f'https://api.github.com/repos/{self._evidence_api.REPO}/issues/{m[1]}':
                raise ValueError('evidence comment belongs to another repository')
            from merge_slot import review_reference
            if review_reference(record,int(m[1]))[1]!=int(c[1]):
                raise ValueError('evidence comment id differs')
            return record['body'].encode()
        m=self._evidence_api.re.fullmatch('/'+self._evidence_api.REPO+r'/blob/([0-9a-f]{40})/(.+)',u.path)
        if not m or u.fragment or '..' in m[2].split('/'):raise ValueError('artifact URL must pin a full commit')
        r=self.git('show',m[1]+':'+m[2])
        if r.returncode:raise ValueError('artifact missing at cited commit')
        return r.stdout.encode()

    def source_comment(self,ref):
        from merge_slot import review_reference
        u=self._evidence_api.urlparse(ref['published_url'])
        m=self._evidence_api.re.fullmatch('/'+self._evidence_api.REPO+r'/(?:issues|pull)/([1-9][0-9]*)',u.path)
        c=self._evidence_api.re.fullmatch(r'issuecomment-([1-9][0-9]*)',u.fragment)
        if u.scheme!='https' or u.netloc!='github.com' or u.query or not m or not c:
            raise ValueError('published review/decision requires exact GitHub comment URL')
        source=self.api('issues/comments/'+c[1])
        _,cid,stamp=review_reference(source,int(m[1]))
        if cid!=int(c[1]) or cid!=ref.get('comment_id') or stamp!=ref.get('updated_at'):
            raise ValueError('published comment id/updated_at differs')
        if self._evidence_api.sha(source['body'].encode())!=ref.get('published_sha256'):
            raise ValueError('published evidence hash differs')
        return source

    def published(self,ref):
        if ref.get('kind')=='published-head-decision-v1':
            from merge_author import decision
            return decision(self,ref)
        source=self.source_comment(ref)
        value=self._evidence_api.json.loads(source['body'])
        if not isinstance(value,dict):raise ValueError('published evidence is not an object')
        if value.get('kind')=='pilot-review-decision':
            from merge_producer import source_pass, latest_source
            original=self.source_comment(value['source'])
            from merge_slot import review_reference
            review_reference(original,value['pr'])
            comments=self.api(f'issues/{value["pr"]}/comments?per_page=100',pages=True)
            if value.get('verdict')!='PASS' or not source_pass(original,value['head'],value['model'],comments,state=self.state,api=self.api,
                    read=self.review_file,packet_inventory=self.review_packet_inventory):
                raise ValueError('translated review no longer PASS')
            latest=latest_source(comments,value['head'],value['model'],read=self.review_file)
            if not latest or latest['id']!=original['id']:
                raise ValueError('translated review superseded by later decision')
        if value.get('kind')=='pilot-merge-decision':
            from plan_records import utc
            comments=self.api(f'issues/{value["pr"]}/comments?per_page=100',pages=True)
            candidates=[]
            for c in comments:
                try:decision=self._evidence_api.json.loads(c.get('body',''))
                except ValueError:continue
                if not isinstance(decision,dict):continue
                if (decision.get('kind')=='pilot-merge-decision' and decision.get('pr')==value['pr'] and
                    decision.get('head')==value['head'] and decision.get('model')==value['model']):
                    candidates.append(c)
            latest=max(candidates,key=lambda c:(utc(c['created_at']),c['id'])) if candidates else None
            if value.get('verdict')!='PASS' or not latest or latest['id']!=source['id']:
                raise ValueError('merge decision is not the latest same-head PASS')
        return value

    def archive(self,path):
        p=self._evidence_api.Path(path);root=self.state/'gate-logs'
        if root.is_symlink() or p.parent.resolve()!=root.resolve() or not self._evidence_api.re.fullmatch(r'[0-9a-f]{64}\.(?:log|manifest\.json)',p.name):raise ValueError('gate archive outside content-addressed directory')
        return self.file(p)

    def all_merged(self):
        branch=self.api('branches/main',fresh=True)
        if not isinstance(branch,dict) or not isinstance(branch.get('commit'),dict):raise ValueError('malformed GitHub main branch')
        head=branch['commit'].get('sha','')
        from merged_inventory import inventory
        def fetch(since):
            rows=[];page=1
            while True:
                path='pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100&page='+str(page)
                chunk=self.api(path,fresh=True)
                from merged_inventory import validate
                validate(chunk);rows.extend(chunk)
                if len(chunk)>100:raise ValueError('malformed PR page')
                if len(chunk)<100 or (since and min(r['updated_at'] for r in chunk)<since):return rows
                page+=1
                if page>10000:raise ValueError('merged inventory pagination bound')
        result=inventory(self._evidence_api.Path.home()/'.cache/baloot-merged',head,fetch)
        # Cache bytes used for completion are explicit replay inputs too.
        self.inputs['merged-inventory']=self._evidence_api.json.dumps(result).encode()
        return result
