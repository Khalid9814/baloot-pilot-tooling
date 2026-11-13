"""Read-only evidence provider; every consumed byte is inventoried for audit replay."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import csv
from datetime import datetime,timezone
from email.utils import parsedate_to_datetime
import gzip
import hashlib
from http.client import parse_headers,HTTPException
import importlib.util
import io
import json
import os
import stat
from pathlib import Path
import re
import subprocess
import tempfile
import time
import zlib
import sys
from urllib.parse import urlparse
from plan_owner import Owner, CHAIN
from plan_records import sha,HEX40
from plan_heavy import gate_rows
from merge_slot import required_green,review_pass

SUP=Path(__file__).resolve().parent
TASKS=Path('/home/khalid/work/codex-tasks')
REPO='Khalid9814/baloot-platform'


def stderr_excerpt(stderr):
    text=stderr.decode('utf-8','replace') if isinstance(stderr,bytes) else (stderr or '')
    text=re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]','',text)
    text=re.sub(r'(?im)(authorization\s*:\s*|(?:token|password|secret)\s*[=:]\s*)[^\r\n]+',r'\1[redacted]',text)
    text=re.sub(r'(?i)\b(?:gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+|bearer\s+\S+)', '[redacted]',text)
    text=re.sub(r'https?://\S+','[url]',text)
    return ' '.join(''.join(c if c.isprintable() else ' ' for c in text).split())[:240] or '(no stderr)'


def retry_delay(stderr,attempt):
    text=stderr.decode('utf-8','replace') if isinstance(stderr,bytes) else (stderr or '')
    status=re.search(r'\bHTTP(?:/\d(?:\.\d)?)?\s+(\d{3})\b',text,re.I)
    code=int(status[1]) if status else None
    rate=bool(re.search(r'\b(?:secondary rate limit|rate limit exceeded|abuse detection)\b',text,re.I))
    # An explicit non-retryable HTTP status takes precedence over incidental text.
    if code is not None:
        transient=500<=code<=599 or code==429 or (code==403 and rate)
    else:transient=rate or bool(re.search(r'connection reset|timed? out|timeout',text,re.I))
    if not transient:return None
    delay=min(5,2**(attempt-1))
    after=re.search(r'(?im)^\s*Retry-After:\s*([^\r\n]+)',text)
    if after:
        try:
            value=after[1].strip()
            delay=int(value) if value.isdecimal() else (parsedate_to_datetime(value)-datetime.now(timezone.utc)).total_seconds()
        except (ValueError,TypeError,OverflowError):pass
    return max(0,min(5,delay))


class Provider:
    def __init__(self,plan,state,repo,merged=None,open_prs=None):
        self.plan=plan;self.state=Path(state);self.repo=Path(repo);self.inputs={};self.memo={};self.known_prs={}
        self.owner=Owner(plan,lambda:self.file(Path(os.environ.get('PILOT_EVIDENCE_TASKS',str(TASKS)))/'claude-ledger.md').decode(),
                         lambda:self.file(Path(os.environ.get('PILOT_EVIDENCE_TASKS',str(TASKS)))/'owner-answers.chain.tsv').decode(),
                         expected_head=lambda:CHAIN.checkpoint_head(CHAIN.checkpoint_path(Path(os.environ.get('PILOT_EVIDENCE_TASKS',str(TASKS)))/'owner-answers.chain.tsv'),self.file),
                         state=self.state,read_file=self.file)
        self.merged=merged if merged is not None else self.all_merged()
        self.open_prs=open_prs if open_prs is not None else self.api('pulls?state=open&per_page=100',pages=True)
        self.no_light_codes=self.exclusion_policy()
        self.gate_problems=[]
        self.gate_rows=gate_rows(self.file(self.state/'heavy-gate-pass.tsv',missing=b'').decode(),self.archive,self.gate_problems)

    def review_file(self,path):
        path=Path(path)
        raw=self.file(path,missing=b'')
        if path.name in {'system.md','standing-lessons.md','review_publishers.py'}:
            self.inputs['review-policy:'+path.name]=raw
        return raw

    def exclusion_policy(self):
        from light_gate_policy import load_exclusions
        try:
            codes=load_exclusions(self.state/'no-light-gate-codes',self.file)
            self.inputs['exclusions-valid']=b'1'
            return codes
        except (OSError,ValueError):
            self.inputs['exclusions-valid']=b'0'
            return None  # heavy evidence remains usable; no light waiver

    def file(self,path,missing=None):
        path=Path(path)
        if path.is_symlink():raise ValueError('symlinked evidence file')
        if path.exists() and not stat.S_ISREG(path.stat().st_mode):raise ValueError('evidence file is not regular')
        if not path.exists() and missing is not None:raw=missing
        else:raw=path.read_bytes()
        self.inputs[str(path)]=raw
        return raw

    def api(self,path,pages=False,fresh=False):
        key='github:'+path+(':pages' if pages else '')
        if not fresh and key in self.memo:return self.memo[key]
        if not fresh:
            cached=self.merged_memo(path,pages,key)
            if cached is not None:return cached
        chunks=[];page=1
        while True:
            target=path+('&' if '?' in path else '?')+'page='+str(page) if pages else path
            r,value=self.api_page(target)
            if not pages:
                data=value;self.inputs[key]=r.stdout;break
            if not isinstance(value,list) or len(value)>100:raise ValueError('incomplete API page')
            chunks.append(value)
            if len(value)<100:
                self.inputs[key]=json.dumps(chunks).encode();data=[row for chunk in chunks for row in chunk];break
            page+=1
        if re.fullmatch(r'pulls/[1-9][0-9]*',path) and self.memo.get(key)!=data:
            self.memo.pop(key+'/files?per_page=100:pages',None)
        self.memo[key]=data
        self.merged_memo(path,pages,key,write=True)
        return data

    def api_page(self,target):
        for attempt in range(1,4):
            self.api_budget=getattr(self,'api_budget',500)
            if self.api_budget<=0:raise ValueError('REST evidence budget exhausted')
            self.api_budget-=1
            try:
                r=subprocess.run(['bash','-c','source "$1" || exit; export GH_NOCACHE=1; _gh_call "${@:2}"',
                                  'plan-evidence',str(SUP/'ghwrap.sh'),'api',f'repos/{REPO}/{target}','--include'],
                                 capture_output=True,timeout=120)
                stderr=r.stderr or b''
                if r.stdout.startswith(b'HTTP/'):
                    response=io.BytesIO(r.stdout);status=response.readline()
                    try:headers=parse_headers(response)
                    except HTTPException:
                        raise ValueError(f'GitHub evidence unreadable: {target} ({attempt} attempts): malformed headers; {stderr_excerpt(stderr)}') from None
                    r.stdout=response.read()
                    stderr+=b'\n'+status
                    if headers.get('Retry-After') is not None:
                        stderr+=b'\nRetry-After: '+headers['Retry-After'].encode()
                delay=retry_delay(stderr,attempt) if r.returncode==1 else None
            except subprocess.TimeoutExpired as exc:
                stderr=b'gh subprocess timeout\n'+(exc.stderr or b'');delay=min(5,2**(attempt-1))
                r=None
            message=f'GitHub evidence unreadable: {target} ({attempt} attempts): {stderr_excerpt(stderr)}'
            if r is not None and not r.returncode:
                try:return r,json.loads(r.stdout)
                except ValueError:raise ValueError(message+'; malformed JSON') from None
            if delay is None or attempt==3:raise ValueError(message)
            if self.api_budget<=0:raise ValueError('REST evidence budget exhausted; '+message)
            time.sleep(delay)

    @staticmethod
    def merged_binding(pr):
        if not isinstance(pr,dict) or not pr.get('merged_at'):return None
        merge=pr.get('merge_commit_sha');head=pr.get('head')
        head=head.get('sha') if isinstance(head,dict) else None
        if all(isinstance(s,str) and HEX40.fullmatch(s) for s in (merge,head)):return [merge,head]

    def merged_memo(self,path,pages,key,write=False):
        match=re.fullmatch(r'pulls/([1-9][0-9]*)(/files\?per_page=100)?',path)
        if not match or pages!=bool(match[2]):return None
        n=int(match[1]);prkey=f'github:pulls/{n}'
        # A current PR observation (including an unmerged one) supersedes the list.
        pr=self.memo.get(prkey)
        if pr is None:
            if any(p.get('number')==n for p in getattr(self,'open_prs',[])):return None
            pr=next((p for p in getattr(self,'merged',[]) if p.get('number')==n),None)
        binding=self.merged_binding(pr)
        if binding is None:return None
        memo=Path.home()/'.cache'/'baloot-merged'/f'pr-{n}-{binding[0]}-{binding[1]}-{"files" if pages else "record"}.json.gz'
        try:
            if not write:
                if memo.is_symlink():return None
                record=json.loads(gzip.decompress(memo.read_bytes()))
                if not isinstance(record,dict) or record.get('key')!=key or record.get('binding')!=binding:return None
                # A refreshed inventory may change mutable prose on the same SHA.
                if not pages and record.get('updated_at')!=pr.get('updated_at'):return None
                raw=record['raw'].encode();value=json.loads(raw)
                if not pages and isinstance(value,dict) and any(
                        field in pr and value.get(field)!=pr[field] for field in ('title','body','updated_at')):return None
                if pages:
                    if (not isinstance(value,list) or not value or
                        any(not isinstance(chunk,list) or len(chunk)!=100 for chunk in value[:-1]) or
                        not isinstance(value[-1],list) or len(value[-1])>=100):return None
                    value=[row for chunk in value for row in chunk]
                    if any(not isinstance(row,dict) or not isinstance(row.get('filename'),str) for row in value):return None
                elif (not isinstance(value,dict) or value.get('number')!=n or self.merged_binding(value)!=binding):return None
                self.inputs[key]=raw;self.memo[key]=value
                return value
            raw=self.inputs[key]
            record=dict(key=key,binding=binding,updated_at=pr.get('updated_at'),raw=raw.decode())
            memo.parent.mkdir(parents=True,exist_ok=True)
            import fcntl
            from merged_inventory import prune
            # Optional publication shares the inventory's nonblocking exclusion
            # and storage bound; no API observation holds this lock.
            with (memo.parent/'.inventory.lock').open('a') as lock:
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:return None
                payload=gzip.compress(json.dumps(record).encode())
                if len(payload)>32*1024*1024:return None
                with tempfile.NamedTemporaryFile(dir=memo.parent,delete=False) as tmp:
                    try:
                        tmp.write(payload);tmp.close();os.replace(tmp.name,memo)
                    finally:
                        Path(tmp.name).unlink(missing_ok=True)
                prune(memo.parent,memo)
        except (OSError,ValueError,TypeError,KeyError,AttributeError,EOFError,zlib.error):
            # A memo is optional; corrupt/unreadable records always fall back to gh.
            return None

    def git(self,*args):
        # Use the chooser/regate boundary, including its environment, replacement
        # and graft protection and local configuration inspection.
        r=subprocess.run([sys.executable,str(SUP/'pilot_git.py'),'-C',str(self.repo),*args],
                         capture_output=True,text=True,timeout=120)
        self.inputs['git:'+json.dumps(args)]=json.dumps(dict(returncode=r.returncode,stdout=r.stdout,stderr=r.stderr)).encode()
        return r

    def read(self,url):
        u=urlparse(url)
        if u.scheme!='https' or u.netloc!='github.com' or u.username or u.query:
            raise ValueError('evidence must be an exact repository GitHub URL')
        m=re.fullmatch('/'+REPO+r'/(?:issues|pull)/([1-9][0-9]*)',u.path)
        c=re.fullmatch(r'issuecomment-([0-9]+)',u.fragment)
        if m and c:
            record=self.api('issues/comments/'+c[1])
            if record.get('issue_url')!=f'https://api.github.com/repos/{REPO}/issues/{m[1]}':
                raise ValueError('evidence comment belongs to another repository')
            from merge_slot import review_reference
            if review_reference(record,int(m[1]))[1]!=int(c[1]):
                raise ValueError('evidence comment id differs')
            return record['body'].encode()
        m=re.fullmatch('/'+REPO+r'/blob/([0-9a-f]{40})/(.+)',u.path)
        if not m or u.fragment or '..' in m[2].split('/'):raise ValueError('artifact URL must pin a full commit')
        r=self.git('show',m[1]+':'+m[2])
        if r.returncode:raise ValueError('artifact missing at cited commit')
        return r.stdout.encode()

    def source_comment(self,ref):
        from merge_slot import review_reference
        u=urlparse(ref['published_url'])
        m=re.fullmatch('/'+REPO+r'/(?:issues|pull)/([1-9][0-9]*)',u.path)
        c=re.fullmatch(r'issuecomment-([1-9][0-9]*)',u.fragment)
        if u.scheme!='https' or u.netloc!='github.com' or u.query or not m or not c:
            raise ValueError('published review/decision requires exact GitHub comment URL')
        source=self.api('issues/comments/'+c[1])
        _,cid,stamp=review_reference(source,int(m[1]))
        if cid!=int(c[1]) or cid!=ref.get('comment_id') or stamp!=ref.get('updated_at'):
            raise ValueError('published comment id/updated_at differs')
        if sha(source['body'].encode())!=ref.get('published_sha256'):
            raise ValueError('published evidence hash differs')
        return source

    def published(self,ref):
        if ref.get('kind')=='published-head-decision-v1':
            from merge_author import decision
            return decision(self,ref)
        source=self.source_comment(ref)
        value=json.loads(source['body'])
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
                try:decision=json.loads(c.get('body',''))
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
        p=Path(path);root=self.state/'gate-logs'
        if root.is_symlink() or p.parent.resolve()!=root.resolve() or not re.fullmatch(r'[0-9a-f]{64}\.(?:log|manifest\.json)',p.name):raise ValueError('gate archive outside content-addressed directory')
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
        result=inventory(Path.home()/'.cache/baloot-merged',head,fetch)
        # Cache bytes used for completion are explicit replay inputs too.
        self.inputs['merged-inventory']=json.dumps(result).encode()
        return result

    def pr(self,n):
        p=dict(self.api('pulls/'+str(n)))
        # A TASK_CODE review is allowed for pre-plan/queue work; later plan PRs name the objective.
        p['pre_plan']=bool(p.get('created_at') and p['created_at']<'2026-11-11T08:05:41Z')
        if not hasattr(self,'known_prs'):self.known_prs={}
        self.known_prs[n]=p
        return p

    def changed_files(self,n):return [f['filename'] for f in self.api(f'pulls/{n}/files?per_page=100',pages=True)]
    def on_main(self,head):return self.git('merge-base','--is-ancestor',head,'origin/main').returncode==0
    def up_to_date(self,head):return self.git('merge-base','--is-ancestor','origin/main',head).returncode==0
    def before_base(self,head):return self.git('merge-base','--is-ancestor',head,self.plan['base']).returncode==0
    def first_parent(self,head):return head in self.git('rev-list','--first-parent','origin/main').stdout.splitlines()
    def reverted(self,n):
        # Merged revert records are explicit; ambiguous/unparseable revert evidence keeps work open.
        return any(re.search(r'(?im)^Reverts(?::)? (?:Khalid9814/baloot-platform)?#'+str(n)+r'(?:$|\s|\.)',(p.get('body') or '')) for p in self.merged)

    def ci_green(self,head):
        key='checks:'+head
        if key not in self.memo:
            r=subprocess.run(['bash',str(SUP/'checks-judge.sh'),head],capture_output=True,timeout=120)
            if r.returncode:raise ValueError('exact-head checks unreadable')
            self.inputs[key]=r.stdout
            required=self.api('rules/branches/main')
            contexts=[x for rule in required if rule.get('type')=='required_status_checks' for x in rule['parameters']['required_status_checks']]
            numbers={p['number'] for p in [*self.merged,*self.open_prs,*getattr(self,'known_prs',{}).values()] if (p.get('head',{}).get('sha') or p.get('headRefOid'))==head}
            if len(numbers)!=1:raise ValueError('CI evidence has no unique PR identity')
            self.memo[key]=required_green(r.stdout.decode(),contexts,state=self.state,head=head,pr=numbers.pop(),
                                           read=lambda path:self.file(path,missing=b''))
        return self.memo[key]

    def current_check_contract(self,pr,record,code):
        from historical_checks import verify
        frozen=verify(record.get('required_check_contract'),pr,code)
        rules=self.api('rules/branches/main')
        live=[x for rule in rules if rule.get('type')=='required_status_checks' for x in rule['parameters']['required_status_checks']]
        if sorted(json.dumps(x,sort_keys=True) for x in live)!=sorted(json.dumps(x,sort_keys=True) for x in frozen):return False
        ci=json.loads(self.file(self.state/f"ci-contract-{pr['number']}-{pr['head']['sha']}.json"))
        return ci.get('task_required_contexts')==record['required_check_contract']['task_required_contexts']

    def historical_ci_green(self,pr,record,code):
        from historical_checks import verify
        required=verify(record.get('required_check_contract'),pr,code)
        head=pr['head']['sha'];key='checks:'+head
        if key not in self.inputs:
            result=subprocess.run(['bash',str(SUP/'checks-judge.sh'),head],capture_output=True,timeout=120)
            if result.returncode:raise ValueError('historical exact-head checks unreadable')
            self.inputs[key]=result.stdout
        ci=json.loads(self.file(self.state/f"ci-contract-{pr['number']}-{head}.json"))
        if ci.get('task_required_contexts')!=record['required_check_contract']['task_required_contexts']:raise ValueError('historical task contract changed')
        return required_green(self.inputs[key].decode(),required,state=self.state,head=head,pr=pr['number'],read=lambda path:self.file(path,missing=b''))

    def independent_head(self,pr):
        text=self.api(f'issues/{pr["number"]}/comments?per_page=100',pages=True)
        # Include the exact local collector bytes in the snapshot inventory.
        self.file(self.state/'sup-reviewed',missing=b'')
        return review_pass(self.state,pr['number'],pr['head']['sha'],text,self.file(self.state/'sup-reviewed',missing=b'').decode(),
                           api=self.api,read=self.review_file,packet_inventory=self.review_packet_inventory)

    def github_diff(self,pr):
        # For merged PRs use its actual base parent, never today's main three-dot head.
        base=pr.get('base',{}).get('sha')
        if not HEX40.fullmatch(base or ''):raise ValueError('PR base SHA missing')
        r=self.git('diff','--no-ext-diff','--no-textconv','--full-index',base+'...'+pr['head']['sha'],'--','.github')
        if r.returncode or not r.stdout:raise ValueError('exact github diff unavailable/empty')
        return sha(r.stdout.encode())

    def queue_tasks(self):
        from queue_registry import tasks
        return tasks(self)

    def packet_scopes(self,code,expected_digest=None,packet_raw=None):
        from packet_scope import parse_expected
        candidates=[self.state/'plan-packets'/f'{code}.md',*self.queue_inventory()] if packet_raw is None else []
        scopes=[]
        raws=(self.file(path,missing=b'') for path in dict.fromkeys(candidates)) if packet_raw is None else [packet_raw]
        for raw in raws:
            if expected_digest is not None and sha(raw)!=expected_digest:continue
            text=raw.decode()
            codes=re.findall(r'^TASK_CODE:[ \t]*(.*?)$',text,re.M)
            if code not in codes:continue
            if codes!=[code]:raise ValueError('ambiguous retained packet identity')
            # A registered historical packet with no canonical scope retains
            # empty scope and can never borrow an unpinned completion fallback.
            if packet_raw is not None and not re.search(r'^EXPECTED_FILES:',text,re.M):continue
            paths,bad=parse_expected(text.splitlines())
            if not paths or bad:raise ValueError('invalid retained packet scope: '+str(bad))
            scopes.append((paths,sha(raw)))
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
        if sha(raw)!=row['evidence_sha256']:return False
        r=json.loads(raw);pr=self.pr(r['pr'])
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
        block=self.owner.block(row['evidence_url'],row['evidence_sha256']);m=re.search(r' pr=#([0-9]+) head=([0-9a-f]{40}) Question:',block)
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

    def pure_split(self,s):
        path=self.state/'plan-splits'/f'{s["slice_id"]}.json'
        raw=self.file(path,missing=b'')
        if not raw:return False
        r=json.loads(raw);parent=next((x for x in self.plan['slices'] if x['slice_id']==r['parent']),None)
        if not parent or r.get('objective')!=parent['objective'] or not r.get('supervisor_receipt'):return False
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
        if not isinstance(reference,dict) or not re.fullmatch(r'https://github.com/'+REPO+r'/issues/1527#issuecomment-[0-9]+',reference.get('url','')):return False
        raw=self.read(reference['url'])
        if sha(raw)!=reference.get('sha256'):return False
        receipt=json.loads(raw)
        return (receipt.get('kind')=='PURE_SPLIT' and receipt.get('author',{}).get('role')=='supervisor' and receipt.get('parent')==r['parent'] and receipt.get('children')==children and
                receipt.get('objective')==parent['objective'] and {a.get('agent') for a in receipt.get('assents',[]) if a.get('assent')=='AGREE'}=={'Claude','Codex'})

    def postmerge_attempted(self,n):
        path=self.state/f'postmerge-heavy-{n}.attempt.json'
        raw=self.file(path,missing=b'')
        if not raw:return False
        r=json.loads(raw);pr=self.pr(n)
        return (r.get('pr')==n and r.get('head')==pr['merge_commit_sha'] and r.get('ran') is True and
                type(r.get('exit_code'))==int and r['exit_code']!=0 and sha(self.archive(r['archive']))==r['sha256'])

    def ruleset_proof(self,a):
        before=a.get('before',{});after=a.get('after',{})
        contexts=after.get('required_contexts',[])
        return (a.get('ruleset_id')==18533694 and bool(before) and
                {'classifier','game-protocol-contract-index'}<=set(contexts) and
                a.get('checks') and all(c.get('head')==a.get('head') and c.get('conclusion')=='success' and c.get('run_id') for c in a['checks']) and
                {'classifier','game-protocol-contract-index'}<={c.get('context') for c in a['checks']})

    def resolve_citation(self,c,audited):
        kind=c.get('kind')
        if kind=='pr':
            pr=self.pr(c['number']);return bool(pr.get('merged_at') and
                self.git('merge-base','--is-ancestor',pr['merge_commit_sha'],audited).returncode==0)
        if kind=='commit':
            return bool(HEX40.fullmatch(c.get('sha','')) and self.git('merge-base','--is-ancestor',c['sha'],audited).returncode==0)
        if kind=='file':
            path=c.get('path','')
            if path.startswith('/') or '..' in path.split('/'):return False
            r=self.git('show',audited+':'+path);return r.returncode==0 and sha(r.stdout.encode())==c.get('sha256')
        if kind=='run':
            r=self.api('actions/runs/'+str(c['id']));return (r.get('head_sha')==c.get('head') and
                r.get('conclusion')=='success' and bool(HEX40.fullmatch(r.get('head_sha',''))) and
                self.git('merge-base','--is-ancestor',r['head_sha'],audited).returncode==0)
        return False

    def audit_binding(self,release):
        from plan_audit import binding,expected_identity
        r=self.git('show',release+':docs/release/FINAL_AUDIT_LR130.md')
        if r.returncode:raise ValueError('audit report missing')
        records=[json.loads(m[1]) for m in re.finditer(r'^AUDIT_BINDING: (\{.*\})$',r.stdout,re.M)]
        if not records:raise ValueError('CLEAN report has no artifact/receipt binding')
        report=records[-1]
        a=json.loads(self.read(report['artifact']['url']));receipt=json.loads(self.read(report['receipt']['url']))
        invalid_raw=self.file(self.state/'audit-binding-invalid',missing=b'')
        if invalid_raw:
            invalid=json.loads(invalid_raw)
            if not isinstance(invalid,dict) or self.git('merge-base','--is-ancestor',invalid['main'],a['audited_sha']).returncode:
                raise ValueError('outside merge voided binding; a new re-audit is required')
        return binding(self,release,report,a,receipt,TASKS/'audit'/a['run_id'],self.plan['execution_policy']['audit_scope'],expected_audit=expected_identity(self.plan))

    def verify_agreement(self,reference,code,pr):
        if isinstance(reference,dict) and reference.get('kind')=='owner-admission-head-passes-v1':
            from merge_author import verify_agreement,validate_record
            from plan_pr import merge_record
            record=merge_record(pr,self)
            validate_record(self,record,pr)
            return verify_agreement(self,reference,code,pr)
        if not isinstance(reference,dict) or not {'url','sha256'}<=reference.keys():return False
        raw=self.read(reference['url'])
        if sha(raw)!=reference['sha256']:return False
        if not pr.get('pre_plan') and code in {s['slice_id'] for s in self.plan['slices']}:
            callback=getattr(self,'agreement_check',None) or self.check_agreement
            s=next(s for s in self.plan['slices'] if s['slice_id']==code)
            path=self.state/'plan-packets'/f'{code}.md'
            bases=re.findall(r'^MEASURED_BASE: ([0-9a-f]{40})$',self.file(path).decode(),re.M)
            if len(bases)!=1:return False
            result=callback(s,path,bases[0])
            if not isinstance(result,dict) or result.get('agreement_sha256')!=sha(raw):return False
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

    def lock_decision(self,row):
        path=self.state/'lock-decisions'/(sha(row['path'].encode())+'.json')
        if not path.exists():return False
        ref=json.loads(self.file(path));url=ref['evidence_url']
        if not re.fullmatch(r'https://github.com/'+REPO+r'/issues/1527#issuecomment-[0-9]+',url):return False
        raw=self.read(url)
        if sha(raw)!=ref['evidence_sha256']:return False
        decision=json.loads(raw)
        valid=(decision.get('kind')=='LOCK_SUPERSEDED' and decision.get('path')==row['path'] and
               decision.get('holder')==row['slice_id'] and decision.get('pr')==row['pr'] and
               decision.get('author',{}).get('role')=='supervisor' and decision.get('successor') and decision.get('successor_regates') is True)
        return bool(valid)

    def agreement_directory(self):
        path=Path(getattr(self,'agreements',TASKS/'packet-agreements'))
        self.inputs['agreement-root']=str(path).encode();return path

    def task_document(self,source,digest):
        from agreement_sources import read_tasks
        raw=read_tasks(source,digest)
        self.inputs['task-source:'+source]=raw
        return raw

    def check_agreement(self,s,path,base):
        from plan_agreement import check
        return check(self,s,path,base)

    def amendment_proposals(self):
        paths=sorted((self.state/'plan-amendments').glob('*.json'))
        self.inputs['amendment-inventory']=json.dumps([str(p) for p in paths]).encode()
        return [json.loads(self.file(p)) for p in paths]

    def queue_inventory(self):
        paths=[*self.state.glob('priority-task.taken-*.md'),*self.state.glob('priority-task.inflight-*.md')]
        if (self.state/'priority-task.md').exists():paths.append(self.state/'priority-task.md')
        for directory in ('priority-queue','dedicated-queue'):paths+=list((self.state/directory).glob('*.md'))
        self.inputs['queue-inventory']=json.dumps([str(p) for p in paths]).encode()
        return paths

    def split_proposals(self):
        paths=sorted((self.state/'plan-splits').glob('*.json'))
        self.inputs['split-inventory']=json.dumps([str(p) for p in paths]).encode()
        return [json.loads(self.file(p)) for p in paths]

    def scope_proposals(self):
        paths=sorted((self.state/'plan-scopes').glob('*.json'))
        self.inputs['scope-inventory']=json.dumps([str(p) for p in paths]).encode()
        from plan_scope_resolution import scope_records
        return scope_records(paths,self.file)

    def review_packet_inventory(self):
        paths=[*self.queue_inventory(),*sorted((self.state/'plan-packets').glob('*.md')),*sorted(self.state.glob('guidance-used-*.md')),*sorted((self.state/'review-output-blocks').glob('*.json'))]
        self.inputs['review-packet-inventory']=json.dumps([str(p) for p in paths]).encode()
        return paths
