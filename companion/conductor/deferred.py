"""Read owner deferrals without closing threads or claiming findings fixed."""
import re


def owner(comment, config):
    account = (comment.get('user') or comment.get('author') or {}).get('login')
    return account == config['repo'].split('/')[0]


def follows(body, number):
    return re.search(r'(?:#|/issues/)' + str(number) + r'\b', body)


def deferred(thread, pr, config):
    nodes = thread['comments']['nodes']
    references = {thread['id']}
    for node in nodes:
        references.update(re.findall(r'#discussion_r(\d+)', node.get('url') or ''))
    allowed = set(config['owner_deferred'].values())
    for comment in nodes:
        body = comment.get('body') or ''
        if not owner(comment, config) or not re.search(r'(?i)defer|owner.accepted|owner.approved', body):
            continue
        if any(re.search(r'\b' + re.escape(finding) + r'\b', body) and follows(body, issue)
               for finding, issue in config['owner_deferred'].items()):
            return True
    for comment in pr['comments']:
        body = comment.get('body') or ''
        if not owner(comment, config) or not re.search(r'(?i)OWNER[_ -]DEFERRED', body):
            continue
        # Match a specific thread, not an arbitrary occurrence of F1/N2 in
        # a review which may also discuss findings that remain in scope.
        for paragraph in body.split('\n\n'):
            if re.search(r'(?i)OWNER[_ -]DEFERRED', paragraph) and any(follows(paragraph, issue) for issue in allowed):
                if any(re.search(r'(?<![\w])' + re.escape(ref) + r'(?![\w])', paragraph) for ref in references):
                    return True
    for issue in pr.get('deferred_issues', []):
        if issue['number'] not in allowed or not owner(issue, config):
            continue
        # The follow-up must belong to this PR; its explicit thread references
        # are authoritative even when the waiver is outside the review thread.
        if not re.search(r'(?i)OWNER[_ -]DEFERRED', issue.get('body') or ''):
            continue
        if not re.search(r'(?:#|/pull/)' + str(pr['number']) + r'\b', issue['body']):
            continue
        sources = [issue] + [c for c in issue.get('comments', []) if owner(c, config)]
        for source in sources:
            body = source.get('body') or ''
            if any(re.search(r'(?<![\w])' + re.escape(ref) + r'(?![\w])', body) for ref in references):
                return True
    return False
