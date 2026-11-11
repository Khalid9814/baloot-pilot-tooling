"""Durable owner-request lifecycle. Pure clock/readiness decisions, kernel flock.

No approval is created here and no owner answer is written. `reserve` is called
only after readiness was established, immediately before publishing the question.
The same reservation file governs github, owner-merge and ruleset requests.
"""
from contextlib import contextmanager
import fcntl
import json
import math
import re
import os
from pathlib import Path
import tempfile
from merge_slot import askable, ready

TTL=12*3600
KINDS={'GITHUB-APPROVAL','MERGE-APPROVAL','OWN-RULESET-PRE'}


class Requests:
    def __init__(self,state,now):
        self.root=Path(state);self.now=now;self.path=self.root/'owner-request.json'

    @contextmanager
    def transaction(self):
        self.root.mkdir(parents=True,exist_ok=True)
        with (self.root/'.owner-request.lock').open('a') as f:
            fcntl.flock(f,fcntl.LOCK_EX)
            yield

    def load(self):
        if not self.path.exists():return dict(active=None,retired=[],ruleset_next=None)
        if self.path.is_symlink():raise ValueError('symlinked request state')
        r=json.loads(self.path.read_text())
        if set(r)!={'active','retired','ruleset_next'} or not isinstance(r['retired'],list):
            raise ValueError('unreadable request state')
        for request in [r['active'],r['ruleset_next'],*r['retired']]:
            if request is not None and (not isinstance(request,dict) or not {'kind','pr','head','requested'}<=request.keys() or
                request['kind'] not in KINDS or type(request['pr'])!=int or
                not isinstance(request['head'],str) or not re.fullmatch('[0-9a-f]{40}',request['head']) or
                type(request['requested']) not in (float,int) or not math.isfinite(request['requested']) or request['requested']>self.now):
                raise ValueError('malformed owner request')
        return r

    def save(self,data):
        fd,tmp=tempfile.mkstemp(prefix='.request-',dir=self.root)
        try:
            with os.fdopen(fd,'w') as f:
                json.dump(data,f);f.flush();os.fsync(f.fileno())
            os.replace(tmp,self.path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)

    def refresh(self,data,rows,ruleset_execution=None):
        current=data['active']
        if current:
            row=next((r for r in rows if r['number']==current['pr']),None)
            elapsed=self.now-current['requested']
            reason=None
            if current['kind']=='OWN-RULESET-PRE' and ruleset_execution:
                if ruleset_execution.get('head')!=current['head'] or ruleset_execution.get('pr')!=current['pr']:
                    raise ValueError('ruleset execution binds a different PR/head')
                data['ruleset_next']=dict(current)
                reason='ruleset executed; named B3B head next'
            elif row is None or row.get('state') in ('MERGED','CLOSED'):reason='merged/closed'
            elif row['head']!=current['head']:reason='head changed'
            elif not ready(row):reason='head behind main, red or review no longer PASS'
            elif elapsed>=TTL:reason='12h expired'
            elif current['kind']=='GITHUB-APPROVAL' and row.get('approved'):reason='answered'
            if reason:
                data['retired'].append(dict(current,reason=reason,ended=self.now));data['active']=None
        nxt=data['ruleset_next']
        if nxt:
            row=next((r for r in rows if r['number']==nxt['pr']),None)
            if row is None or row.get('state')=='MERGED':data['ruleset_next']=None
            elif row['head']!=nxt['head'] or not ready(row):
                raise ValueError('ruleset successor changed/unready: supervisor must re-request exact head')
        return data

    def reserve(self,row,kind,rows,ruleset_execution=None):
        if kind not in KINDS:raise ValueError('unknown owner request kind')
        if kind=='OWN-RULESET-PRE':
            if row.get('task_code')!='CI-READY-2-P1B3B' or not ready(row):
                raise ValueError('ruleset question needs up-to-date green reviewed B3B')
        elif not askable(row,kind):raise ValueError('owner request is not ready on this exact head')
        with self.transaction():
            data=self.refresh(self.load(),rows,ruleset_execution)
            successor=data['ruleset_next']
            successor_approval=(successor and kind=='GITHUB-APPROVAL' and successor['pr']==row['number'] and successor['head']==row['head'])
            if data['active'] or (successor and not successor_approval):
                raise ValueError('another owner request/pause is outstanding')
            if any(r.get('github') and r.get('approved') and ready(r) for r in rows):
                raise ValueError('approved .github winner must merge before the next request')
            if any(r['kind']==kind and r['pr']==row['number'] and r['head']==row['head'] for r in data['retired']):
                raise ValueError('retired request needs a new up-to-date green head')
            data['active']=dict(kind=kind,pr=row['number'],head=row['head'],requested=self.now)
            self.save(data)
            return data['active']

    def decision(self,rows,ruleset_execution=None):
        with self.transaction():
            data=self.refresh(self.load(),rows,ruleset_execution);self.save(data)
        # One precedence order: ruleset pause, owner-merge pause, ruleset successor,
        # then the scheduler's github priority. A pending github answer uses no slot.
        active=data['active']
        if active and active['kind'] in ('OWN-RULESET-PRE','MERGE-APPROVAL'):
            return dict(pause=active['kind'],next=None)
        if data['ruleset_next']:return dict(pause=None,next=data['ruleset_next']['pr'])
        return dict(pause=None,next=None)


def conditional_dependencies(slice_, answer):
    """Only an (a) yes to the named confirm point drops its exact edge."""
    deps=list(slice_.get('depends_on') or [])
    import re
    for edge in slice_.get('conditional_edges') or []:
        m=re.fullmatch(r'(OWN-[A-Z0-9-]+) \(([0-9]+)\) answered yes \(owner_evidence \(a\)\); kept on no or while unanswered',edge['dropped_when'])
        if not m:raise ValueError('unrecognized conditional-edge contract')
        record=answer(m[1],int(m[2]))
        if record and record.get('class')=='a' and record.get('answer')=='yes' and edge['dep'] in deps:
            deps.remove(edge['dep'])
    return deps
