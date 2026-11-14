"""Writes are confined to #1527 and identifiable generated table comments."""
from __future__ import annotations

import hashlib
import json

from common import ClosedError
from roadmap_view import LIMIT

ISSUE = 1527
MARKER = '<!-- roadmap-live:track '


def table_parts(track, table):
    key = hashlib.sha256(track.encode()).hexdigest()[:16]
    lines = table.splitlines()
    header = '\n'.join(lines[:4])
    parts, current = [], []
    for line in lines[4:]:
        if len(header) + sum(len(v) + 1 for v in current) + len(line) + 200 > LIMIT:
            if not current:
                raise ClosedError('roadmap: a table row exceeds the comment limit')
            parts.append(current)
            current = []
        current.append(line)
    parts.append(current)
    return [(f'{MARKER}{key} part={i} -->', header + '\n' + '\n'.join(part)) for i, part in enumerate(parts)]


def existing_tables(comments, owner, repo):
    found = {}
    for comment in comments:
        body = comment.get('body') or ''
        if not body.startswith(MARKER) or comment.get('tracker_issue') != ISSUE:
            continue
        marker = body.splitlines()[0]
        if comment.get('user', {}).get('login') != owner:
            raise ClosedError('roadmap: generated table marker has an unexpected author')
        if comment.get('issue_url') != f'https://api.github.com/repos/{repo}/issues/{ISSUE}':
            raise ClosedError('roadmap: generated table belongs to another issue')
        if marker in found:
            raise ClosedError('roadmap: ambiguous duplicate table markers')
        found[marker] = comment
    return found


def publication_plan(core, tables, existing, repo):
    inline, spill = dict(tables), {}
    for track, table in tables:
        if any(marker in existing for marker, _ in table_parts(track, table)):
            spill[track] = inline.pop(track)

    def assemble(links=None):
        sections = [core]
        for track, _ in tables:
            if track in inline:
                sections.append(inline[track])
            else:
                refs = []
                for marker, _ in table_parts(track, spill[track]):
                    url = (links or {}).get(marker, f'https://github.com/{repo}/issues/{ISSUE}#issuecomment-' + '9' * 20)
                    refs.append(f'[جدول مثبت]({url})')
                sections.append(f'### {track}\n\n' + ' · '.join(refs))
        return '\n\n'.join(sections) + '\n'

    for track, table in sorted(tables, key=lambda item: -len(item[1])):
        if len(assemble()) <= LIMIT:
            break
        if track in inline:
            spill[track] = inline.pop(track)
    if len(assemble()) > LIMIT:
        raise ClosedError('roadmap: summary/PR/decision blocks exceed 60000 characters; no publication')
    comments = [part for track, _ in tables if track in spill for part in table_parts(track, spill[track])]
    if any(len(marker + '\n' + text) > LIMIT for marker, text in comments):
        raise ClosedError('roadmap: generated comment exceeds 60000 characters')
    return assemble, comments


class RoadmapWriter:
    def __init__(self, api):
        self.api = api

    def write(self, method, suffix, body=None):
        args = ['--method', method, self.api.prefix + suffix]
        if body is not None:
            args += ['--input', '-']
        return self.api._run(args, 'ROADMAP-LIVE #1527', json.dumps({'body': body}) if body is not None else None)

    def publish(self, assemble, comments, existing):
        links = {}
        for marker, text in comments:
            body = marker + '\n' + text
            old = existing.get(marker)
            if old:
                ident = old['id']
                if old['body'] != body:
                    response = self.write('PATCH', f'/issues/comments/{ident}', body)
                    if response.get('id') != ident:
                        raise ClosedError('roadmap: comment update not acknowledged')
            else:
                response = self.write('POST', f'/issues/{ISSUE}/comments', body)
                ident = response.get('id')
                if type(ident) is not int or ident <= 0:
                    raise ClosedError('roadmap: new table comment ID missing')
            if not old or not old.get('pin'):
                response = self.write('PUT', f'/issues/comments/{ident}/pin')
                if response.get('id') != ident or not response.get('pin'):
                    raise ClosedError('roadmap: table pin not acknowledged')
            links[marker] = f'https://github.com/{self.api.repo}/issues/{ISSUE}#issuecomment-{ident}'
        # A shrinking/disappearing table must not leave stale pinned evidence.
        for marker in set(existing) - set(links):
            old = existing[marker]
            retired = marker + '\nهذا الجزء مؤرشف؛ الجدول الحالي مرتبط من #1527.'
            if old['body'] != retired:
                response = self.write('PATCH', f'/issues/comments/{old["id"]}', retired)
                if response.get('id') != old['id']:
                    raise ClosedError('roadmap: obsolete table retirement not acknowledged')
            if old.get('pin'):
                self.write('DELETE', f'/issues/comments/{old["id"]}/pin')
        body = assemble(links)
        if len(body) > LIMIT:
            raise ClosedError('roadmap: final body exceeds limit')
        response = self.write('PATCH', f'/issues/{ISSUE}', body)
        if response.get('number') != ISSUE or response.get('body') != body:
            raise ClosedError('roadmap: body update not acknowledged')
        return body
