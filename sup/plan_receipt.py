"""v53 final enforcement receipt: every a-z case and exact-commit non-authors.

JSON format is documented in sup/enforcement-evidence.md. Author assessments
never satisfy independent reviews. No receipt is produced by this verifier.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json
from pathlib import Path
import re
from plan_records import sha,HEX40,HEX64

PARTS={'PILOT-ENFORCE-0A','PILOT-ENFORCE-0B','PILOT-ENFORCE-0D','PILOT-ENFORCE-0E','PILOT-ENFORCE-0C'}
APPROVED='973df172a1b1af02967770aa996ea1fb47c73a23dd3ca1cbcf79501371e31c46'


def verify(path,files,read=None,commit_exists=None):
    errors=[]
    try:
        r=json.loads(Path(path).read_text())
        if r.get('status')!='FINAL':raise ValueError('receipt is not FINAL')
        if r.get('plan_sha256')!=APPROVED:raise ValueError('receipt is not for exact owner-approved v53 bytes')
        inventory=r.get('files',{})
        identity=sha(json.dumps(inventory,sort_keys=True,separators=(',',':')).encode())
        for file in files:
            if inventory.get(str(file))!=sha(Path(file).read_bytes()):raise ValueError('missing/stale pilot file '+str(file))
        parts=r.get('parts',[])
        if {p.get('id') for p in parts}!=PARTS or len(parts)!=len(PARTS):raise ValueError('missing/duplicate authored part')
        for part in parts:
            commit=part.get('commit','');author=part.get('author',{})
            if not HEX40.fullmatch(commit) or not all(author.get(k) for k in ('agent','model','instance')):raise ValueError('part author/commit missing')
            if commit_exists and not commit_exists(commit):raise ValueError('pilot commit unavailable')
            assessment=part.get('assessment',{})
            if assessment.get('commit')!=commit or assessment.get('complete') is not True or assessment.get('instance')!=author['instance']:
                raise ValueError('complete author assessment missing')
            reviews=part.get('reviews',[]);agents=set();instances=set()
            for review in reviews:
                person=review.get('reviewer',{})
                if (review.get('commit')!=commit or review.get('outcome')!='PASS' or review.get('files_sha256')!=identity or
                    not all(person.get(k) for k in ('agent','model','instance')) or
                    person['instance']==author['instance'] or person['instance'] in instances):
                    raise ValueError('self, stale, duplicate or incomplete review')
                evidence=review.get('evidence',{})
                if not evidence.get('url') or not HEX64.fullmatch(evidence.get('sha256','')):raise ValueError('review evidence reference missing')
                agents.add(person['agent']);instances.add(person['instance'])
                if read:
                    raw=read(review['evidence']['url'])
                    if sha(raw)!=review['evidence']['sha256']:raise ValueError('review evidence hash mismatch')
                    actual=json.loads(raw)
                    if any(actual.get(k)!=review.get(k) for k in ('commit','outcome','reviewer','files_sha256')):raise ValueError('review citation does not contain the claimed review')
            if not {'Claude','Codex'}<=agents:raise ValueError('each part needs Claude and non-author Codex reviews')
        cases=r.get('cases',{})
        if set(cases)!=set('abcdefghijklmnopqrstuvwxyz'):raise ValueError('missing/extra acceptance case (a-z)')
        for case,halves in cases.items():
            if set(halves)!= {'positive','negative'}:raise ValueError('case lacks positive or negative evidence: '+case)
            for phase,half in halves.items():
                if half.get('exit_code')!=0 or not half.get('evidence') or not HEX64.fullmatch(half.get('sha256','')):
                    raise ValueError('case evidence failed/missing: '+case)
                if read:
                    raw=read(half['evidence'])
                    if sha(raw)!=half['sha256']:raise ValueError('case evidence hash mismatch')
                    actual=json.loads(raw)
                    identity=sha(json.dumps(inventory,sort_keys=True,separators=(',',':')).encode())
                    if (not isinstance(actual,dict) or actual.get('version')!=1 or
                        actual.get('case')!=case or actual.get('phase')!=phase or
                        actual.get('files_sha256')!=identity or
                        actual.get('part_commits')!={p['id']:p['commit'] for p in parts} or
                        actual.get('exit_code')!=0 or not isinstance(actual.get('command'),list) or
                        not actual['command'] or not all(isinstance(x,str) and x.strip() for x in actual['command']) or
                        not isinstance(actual.get('mutation'),str) or not actual['mutation'].strip() or
                        not isinstance(actual.get('detector'),str) or not actual['detector'].strip() or
                        actual.get('expected_consequence') not in ('allow','refuse','alert','complete') or
                        actual.get('observed_consequence')!=actual['expected_consequence']):
                        raise ValueError('case runner identity/probe/consequence mismatch: '+case+'/'+phase)
    except (OSError,ValueError,KeyError,TypeError) as e:errors.append(str(e))
    return errors


def executable(plan,receipt,files,owner,read,commit_exists):
    problems=verify(receipt,files,read,commit_exists)
    if plan.get('_source_sha256')!=APPROVED:problems.append('plan bytes differ from owner-approved v53')
    try:
        r=json.loads(Path(receipt).read_text())
        approval=owner.block(r['plan_approval'])
        if (not approval.startswith('- 2026-11-11T08:05:41Z OWNER chat PLAN-APPROVAL v53 ') or
            APPROVED not in approval or 'Answer verbatim: «اعتمد الخطة»' not in approval):
            raise ValueError('v53 owner approval does not bind these plan bytes')
        owner.current('PLAN-APPROVAL',{},approval,{})
    except (OSError,ValueError,KeyError,TypeError) as e:problems.append(str(e))
    return problems


def inventory(pilot,legacy):
    names=('merge_enforcement.py','merge_record.py','merge_producer.py','merge_independent.py','merge_slot.py','owner_requests.py','owner-ask.py','github-ask.sh',
           'approve-github.sh','record-gate-pass.py','ensure-plan-token.py','enforcement-selftest.sh','merge-slot-yield.sh','plan-bind-locks.py',
           'ledger-approval-check.sh','owner-ledger-chain.py','checks-judge.sh','packet-hash.sh','packet-dryrun.sh',
           'accept-packet.sh','review.sh','patch-id.sh','digest.sh','selftest.sh','enforce-case-map.json')
    # Pin the complete production tooling tree rather than a manually curated
    # import list. New launchers/helpers automatically invalidate qualification.
    production=[p for base in (pilot,pilot/'sup',pilot/'hooks') if base.is_dir()
                for p in (base.iterdir() if base==pilot else base.rglob('*')) if p.is_file() and
                '__pycache__' not in p.parts and
                (base!=pilot or p.parent==pilot) and
                (p.suffix in ('.py','.sh','.json') or p.stat().st_mode & 0o111 or base==pilot/'hooks') and
                (base!=pilot/'sup' or 'tests' not in p.relative_to(base).parts)]
    return sorted(set([*production,*legacy,*sorted((pilot/'sup').glob('plan_*.py')),
                       *[pilot/name for name in ('prep.sh','baloot.sh','gate.sh','mergegate.sh','watchdog.sh')],
                       *sorted((pilot/'sup/tests').glob('test_enforce_*.py')),*sorted((pilot/'sup/tests').glob('test_audit8_*.py')),*[pilot/'sup'/name for name in names]]))
