"""One class-(a)/(b) owner evidence implementation, always chain-verified first.

Exact GITHUB/MERGE approvals are delegated to ledger-approval-check.sh. Ordinary
chat uses a verbatim Question/Answer pair and the named item, never a quote from
an agent/GitHub comment. Unknown or multi-answer prose is unresolved, not guessed.
"""
import importlib.util
import json
from pathlib import Path
import re
import subprocess
from plan_records import sha

SUP=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('owner_chain_evidence',SUP/'owner-ledger-chain.py')
CHAIN=importlib.util.module_from_spec(spec);spec.loader.exec_module(CHAIN)
AFFIRM={'نعم','موافق','أوافق','اوافق','اعتمد','اعتمده','اعتمدها','اعتمد الخطة','نعم اعتمده','نعم موافق','نعم أوافق','نعم اوافق','موافق ادمج','ادمج','نعم ادمج','yes','approve','approved'}

BRANCH_ANSWERS={
    'OWN-BETA-ENV':{'staging':'staging','ستيجنق':'staging','التجريبية':'staging',
                    'production':'production','الإنتاج':'production','الانتاج':'production'},
    'OWN-SANDBOX-POLICY':{'no reset':'no reset','لا إعادة ضبط':'no reset','بدون تصفير':'no reset','reset':'reset'},
}


def branch_answer(sid,answer):
    return BRANCH_ANSWERS.get(sid,{}).get(answer.lower(),answer)


class Owner:
    def __init__(self,plan,ledger,chain,expected_head=None):
        self.plan=plan;self.ledger=ledger;self.chain=chain;self.expected_head=expected_head

    def blocks(self):
        plan=self.plan
        if 'owner_answers_chain_seed' not in plan.get('execution_policy',{}):
            plan=CHAIN.seed_plan(self.chain())
        expected=CHAIN.inventory(self.ledger(),plan)
        CHAIN.verify(self.chain(),expected,expected_head=self.expected_head)
        return [(r[1],json.loads(r[4])) for r in expected]

    def block(self,reference,digest=None):
        match=re.fullmatch(r'ledger:('+CHAIN.STAMP+r')(?:#L([1-9][0-9]*))?',reference)
        if not match:raise ValueError('owner evidence must cite chained chat, never a GitHub comment')
        blocks=[b for span,b in self.blocks() if CHAIN.OWNER.match(b)[1]==match[1] and
                (not match[2] or span.split('-')[0]==match[2])]
        if len(blocks)!=1:raise ValueError('missing/ambiguous chained owner block')
        if digest and sha(blocks[0].encode())!=digest:raise ValueError('owner block digest mismatch')
        return blocks[0]

    def answer(self,sid,row):
        block=self.block(row['evidence_url'],row.get('evidence_sha256'))
        # One complete pair only. A header naming an item cannot bind an unrelated
        # question (or the first answer of a bulk record) to that item.
        q=re.fullmatch(r'[^\n]*? OWNER chat ([^«»\n]*?) Question: «([^«»]+)» Answer verbatim: «([^«»]+)»\s*',block)
        token=lambda name,text: bool(re.search(r'(?<![A-Za-z0-9_-])'+re.escape(name)+r'(?![A-Za-z0-9_-])',text))
        item=next((s for s in self.plan.get('slices',[]) if s['slice_id']==sid),{})
        adopted=bool(q and q[2] in {item.get('question_ar'),item.get('question_en')})
        if not q or not q[2].strip() or not (token(sid,q[2]) or (token(sid,q[1]) and adopted)):
            raise ValueError('owner question missing or not about this item')
        if not adopted and any(s['slice_id']!=sid and s.get('kind')=='OWNER' and token(s['slice_id'],q[2]) for s in self.plan.get('slices',[])):
            raise ValueError('owner question names multiple items')
        answer=q[3].strip().rstrip('.!،')
        if '?' in answer or '؟' in answer:raise ValueError('answer is a question')
        return dict(**{'class':'a'},answer=branch_answer(sid,answer),question=q[2],block=block,source=row['evidence_url'])

    def approved(self,sid,row):
        a=self.answer(sid,row)
        if a['answer'] not in AFFIRM:raise ValueError('no unambiguous owner authorization')
        return a

    def exact(self,kind,pr,head,diff,reference):
        self.block(reference)
        ts=reference.split('#L')[0][7:]
        args=['--merge',str(pr),head,ts] if kind=='MERGE-APPROVAL' else [str(pr),head,diff,ts]
        # The ledger snapshot is supplied by the caller; no owner ledger writes.
        import tempfile
        with tempfile.TemporaryDirectory(prefix='owner-check-') as d:
            root=Path(d)
            (root/'ledger').write_text(self.ledger())
            (root/'chain').write_text(self.chain())
            (root/'plan').write_text(json.dumps(self.plan if 'owner_answers_chain_seed' in self.plan.get('execution_policy',{}) else CHAIN.seed_plan(self.chain())))
            import os
            r=subprocess.run(['bash',str(SUP/'ledger-approval-check.sh'),*args],
                env=dict(os.environ,LEDGER=str(root/'ledger'),OWNER_CHAIN=str(root/'chain'),
                         OWNER_CHAIN_PLAN=str(root/'plan')),capture_output=True)
        return r.returncode==0


def other_branch(sid,answers):
    """Plan's explicitly enumerated beta and reset branch closures (case o)."""
    base=sid.removesuffix('-EXECUTED')
    beta=answers.get('OWN-BETA-ENV')
    if beta and beta.get('class')=='a':
        branch=branch_answer('OWN-BETA-ENV',beta['answer'])
        if branch=='staging' and base in {'OWN-BETA-PROD-BRANCH','OWN-BETA-PROD-SETUP','OWN-BETA-SANDBOX-RESET'}:return True
        if branch=='production' and base in {'OWN-PROD-ADMIN-BOOTSTRAP','OWN-PROD-DATA','OWN-STORE-URLS-PROD'}:return True
    reset=answers.get('OWN-SANDBOX-POLICY')
    return bool(base=='OWN-BETA-SANDBOX-RESET' and reset and reset.get('class')=='a' and branch_answer('OWN-SANDBOX-POLICY',reset['answer'])=='no reset')
