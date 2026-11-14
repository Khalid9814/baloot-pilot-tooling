"""GitHub observations and review requests; roadmap writes live in roadmap_publish."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import time
from email.utils import parsedate_to_datetime
from pathlib import Path

from common import ClosedError
from tracker import tracker_comments


THREAD_QUERY = '''query($owner:String!,$repo:String!,$number:Int!,$cursor:String){
 repository(owner:$owner,name:$repo){pullRequest(number:$number){
 reviewThreads(first:100,after:$cursor){pageInfo{hasNextPage endCursor}
 nodes{id isResolved comments(first:100){pageInfo{hasNextPage} nodes{body url author{login}}}}}
 }}}'''

MAX_READ_ATTEMPTS = 3
READ_ATTEMPT_SECONDS = 18
READ_DEADLINE_SECONDS = 27
MAX_RETRY_AFTER_SECONDS = 5


def _failure_advice(stderr, *, timed_out=False, graphql=False):
    """Return a safe error class and optional delay; never return raw gh output."""
    if isinstance(stderr, bytes):
        stderr = stderr.decode('utf-8', errors='replace')
    stderr = stderr or ''
    # A 4xx anywhere is conclusive even if a partial debug stream is confusing.
    forbidden = re.findall(r'(?m)^< HTTP/\S+ (4[0-9]{2})\b', stderr)
    if forbidden:
        return f'http_{forbidden[-1]}', None
    # Paginated gh may have completed earlier requests. For retry admission,
    # use the last request's response headers and gh's final diagnostic only.
    segment = stderr.rsplit('* Request at ', 1)[-1]
    responses = list(re.finditer(r'(?m)^< HTTP/\S+ (\d{3})[^\n]*\n((?:< [^\n]*\n)*)', segment))
    diagnostic = re.split(r'(?m)^\* Request took [^\n]*\n', segment)[-1]
    reported = re.findall(r'\bHTTP(?:/\d(?:\.\d)?)?\s+(\d{3})\b', diagnostic)
    status = int(responses[-1][1]) if responses else int(reported[-1]) if reported else None
    # An inconsistent diagnostic is not evidence that a 4xx can be retried.
    if status is not None and 400 <= status < 500:
        return f'http_{status}', None
    if any(400 <= int(value) < 500 for value in reported):
        return 'http_4xx', None

    headers = responses[-1][2] if responses else ''
    remaining = re.findall(r'(?im)^< x-ratelimit-remaining:[ \t]*([^\r\n]*)$', headers)
    remaining = [value.strip() for value in remaining]
    if remaining and (len(remaining) != 1 or not re.fullmatch(r'[0-9]+', remaining[0]) or not remaining[0].lstrip('0')):
        return 'rate_limit', None
    values = re.findall(r'(?im)^< retry-after:[ \t]*([^\r\n]*)$', headers)
    if len(values) > 1:
        return 'invalid_retry_after', None
    delay = 0.0
    if values:
        try:
            value = values[0].strip()
            if re.fullmatch(r'[0-9]+', value):
                delay = int(value)
            else:
                date = parsedate_to_datetime(value)
                if date.tzinfo is None:
                    raise ValueError('missing timezone')
                delay = max(0.0, date.timestamp() - time.time())
        except (TypeError, ValueError, OverflowError):
            return 'invalid_retry_after', None
        if delay > MAX_RETRY_AFTER_SECONDS:
            return 'retry_after_out_of_bound', None

    text = diagnostic.lower()
    if any(phrase in text for phrase in ('bad credentials', 'authentication failed', 'invalid token',
                                         'token expired', 'requires authentication', 'permission denied',
                                         'insufficient permission', 'not authorized', 'unauthorized', 'forbidden')):
        return 'auth_or_permission', None
    if 'secondary rate limit' in text:
        # REST secondary limits are 4xx. GraphQL can report them with HTTP 200;
        # without Retry-After GitHub requires a wait of at least one minute.
        if graphql and status == 200 and values:
            return 'secondary_rate_limit', delay
        return 'rate_limit', None
    if status is not None and 500 <= status < 600:
        return f'http_{status}', delay
    if timed_out:
        return 'timeout', delay
    if re.search(r'(?m)^gh: (?:(?:the )?github(?: api)? (?:is )?|(?:the )?(?:authentication )?service (?:is )?)?temporarily unavailable\b', text):
        return 'temporarily_unavailable', delay
    if 'connection reset' in text or re.search(r'\beconnreset\b', text):
        return 'connection_reset', delay
    if any(phrase in text for phrase in ('context deadline exceeded', 'i/o timeout',
                                         'connection timed out', 'tls handshake timeout',
                                         'client.timeout exceeded')) or re.search(r'\betimedout\b', text):
        return 'timeout', delay
    return 'other', None


class GitHub:
    def __init__(self, config):
        self.config = config
        self.repo = config['repo']
        self.prefix = 'repos/' + self.repo
        self.timeout = config['github']['request_timeout_seconds']

    def _run(self, args, stage, body=None):
        graphql = args[:3] == ['graphql', '-f', 'query=' + THREAD_QUERY]
        read = body is None and (args[:2] == ['--method', 'GET'] or graphql)
        deadline = time.monotonic() + READ_DEADLINE_SECONDS if read else None
        for attempt in range(MAX_READ_ATTEMPTS if read else 1):
            timeout = min(self.timeout, READ_ATTEMPT_SECONDS, deadline - time.monotonic()) if read else self.timeout
            if timeout <= 0:
                raise ClosedError(f'GitHub {stage}: read deadline exhausted')
            try:
                # gh's debug stream contains response headers even on errors;
                # it stays in memory and is never printed or used as JSON.
                env = {**os.environ, 'GH_DEBUG': 'api', 'NO_COLOR': '1'} if read else None
                result = subprocess.run(['gh', 'api', *args], input=body, capture_output=True,
                                        text=True, timeout=timeout, env=env)
            except subprocess.TimeoutExpired as exc:
                kind, delay = _failure_advice(exc.stderr, timed_out=True, graphql=graphql) if read else ('timeout', None)
                error = f'GitHub {stage}: transport failure (TimeoutExpired; class {kind})'
            except OSError as exc:
                kind = 'connection_reset' if isinstance(exc, ConnectionResetError) else 'timeout' if isinstance(exc, TimeoutError) else 'other'
                delay = 0 if read and kind != 'other' else None
                error = f'GitHub {stage}: transport failure ({type(exc).__name__})'
            else:
                if not result.returncode:
                    break
                kind, delay = _failure_advice(result.stderr, graphql=graphql) if read else ('other', None)
                error = f'GitHub {stage}: API command failed (exit {result.returncode}; class {kind}; output withheld)'
            if delay is None or attempt + 1 == MAX_READ_ATTEMPTS or not read:
                raise ClosedError(error)
            delay = max(delay, .25 * 2 ** attempt)
            if delay >= deadline - time.monotonic():
                raise ClosedError(error)
            time.sleep(delay)
        if not result.stdout.strip() and args[:2] == ['--method', 'DELETE']:
            return None  # Documented 204 response when retiring a generated table pin.
        try:
            data = json.loads(result.stdout)
        except ValueError as exc:
            raise ClosedError(f'GitHub {stage}: invalid JSON') from exc
        if isinstance(data, dict) and data.get('errors'):
            raise ClosedError(f'GitHub {stage}: GraphQL errors; data not authoritative')
        return data

    def get(self, endpoint):
        return self._run(['--method', 'GET', endpoint], endpoint.split('?')[0])

    def items(self, endpoint, key=None):
        pages = self._run(['--method', 'GET', '--paginate', '--slurp', endpoint], endpoint.split('?')[0])
        if not isinstance(pages, list):
            raise ClosedError('GitHub pagination: expected pages')
        result = []
        for page in pages:
            items = page.get(key) if key and isinstance(page, dict) else page
            if not isinstance(items, list):
                raise ClosedError('GitHub pagination: missing list')
            result.extend(items)
        return result

    def threads(self, number):
        owner, repo = self.repo.split('/')
        args = ['graphql', '-f', 'query=' + THREAD_QUERY, '-f', 'owner=' + owner,
                '-f', 'repo=' + repo, '-F', f'number={number}']
        result, cursor = [], None
        while True:
            data = self._run(args + (['-f', 'cursor=' + cursor] if cursor else []), f'threads #{number}')
            try:
                connection = data['data']['repository']['pullRequest']['reviewThreads']
                for thread in connection['nodes']:
                    if thread['comments']['pageInfo']['hasNextPage']:
                        raise ClosedError(f'GitHub thread #{number}: >100 comments unsupported; fail closed')
                result.extend(connection['nodes'])
                if not connection['pageInfo']['hasNextPage']:
                    return result
                next_cursor = connection['pageInfo']['endCursor']
                if not next_cursor or next_cursor == cursor:
                    raise ClosedError(f'GitHub thread #{number}: invalid pagination cursor')
                cursor = next_cursor
            except (KeyError, TypeError) as exc:
                raise ClosedError(f'GitHub thread #{number}: incomplete response') from exc

    def collect(self):
        quota = self.get('rate_limit')['resources']['core']
        if not isinstance(quota.get('remaining'), int):
            raise ClosedError('GitHub quota response invalid')
        if quota['remaining'] < self.config['github']['minimum_core_remaining']:
            raise ClosedError(f'quota_exhaustion: GitHub core remaining={quota["remaining"]}; reset={quota["reset"]}')
        ruleset = self.get(f'{self.prefix}/rulesets/{self.config["github"]["ruleset_id"]}')
        fallback = json.loads(Path(self.config['paths']['check_app_pins']).read_text())
        pins = {}
        for rule in ruleset['rules']:
            if rule['type'] != 'required_status_checks':
                continue
            for check in rule['parameters']['required_status_checks']:
                pin = check.get('integration_id') if 'integration_id' in check else fallback.get(check['context'])
                if type(pin) is not int:
                    raise ClosedError('GitHub required check has no numeric app pin')
                pins[check['context']] = pin
        if not pins:
            raise ClosedError('GitHub required checks absent; fail closed')
        opened = self.items(f'{self.prefix}/pulls?state=open&per_page=100')
        closed = self.items(f'{self.prefix}/pulls?state=closed&sort=updated&direction=desc&per_page=100')
        supervisor_comments = tracker_comments(self)
        deferred_issues = []
        for number in sorted(set(self.config['owner_deferred'].values())):
            issue = self.get(f'{self.prefix}/issues/{number}')
            issue['comments'] = self.items(f'{self.prefix}/issues/{number}/comments?per_page=100')
            deferred_issues.append(issue)
        for pr in opened:
            number = pr['number']
            live = self.get(f'{self.prefix}/pulls/{number}')
            if live['state'] != 'open' or live['head']['sha'] != pr['head']['sha']:
                raise ClosedError(f'GitHub PR #{number}: changed during observation; retry next cycle')
            pr.update(live)
            sha = pr['head']['sha']
            if not re.fullmatch('[0-9a-f]{40}', sha):
                raise ClosedError(f'GitHub PR #{number}: invalid exact head')
            pr['comments'] = self.items(f'{self.prefix}/issues/{number}/comments?per_page=100')
            pr['reviews'] = self.items(f'{self.prefix}/pulls/{number}/reviews?per_page=100')
            pr['threads'] = self.threads(number)
            pr['deferred_issues'] = deferred_issues
            pr['timeline'] = self.items(f'{self.prefix}/issues/{number}/timeline?per_page=100')
            pr['checks'] = self.items(f'{self.prefix}/commits/{sha}/check-runs?filter=all&per_page=100', 'check_runs')
            # Check-run REST records do not always expose created_at. Bind
            # Actions jobs to their workflow creation, including late draft jobs.
            runs = self.items(f'{self.prefix}/actions/runs?head_sha={sha}&per_page=100', 'workflow_runs')
            suites = {run['check_suite_id']: run for run in runs if run.get('head_sha') == sha and run.get('check_suite_id')}
            for check in pr['checks']:
                workflow = suites.get((check.get('check_suite') or {}).get('id'))
                if workflow:
                    check['workflow_created_at'] = workflow['created_at']
                    check['workflow_run_id'] = workflow['id']
            for comment in pr['comments']:
                if (comment.get('body') or '').startswith(f'REVIEWER RECEIPT {sha}: PASS'):
                    comment['signature_valid'] = verify_public_receipt(self.config, number, sha, comment['body'])
        return dict(open_prs=opened, all_prs=opened + closed, pins=pins, quota=quota,
                    supervisor_comments=supervisor_comments,
                    merged=[pr for pr in closed if pr.get('merged_at')])

    def confirm_head(self, number, sha):
        live = self.get(f'{self.prefix}/pulls/{number}')
        if live.get('state') != 'open' or live.get('head', {}).get('sha') != sha:
            raise ClosedError(f'GitHub PR #{number}: head changed; actions withheld')

    def request_review(self, number, sha, retry):
        if not isinstance(number, int) or not re.fullmatch('[0-9a-f]{40}', sha):
            raise ClosedError('review comment admission invalid')
        footer = self.config['github']['claude_attribution']
        body = (f'@codex review — exact head {sha}\n\n'
                f'<!-- conductor:codex-review pr={number} head={sha} retry={retry} -->\n\n---\n{footer}')
        # No general-purpose mutation method exists in this adapter.
        return self._run(['--method', 'POST', f'{self.prefix}/issues/{number}/comments', '--input', '-'],
                         f'review request #{number}', json.dumps({'body': body}))


def verify_public_receipt(config, number, sha, body):
    """Import only the existing public-key verifier. Never load any signing code."""
    if not re.search(r'(?m)^CLAUDE-SIG v1 ', body):
        return False
    path = Path(config['paths']['receipt_verifier'])
    if path.name != 'receipt_signature.py':
        raise ClosedError('unsupported public receipt verifier')
    try:
        spec = importlib.util.spec_from_file_location('conductor_public_receipt', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return bool(module.verify_receipt_body(number, sha, body))
    except (OSError, AttributeError, ImportError) as exc:
        raise ClosedError('public receipt verification unavailable') from exc
