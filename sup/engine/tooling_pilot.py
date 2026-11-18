"""Shared issue path parsing and bounded implementation-plan validation."""
import json
import re
import sys
from pathlib import Path


def allowed_paths(issue_text):
    lines = issue_text.splitlines()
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
    result = []
    for line in lines[strict[0] + 1:]:
        if not line.strip():
            continue
        if not re.match(r'\s*[-*]\s', line):
            break
        match = re.fullmatch(r'\s*[-*]\s+`([^`\n]+)`(\s+\([^()\n]*\))?\s*', line)
        if not match:
            raise ValueError('allowed-files section not parseable')
        result.append(match.group(1))
    if not result:
        raise ValueError('allowed-files section not parseable')
    return result


def neutralize(value):
    value = re.sub(r'\s+', ' ', value).strip()[:240]
    value = re.sub(r'(?i)\b(close[sd]?|fix(e[sd])?|resolve[sd]?)\b', lambda m: m[1] + '\u200b', value)
    value = re.sub(r'#(?=\d)', '#\u200b', value)
    value = re.sub(r'(?i)\b(gh)-(?=\d)', lambda m: m[1] + '\u200b-', value)
    value = re.sub(r'(?i)(github)(\.com)', lambda m: m[1] + '\u200b' + m[2], value)
    value = re.sub(r'(?<![\w@])@(?=[A-Za-z0-9_])', '@\u200b', value)
    return value.replace('`', "'")


def normalize(raw, allowed):
    if len(raw.encode('utf-8')) > 65536:
        raise ValueError('plan output exceeds 65536 bytes')
    value = raw.strip()
    if value.startswith('```json') and value.endswith('```'):
        value = value[len('```json'): -3].strip()
    try:
        plan = json.loads(value)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError('plan is not valid JSON') from exc
    if not isinstance(plan, dict):
        raise ValueError('plan must be a JSON object')
    files = plan.get('files')
    tests = plan.get('tests')
    if not isinstance(files, list) or not files or len(files) > 50:
        raise ValueError('files must be a nonempty list of at most 50 paths')
    if not isinstance(tests, list) or not tests or len(tests) > 50:
        raise ValueError('tests must be a nonempty list of at most 50 items')
    if not all(isinstance(x, str) and x.strip() for x in files):
        raise ValueError('files must contain nonempty strings')
    if len(set(files)) != len(files):
        raise ValueError('files contains duplicate paths')
    for path in files:
        if path.startswith('/') or '\\' in path or re.match(r'^[A-Za-z]:', path) or '..' in Path(path).parts:
            raise ValueError('unsafe plan path: ' + path[:100])
        if path not in allowed:
            raise ValueError('plan path outside allowed files: ' + path[:100])
    for key in ('approach', 'reuse'):
        if not isinstance(plan.get(key), str) or not plan[key].strip():
            raise ValueError(key + ' must be a nonempty string')
    if not all(isinstance(x, str) and x.strip() for x in tests):
        raise ValueError('tests must contain nonempty strings')
    safe = {'files': files, 'approach': neutralize(plan['approach']),
            'reuse': neutralize(plan['reuse']), 'tests': [neutralize(x) for x in tests]}
    rendered = json.dumps(safe, ensure_ascii=False, indent=2)
    if len(rendered) > 4000:
        raise ValueError('normalized plan exceeds 4000 characters')
    return rendered


if __name__ == '__main__':
    try:
        mode, issue_path, *rest = sys.argv[1:]
        paths = allowed_paths(Path(issue_path).read_text(encoding='utf-8'))
        if mode == 'paths':
            print(json.dumps(paths))
        elif mode == 'normalize':
            plan_path = Path(rest[0])
            if plan_path.stat().st_size > 65536:
                raise ValueError('plan output exceeds 65536 bytes')
            print(normalize(plan_path.read_text(encoding='utf-8'), paths))
        else:
            raise ValueError('unknown mode')
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        print(str(exc)[:500], file=sys.stderr)
        raise SystemExit(1)
