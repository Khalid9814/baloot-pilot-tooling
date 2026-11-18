"""Bounded planning artifact validation for the tooling pilot."""
import json
import re
import sys
from pathlib import Path

MAX_PLAN_BYTES = 65536
MAX_ITEMS = 50
MAX_FIELD = 240
MAX_RENDERED = 4000
MAX_NEEDS_FIX_BYTES = 65536


def allowed_paths(text):
    lines = text.splitlines()
    strict = [i for i, line in enumerate(lines) if line == '## Allowed files']
    if not strict:
        raise ValueError('allowed-files section missing')
    if len(strict) != 1:
        raise ValueError('allowed-files section not parseable')

    def label(line):
        core = re.sub(r'[\s_-]+', ' ', line.strip().strip('>#*_: \t')).lower()
        return re.fullmatch(r'allowed files?', core) is not None

    if any(label(line) for i, line in enumerate(lines) if i != strict[0]):
        raise ValueError('allowed-files section not parseable')
    allowed = []
    for line in lines[strict[0] + 1:]:
        if not line.strip():
            continue
        if not re.match(r'\s*[-*]\s', line):
            break
        match = re.fullmatch(r'\s*[-*]\s+`([^`\n]+)`(\s+\([^()\n]*\))?\s*', line)
        if not match:
            raise ValueError('allowed-files section not parseable')
        allowed.append(match.group(1))
    if not allowed:
        raise ValueError('allowed-files section not parseable')
    return allowed


def neutralize(value):
    text = ' '.join(str(value).split())
    text = text.replace('`', "'")[:MAX_FIELD]
    closing = re.compile(r'(?i)\b(close[sd]?|fix(e[sd])?|resolve[sd]?)\b\W*((([\w.-]+/[\w.-]+)?\s*(#|gh-)\d)|(https?://)?(www\.)?github\.com/|@)')
    text = closing.sub(lambda m: m.group(0).replace(' ', '\u200b', 1), text)
    text = re.sub(r'#(?=\d)', '#\u200b', text)
    text = re.sub(r'(?i)\b(gh)-(?=\d)', lambda m: m.group(1) + '\u200b-', text)
    text = re.sub(r'(?i)(github)\.com', lambda m: m.group(1) + '\u200b.com', text)
    text = re.sub(r'(?<![\w])@(?=[\w])', '@\u200b', text)
    return text


def parse_needs_fix_record(raw, expected):
    """Validate bounded needs-fix evidence against its immutable identity."""
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_NEEDS_FIX_BYTES:
        raise ValueError('needs-fix record missing or exceeds size limit')
    try:
        record = json.loads(raw.decode('utf-8'))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError('malformed needs-fix record') from exc
    if not isinstance(record, dict) or record.get('schema') != 1:
        raise ValueError('unknown needs-fix schema')
    if not isinstance(expected, dict):
        raise ValueError('expected identity must be an object')
    for key in ('pr', 'sha', 'issue', 'repository'):
        value = expected.get(key)
        if not isinstance(value, (str, int)) or isinstance(value, bool) or not str(value):
            raise ValueError('invalid expected identity')
        if record.get(key) != value:
            raise ValueError('needs-fix identity mismatch: ' + key)
    summary = record.get('summary')
    findings = record.get('findings')
    if not isinstance(summary, str) or not isinstance(findings, list):
        raise ValueError('invalid needs-fix evidence')
    return {'schema': 1, 'pr': record['pr'], 'sha': record['sha'],
            'issue': record['issue'], 'repository': record['repository'],
            'summary': neutralize(summary),
            'findings': [neutralize(item) for item in findings if isinstance(item, str)][:50]}


def validate_needs_fix_scope(paths, issue_body):
    """Refuse changed paths outside the original issue's allowed-files list."""
    allowed = allowed_paths(issue_body)
    if not isinstance(paths, list) or not paths:
        raise ValueError('changed paths must be a nonempty list')
    for path in paths:
        if not isinstance(path, str) or path not in allowed:
            raise ValueError('changed path outside allowed files: ' + neutralize(path))
    return paths


def normalize(value, allowed):
    if not isinstance(value, dict):
        raise ValueError('plan must be a JSON object')
    files = value.get('files')
    tests = value.get('tests')
    if not isinstance(files, list) or not files or len(files) > MAX_ITEMS:
        raise ValueError('files must be a nonempty list of at most 50 paths')
    if not isinstance(tests, list) or not tests or len(tests) > MAX_ITEMS:
        raise ValueError('tests must be a nonempty list of at most 50 items')
    clean_files = []
    for path in files:
        if not isinstance(path, str) or not path or path.startswith('/') or '\\' in path or re.match(r'^[A-Za-z]:', path):
            raise ValueError('unsafe plan path')
        parts = path.split('/')
        if any(part in ('', '.', '..') for part in parts):
            raise ValueError('unsafe plan path')
        if path not in allowed:
            raise ValueError('plan path outside allowed files: ' + neutralize(path))
        if path in clean_files:
            raise ValueError('duplicate plan path')
        clean_files.append(path)
    for key in ('approach', 'reuse'):
        if not isinstance(value.get(key), str) or not value[key].strip():
            raise ValueError(key + ' must be a nonempty string')
    if any(not isinstance(item, str) or not item.strip() for item in tests):
        raise ValueError('tests must contain nonempty strings')
    result = {'files': clean_files, 'approach': neutralize(value['approach']),
              'reuse': neutralize(value['reuse']), 'tests': [neutralize(x) for x in tests]}
    rendered = render(result)
    if len(rendered) > MAX_RENDERED:
        raise ValueError('normalized plan exceeds 4000 characters')
    return result


def render(plan):
    return ('Files: ' + ', '.join(plan['files']) + '\nApproach: ' + plan['approach'] +
            '\nReuse: ' + plan['reuse'] + '\nTests: ' + '; '.join(plan['tests']))


def read_plan(path):
    plan_path = Path(path)
    if plan_path.stat().st_size > MAX_PLAN_BYTES:
        raise ValueError('plan output exceeds 65536 bytes')
    with plan_path.open('rb') as source:
        raw = source.read(MAX_PLAN_BYTES + 1)
    if len(raw) > MAX_PLAN_BYTES:
        raise ValueError('plan output exceeds 65536 bytes')
    text = raw.decode('utf-8')
    text = text.strip()
    if text.startswith('```json') and text.endswith('```'):
        text = text[len('```json'): -3].strip()
    try:
        return json.loads(text)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError('malformed plan JSON') from exc


def main(argv):
    try:
        issue, raw, output = map(Path, argv[1:4])
        plan = normalize(read_plan(raw), allowed_paths(issue.read_text(encoding='utf-8')))
        output.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        print(neutralize(str(exc))[:500], file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
