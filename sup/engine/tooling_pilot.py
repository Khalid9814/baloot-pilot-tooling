"""Plan validation helpers shared by the tooling pilot phases."""
import json
import re
import sys


def allowed_paths(lines):
    strict = [i for i, line in enumerate(lines) if line == '## Allowed files']
    if len(strict) != 1:
        raise ValueError('allowed-files section missing' if not strict else 'allowed-files section not parseable')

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


def neutralize(value, limit=240):
    text = ' '.join(value.split())[:limit]
    closing = re.compile(r'(?i)\b(close[sd]?|fix(e[sd])?|resolve[sd]?)\b\W*((([\w.-]+/[\w.-]+)?\s*(#|gh-)\d)|(https?://)?(www\.)?github\.com/)')
    if closing.search(text):
        text = re.sub(r'(?i)\b(close[sd]?|fix(e[sd])?|resolve[sd]?)\b', 'reference', text)
    text = re.sub(r'#(?=\d)', '#\u200b', text)
    text = re.sub(r'(?i)\b(gh)-(?=\d)', lambda m: m.group(1) + '\u200b-', text)
    text = re.sub(r'(?i)(github)(\.com)', lambda m: m.group(1) + '\u200b' + m.group(2), text)
    text = re.sub(r'(?<![\w.])@(?=[\w-])', '@\u200b', text)
    return text.replace('`', "'")


def normalize(raw, allowed):
    source = raw.strip()
    if source.startswith('```json') and source.endswith('```') and source.count('```') == 2:
        source = source[len('```json'): -3].strip()
    try:
        value = json.loads(source)
    except (ValueError, TypeError) as exc:
        raise ValueError('plan is not valid JSON') from exc
    if not isinstance(value, dict):
        raise ValueError('plan must be a JSON object')
    files = value.get('files')
    if not isinstance(files, list) or not files or any(not isinstance(p, str) or not p for p in files):
        raise ValueError('files must be a nonempty list of paths')
    if len(files) != len(set(files)):
        raise ValueError('files contains duplicate paths')
    for path in files:
        if path.startswith('/') or '\\' in path or re.match(r'^[A-Za-z]:', path) or any(p in ('', '.', '..') for p in path.split('/')):
            raise ValueError('unsafe plan path')
        if path not in allowed:
            raise ValueError('plan path outside Allowed files')
    approach, reuse = value.get('approach'), value.get('reuse')
    tests = value.get('tests')
    if not isinstance(approach, str) or not approach.strip() or not isinstance(reuse, str) or not reuse.strip():
        raise ValueError('approach and reuse must be nonempty strings')
    if not isinstance(tests, list) or not tests or any(not isinstance(x, str) or not x.strip() for x in tests):
        raise ValueError('tests must be a nonempty list of strings')
    return {'files': files, 'approach': neutralize(approach), 'reuse': neutralize(reuse),
            'tests': [neutralize(x) for x in tests]}


if __name__ == '__main__':
    try:
        issue_path, raw_path, output_path = sys.argv[1:4]
        import pathlib
        issue_lines = pathlib.Path(issue_path).read_text(encoding='utf-8').splitlines()
        allowed = allowed_paths(issue_lines)
        raw = pathlib.Path(raw_path).read_text(encoding='utf-8')
        plan = normalize(raw, allowed)
        pathlib.Path(output_path).write_text(json.dumps(plan, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    except (OSError, ValueError) as exc:
        print(str(exc)[:500], file=sys.stderr)
        raise SystemExit(1)
