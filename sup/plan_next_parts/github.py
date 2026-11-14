"""Plan chooser github; explicit call-time context preserves public dependency seams."""


def norm_open(_module_context, /, prs):
    if not isinstance(prs, list):
        raise _module_context['Fatal']('open PR list is not a list')
    if len(prs) >= 200:
        raise _module_context['Fatal']('200+ open PRs: list may be truncated')
    out = []
    for pr in prs:
        if not isinstance(pr,dict) or type(pr.get('number')) is not int or pr['number']<=0 or not isinstance(pr.get('title'),str):raise _module_context['Fatal']('malformed open PR row')
        if 'files' in pr and not isinstance(pr['files'],list):raise _module_context['Fatal']('malformed open PR files')
        if isinstance(pr.get('files'),list) and any(not isinstance(f,str) and (not isinstance(f,dict) or not isinstance(f.get('path'),str)) for f in pr['files']):raise _module_context['Fatal']('malformed open PR file row')
        files = [f['path'] if isinstance(f, dict) else f for f in pr.get('files') or []]
        out.append(dict(number=int(pr['number']), title=str(pr['title']), headRefName=str(pr.get('headRefName', '')),
                        files=files, truncated=not isinstance(pr.get('files'),list) or len(files)>=100, headRefOid=pr.get('headRefOid')))
    return out


def fetch_merged(_module_context, /, state, since):
    """(number, title) of merged PRs updated since `since`, via REST (no GraphQL budget)."""
    out, page = {}, 1
    while True:
        raw = _module_context['gh'](state, ['api', f'repos/{_module_context['REPO']}/pulls?state=closed&sort=updated&direction=desc&per_page=100&page={page}'],
                 cache=f'merged-p{page}')
        items = _module_context['json'].loads(raw)
        if not isinstance(items,list) or any(not isinstance(it,dict) or not isinstance(it.get('updated_at'),str) or type(it.get('number')) is not int or not isinstance(it.get('title'),str) for it in items):raise _module_context['Fatal']('malformed merged PR update page')
        for it in items:
            if it.get('merged_at'):
                out[it['number']] = it['title']
        if len(items) < 100 or min(it['updated_at'] for it in items) < since:
            return sorted(out.items())
        page += 1
        if page > 30:
            raise _module_context['Fatal']('merged PR history longer than 30 pages since the floor date')


def merged_commit_index(_module_context, /, rows):
    """Validate the complete PR inventory once, then index by immutable merge SHA."""
    mapping, numbers = {}, set()
    for row in rows:
        if not isinstance(row,dict):raise _module_context['Fatal']('malformed merged-PR row')
        n, sha = row.get('number'), row.get('merge_commit_sha')
        if type(n) is not int or n <= 0 or n in numbers or not isinstance(sha, str) or not _module_context['HEX40'].fullmatch(sha):
            raise _module_context['Fatal']('malformed or duplicate merged-PR row')
        numbers.add(n)
        mapping.setdefault(sha, set()).add(n)
    return mapping


def git_merges_since(_module_context, /, repo, base, merged_prs, index):
    """Count distinct merged PRs, mapping EVERY commit in base..main. Fail closed."""
    def git(*args):
        return _module_context['subprocess'].run([_module_context['sys'].executable, str(_module_context['Path'](_module_context['__file__']).with_name('pilot_git.py')), '-C', str(repo), *args], capture_output=True, text=True, timeout=120)
    ancestry = git('merge-base', '--is-ancestor', base, 'origin/main')
    if ancestry.returncode:
        return None
    if index is None:
        if merged_prs is None:
            raise _module_context['Fatal']('packet freshness requires a complete merged-PR listing')
        index = _module_context['merged_commit_index'](merged_prs)
    revs = git('rev-list', f'{base}..origin/main')
    if revs.returncode:
        raise _module_context['Fatal']('packet freshness rev-list failed')
    commits = set(revs.stdout.split())
    # rev-list established these objects exist. Historical objects outside this
    # range cannot affect packet age, so there is no per-old-PR cat-file process.
    if commits - index.keys():
        raise _module_context['Fatal']('packet base..main contains unmappable commits')
    if any(len(index[sha]) != 1 for sha in commits):
        raise _module_context['Fatal']('multiple PRs map to one merge commit')
    return len({number for sha in commits for number in index[sha]})


def fetch_all_merged(_module_context, /, state):
    """Complete main REST inventory cached outside /tmp by exact main SHA (lesson 349)."""
    head = _module_context['gh'](state, ['api', f'repos/{_module_context['REPO']}/branches/main', '--jq', '.commit.sha']).strip()
    if not _module_context['re'].fullmatch(r'[0-9a-f]{40}', head):
        raise _module_context['Fatal']('main head unreadable for the merged-PR listing')
    from merged_inventory import inventory
    try:return inventory(_module_context['Path'].home()/'.cache/baloot-merged',head,lambda since:_module_context['_fetch_all_merged_pages'](state,since))
    except (ValueError,KeyError,TypeError) as error:raise _module_context['Fatal']('merged inventory malformed: '+str(error)) from error


def _fetch_all_merged_pages(_module_context, /, state, since):
    rows, page = [], 1
    while True:
        items = _module_context['json'].loads(_module_context['gh'](state, ['api', f'repos/{_module_context['REPO']}/pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100&page={page}']))
        if not isinstance(items, list) or len(items) > 100:
            raise _module_context['Fatal']('incomplete/malformed merged-PR listing')
        for row in items:
            if not isinstance(row, dict) or not {'number','title','merged_at','merge_commit_sha','base'} <= row.keys():
                raise _module_context['Fatal']('incomplete merged-PR row')
            if not isinstance(row['base'],dict) or row['base'].get('ref') != 'main':
                raise _module_context['Fatal']('merged-PR listing has another base')
            rows.append(row)
        if len(items) < 100 or (since and min(row['updated_at'] for row in items)<since):
            return rows
        page += 1
        if page > 10000:
            raise _module_context['Fatal']('incomplete merged-PR listing (pagination bound)')
