"""PR identity, exact-head merge evidence, local gate and owner boundaries."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json
import re
from plan_records import artifact, independent, sha, HEX40
from plan_heavy import gate_pass
from merge_enforcement import owner_merge, merge_document


def identifies(pr,code,ext=False,marker=None):
    if '('+code+')' in pr['title']:
        return ext or '('+code+')' in pr.get('body','')
    if not ext:return False
    slug=re.sub('[^a-z0-9]+','-',code.lower()).strip('-')
    branch=pr['head']['ref'].lower().rsplit('/',1)[-1]
    for prefix in ('impl-','fix-','split-'):
        if branch.startswith(prefix):branch=branch[len(prefix):];break
    return branch==slug or marker==code


def merge_record(pr,provider):
    return merge_document(pr.get('body',''),pr['head']['sha'],provider.read,getattr(provider,'published',None))


def ready(pr,provider):
    h=pr['head']['sha']
    if not HEX40.fullmatch(h) or not provider.up_to_date(h) or not provider.ci_green(h):return False
    return provider.independent_head(pr)


def exact_scope(expected):
    """Nonempty JSON list of unique, literal repository-relative file paths."""
    from pathlib import PurePosixPath
    return (isinstance(expected,list) and bool(expected) and
            all(isinstance(x,str) and bool(x) and not PurePosixPath(x).is_absolute() and
                str(PurePosixPath(x))==x and '..' not in PurePosixPath(x).parts and
                not any(c in x for c in '*?[]\\') for x in expected) and len(set(expected))==len(expected))


def complete(pr,slice_,engine,ext=False,require_merged=True,raise_evidence=False):
    """Contain CI errors for completion; readiness may preserve its exception API."""
    p=engine.provider;head=pr['head']['sha'];code=slice_['slice_id']
    def refuse(condition,detail):
        receipts=getattr(engine,'scope_receipts',{})
        scope=receipts.get(code) if isinstance(receipts,dict) else None
        if scope and scope['evidence_url']:detail+='; plan_scope='+json.dumps(scope,sort_keys=True)
        problems=getattr(engine,'problems',None)
        if isinstance(problems,dict):problems[code]='complete: '+condition+': '+detail
        return False
    if slice_.get('scope_resolution_problem'):return refuse('scope_resolution',slice_['scope_resolution_problem'])
    if require_merged and (not pr.get('merged_at') or not p.on_main(pr['merge_commit_sha'])):return refuse('merged','PR is not merged on main')
    if not require_merged and not p.up_to_date(head):return refuse('up_to_date','current head does not contain origin/main')
    if not identifies(pr,code,ext,pr.get('task_marker')):return refuse('identifies','PR does not identify '+code)
    paths=p.changed_files(pr['number'])
    expected=slice_.get('expected_files')
    slices=getattr(engine,'slices',{})
    if isinstance(slices,dict) and code in slices:
        from plan_scope import effective_expected_files
        scope=effective_expected_files(slice_,p.owner)
        engine.scope_receipts[code]=scope
        if scope['error']:return refuse('expected_files',scope['error'])
        expected=scope['expected_files']
    elif not slice_.get('queue_registered'):expected=expected or p.packet_paths(code)
    resolution=slice_.get('scope_resolution')
    if resolution:
        scopes=p.packet_scopes(code,expected_digest=resolution['packet_sha256'])
        if not scopes or any(digest!=resolution['packet_sha256'] or set(scope)!=set(expected) for scope,digest in scopes):return refuse('scope_resolution','retained packet differs from reviewed scope resolution')
    from plan_scope_resolution import concrete
    if not concrete(expected):return refuse('expected_files','missing/invalid exact EXPECTED_FILES JSON list for '+code)
    # GitHub's actual diff is completion scope; prose packets are not parsed.
    if not paths or not set(paths)<=set(expected):return refuse('expected_files','empty diff or changed files outside admitted scope: '+repr(set(paths)-set(expected)))
    try:r=merge_record(pr,p)
    except (ValueError,KeyError,TypeError,OSError) as exc:return refuse('merge_record',type(exc).__name__+': '+str(exc))
    if require_merged and hasattr(p,'historical_ci_green'):
        try:
            if not p.historical_ci_green(pr,r,code):return refuse('historical_ci_green','frozen exact-head required checks refused')
        except (ValueError,KeyError,TypeError,OSError) as exc:
            refuse('ci_green',str(exc))
            if raise_evidence:raise
            return False
    else:
        try:
            if hasattr(p,'current_check_contract') and not p.current_check_contract(pr,r,code):return refuse('current_check_contract','current required check contract differs')
            if not p.ci_green(head):return refuse('ci_green','exact-head required checks are not green')
        except (ValueError,KeyError,TypeError,OSError) as exc:
            refuse('ci_green',str(exc))
            if raise_evidence:raise
            return False
    if not p.verify_agreement(r.get('agreement'),code,pr):return refuse('verify_agreement','agreement verification refused')
    if r.get('author_assessment',{}).get('scope') is not None and set(r['author_assessment']['scope'])!=set(paths):return refuse('scope','author assessment scope differs from actual diff')
    target=code if pr.get('pre_plan') else slice_.get('objective')
    review=r.get('independent_review',{})
    if not independent(review,r.get('author'),code,r.get('finding_sha256'),head,target):return refuse('independent','review identity/head/objective/finding binding refused')
    if r.get('slice_id')!=code or r.get('objective')!=target:return refuse('slice/objective','merge record task/objective differs')
    if not gate_pass(pr,p.gate_rows,p.git,p.owner,p.no_light_codes,engine.local_disposition(code,pr),engine.local_exception(code,pr)):return refuse('gate_pass','no admissible heavy gate, standing light basis, disposition or exception')
    if not engine.merge_checks(slice_,pr):return refuse('merge_checks',getattr(engine,'problems',{}).get(code,'dependency/admission/generated/owner merge check refused'))
    if owner_merge(paths):
        # Agents always hold these paths. Completion after the OWNER squash needs
        # the exact MERGE-APPROVAL and main history proof, never account identity.
        source=r.get('owner_merge_approval','')
        if not require_merged or not p.owner.exact('MERGE-APPROVAL',pr['number'],head,None,source):return refuse('owner_merge','reserved paths require owner squash and exact MERGE-APPROVAL')
        if not p.first_parent(pr['merge_commit_sha']):return refuse('owner_merge','merge commit is not on main first-parent history')
    if any(x.startswith('.github/') for x in paths):
        source=r.get('github_approval','')
        if not p.owner.exact('GITHUB-APPROVAL',pr['number'],head,p.github_diff(pr),source):return refuse('github_approval','missing/stale exact-head exact-diff GITHUB-APPROVAL')
    return True
