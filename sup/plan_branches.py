"""Closed adapters for the adopted plan's owner branch decisions.

This data interprets the frozen plan; it grants no access or owner operations.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import re

BRANCHES={
    'OWN-BETA-ENV':dict(
        aliases={'staging':'staging','ستيجنق':'staging','التجريبية':'staging','production':'production','الإنتاج':'production','الانتاج':'production'},
        untaken={'staging':{'OWN-BETA-PROD-BRANCH','OWN-BETA-PROD-SETUP','OWN-BETA-PROD-S-DEPLOY','OWN-BETA-SANDBOX-RESET'},
                 'production':{'OWN-PROD-ADMIN-BOOTSTRAP','OWN-PROD-DATA','OWN-STORE-URLS-PROD'}}),
    'OWN-SANDBOX-POLICY':dict(
        aliases={'no reset':'no reset','لا إعادة ضبط':'no reset','بدون تصفير':'no reset','reset':'reset'},
        untaken={'no reset':{'BETA-RESET-TOOL','OWN-BETA-SANDBOX-RESET'},'reset':set()}),
    'OWN-RULESET-18533694':dict(
        aliases={x:option for option,values in {'a':('a','(a)','أ','(أ)','keep both contexts required'),
                                               'b':('b','(b)','ب','(ب)','remove the old context')}.items() for x in values},
        untaken={'a':{'TASKFLOW-RULESET-AMEND','OWN-MERGE-TASKFLOW-RULESET-AMEND'},'b':set()}),
}


def choice(sid,answer):
    if not isinstance(answer,str):return None
    value=answer.strip().lower()
    return BRANCHES.get(sid,{}).get('aliases',{}).get(value)


def untaken(sid,answers):
    base=sid.removesuffix('-EXECUTED')
    for owner,answer in answers.items():
        if owner not in BRANCHES or not answer or answer.get('class')!='a':continue
        option=choice(owner,answer.get('answer'))
        if option and base in BRANCHES[owner]['untaken'][option]:return True
    return False
