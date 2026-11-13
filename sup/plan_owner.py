"""One class-(a)/(b) owner evidence implementation, always chain-verified first.

Exact GITHUB/MERGE approvals are delegated to ledger-approval-check.sh. Ordinary
chat uses a verbatim Question/Answer pair and the named item, never a quote from
an agent/GitHub comment. Unknown or multi-answer prose is unresolved, not guessed.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
from plan_records import sha

SUP=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('owner_chain_evidence',SUP/'owner-ledger-chain.py')
CHAIN=importlib.util.module_from_spec(spec);spec.loader.exec_module(CHAIN)
AFFIRM={'نعم','موافق','أوافق','اوافق','اعتمد','اعتمده','اعتمدها','اعتمد الخطة','نعم اعتمده','نعم موافق','نعم أوافق','نعم اوافق','موافق ادمج','ادمج','نعم ادمج','yes','approve','approved'}

from plan_branches import BRANCHES,choice,untaken
BRANCH_ANSWERS={sid:row["aliases"] for sid,row in BRANCHES.items()}

PAIR=re.compile(r'[^\n]*? OWNER chat ([^«»\n]*?) Question: «([^«»]+)» Answer verbatim: «([^«»]+)»\s*')
# Only these exact, already adopted historical blocks have a legacy adapter.
ADOPTED={
    'OWN-ECON-CONFIRM':('35212040b07cfc79a940db7953be124e6504e1a72d7fb5fe643755fd0b2b9efe',),
    'OWN-HISTORY-CONFIRM':('5e373f4701d0da53283b99e1002ef3ff72c117bac5c0ac587a2f66eb9ef101cd',
                           'd1c1d297b51105e9465a269ae6ba446b9a38f8233e00be58d75b9358a24acd82'),
}


def token(name,text):
    return bool(re.search(r'(?<![A-Za-z0-9_-])'+re.escape(name)+r'(?![A-Za-z0-9_-])',text))


def plan_scope_subject(sid,block):
    subject=block.split('Answer verbatim:',1)[0]
    boundary=r'(?![A-Za-z0-9._-])'
    header=subject.split(' Question:',1)[0]
    named=(re.search(r'(?<![A-Za-z0-9._-])'+re.escape(sid)+boundary,header) or
           re.search(r'plan scope for '+re.escape(sid)+boundary,subject,re.I))
    return bool(named and ('plan-scope' in subject.lower() or 'plan scope' in subject.lower()))


def action_question(sid,row,question):
    """Closed positive contracts for approvals without an adopted plan question."""
    kind=row.get('kind')
    if kind=='PLAN-SCOPE':
        return question==f'Approve plan scope for {sid} EXPECTED_FILES: '+json.dumps(row['expected_files'])+'?'
    if kind=='QUEUE-SCOPE':
        return question==f'Approve queue scope for {sid} EXPECTED_FILES: '+json.dumps(row['expected_files'],ensure_ascii=False)+'?'
    if kind=='LOCAL-GATE-EXCEPTION':return question==f'Authorize LOCAL-GATE-EXCEPTION for {sid}?'
    if kind=='LOCAL-GATE-DISPOSITION':
        return bool(re.fullmatch(r'Approve LOCAL-GATE-DISPOSITION for '+re.escape(sid)+r' at [0-9a-f]{40}\?',question))
    return (question in {f'{sid} approve?',f'{sid} authorize action?',f'Approve {sid}?'} or
            (sid in BRANCH_ANSWERS and question==f'{sid} choose?') or
            bool(re.fullmatch(r'Approve deferral amendment '+re.escape(sid)+r' sha256=[0-9a-f]{64}\?',question)) or
            bool(re.fullmatch(r'Approve mini-replan '+re.escape(sid)+r' sha256=[0-9a-f]{64}\?',question)))


def branch_answer(sid,answer):
    return choice(sid,answer) or answer


class Owner:
    def __init__(self,plan,ledger,chain,expected_head=None,state=None,read_file=None):
        self.plan=plan;self.ledger=ledger;self.chain=chain
        self.state=state;self.read_file=read_file
        if expected_head is None:
            # Bound Path readers retain their source path. Providers that wrap
            # reads pass an explicit callback so every read gets the latest echo.
            source=getattr(chain,'__self__',None)
            path=source if isinstance(source,Path) else Path(os.environ.get('OWNER_CHAIN',str(CHAIN.TASKS/'owner-answers.chain.tsv')))
            self.expected_head=lambda:CHAIN.checkpoint_head(CHAIN.checkpoint_path(path))
        else:self.expected_head=expected_head

    def checkpoint(self):
        import socket
        if os.environ.get('BALOOT_HOST',socket.gethostname())=='sknana':
            # decision-sync currently transports markers only. Even a complete
            # local chain/checkpoint pair can be rolled back together. Until the
            # central publication/transport is implemented, no worker-local
            # callback or checkpoint may authorize an owner action.
            raise ValueError('DEFERRED-NEEDS-FILE: central owner freshness attestation unavailable on worker')
        value=self.expected_head() if callable(self.expected_head) else self.expected_head
        if not isinstance(value,str) or not re.fullmatch('[0-9a-f]{64}',value):
            raise ValueError('latest echoed owner checkpoint required')
        return value

    def authority(self):
        ledger=self.ledger();chain=self.chain();checkpoint=self.checkpoint()
        identity=CHAIN.evidence_identity(ledger,chain,self.plan,checkpoint)
        return ledger,chain,identity

    def bind(self,reference,digest):
        """Bind a grant to exact evidence bytes, chain head and echoed anchor."""
        if not isinstance(digest,str) or not re.fullmatch('[0-9a-f]{64}',digest):
            raise ValueError('owner grant evidence_sha256 required')
        ledger,chain,identity=self.authority()
        frozen=Owner(self.plan,lambda:ledger,lambda:chain,
                     expected_head=identity['checkpoint'],state=self.state,read_file=self.read_file)
        block=frozen.block(reference,digest)
        return frozen,block,dict(identity,evidence_sha256=digest)

    def unchanged(self,identity):
        if self.authority()[2]!={k:v for k,v in identity.items() if k!='evidence_sha256'}:
            raise ValueError('owner authority changed during grant verification')

    def blocks(self):
        ledger,chain,_=self.authority()
        plan=self.plan
        if 'owner_answers_chain_seed' not in plan.get('execution_policy',{}):
            plan=CHAIN.seed_plan(chain)
        expected=CHAIN.inventory(ledger,plan)
        return [(r[1],json.loads(r[4])) for r in expected]

    def block(self,reference,digest=None):
        match=re.fullmatch(r'ledger:('+CHAIN.STAMP+r')(?:#L([1-9][0-9]*))?',reference)
        if not match:raise ValueError('owner evidence must cite chained chat, never a GitHub comment')
        selected=[(span,b) for span,b in self.blocks() if CHAIN.OWNER.match(b)[1]==match[1] and
                (not match[2] or span.split('-')[0]==match[2])]
        if len(selected)!=1:raise ValueError('missing/ambiguous chained owner block')
        span,block=selected[0]
        if digest and sha(block.encode())!=digest:raise ValueError('owner block digest mismatch')
        from owner_channel import require
        try:
            require(block,CHAIN.decode(self.chain()),self.state,self.read_file,selected_span=span)
        except (KeyError,TypeError,IndexError) as error:
            raise ValueError('invalid TELEGRAM channel evidence') from error
        return block

    def answer(self,sid,row,point=None):
        ledger,chain,identity=self.authority()
        frozen=Owner(self.plan,lambda:ledger,lambda:chain,
                     expected_head=identity['checkpoint'],state=self.state,read_file=self.read_file)
        result=frozen._answer(sid,row,point)
        self.unchanged(identity)
        return result

    def _answer(self,sid,row,point=None):
        block=self.block(row['evidence_url'],row.get('evidence_sha256'))
        item=next((s for s in self.plan.get('slices',[]) if s['slice_id']==sid),{})
        if sid in ADOPTED and sha(block.encode())==ADOPTED[sid][0]:
            return self.adopted(sid,row,block,item)
        # One complete pair only. A header naming an item cannot bind an unrelated
        # question (or the first answer of a bulk record) to that item.
        q=PAIR.fullmatch(block)
        adopted=bool(q and q[2] in {item.get('question_ar'),item.get('question_en')})
        if not q or not q[2].strip() or not (token(sid,q[2]) or (token(sid,q[1]) and adopted)):
            raise ValueError('owner question missing or not about this item')
        if not adopted and any(s['slice_id']!=sid and s.get('kind')=='OWNER' and token(s['slice_id'],q[2]) for s in self.plan.get('slices',[])):
            raise ValueError('owner question names multiple items')
        if not adopted and not action_question(sid,row,q[2]):
            raise ValueError('owner question does not bind the positive action or adopted question')
        self.current(sid,row,block,item,point=point)
        answer=q[3].strip().rstrip('.!،')
        if '?' in answer or '؟' in answer:raise ValueError('answer is a question')
        return dict(**{'class':'a'},answer=branch_answer(sid,answer),question=q[2],block=block,source=row['evidence_url'])

    def adopted(self,sid,row,block,item):
        inventory={sha(b.encode()):b for _,b in self.blocks()}
        if any(h not in inventory for h in ADOPTED[sid]):raise ValueError('incomplete adopted owner evidence')
        blocks=[inventory[h] for h in ADOPTED[sid]]
        if sid=='OWN-ECON-CONFIRM':
            pairs=re.findall(r'  Q[1-4] "([^"\n]+)" -> OWNER: «([^«»]+)»',blocks[0])
        else:
            pairs=[re.search(r'Question: «([^«»]+)» Answer verbatim: «([^«»]+)»',b).groups() for b in blocks]
        points={f'Q{i+1}':dict(question=q,answer=a) for i,(q,a) in enumerate(pairs)}
        if item.get('owner_answer')!={key:'«'+p['answer']+'»' for key,p in points.items()}:
            raise ValueError('historical owner points differ from the adopted item')
        self.current(sid,row,block,item)
        # Each point above is independently pinned, including substantive alternatives.
        return dict(**{'class':'a'},answer='approved',question=item.get('question_en',''),points=points,
                    block=block,source=row['evidence_url'],block_sha256=list(ADOPTED[sid]))

    def current(self,sid,row,block,item,point=None):
        """A later applicable chained response retires the cited receipt, even if malformed."""
        blocks=[b for _,b in self.blocks()]
        selected=blocks.index(block)
        kind=row.get('kind')
        for later in blocks[selected+1:]:
            if kind=='PLAN-SCOPE' and not plan_scope_subject(sid,later):continue
            pair=PAIR.fullmatch(later)
            subject=later.split('Answer verbatim:',1)[0]
            applies=token(sid,subject) or (pair and pair[2] in {item.get('question_ar'),item.get('question_en')})
            if not applies:continue
            if point is not None and pair:
                named=re.findall(r'\(([^()]+)\)\s*[:=-]',pair[3])
                # A clearly named different point is independent. Unscoped or
                # malformed later decisions remain conservative supersessions.
                if named and str(point) not in named:continue
            if kind in {'LOCAL-GATE-EXCEPTION','LOCAL-GATE-DISPOSITION'}:
                actions={'LOCAL-GATE-EXCEPTION','LOCAL-GATE-DISPOSITION','GITHUB-APPROVAL','MERGE-APPROVAL'}
                if any(other in subject for other in actions-{kind}) and kind not in subject:continue
            raise ValueError('owner evidence superseded by a later chained decision')

    def approved(self,sid,row):
        a=self.answer(sid,row)
        if a['answer'] not in AFFIRM:raise ValueError('no unambiguous owner authorization')
        return a

    def exact(self,kind,pr,head,diff,reference):
        match=re.fullmatch(r'ledger:('+CHAIN.STAMP+r')(?:#L([1-9][0-9]*))?',reference)
        if not match or kind not in {'GITHUB-APPROVAL','MERGE-APPROVAL'}:return False
        ts=match[1]
        identity=f'- {ts} OWNER chat {kind} pr=#{pr} head={head}'
        if kind=='GITHUB-APPROVAL':identity+=f' diff={diff}'
        # The timestamp alone is not unique. Verify the chain, then bind the
        # complete tuple and any explicit line anchor before the shared verifier.
        selected=[(span,b) for span,b in self.blocks() if
                  re.match(re.escape(identity)+r'(?: TELEGRAM [^\n]+)? Question: «',b) and
                  (not match[2] or span.split('-')[0]==match[2])]
        if len(selected)!=1:return False
        span,block=selected[0]
        self.block('ledger:'+ts+'#L'+span.split('-')[0])
        args=['--merge',str(pr),head,ts] if kind=='MERGE-APPROVAL' else [str(pr),head,diff,ts]
        # The ledger snapshot is supplied by the caller; no owner ledger writes.
        import tempfile
        with tempfile.TemporaryDirectory(prefix='owner-check-') as d:
            root=Path(d)
            (root/'ledger').write_text(self.ledger())
            (root/'chain').write_text(self.chain())
            (root/'plan').write_text(json.dumps(self.plan if 'owner_answers_chain_seed' in self.plan.get('execution_policy',{}) else CHAIN.seed_plan(self.chain())))
            # Copy the caller's independent freshness anchor, never derive one
            # from this ledger/chain snapshot (which could be rolled back).
            CHAIN.record_checkpoint(root/'checkpoint',self.checkpoint(),'snapshot:verified-supervisor-echo')
            from owner_channel import state_root, read, MARKER
            source=state_root(self.state); state=root/'state';state.mkdir()
            def copy(name,missing=None):
                path=source/name
                raw=(self.read_file(path,missing=missing) if self.read_file is not None else
                     missing if not path.exists() and not path.is_symlink() and missing is not None else read(path))
                target=state/name;target.parent.mkdir(parents=True,exist_ok=True)
                fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,'wb') as stream:stream.write(raw)
                return raw
            mode=copy('owner-approval-mode',b'both\n').decode().strip()
            if mode=='telegram-only':copy('owner-approval-cutover.json')
            marker=MARKER.search(block)
            if marker:copy('owner-telegram/'+marker[1]+'.json')
            r=subprocess.run(['bash',str(SUP/'ledger-approval-check.sh'),*args],
                env=dict(os.environ,LEDGER=str(root/'ledger'),OWNER_CHAIN=str(root/'chain'),
                         OWNER_CHAIN_PLAN=str(root/'plan'),OWNER_CHAIN_CHECKPOINT=str(root/'checkpoint'),
                         OWNER_APPROVAL_STATE=str(state)),capture_output=True)
        return r.returncode==0


def other_branch(sid,answers):
    """Plan's explicitly enumerated owner branch closures (case o)."""
    return untaken(sid,answers)
