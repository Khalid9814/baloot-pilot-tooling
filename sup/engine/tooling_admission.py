"""Library admission validation and publication helpers for the tooling pilot."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from markdown_it import MarkdownIt

MAX_ITEMS = 50
BOOTSTRAP_LIBRARIES = {
    'PyYAML': '6.0.1',
    'jsonschema': '4.10.3',
    'pyparsing': '3.1.1',
    'psutil': '5.9.8',
    'markdown-it-py': '3.0.0',
    'attrs': '23.2.0',
    'pyrsistent': '0.20.0',
    'mdurl': '0.1.2',
}


def _neutralize(value, limit):
    text = ' '.join(str(value).split())
    text = text.replace('`', "'")[:limit]
    closing = re.compile(
        r'(?i)\b(close[sd]?|fix(e[sd])?|resolve[sd]?)\b\W*'
        r'((([\w.-]+/[\w.-]+)?\s*(#|gh-)\d)|(https?://)?(www\.)?github\.com/|@)')
    text = closing.sub(lambda m: m.group(0).replace(' ', '\u200b', 1), text)
    text = re.sub(r'#(?=\d)', '#\u200b', text)
    text = re.sub(r'(?i)\b(gh)-(?=\d)', lambda m: m.group(1) + '\u200b-', text)
    text = re.sub(r'(?i)(github)\.com', lambda m: m.group(1) + '\u200b.com', text)
    text = re.sub(r'(?<![\w])@(?=[\w])', '@\u200b', text)
    return text


def _parse_admission(rows):
    """Validate rows; the trimmed exception discriminator is case-insensitive."""
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ITEMS:
        raise ValueError('plan library admission malformed')
    result = []
    has_exception = False
    for row in rows:
        if (not isinstance(row, str) or len(row) > 300
                or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in row)
                or '`' in row):
            raise ValueError('plan library admission malformed')
        clean = _neutralize(row, 300)
        fields = [part.strip() for part in clean.split('|')]
        kind = fields[0].casefold() if fields else ''
        if len(fields) == 2 and kind == 'none' and fields[1]:
            if len(rows) != 1:
                raise ValueError('plan library admission malformed')
        elif len(fields) == 5 and kind == 'exception' and all(fields):
            has_exception = True
        elif len(fields) == 5 and all(fields):
            provider = fields[1]
            if provider in sys.stdlib_module_names:
                pass
            elif '@' in provider:
                name, version = provider.split('@', 1)
                if admitted_libraries().get(name) != version:
                    raise _unadmitted(provider, fields[0])
            else:
                raise _unadmitted(provider, fields[0])
        else:
            raise ValueError('plan library admission malformed')
        result.append(clean)
    if sum(map(len, result)) > 10000:
        raise ValueError('plan library admission malformed')
    return result, has_exception


def validate_admission(rows):
    return _parse_admission(rows)[0]


def validate_repair_body(body, rows):
    found = _admission_rows(body)
    if found != rows:
        raise ValueError('plan library admission malformed')


def _unadmitted(provider, need):
    request = _neutralize(f'{provider} | {_neutralize(need, 120)} | missing from admitted lock', 120)
    return ValueError('plan library not admitted\nDEPENDENCY_REQUEST: ' + request)


def admitted_libraries():
    path = Path(__file__).resolve().parents[1] / 'ci' / 'admitted-libraries.json'
    if not path.exists():
        return BOOTSTRAP_LIBRARIES
    data = json.loads(path.read_text(encoding='utf-8'))
    return data if isinstance(data, dict) else {}


def admission_action(argv):
    action, source = argv[2], Path(argv[3])
    plan = {}
    if action in ('prompt', 'label'):
        plan = json.loads(source.read_text(encoding='utf-8'))
    elif action == 'body':
        plan = json.loads(Path(argv[4]).read_text(encoding='utf-8'))
    elif action == 'repair-request':
        result = subprocess.run(
            ['gh', 'pr', 'view', argv[3], '-R', argv[4], '--json', 'body', '--jq', '.body'],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        if result.returncode:
            raise ValueError('cannot read repair admission')
        source = Path(argv[5])
        source.write_text(result.stdout, encoding='utf-8')
        found = _admission_rows(result.stdout)
        if not found:
            raise ValueError('plan library admission malformed')
        request = source.with_name('plan-request.md')
        with request.open('a', encoding='utf-8') as output:
            output.write('\nCarried LIBRARY_ADMISSION entries:\n')
            output.write('\n'.join(found))
            output.write('\n')
        return 0
    elif action == 'repair-label':
        args = [
            'gh', 'pr', 'edit', argv[3], '-R', argv[4],
            '--remove-label', argv[5],
        ]
        if argv[6]:
            args.extend(['--add-label', argv[6]])
        result = subprocess.run(
            args,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if result.returncode:
            raise ValueError('library exception label update failed')
        return 0
    elif action == 'publish':
        body = source.read_text(encoding='utf-8')
        plan = json.loads(Path(argv[4]).read_text(encoding='utf-8'))
        rows, has_exception = _parse_admission(plan['library_admission'])
        if '## LIBRARY_ADMISSION' in body and _admission_rows(body) != rows:
            raise ValueError('PR library admission missing')
        section = _render_admission_section(rows)
        if has_exception:
            section += '\nLIBRARY_ADMISSION_REVIEW: REQUIRED\n'
        if len(section) > 10000 or _admission_rows(section) != rows:
            raise ValueError('PR library admission missing')
        final_body = source.with_name('pr-body.final.md')
        final_body.write_text(body + section, encoding='utf-8')
        args = [
            'gh', 'pr', 'create', '-R', os.environ['REPO'], '--draft', '--base', 'main',
            '--head', os.environ['BRANCH'], '--title',
            f"pilot: {os.environ['TITLE']} (#{os.environ['ISSUE']})",
            '--body-file', str(final_body),
        ]
        if os.environ.get('LIB_LABEL'):
            args.extend(['--label', os.environ['LIB_LABEL']])
        result = subprocess.run(
            args,
            cwd=source.parent,
            check=False,
            stdout=subprocess.PIPE,
            text=True,
        )
        if result.returncode:
            raise ValueError('pull request creation failed')
        print(result.stdout.strip())
        return 0
    rows = plan.get('library_admission', []) if isinstance(plan, dict) else []
    has_exception = False
    if action in ('prompt', 'body', 'label'):
        rows, has_exception = _parse_admission(rows)
    if action == 'prompt':
        print('\n## Frozen LIBRARY_ADMISSION\n' + '\n'.join(rows))
        print('\nUse CPython 3.12.16 stdlib or an admitted library. Missing packages require DEPENDENCY_REQUEST.')
        if has_exception:
            print('Exceptions require non-author approval before merge.')
    elif action == 'body':
        body = source.read_text(encoding='utf-8')
        plan = json.loads(Path(argv[4]).read_text(encoding='utf-8'))
        rows, has_exception = _parse_admission(plan['library_admission'])
        if '## LIBRARY_ADMISSION' in body:
            existing = _admission_rows(body)
            if existing != rows:
                raise ValueError('PR library admission missing')
        section = _render_admission_section(rows)
        if has_exception:
            section += '\nLIBRARY_ADMISSION_REVIEW: REQUIRED\n'
        if len(section) > 10000:
            raise ValueError('plan library admission malformed')
        if _admission_rows(section) != rows:
            raise ValueError('PR library admission missing')
        print(body + section)
    elif action == 'label':
        if has_exception:
            label = 'pilot:library-exception'
            repository = argv[4]
            created = subprocess.run(
                ['gh', 'label', 'create', label, '-R', repository, '--color', '5319e7'],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if created.returncode:
                viewed = subprocess.run(
                    ['gh', 'label', 'view', label, '-R', repository],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
                if viewed.returncode:
                    raise ValueError('library exception label unavailable')
            print(label)
    elif action == 'repair':
        found = _admission_rows(source.read_text(encoding='utf-8'))
        if len(argv) > 4:
            plan = json.loads(Path(argv[4]).read_text(encoding='utf-8'))
            expected, _ = _parse_admission(plan.get('library_admission'))
            if found != expected:
                raise ValueError('plan library admission malformed')
        elif not found:
            raise ValueError('plan library admission malformed')
        print('\nCarried LIBRARY_ADMISSION entries:\n' + '\n'.join(found))
    else:
        raise ValueError('unknown admission action')
    return 0


def _admission_rows(body):
    tokens = MarkdownIt('commonmark').parse(body)
    headings = [index for index, token in enumerate(tokens)
                if token.type == 'heading_open' and token.tag == 'h2'
                and index + 2 < len(tokens)
                and tokens[index + 1].type == 'inline'
                and tokens[index + 1].content == 'LIBRARY_ADMISSION'
                and tokens[index + 2].type == 'heading_close']
    if len(headings) != 1:
        return []
    start = headings[0] + 3
    while start < len(tokens) and tokens[start].type == 'blank_line':
        start += 1
    if start >= len(tokens) or tokens[start].type != 'fence':
        return []
    if tokens[start].info.strip() != 'text':
        return []
    try:
        return validate_admission(tokens[start].content.rstrip('\n').split('\n'))
    except ValueError:
        return []


def _render_admission_section(rows):
    return '\n## LIBRARY_ADMISSION\n```text\n' + '\n'.join(rows) + '\n```\n'
