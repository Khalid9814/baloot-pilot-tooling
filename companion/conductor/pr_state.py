"""Pure exact-head PR classification. This module cannot mutate GitHub."""
from __future__ import annotations

import json
import re

from common import iso, stamp
from deferred import deferred


def claude_review(pr, config):
    candidates = []
    for comment in pr['comments']:
        body = comment.get('body') or ''
        if comment['user']['login'] not in config['github']['claude_logins']:
            continue
        receipt = re.match(r'^REVIEWER RECEIPT ([0-9a-f]{40}): (PASS|FAIL)', body)
        if receipt and not comment.get('signature_valid') and config['github']['claude_attribution'] not in body:
            continue
        text = re.sub(r'[*`]', '', body)
        verdict = re.search(r'(?im)^\s*(?:(?:Re-assessed|Reassessed|Overall)\s+)?(?:VERDICT|CLAUDE REVIEW|REVIEW VERDICT)\s*:\s*(PASS|FAIL|BLOCKED|CHANGES)\b', text)
        heading = re.match(r'^## (?:Claude independent review|Independent Claude review)\b', body)
        if not receipt and not (verdict and (heading or ('Claude' in body and config['github']['claude_attribution'] in body))):
            continue
        head = receipt.group(1) if receipt else None
        if not head:
            exact = re.search(r'(?i)(?:exact[- ]head|reviewed (?:head|commit)|\bHEAD(?: reviewed)?)\s*[:=]?\s*([0-9a-f]{40})\b', text)
            head = exact.group(1) if exact else None
        if not head and heading and re.search(r'\b' + pr['head']['sha'] + r'\b', text):
            head = pr['head']['sha']
        candidates.append(dict(head=head, passed=(receipt or verdict).group(2 if receipt else 1) == 'PASS',
                               at=comment.get('created_at'), id=comment['id'], signed=comment.get('signature_valid', False)))
    current = [c for c in candidates if c['head'] == pr['head']['sha']]
    return max(current or candidates, key=lambda c: (stamp(c['at']), c['id'])) if candidates else None


def bot_review(pr, config):
    sha, candidates = pr['head']['sha'], []
    for comment in pr['comments']:
        if comment['user']['login'] != config['github']['bot_login']:
            continue
        body = comment.get('body') or ''
        marker = re.search(r'codex-review-state:v1\s+(\{[^\n]+\})\s*-->', body)
        record = None
        if marker:
            try:
                review = json.loads(marker.group(1))['code_review']
            except (ValueError, KeyError, TypeError):
                continue
            if review.get('commit_sha') != sha:
                continue
            findings = review.get('has_unresolved_findings', review.get('has_any_findings'))
            status = review.get('status')
            state = 'running' if status in ('running', 'pending', 'queued', 'in_progress') else (
                'clean' if status == 'completed' and findings is False else 'findings' if findings is True else 'unknown')
            since = re.search(r'since\s*<relative-time datetime="([^"]+)"', body)
            record = dict(state=state, since=since.group(1) if since else comment.get('updated_at', comment['created_at']))
        elif 'codex-review-receipt:v1' in body:
            commit = re.search(r'Reviewed commit:\*\*\s*`([0-9a-f]{7,40})`', body)
            if commit and sha.startswith(commit.group(1)):
                record = dict(state='clean' if "Didn't find any major issues" in body else 'findings', since=comment['created_at'])
        if record:
            record.update(at=comment.get('updated_at', comment['created_at']), id=comment['id'])
            candidates.append(record)
    if candidates:
        return max(candidates, key=lambda c: (stamp(c['at']), c['id']))
    # A submitted bot review proves a review exists, but without its explicit
    # clean marker it cannot become MERGE_ELIGIBLE or trigger a missing review.
    if any(r.get('commit_id') == sha and r['user']['login'] == config['github']['bot_login'] for r in pr.get('reviews', [])):
        return dict(state='unknown', since=pr['updated_at'])
    return dict(state='missing', since=None)


def required_checks(pr, pins):
    ready_times = [event['created_at'] for event in pr.get('timeline', []) if event.get('event') == 'ready_for_review']
    ready_at = max(map(stamp, ready_times)) if ready_times else None
    rows = []
    for name, app in pins.items():
        matching = [run for run in pr['checks'] if run['name'] == name and run.get('app', {}).get('id') == app and run.get('head_sha') == pr['head']['sha']]
        if not pr['draft']:
            matching = [run for run in matching if ready_at is not None and
                        (run.get('workflow_created_at') or run.get('created_at') or run.get('started_at')) and
                        stamp(run.get('workflow_created_at') or run.get('created_at') or run['started_at']) >= ready_at]
        # Missing time is unresolved. Never let a timestamp-less queued run
        # disappear behind an older green run on the same head.
        unknown_time = any(not (r.get('started_at') or r.get('created_at') or r.get('workflow_created_at')) for r in matching)
        latest = max(matching, key=lambda r: (r.get('started_at') or r.get('created_at') or r.get('workflow_created_at') or '', r['id'])) if matching else None
        authoritative = bool(latest) and not unknown_time
        success = bool(authoritative and latest['status'] == 'completed' and latest.get('conclusion') == 'success')
        failed = bool(authoritative and latest.get('conclusion') in ('failure', 'cancelled', 'timed_out', 'action_required', 'startup_failure'))
        rows.append(dict(context=name, success=success, failed=failed, authoritative=authoritative,
                         run_id=latest['id'] if latest else None, conclusion=latest.get('conclusion') if latest else None))
    return dict(green=bool(rows) and all(row['success'] for row in rows),
                failed=[row['context'] for row in rows if row['failed']],
                missing=[row['context'] for row in rows if not row['success']],
                contexts=rows, ready_at=iso(ready_at) if ready_at else None)


def open_threads(pr, config):
    unresolved = []
    for thread in pr['threads']:
        if thread['isResolved']:
            continue
        if not deferred(thread, pr, config):
            unresolved.append(thread['id'])
    return unresolved


def classify(pr, pins, config, now):
    sha = pr['head']['sha']
    claude, bot = claude_review(pr, config), bot_review(pr, config)
    checks, threads = required_checks(pr, pins), open_threads(pr, config)
    passed = bool(claude and claude['head'] == sha and claude['passed'])
    signed = any(c.get('signature_valid') and (c.get('body') or '').startswith(f'REVIEWER RECEIPT {sha}: PASS') for c in pr['comments'])
    signed_ok = signed or not config['github']['require_signed_receipt_for_merge_eligible']
    stuck = bot['state'] == 'running' and (stamp(now) - stamp(bot['since'])).total_seconds() > config['github']['bot_stuck_minutes'] * 60
    if pr.get('mergeable') is False or pr.get('mergeable_state') == 'dirty':
        state = 'DIRTY'
    elif claude and claude['head'] != sha:
        state = 'STALE_REVIEW'
    elif checks['failed']:
        state = 'CI_RED'
    elif stuck:
        state = 'BOT_RUNNING_STUCK'
    elif passed and bot['state'] == 'missing':
        state = 'REVIEW_PASS_BOT_MISSING'
    elif pr['draft']:
        state = 'DRAFT_REVIEW_PASS' if passed else 'DRAFT_NEEDS_REVIEW'
    elif passed and signed_ok and bot['state'] == 'clean' and not threads and checks['green'] and pr.get('mergeable') is True:
        state = 'MERGE_ELIGIBLE'
    else:
        state = 'READY_CI_RUNNING'
    return dict(state=state, head=sha, claude_pass=passed, signed_receipt=signed,
                bot=bot, checks=checks, open_threads=threads, stuck=stuck)


def review_request(pr, status, config, state, now):
    if not status['claude_pass'] or status['bot']['state'] not in ('missing', 'running'):
        return None
    if status['bot']['state'] == 'running' and not status['stuck']:
        return None
    key, sha = f'{pr["number"]}:{status["head"]}', status['head']
    requests = [c for c in pr['comments'] if '@codex review' in (c.get('body') or '') and sha in (c.get('body') or '')
                and c['user']['login'] in config['github']['claude_logins']]
    attempts = state.get('bot_requests', {}).get(key, {})
    count = max(len(requests), attempts.get('count', 0))
    limit = 1 + config['github']['max_bot_rerequests_per_head']
    if count >= limit:
        return dict(blocked='max 2 re-requests per head reached', key=key)
    times = [stamp(c['created_at']) for c in requests]
    if attempts.get('at'):
        times.append(stamp(attempts['at']))
    if times and (stamp(now) - max(times)).total_seconds() <= config['github']['bot_stuck_minutes'] * 60:
        return None
    return dict(pr=pr['number'], head=sha, retry=count, count=count + 1, key=key)
