"""One fail-closed comment stream for the live roadmap and its open archive."""
from __future__ import annotations

import re

from common import ClosedError, stamp

ISSUES = (1527, 929)


def comment_refs(text):
    return set(re.findall(r'(?:/(?:issues|pull)/(?:1527|929)#issuecomment-|#(?:1527|929)\s+c)(\d+)\b', text))


def tracker_comments(api, since=None):
    found = {}
    for number in ISSUES:
        endpoint = f'{api.prefix}/issues/{number}/comments?per_page=100'
        comments = api.items(endpoint + ('&since=' + since if since else ''))
        if not isinstance(comments, list):
            raise ClosedError(f'tracker #{number}: missing comments')
        for comment in comments:
            try:
                if type(comment['id']) is not int or comment['id'] <= 0:
                    raise ValueError()
                stamp(comment['created_at'])
                updated = stamp(comment.get('updated_at', comment['created_at']))
                if not isinstance(comment['body'], str) or not comment['user']['login']:
                    raise ValueError()
                old = found.get(comment['id'])
                if old:
                    old_time = stamp(old.get('updated_at', old['created_at']))
                    if old_time == updated and any(old[k] != comment[k] for k in ('body', 'user', 'created_at')):
                        raise ClosedError('tracker: conflicting duplicate comment')
                    if old_time >= updated:
                        continue
                found[comment['id']] = {**comment, 'tracker_issue': number}
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                raise ClosedError(f'tracker #{number}: malformed comment evidence') from exc
    return sorted(found.values(), key=lambda c: (stamp(c['created_at']), c['id']), reverse=True)
