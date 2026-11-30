"""Bind existing author/reviewer publications; never infer PASS from slot state.

Queue/pre-plan agreement is a receipt binding owner admission and the two real
head-bound decisions. It is not a packet agreement and cannot replace one for
post-plan tasks. GitHub publisher identity is distinct from the agent identity.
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
from merge_slot import review_pass, review_verdict
from plan_records import sha, utc

DECISION = 'published-head-decision-v1'
AGREEMENT = 'owner-admission-head-passes-v1'


def unique_author_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('retained author assessment: duplicate JSON key')
        result[key] = value
    return result


def validate_retained_author(value, pr, head):
    fields = {'complete', 'head', 'authored_by', 'assessment_text', 'source'}
    source_fields = {'published_url', 'published_sha256', 'comment_id', 'updated_at'}
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError('retained author assessment: invalid fields')
    if (value['complete'] is not True or value['head'] != head or
            any(not isinstance(value[k], str) or not value[k] for k in ('head', 'authored_by', 'assessment_text'))):
        if value.get('head') != head:
            raise ValueError('retained author assessment: head mismatch')
        raise ValueError('retained author assessment: invalid fields')
    source = value['source']
    if not isinstance(source, dict) or set(source) != source_fields:
        raise ValueError('retained author assessment: invalid source reference')
    cid = source['comment_id']
    if (type(cid) is not int or cid <= 0 or
            not isinstance(source['published_sha256'], str) or
            not re.fullmatch(r'[0-9a-f]{64}', source['published_sha256']) or
            any(not isinstance(source[k], str) or not source[k] for k in ('published_url', 'updated_at'))):
        raise ValueError('retained author assessment: invalid source reference')
    from merge_slot import review_reference
    comment = dict(id=cid, html_url=source['published_url'], updated_at=source['updated_at'],
                   issue_url=f'https://api.github.com/repos/Khalid9814/baloot-platform/issues/{pr}',
                   user={'login': value['authored_by']})
    try:
        review_reference(comment, pr)
    except (ValueError, TypeError):
        raise ValueError('retained author assessment: source PR mismatch') from None


def author_source(pr, comments):
    from merge_producer import source_pass
    head = pr['head']['sha']
    candidates = [c for c in comments if re.search(
        r'^Codex autopilot (?:pre-review \([^\n]+\)|author-assessment) on head `'+re.escape(head)+r'`', c.get('body', ''))]
    publishers = {c.get('user', {}).get('login') for c in candidates}
    if candidates and publishers != {pr.get('user', {}).get('login')}:
        raise ValueError('ambiguous or different author identities in current-head pre-review')
    if not candidates:
        raise ValueError('one current-head author MERGE_ASSESSMENT required: missing author pre-review')
    c = max(candidates, key=lambda c: (utc(c['created_at']), c['id']))
    if not source_pass(c, head, 'Codex'):
        raise ValueError('author pre-review is not current-head APPROVE')
    return c


def author_assessment(pr, comments):
    from merge_producer import source_ref
    c = author_source(pr, comments)
    return dict(complete=True, head=pr['head']['sha'], authored_by=c['user']['login'],
                assessment_text=c['body'], source=source_ref(c, pr['number']))


def retain_author(state, pr, comments):
    """Run after the author publishes; a new head always requires new evidence."""
    from merge_record import save
    a = author_assessment(pr, comments)
    path = Path(state)/'author-assessments'/f'{pr["number"]}-{pr["head"]["sha"]}.json'
    if path.is_symlink(): raise ValueError('symlinked author assessment')
    if path.exists():
        try:
            from repair_lifecycle.records import read
            raw = read(path, 65536)
            if raw is None:
                raise FileNotFoundError(path)
            previous = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_author_object)
        except ValueError as error:
            if 'duplicate JSON key' in str(error): raise
            raise ValueError('retained author assessment: invalid fields') from None
        except TypeError:
            raise ValueError('retained author assessment: invalid fields') from None
        validate_retained_author(previous, pr['number'], pr['head']['sha'])
        if previous != a and previous['source']['comment_id'] == a['source']['comment_id']:
            raise ValueError('retained author evidence hash differs; explicit new assessment required')
    save(path, a)
    return a


def clean_claude(c):
    # The collected review must explicitly report an empty blocking section.
    # Historical findings in its earlier-findings table do not become blockers.
    sections = re.findall(r'^## Blocking findings\s*\n(.*?)(?=^## |\Z)', c['body'], re.M | re.S)
    if len(sections) != 1 or sections[0].replace('ALL-FINDINGS-LISTED', '').strip().lower() != 'none':
        raise ValueError('Claude review has blocking findings or lacks their disposition')


def decision(provider, ref):
    """Interpret the pinned original comment, returning only evidenced fields."""
    from merge_producer import source_pass, source_ref
    pr = provider.api(f'pulls/{ref["pr"]}')
    if pr['head']['sha'] != ref['head']: raise ValueError('published decision head changed')
    original = provider.source_comment(ref)
    comments = provider.api(f'issues/{ref["pr"]}/comments?per_page=100', pages=True)
    model = ref['model']
    if model == 'Codex':
        latest = author_source(pr, comments)
    elif model == 'Claude':
        verdict, url = review_verdict(comments, ref['head'], ref['pr'])
        if verdict != 'PASS': raise ValueError('Claude decision is not current-head PASS')
        latest = next(c for c in comments if c['html_url'] == url)
        clean_claude(latest)
        collector=provider.file(provider.state/'sup-reviewed',missing=b'').decode()
        if not review_pass(provider.state, ref['pr'], ref['head'], comments,collector,
                           api=provider.api,read=provider.review_file,packet_inventory=provider.review_packet_inventory):
            raise ValueError('Claude decision lacks matching collector receipt')
    else: raise ValueError('unknown decision agent')
    if source_ref(latest, ref['pr']) != {k: ref[k] for k in source_ref(latest, ref['pr'])}:
        raise ValueError('published decision superseded or edited')
    if not source_pass(original, ref['head'], model, comments, provider.state, provider.api, provider.review_file, provider.review_packet_inventory):
        raise ValueError('published source verdict is not PASS')
    result = dict(pr=ref['pr'], head=ref['head'], model=model, verdict='PASS',
                  slice_id=ref['slice_id'], objective=ref['objective'])
    if model == 'Claude':
        result.update(outcome='PASS', sha256=sha(original['body'].encode()),
                      reviewer=dict(agent='Claude', model='Claude', instance=ref['published_url']))
    return result


def admission(provider, code, pr):
    from queue_registry import load, receipt
    registered = provider.queue_tasks()  # verifies every row, packet and owner chain
    if code in registered:
        return dict(kind='approved-queue', entry=next(e for e in load(provider) if e['code'] == code))
    if not (pr.get('created_at') and pr['created_at'] < '2026-11-11T08:05:41Z'):
        raise ValueError('no recorded queue/pre-plan owner admission; packet agreement required')
    # Pre-plan tasks still need one current, chained, positive owner task grant.
    hits = []
    from plan_owner import token
    from plan_owner import CHAIN
    for span, block in provider.owner.blocks():
        if not token(code, block.split('Answer verbatim:', 1)[0]): continue
        ref = 'ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
        r = receipt(provider.owner, ref)
        try: provider.owner.approved(code, r)
        except ValueError: continue
        hits.append(r)
    if len(hits) != 1: raise ValueError('missing/ambiguous pre-plan owner admission')
    return dict(kind='pre-plan', owner=hits[0])


def verify_agreement(provider, value, code, pr):
    if (value.get('kind') != AGREEMENT or value.get('pr') != pr['number'] or
        value.get('head') != pr['head']['sha'] or value.get('slice_id') != code):
        raise ValueError('agreement PR/head/task differs')
    pre_plan=bool(pr.get('created_at') and pr['created_at'] < '2026-11-11T08:05:41Z')
    if code in {s['slice_id'] for s in provider.plan['slices']} and not pre_plan:
        raise ValueError('installed-plan task requires its packet agreement')
    if value['admission'] != admission(provider, code, pr):
        raise ValueError('agreement owner admission differs')
    refs = value['decisions']
    if len(refs) != 2 or {r.get('model') for r in refs} != {'Claude', 'Codex'}:
        raise ValueError('agreement requires both agents')
    for ref in refs:
        if (ref.get('kind') != DECISION or ref.get('pr') != pr['number'] or
            ref.get('head') != pr['head']['sha'] or ref.get('slice_id') != code or ref.get('objective') != code):
            raise ValueError('agreement decision binding differs')
        decision(provider, ref)
    return True


def build(provider, pr, code, comments):
    from merge_producer import source_ref
    from merge_record import save
    a = retain_author(provider.state, pr, comments)
    head = pr['head']['sha']; n = pr['number']
    collector=provider.file(provider.state/'sup-reviewed',missing=b'').decode()
    if not review_pass(provider.state, n, head, comments,collector,
                       api=provider.api,read=provider.review_file,packet_inventory=provider.review_packet_inventory):
        raise ValueError('producer needs exact-head Claude PASS collector receipt')
    _, url = review_verdict(comments, head, n)
    claude = next(c for c in comments if c['html_url'] == url)
    clean_claude(claude)
    refs = [dict(source_ref(c, n), kind=DECISION, model=model, pr=n, head=head,
                 slice_id=code, objective=code) for model, c in
            [('Codex', author_source(pr, comments)), ('Claude', claude)]]
    agreement = dict(kind=AGREEMENT, pr=n, head=head, slice_id=code,
                     admission=admission(provider, code, pr), decisions=refs)
    verify_agreement(provider, agreement, code, pr)
    value = dict(pr=n, head=head, slice_id=code, objective=code,
                 author=dict(agent='Codex', model='Codex', instance=refs[0]['published_url']),
                 author_assessment=a, decisions=refs, independent_review=refs[1],
                 finding_sha256=sha(claude['body'].encode()), agreement=agreement)
    # Preserve the exact .github approval reference already recorded by the owner.
    from plan_owner import CHAIN
    for span, block in provider.owner.blocks():
        if f' GITHUB-APPROVAL pr=#{n} head={head} ' in block:
            ref = 'ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
            if provider.owner.exact('GITHUB-APPROVAL', n, head, provider.github_diff(pr), ref):
                value['github_approval'] = ref
    save(provider.state/'merge-assessments'/f'{n}-{head}.json', value)
    return value


def validate_record(provider, value, pr):
    """Recheck original bytes even when a retained assessment already exists."""
    from merge_producer import validate_authored
    validate_authored(value, pr)
    a = value['author_assessment']
    provider.source_comment(a['source'])
    comments = provider.api(f'issues/{pr["number"]}/comments?per_page=100', pages=True)
    current = author_assessment(pr, comments)
    if a != current: raise ValueError('retained author assessment differs from published source')
    author = dict(agent='Codex', model='Codex', instance=a['source']['published_url'])
    if value.get('author') != author: raise ValueError('different author identities in merge assessment')
    verify_agreement(provider, value['agreement'], value['slice_id'], pr)
    if value['decisions'] != value['agreement']['decisions']:
        raise ValueError('assessment decisions differ from agreement')


def refresh(provider, value, pr, code, comments):
    """A new publication can supersede one; edits cannot rewrite pinned evidence."""
    a=value['author_assessment']
    expected=dict(agent='Codex',model='Codex',instance=a['source']['published_url'])
    if value['author']!=expected:raise ValueError('different author identities in merge assessment')
    provider.source_comment(a['source'])
    for ref in value['decisions']:provider.source_comment(ref)
    old={ref['model']:ref['comment_id'] for ref in value['decisions']}
    _,url=review_verdict(comments,pr['head']['sha'],pr['number'])
    current={'Codex':author_source(pr,comments)['id'],
             'Claude':next(c['id'] for c in comments if c['html_url']==url)}
    if current!=old:return build(provider,pr,code,comments)
    validate_record(provider,value,pr)
    # Backfill historical publications only after revalidating the exact pinned
    # sources, latest verdicts and owner admission. Never infer a slot verdict.
    retain_author(provider.state,pr,comments)
    return value


def main():
    import argparse
    import merge_record as writer
    from merge_slot import pages
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--state', required=True); ap.add_argument('--pr', type=int, required=True)
    ap.add_argument('--head', required=True); ap.add_argument('--author-only', action='store_true')
    a = ap.parse_args()
    try:
        pr = writer.api(f'pulls/{a.pr}')
        if pr['state'] != 'open' or pr['head']['sha'] != a.head: raise ValueError('author head changed')
        if a.author_only: retain_author(a.state, pr, pages(f'issues/{a.pr}/comments?per_page=100'))
        else:
            from merge_producer import produce
            produce(a.state, a.pr, a.head, pr=pr)
        return 0
    except (ValueError, KeyError, TypeError, OSError) as e:
        print('author evidence refused: '+str(e), file=__import__('sys').stderr); return 1


if __name__ == '__main__': raise SystemExit(main())
