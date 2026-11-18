"""Bounded plan parsing and validation for the tooling pilot."""
import json
import re
import sys


def allowed_paths(issue_text):
    lines = issue_text.splitlines()
    headings = [i for i, line in enumerate(lines) if line == '## Allowed files']
    if not headings:
        raise ValueError('allowed-files section missing')
    if len(headings) != 1:
        raise ValueError('allowed-files section not parseable')

    def label(line):
        core = re.sub(r'[\s_-]+', ' ', line.strip().strip('>#*_: \t')).lower()
        return re.fullmatch(r'allowed files?', core) is not None

    if any(label(line) for i, line in enumerate(lines) if i != headings[0]):
        raise ValueError('allowed-files section not parseable')
    paths = []
    for line in lines[headings[0] + 1:]:
        if not line.strip():
            continue
        if not re.match(r'\s*[-*]\s', line):
            break
        match = re.fullmatch(r'\s*[-*]\s+`([^`\n]+)`(\s+\([^()\n]*\))?\s*', line)
        if not match:
            raise ValueError('allowed-files section not parseable')
        paths.append(match.group(1))
    if not paths:
        raise ValueError('allowed-files section not parseable')
    return paths


def neutralize(value):
    value = re.sub(r'[\s\u2028\u2029]+', ' ', value).strip()
    value = value[:240]
    value = re.sub(r'(?i)\b(close[sd]?|fix(e[sd])?|resolve[sd]?)\b', lambda m: m.group(1) + '\u200b', value)
    value = re.sub(r'#(?=\d)', '#\u200b', value)
    value = re.sub(r'(?i)\bGH(?=-\d)', lambda m: m.group(0) + '\u200b', value)
    value = re.sub(r'(?i)(github)(\.com)', lambda m: m.group(1) + '\u200b' + m.group(2), value)
    value = re.sub(r'(?<![\w@])@(?=[A-Za-z0-9_])', '@\u200b', value)
    return value.replace('`', "'")


def normalize(raw, allowed):
    if len(raw) > 65536:
        raise ValueError('plan file exceeds 65536 bytes')
    try:
        source = raw.decode('utf-8')
        if source.startswith('```json\n') and source.endswith('\n```'):
            source = source[8:-4].strip()
        data = json.loads(source)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError('plan is not valid JSON') from exc
    if not isinstance(data, dict):
        raise ValueError('plan must be a JSON object')
    files, tests = data.get('files'), data.get('tests')
    if not isinstance(files, list) or not files or len(files) > 50:
        raise ValueError('files must be a nonempty list of at most 50 paths')
    if any(not isinstance(p, str) or not p for p in files):
        raise ValueError('files must contain nonempty strings')
    if len(set(files)) != len(files):
        raise ValueError('files contains duplicate paths')
    for path in files:
        if path.startswith('/') or '\\' in path or re.match(r'^[A-Za-z]:', path) or '..' in path.split('/') or path.startswith('./'):
            raise ValueError('unsafe plan path')
        if path not in allowed:
            raise ValueError('plan path outside allowed files: ' + neutralize(path))
    for key in ('approach', 'reuse'):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ValueError(key + ' must be a nonempty string')
    if not isinstance(tests, list) or not tests or len(tests) > 50 or any(not isinstance(t, str) or not t.strip() for t in tests):
        raise ValueError('tests must be a nonempty list of at most 50 strings')
    clean = {'files': files, 'approach': neutralize(data['approach']),
             'reuse': neutralize(data['reuse']), 'tests': [neutralize(t) for t in tests]}
    rendered = json.dumps(clean, ensure_ascii=False, indent=2)
    if len(rendered) > 4000:
        raise ValueError('normalized plan exceeds 4000 characters')
    return clean, rendered


if __name__ == '__main__':
    try:
        obj, rendered = normalize(open(sys.argv[1], 'rb').read(), allowed_paths(open(sys.argv[2], encoding='utf-8').read()))
        with open(sys.argv[3], 'w', encoding='utf-8') as out:
            out.write(rendered + '\n')
    except (OSError, ValueError, RecursionError) as exc:
        print(neutralize(str(exc))[:500], file=sys.stderr)
        raise SystemExit(1)
