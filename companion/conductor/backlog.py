"""Deterministic Markdown plan normalization and fail-closed admission."""
from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path

from common import ClosedError, stamp


def clean(value):
    return re.sub(r'[*`]', '', value).strip()


def item_id(value):
    value = clean(value).split(' / ')[0]
    value = re.sub(r'\s*\(R\d+\)$', '', value)
    return re.sub(r'[^A-Z0-9]+', '-', value.upper()).strip('-')


def has_code(text, code):
    """Match whole scope IDs; LR-026 and LR026 are equivalent, LR-026B is not."""
    parts = re.findall(r'[A-Z]+|\d+', code.upper())
    if not parts:
        return False
    pattern = r'(?<![A-Za-z0-9])' + r'[-_ ]?'.join(map(re.escape, parts)) + r'(?![A-Za-z0-9])'
    return bool(re.search(pattern, text, re.I))


def tables(text):
    header = None
    for number, line in enumerate(text.splitlines(), 1):
        if not line.lstrip().startswith('|'):
            header = None
            continue
        cells = [cell.strip() for cell in re.split(r'(?<!\\)\|', line.strip().strip('|'))]
        if all(re.fullmatch(r'[:\- ]+', cell or ' ') for cell in cells):
            continue
        if header is None:
            header = [clean(cell).lower() for cell in cells]
            continue
        if len(cells) != len(header):
            raise ClosedError(f'malformed plan table row {number}')
        yield number, dict(zip(header, cells))


def field(row, *names):
    return next((row[name] for name in names if name in row), '')


def paths_in(value):
    paths = re.findall(r'`([^`]+)`', value)
    valid = [p for p in paths if re.fullmatch(r'(?:[A-Za-z0-9_.@\[\]-]+/)+[A-Za-z0-9_.@\[\]-]+', p)
             and not any(part in ('.', '..') for part in p.split('/'))]
    incomplete = bool(re.search(r'(?i)exact .*require|focused new|relevant .*tests|unmeasured|\{[^}]+\}|\*', re.sub(r'`[^`]+`', '', value)))
    return sorted(set(valid)), bool(valid) and len(valid) == len(paths) and not incomplete


def dependencies(value, local_rows=None):
    value = clean(value)
    if value in ('', '-', '—', 'none', 'None') or value == 'Parallel-safe now: Yes.':
        return []
    if 'Parallel-safe now: No' in value:
        return ['unresolved:' + value]
    deps, remainder = [], value
    if local_rows is not None:
        for match in re.finditer(r'(?<!@)#(\d+)', value):
            deps.append(local_rows.get(match[1], 'unresolved:row-' + match[1]))
        remainder = re.sub(r'(?<!@)#\d+', '', remainder)
        for match in re.finditer(r'@#(\d+)', value):
            deps.append('pr:' + match[1])
        remainder = re.sub(r'@#\d+', '', remainder)
    else:
        for match in re.finditer(r'#(\d+)', value):
            deps.append('pr:' + match[1])
        remainder = re.sub(r'#\d+', '', remainder)
    # An external PR followed by "merge/merged" is exact. Disposition, overlap,
    # cost, packet and activation requirements remain explicit unresolved holds.
    remainder = re.sub(r'(?i)\bmerge(?:d)?\b', '', remainder)
    remainder = remainder.strip(' ;,.@()')
    if remainder:
        deps.append('unresolved:' + remainder)
    return list(dict.fromkeys(deps))


def parse_plan(path):
    text = path.read_text()
    snapshot = re.search(r'Snapshot:\s*\**(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}) UTC', text)
    snapshot_at = snapshot[1] + 'T' + snapshot[2] + ':00Z' if snapshot else None
    raw_rows = list(tables(text))
    local = {row['#']: item_id(row['id / task_code']) for _, row in raw_rows if 'id / task_code' in row}
    result = []
    for line, row in raw_rows:
        candidate = 'id / task_code' in row or 'paths touched' in row or 'first slice' in row
        disposition = 'disposition' in row
        if not candidate and not disposition:
            continue
        ident = field(row, 'id / task_code', 'id', 'lr')
        if not ident:
            continue
        title = field(row, 'title', 'first slice', 'roadmap row / remaining scope', 'row / title', 'row', 'scope')
        if disposition and not title:
            # The row-by-row table uses "tracker row" in the current plan.
            title = next((v for k, v in row.items() if 'title' in k or 'tracker' in k), '')
        combined = clean(field(row, 'machine / tier / risk'))
        machine, model, risk = (combined.split(' / ') + ['', '', ''])[:3] if combined else (
            clean(field(row, 'machine')), clean(field(row, 'tier', 'model tier')), clean(field(row, 'risk', 'review risk')))
        path_text = field(row, 'paths touched', 'expected_files hints (repository-relative exact paths)', 'paths', 'expected_files')
        paths, complete = paths_in(path_text)
        owner = clean(field(row, 'owner decision', 'owner-decision-needed', 'owner-decision-needed=y'))
        wave = clean(field(row, 'wave')).upper()
        status_raw = clean(field(row, 'status', 'disposition')).upper()
        dep_text = field(row, 'depends on (new #; external @)', 'depends-on', 'deps')
        deps = dependencies(dep_text, local if 'id / task_code' in row else None)
        if 'first slice' in row:
            status = 'READY'
        elif status_raw:
            status = re.split(r'[ (]', status_raw)[0]
            if status_raw.startswith('READY-AFTER'):
                status = 'READY_AFTER'
                inner = re.search(r'\((.*?)\)', status_raw)
                deps = [('pr:' + v.strip()[1:]) if re.fullmatch(r'#\d+', v.strip()) else item_id(v) for v in inner.group(1).split(',')] if inner else ['unresolved:missing dependencies']
        elif wave == 'WIP':
            status = 'WIP'
        elif wave == 'H':
            status = 'HELD'
        elif 'Parallel-safe now: No' in clean(dep_text):
            status = 'HELD'
        else:
            status = 'READY_AFTER' if deps else 'READY'
        result.append(dict(id=item_id(ident), title=clean(title), deps=deps, machine=machine,
                           model_tier=model, risk=risk, est_lines=clean(field(row, 'est. logic lines', 'est lines', 'est. changed lines')),
                           paths=paths, paths_complete=complete, status=status,
                           track=clean(field(row, 'track')), owner_decision=owner,
                           scope=clean(field(row, 'remaining scope', 'scope', 'boundary', 'evidence / next independent action', 'evidence and exact remaining condition', 'evidence')),
                           sources=[f'{path.name}:{line}'], raw_disposition=status_raw, snapshot_at=snapshot_at))
    return result


def read_backlog(config, *, directory=None, snapshot=None, inventory=None):
    root, grouped = Path(config['paths']['tasks']), {}
    for plan in config['plans']:
        path = root / plan['file']
        if not path.exists():
            if plan['optional']:
                continue
            raise ClosedError(f'missing required plan: {path.name}')
        for row in parse_plan(path):
            existing = grouped.get(row['id'])
            if not existing:
                grouped[row['id']] = row
                continue
            existing['sources'] += row['sources']
            # A row-by-row disposition has no executable metadata. Preserve the
            # narrow first slice, but never remove explicit owner holds.
            if row['owner_decision'].upper().startswith('Y'):
                existing['owner_decision'] = row['owner_decision']
            if row['status'] in ('OWNER-RESERVED', 'OWNER-DECISION') and existing['status'] != 'READY':
                existing['status'] = row['status']
            if row['paths_complete']:
                if existing['paths_complete'] and set(existing['paths']) != set(row['paths']):
                    existing['status'] = 'HELD'
                    existing['deps'].append('unresolved:conflicting path scopes in plans')
                else:
                    existing['paths'], existing['paths_complete'] = row['paths'], True
            for key in ('title', 'machine', 'model_tier', 'risk', 'est_lines', 'track', 'scope'):
                existing[key] = existing[key] or row[key]
    for row in grouped.values():
        row['priority'] = next(p['rank'] for p in config['priorities'] if re.search(p['pattern'], row['track']))
    rows = apply_overrides(list(grouped.values()), config, directory)
    if any(row.get('verification', {}).get('active_tasks') for row in rows):
        if inventory is None:
            from telemetry import slots
            inventory = slots(config, stamp())
        for row in rows:
            reconcile_task(row, inventory)
    if snapshot is not None:
        rows = reconcile_backlog(rows, snapshot, inventory)
    for row in rows:
        row['priority'] = next(p['rank'] for p in config['priorities'] if re.search(p['pattern'], row['track']))
    return sorted(rows, key=lambda r: (r['priority'], r['sources'][0]))


OWNER_HOLDS = ('OWNER-RESERVED', 'OWNER-DECISION')
STATUSES = {'READY', 'READY_AFTER', 'WIP', 'HELD', 'BLOCKED', 'ALREADY-DONE', 'DUPLICATE', *OWNER_HOLDS}


def row_fingerprint(row):
    """Bind reviewed corrections to the complete normalized source row."""
    data = json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(data.encode()).hexdigest()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ClosedError('backlog overrides: duplicate JSON key')
        result[key] = value
    return result


def apply_overrides(rows, config, directory=None):
    try:
        return _apply_overrides(rows, config, directory)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ClosedError('backlog overrides: malformed evidence; review required') from exc


def _apply_overrides(rows, config, directory=None):
    """Required evidence survives cache deletion; changed inputs require review.

    The cache is output, never evidence. Immutable corrections are source-bound;
    PR state and task liveness are re-observed, not frozen by verified_at.
    """
    directory = Path(directory) if directory is not None else Path(config['paths']['tasks']) / 'conductor'
    path = directory / 'backlog.overrides.json'
    try:
        overlay = json.loads(path.read_text(), object_pairs_hook=unique_object)
    except (OSError, ValueError) as exc:
        raise ClosedError('backlog overrides: required evidence file missing/invalid') from exc
    if not isinstance(overlay, dict) or overlay.get('version') != 1 or not isinstance(overlay.get('rows'), dict):
        raise ClosedError('backlog overrides: invalid version/rows')
    expected = overlay.get('source', {}).get('expected_rows', len(overlay['rows']))
    if type(expected) is not int or len(overlay['rows']) != expected:
        raise ClosedError('backlog overrides: reviewed row count changed; review required')
    reviews = overlay.get('completion_reviews', {})
    expected_reviews = overlay.get('source', {}).get('expected_completion_reviews', len(reviews))
    if (not isinstance(reviews, dict) or type(expected_reviews) is not int
            or len(reviews) != expected_reviews or set(reviews) - set(overlay['rows'])
            or any(not isinstance(review, dict) for review in reviews.values())):
        raise ClosedError('backlog overrides: partial completion reviews changed; review required')
    lookup = {row['id']: row for row in rows}
    url_pattern = r'https://github.com/' + re.escape(config['repo']) + r'/(?:pull/\d+|issues/\d+(?:#issuecomment-\d+)?)'
    for ident, entry in overlay['rows'].items():
        error = 'backlog overrides ' + ident + ': stale/invalid evidence; review required'
        if not isinstance(entry, dict) or ident not in lookup:
            raise ClosedError(error)
        row = lookup[ident]
        fields, evidence = entry.get('fields'), entry.get('evidence')
        if (entry.get('source_sha256') != row_fingerprint(row) or not isinstance(fields, dict)
                or not fields or set(fields) - {'status', 'deps', 'machine', 'track', 'admission', 'completion', 'remaining_scope'}
                or not isinstance(evidence, list) or not evidence):
            raise ClosedError(error)
        if not isinstance(entry.get('verified_at'), str) or not re.fullmatch(
                r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z', entry['verified_at']):
            raise ClosedError(error)
        try:
            verified = stamp(entry['verified_at'])
        except (KeyError, TypeError, ValueError) as exc:
            raise ClosedError(error) from exc
        if verified > stamp():
            raise ClosedError(error)
        for fact in evidence:
            if (not isinstance(fact, dict) or not re.fullmatch(url_pattern, fact.get('url', ''))
                    or ('sha' in fact and not re.fullmatch('[a-f0-9]{40}', fact['sha']))):
                raise ClosedError(error)
        if ('status' in fields and fields['status'] not in STATUSES
                or 'deps' in fields and (not isinstance(fields['deps'], list) or
                                         any(not isinstance(dep, str) for dep in fields['deps']))
                or 'machine' in fields and fields['machine'] not in config['slots']
                or any(key in fields and not isinstance(fields[key], str) for key in ('track', 'admission'))):
            raise ClosedError(error)
        validate_completion(entry, reviews.get(ident), verified, url_pattern, error)
        named, tasks = entry.get('named_prs', []), entry.get('active_tasks', [])
        if not isinstance(named, list) or not isinstance(tasks, list):
            raise ClosedError(error)
        for pr in named:
            if (not isinstance(pr, dict) or type(pr.get('number')) is not int or pr['number'] <= 0
                    or not any(f['url'].endswith('/pull/' + str(pr['number'])) for f in evidence)
                    or 'merge_sha' in pr and not any(f.get('sha') == pr['merge_sha'] and
                        f['url'].endswith('/pull/' + str(pr['number'])) for f in evidence)):
                raise ClosedError(error)
        if fields.get('status', row['status']) == 'ALREADY-DONE' and (not named or any(not p.get('merge_sha') for p in named)):
            raise ClosedError(error)
        for task in tasks:
            if (not isinstance(task, dict) or task.get('machine') not in config['slots']
                    or not re.fullmatch('[a-z0-9-]+', task.get('task', ''))
                    or 'started_at' in task and (not isinstance(task['started_at'], str) or
                        not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z', task['started_at']) or
                        stamp(task['started_at']) > verified)):
                raise ClosedError(error)
        if row['status'] in OWNER_HOLDS and fields.get('status', row['status']) != row['status']:
            resolution = entry.get('owner_resolution_url', '')
            if (row['status'] == 'OWNER-RESERVED' or '#issuecomment-' not in resolution
                    or not any(f['url'] == resolution for f in evidence)):
                raise ClosedError(error)
        row.update(copy.deepcopy(fields))
        # Owner-held rows retain the reviewed schema/values exactly.
        if row['status'] not in OWNER_HOLDS:
            row['verification'] = copy.deepcopy(entry)
    return rows


def validate_completion(entry, review, verified, url_pattern, error):
    """Keep the original partial review after release; require new evidence.

    This review ledger is input, like source_sha256 and expected_rows. It must
    survive cache deletion and must not be retired when the flag is cleared.
    """
    fields = entry['fields']
    partial = fields.get('completion') == 'partial'
    if ('completion' in fields and not partial or 'remaining_scope' in fields and not partial
            or partial and (fields.get('status') not in ('WIP', 'HELD', 'READY_AFTER')
                or not isinstance(fields.get('remaining_scope'), str) or not fields['remaining_scope'].strip())):
        raise ClosedError(error)
    if review is None:
        if partial or 'completion_resolution_url' in entry:
            raise ClosedError(error)
        return
    if (not isinstance(review, dict) or set(review) != {'verified_at', 'evidence_urls'}
            or not isinstance(review['verified_at'], str) or not re.fullmatch(
                r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z', review['verified_at'])):
        raise ClosedError(error)
    reviewed = stamp(review['verified_at'])
    urls = review['evidence_urls']
    if (reviewed > verified or not isinstance(urls, list) or not urls
            or any(not isinstance(url, str) or not re.fullmatch(url_pattern, url) for url in urls)
            or len(set(urls)) != len(urls)):
        raise ClosedError(error)
    evidence_urls = {fact['url'] for fact in entry['evidence']}
    if not set(urls) <= evidence_urls:
        raise ClosedError(error)
    if partial:
        if 'completion_resolution_url' in entry or set(urls) != evidence_urls:
            raise ClosedError(error)
    elif (verified <= reviewed or entry.get('completion_resolution_url') not in evidence_urls
            or entry['completion_resolution_url'] in urls):
        raise ClosedError(error)


def pr_dependency(dep):
    match = re.fullmatch(r'pr:(\d+)(?: merged)?', dep)
    if not match:
        raise ClosedError('backlog: malformed PR dependency')
    return int(match[1])


def reconcile_task(row, inventory):
    tasks = row.get('verification', {}).get('active_tasks', [])
    if not tasks or row.get('completion') == 'partial':
        return
    active = all(t['task'] in inventory['active'].get(t['machine'], []) and
                 (t['machine'] != 'sknana' or inventory['remote_fresh']) for t in tasks)
    row['status'] = 'WIP' if active else 'HELD'
    row['admission'] = 'Verified task currently active' if active else 'Verified task no longer active; review required'


def reconcile_backlog(rows, snapshot, inventory=None):
    """Pure reconciliation shared by admission and standalone roadmap rendering.

    Only explicitly named implementation PRs, or scope IDs merged after the
    source cutoff, prove completion unless a reviewed partial flag remains.
    PR references in scope/dependencies do not prove completion.
    """
    rows = copy.deepcopy(rows)
    prs = snapshot['all_prs']
    by_number = {pr['number']: pr for pr in prs}
    merged = {pr['number'] for pr in prs if pr.get('merged_at')}
    protected = lambda row: row['status'] in (*OWNER_HOLDS, 'DUPLICATE') or row.get('owner_decision', '').upper().startswith('Y')
    for row in rows:
        if protected(row):
            continue
        proof = row.get('verification', {})
        named = proof.get('named_prs', [])
        for ref in named:
            pr = by_number.get(ref['number'])
            if pr is None or ref.get('merge_sha') and (not pr.get('merged_at') or pr.get('merge_commit_sha') != ref['merge_sha']):
                raise ClosedError(f'backlog {row["id"]}: named PR evidence changed/missing; review required')
        # WIP #123 / existing_pr identify this implementation; READY-AFTER(#123)
        # is a dependency, and old foundation mentions cannot complete a row.
        explicit = row.get('existing_pr')
        if not named and re.match(r'^(?:WIP|PR-OPEN|OPEN|ALREADY-DONE|DONE)\b', row.get('raw_disposition', '')):
            named = [{'number': int(n)} for n in re.findall(r'#(\d+)', row['raw_disposition'])]
        if explicit and not named:
            named = [{'number': explicit}]
        if not named and proof.get('active_tasks'):
            # A task may publish its PR after the audit. Follow that exact scope,
            # including after the task exits; pre-task foundations stay excluded.
            cutoff = min([stamp(proof['verified_at']), *[stamp(t['started_at']) for t in
                         proof['active_tasks'] if t.get('started_at')]])
            named = [{'number': pr['number']} for pr in prs if pr_matches(pr, row) and
                     (pr.get('state') == 'open' or pr.get('merged_at')) and
                     stamp(pr.get('created_at', 0)) >= cutoff]
        candidates = [by_number[r['number']] for r in named if r['number'] in by_number]
        if named and len(candidates) != len(named):
            raise ClosedError(f'backlog {row["id"]}: named PR absent from live observation')
        if not named and not proof:
            cutoff = row.get('snapshot_at')
            candidates = [pr for pr in prs if pr_matches(pr, row) and pr.get('merged_at') and
                          (not cutoff or stamp(pr['merged_at']) >= stamp(cutoff))]
        if row.get('completion') == 'partial':
            # A merged slice remains evidence, never proof of the parent scope.
            row['status'] = proof.get('fields', {}).get('status', row['status'])
            row['merged_pr_evidence'] = [dict(number=pr['number'], url=pr.get('html_url', ''),
                sha=pr.get('merge_commit_sha', ''), merged_at=pr['merged_at'])
                for pr in candidates if pr.get('merged_at')]
            row['admission'] = proof.get('fields', {}).get('admission', '') + '; remaining scope: ' + row['remaining_scope']
            if row['merged_pr_evidence']:
                row['admission'] += '; Live GitHub MERGED (partial): ' + '; '.join(
                    f'#{pr["number"]} {pr["url"]} @ {pr["sha"]}' for pr in row['merged_pr_evidence'])
        elif candidates and all(pr.get('merged_at') for pr in candidates):
            row['status'] = 'ALREADY-DONE'
            row['admission'] = 'Live GitHub MERGED: ' + '; '.join(
                f'#{pr["number"]} {pr.get("html_url", "")} @ {pr.get("merge_commit_sha", "")}' for pr in candidates)
        elif named:
            opened = all(pr.get('merged_at') or pr.get('state') == 'open' for pr in candidates)
            row['status'] = 'WIP' if opened else 'HELD'
            row['admission'] = 'Live GitHub: ' + ('implementation PR open' if opened else 'implementation PR closed unmerged')
        elif inventory is not None:
            reconcile_task(row, inventory)
        row['deps'] = [dep for dep in row['deps'] if not (dep.startswith('pr:') and pr_dependency(dep) in merged)]
        row['deps'] = ['pr:' + str(pr_dependency(dep)) if dep.startswith('pr:') else dep for dep in row['deps']]
    partial = {row['id'] for row in rows if row.get('completion') == 'partial'}
    done = {row['id'] for row in rows if row['status'] == 'ALREADY-DONE' and row['id'] not in partial}
    for row in rows:
        if not protected(row):
            # Preserve the hold for every consumer, including PR waiting_on
            # renderers that otherwise infer dependency completion from a PR.
            row['deps'] = ['unresolved:' + dep + ' partial completion' if dep in partial else dep
                           for dep in row['deps'] if dep not in done]
    return rows


def pr_matches(pr, row):
    if has_code(pr.get('title', ''), row['id']) or has_code(pr.get('head', {}).get('ref', ''), row['id']):
        return True
    # NEXT_TASK and dependency mentions in PR bodies are not implementation proof.
    return any(has_code(code, row['id']) for code in re.findall(r'(?im)^\s*TASK_CODE\s*[:=]\s*(.+)$', pr.get('body') or ''))


def task_claims(root, rows):
    claimed = {}
    for path in root.glob('*.md'):
        if path.name.endswith(('-result.md', '-last.md', '-pr-body.md')):
            continue
        text = path.read_text(errors='replace')[:2500]
        if not re.search(r'(?m)^TASK\s', text):
            continue
        paragraph = re.split(r'\n\s*\n', text)[0]
        for row in rows:
            if has_code(path.stem, row['id']) or has_code(paragraph, row['id']):
                claimed[row['id']] = path.name
    claims = root / 'opener-claims.md'
    if claims.exists():
        for line in claims.read_text(errors='replace').splitlines():
            for row in rows:
                if has_code(line.split(' ', 1)[0], row['id']):
                    claimed.setdefault(row['id'], claims.name)
    return claimed


def admission(row, merged, all_prs, claims, state, config, lookup=None):
    if row['owner_decision'].upper().startswith('Y'):
        return 'owner decision: ' + row['owner_decision']
    if row['status'] in ('OWNER-RESERVED', 'OWNER-DECISION'):
        return row['status']
    if row['status'] not in ('READY', 'READY_AFTER'):
        return 'row status ' + row['status']
    if row['id'] in state.get('tasks', {}) or row['id'] in claims:
        return 'already has task/claim: ' + claims.get(row['id'], 'state.json')
    match = next((pr for pr in all_prs if pr_matches(pr, row)), None)
    if match:
        return f'already has PR #{match["number"]}' + (' MERGED' if match.get('merged_at') else '')
    for dep in row['deps']:
        if dep.startswith('pr:'):
            done = pr_dependency(dep) in merged
        elif dep.startswith('unresolved:'):
            done = False
        else:
            dependency = (lookup or {}).get(dep, {})
            cutoff = dependency.get('snapshot_at')
            done = dependency.get('completion') != 'partial' and any(pr.get('merged_at') and pr_matches(pr, {'id': dep}) and
                       (not cutoff or stamp(pr['merged_at']) >= stamp(cutoff)) for pr in all_prs)
        if not done:
            return 'dependency not MERGED: ' + dep
    if row['machine'] not in config['slots'] or row['model_tier'] not in ('luna', 'sol', 'terra'):
        return 'missing/unsupported machine or model tier'
    if not row['paths_complete']:
        return 'exact path scope incomplete; impact scan/packet needed'
    for path in row['paths']:
        if any(re.search(pattern, path) for pattern in config['owner_reserved']['paths']):
            return 'owner-reserved path: ' + path
    return ''
