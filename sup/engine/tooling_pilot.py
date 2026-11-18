"""Validate and normalize a tooling-pilot implementation plan."""
import json
import pathlib
import re
import sys


def allowed_paths(issue_text):
    lines = issue_text.splitlines()
    headings = [i for i, line in enumerate(lines) if line == '## Allowed files']
    if len(headings) != 1:
        raise ValueError('allowed-files section missing')
    heading = headings[0]

    def label(line):
        core = re.sub(r'[\s_-]+', ' ', line.strip().strip('>#*_: \t')).lower()
        return re.fullmatch(r'allowed files?', core) is not None

    if any(label(line) for i, line in enumerate(lines) if i != heading):
        raise ValueError('allowed-files section not parseable')
    result = []
    for line in lines[heading + 1:]:
        if not line.strip():
            continue
        if not re.match(r'\s*[-*]\s', line):
            break
        match = re.fullmatch(r'\s*[-*]\s+`([^`\n]+)`(?:\s+\([^()\n]*\))?\s*', line)
        if not match:
            raise ValueError('allowed-files section not parseable')
        result.append(match.group(1))
    if not result or len(set(result)) != len(result):
        raise ValueError('allowed-files section not parseable')
    return set(result)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key: ' + key)
        result[key] = value
    return result


def normalize(issue_text, raw_text):
    allowed = allowed_paths(issue_text)
    try:
        plan = json.loads(raw_text, object_pairs_hook=_unique_object)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValueError('plan is not valid JSON: ' + str(exc)) from exc
    if not isinstance(plan, dict):
        raise ValueError('plan must be a JSON object')
    files = plan.get('files')
    if not isinstance(files, list) or not files or any(not isinstance(p, str) or not p for p in files):
        raise ValueError('files must be a nonempty list of paths')
    if len(set(files)) != len(files):
        raise ValueError('files contains duplicate paths')
    for path in files:
        if '\\' in path or path.startswith('/') or re.match(r'^[A-Za-z]:', path):
            raise ValueError('unsafe plan path: ' + path)
        parts = pathlib.PurePosixPath(path).parts
        if not parts or any(part in ('.', '..') for part in parts) or pathlib.PurePosixPath(path).as_posix() != path:
            raise ValueError('unsafe plan path: ' + path)
        if path not in allowed:
            raise ValueError('plan path is outside Allowed files: ' + path)
    approach = plan.get('approach')
    reuse = plan.get('reuse')
    tests = plan.get('tests')
    if not isinstance(approach, str) or not approach.strip():
        raise ValueError('approach must be a nonempty string')
    if not isinstance(reuse, str) or not reuse.strip():
        raise ValueError('reuse must be a nonempty string')
    if not isinstance(tests, list) or not tests or any(not isinstance(t, str) or not t.strip() for t in tests):
        raise ValueError('tests must be a nonempty list of commands or names')
    return {'files': files, 'approach': approach.strip(), 'reuse': reuse.strip(),
            'tests': [test.strip() for test in tests]}


def main(argv):
    if len(argv) != 4:
        print('usage: tooling_pilot.py ISSUE RAW_PLAN NORMALIZED_PLAN', file=sys.stderr)
        return 2
    try:
        issue = pathlib.Path(argv[1]).read_text(encoding='utf-8')
        raw = pathlib.Path(argv[2]).read_text(encoding='utf-8')
        plan = normalize(issue, raw)
        pathlib.Path(argv[3]).write_text(json.dumps(plan, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    except (OSError, UnicodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
