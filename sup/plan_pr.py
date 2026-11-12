"""PR identity, exact-head merge evidence, local gate and owner boundaries."""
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


def complete(pr,slice_,engine,ext=False,require_merged=True):
    if slice_.get('scope_resolution_problem'):return False
    p=engine.provider;head=pr['head']['sha'];code=slice_['slice_id']
    if require_merged and (not pr.get('merged_at') or not p.on_main(pr['merge_commit_sha'])):return False
    if not require_merged and not p.up_to_date(head):return False
    if not identifies(pr,code,ext,pr.get('task_marker')):return False
    paths=p.changed_files(pr['number'])
    expected=slice_.get('expected_files') or p.packet_paths(code)
    resolution=slice_.get('scope_resolution')
    if resolution:
        scopes=p.packet_scopes(code,expected_digest=resolution['packet_sha256'])
        if not scopes or any(digest!=resolution['packet_sha256'] or set(scope)!=set(expected) for scope,digest in scopes):return False
    from plan_scope_resolution import concrete
    if not concrete(expected):return False
    # GitHub's actual diff is completion scope; prose packets are not parsed.
    if not paths or not set(paths)<=set(expected):return False
    try:r=merge_record(pr,p)
    except (ValueError,KeyError,TypeError,OSError):return False
    if require_merged and hasattr(p,'historical_ci_green'):
        try:
            if not p.historical_ci_green(pr,r,code):return False
        except (ValueError,KeyError,TypeError,OSError):return False
    else:
        try:
            if hasattr(p,'current_check_contract') and not p.current_check_contract(pr,r,code):return False
            if not p.ci_green(head):return False
        except (ValueError,KeyError,TypeError,OSError):return False
    if not p.verify_agreement(r.get('agreement'),code,pr):return False
    if r.get('author_assessment',{}).get('scope') is not None and set(r['author_assessment']['scope'])!=set(paths):return False
    target=code if pr.get('pre_plan') else slice_.get('objective')
    review=r.get('independent_review',{})
    if not independent(review,r.get('author'),code,r.get('finding_sha256'),head,target):return False
    if r.get('slice_id')!=code or r.get('objective')!=target:return False
    if not gate_pass(pr,p.gate_rows,p.git,p.owner,p.no_light_codes,engine.local_disposition(code,pr),engine.local_exception(code,pr)):return False
    if not engine.merge_checks(slice_,pr):return False
    if owner_merge(paths):
        # Agents always hold these paths. Completion after the OWNER squash needs
        # the exact MERGE-APPROVAL and main history proof, never account identity.
        source=r.get('owner_merge_approval','')
        if not require_merged or not p.owner.exact('MERGE-APPROVAL',pr['number'],head,None,source):return False
        if not p.first_parent(pr['merge_commit_sha']):return False
    if any(x.startswith('.github/') for x in paths):
        source=r.get('github_approval','')
        if not p.owner.exact('GITHUB-APPROVAL',pr['number'],head,p.github_diff(pr),source):return False
    return True
