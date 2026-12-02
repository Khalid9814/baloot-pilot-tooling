"""Library admission validation and publication helpers for the tooling pilot."""
# LIBRARY_ADMISSION: JSON | Python 3.12 stdlib json | json.loads |
#   Python 3.12 Library Reference, json, checked 2026-11-27 |
#   sup/engine/tooling_admission.py |
# LIBRARY_ADMISSION: regex | Python 3.12 stdlib re | compile, sub |
#   Python 3.12 Library Reference, re, checked 2026-11-27 |
#   sup/engine/tooling_admission.py |
# LIBRARY_ADMISSION: environment | Python 3.12 stdlib os | environ.get |
#   Python 3.12 Library Reference, os, checked 2026-11-27 |
#   sup/engine/tooling_admission.py |
# LIBRARY_ADMISSION: interpreter | Python 3.12 stdlib sys | stdlib_module_names |
#   Python 3.12 Library Reference, sys, checked 2026-11-27 |
#   sup/engine/tooling_admission.py |
# LIBRARY_ADMISSION: paths | Python 3.12 stdlib pathlib | Path.read_text, Path.resolve |
#   Python 3.12 Library Reference, pathlib, checked 2026-11-27 |
#   sup/engine/tooling_admission.py |
# LIBRARY_ADMISSION: named paths | Python 3.12 stdlib pathlib | Path.with_name, parents |
#   Python 3.12 Library Reference, pathlib, checked 2026-11-27 |
#   sup/engine/tooling_admission.py |
# LIBRARY_ADMISSION: GitHub | Python 3.12 stdlib subprocess | subprocess.run(argv) |
#   Python 3.12 Library Reference, subprocess, checked 2026-11-27 |
#   sup/engine/tooling_admission.py |
# LIBRARY_ADMISSION: spec load | Python 3.12 stdlib importlib.util | spec_from_file_location |
#   Python 3.12 Library Reference, importlib.util, checked 2026-11-27 |
#   sup/engine/tooling_admission.py |
# LIBRARY_ADMISSION: module load | Python 3.12 stdlib importlib.util | module_from_spec |
#   Python 3.12 Library Reference, importlib.util, checked 2026-11-27 |
#   sup/engine/tooling_admission.py |
# LIBRARY_ADMISSION: Markdown | markdown-it-py 3.0.0 | MarkdownIt, parse |
#   markdown-it-py 3.0.0 API documentation, checked 2026-11-27 |
#   sup/engine/tooling_admission.py |
# LIBRARY_ADMISSION: headings | repo tooling_admission.py | _admission_headings |
#   source receipt origin/main 5b051c58, checked 2026-11-27 |
#   sup/engine/tooling_admission.py |
# LIBRARY_ADMISSION: safe text | repo tooling_admission.py | _neutralize |
#   source receipt origin/main 5b051c58, checked 2026-11-27 |
#   sup/engine/tooling_admission.py |
# LIBRARY_ADMISSION: row normalization | repo tooling_admission.py | normalize_admission_row, split_admission_fields |
#   source receipt current candidate, checked 2026-11-27 |
#   sup/engine/tooling_admission.py |
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from markdown_it import MarkdownIt

MAX_ITEMS = 50
PLAN_MAX_FIELD = 240
PLAN_MAX_RENDERED = 4000
MAX_ADMISSION_SECTION = 10000
ADMISSION_KEY = 'library_admission'
LIBRARY_ROW_FIELDS = (
    'need', 'stdlib or admitted module path / distribution@version', 'exact API',
    'documentation receipt: source, version, date', 'calling file',
)
LIBRARY_PROVIDER_GUIDANCE = 'Dotted module paths are accepted for stdlib and admitted imports.'
EXCEPTION_ROW_FIELDS = (
    'exception', 'need', 'why each candidate library does not cover it',
    'cited spec', 'edge-case + bypass tests',
)
NONE_ROW_FIELDS = ('none', 'specific reason no generic logic is added')
LIBRARY_ROW_EXAMPLE = (
    'Plan | json | json.loads | Python 3.12.16 Library Reference, json, '
    'checked 2026-11-23 | sup/engine/tooling_pilot.py'
)
EXCEPTION_ROW_EXAMPLE = (
    'exception | parse this fixed format | candidate libraries lack the required '
    'recovery behavior | SPEC-1 section 2 | malformed input and bypass tests'
)
BOOTSTRAP_LIBRARIES = {
    'PyYAML': '6.0.1',
    'jsonschema': '4.10.3',
    'pyparsing': '3.1.1',
    'psutil': '5.9.8',
    'markdown-it-py': '3.0.0',
    'attrs': '23.2.0',
    'pyrsistent': '0.20.0',
    'mdurl': '0.1.2',
    'tenacity': '9.2.1',
}
ADMITTED_IMPORT_ALIASES = {'PyYAML': 'yaml', 'markdown-it-py': 'markdown_it'}


def _provider_admitted(provider):
    if provider.startswith('repo:'):
        if os.environ.get('PILOT_REQUIRE_REQUIRED_LIBRARIES') != '1':
            return False
        path = Path(__file__).with_name('library_gate.py')
        spec = importlib.util.spec_from_file_location('library_gate_provider', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.is_repo_provider(provider)
    if '@' in provider:
        if provider.count('@') != 1:
            return False
        distribution, version = provider.split('@', 1)
        return bool(version) and admitted_libraries().get(distribution) == version
    parts = provider.split('.')
    if not parts or any(not part.isidentifier() for part in parts):
        return False
    top_level = parts[0]
    if top_level in sys.stdlib_module_names:
        return True
    libraries = admitted_libraries()
    imports = {}
    for distribution in libraries:
        names = (distribution, ADMITTED_IMPORT_ALIASES.get(distribution))
        for name in names:
            imports[name] = distribution
    return imports.get(top_level) in libraries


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


def normalize_admission_row(value, limit=10000):
    """Normalize an admission row while preserving escaped pipes for storage."""
    return _neutralize(value, limit).strip()


def split_admission_fields(row):
    """Split row delimiters while retaining escaped pipes inside field values."""
    text = str(row)
    marker = 'LIBGATE_ESCAPED_PIPE'
    while marker in text:
        marker += '_'
    masked = text.replace('\\|', marker)
    return [part.replace(marker, '\\|').strip() for part in masked.split('|')]


def _has_control_characters(value):
    return any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in value)


def _parse_admission(rows):
    """Return neutralized canonical rows and validate their stored form."""
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ITEMS:
        raise ValueError('plan library admission malformed')
    result = []
    has_exception = False
    for row in rows:
        opted_in = os.environ.get('PILOT_REQUIRE_REQUIRED_LIBRARIES') == '1'
        if (not isinstance(row, str) or (not opted_in and len(row) > 300)
                or _has_control_characters(row)
                or '`' in row):
            raise ValueError('plan library admission malformed')
        clean = normalize_admission_row(row)
        if opted_in and len(clean) > 300:
            raise ValueError('DEPENDENCY_REQUEST: normalized library admission row exceeds 300 characters')
        if (len(clean) > 300
                or _has_control_characters(clean)
                or '`' in clean):
            raise ValueError('plan library admission malformed')
        fields = split_admission_fields(clean)
        kind = fields[0].casefold() if fields else ''
        if len(fields) == len(NONE_ROW_FIELDS) and kind == 'none' and fields[1]:
            if len(rows) != 1:
                raise ValueError('plan library admission malformed')
        elif len(fields) == len(EXCEPTION_ROW_FIELDS) and kind == 'exception' and all(fields):
            has_exception = True
        elif len(fields) == len(LIBRARY_ROW_FIELDS) and all(fields):
            provider = fields[1]
            if not _provider_admitted(provider):
                raise _unadmitted(provider, fields[0])
        else:
            raise ValueError('plan library admission malformed')
        result.append(clean)
    try:
        _validate_admission_section_size(result, has_exception)
    except ValueError as error:
        raise ValueError('plan library admission malformed') from error
    return result, has_exception


def validate_admission(rows):
    return _parse_admission(rows)[0]


def canonical_admission(rows):
    """Parse, neutralize, and validate the one form used by every stage."""
    return validate_admission(rows)


def validate_repair_body(body, rows):
    rows = canonical_admission(rows)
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
    action = argv[2]
    if action == 'tail':
        return _load_failure_tail().main(argv[3:])
    if action == 'direct-round':
        return _load_direct_round_gate().action(argv[3:])
    if action in ('required-issue', 'required-plan', 'required-imports'):
        module = _load_library_gate()
        args = argv[3:]
        mode = {'required-issue': 'issue', 'required-plan': 'plan',
                'required-imports': 'imports'}[action]
        result = module.action([mode, *args])
        if action == 'required-imports':
            if os.environ.get('PILOT_REQUIRE_NAMED_TESTS') == '1':
                gate = _named_test_gate(module)
                report = gate.check(args[0], os.environ['CAP_BASE'], args[2],
                                    Path(os.environ['RUN']) / 'issue.md')
                _write_named_test_result(report)
                if report['state'] == 'refuse':
                    names = ', '.join(_format_missing(item) for item in report['missing'])
                    reason = report.get('refusal_reason', 'named test requirements missing')
                    print(reason + (': ' + names if names else ''), file=sys.stderr)
                    return 1
            else:
                print('named test gate: named_test_gate_disabled', file=sys.stderr)
        return result
    if action == 'schema':
        print(planner_schema())
        return 0
    source = Path(argv[3])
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
            stderr=subprocess.PIPE,
            text=True,
        )
        if result.returncode:
            _load_failure_tail().report_cause(result.stderr.encode())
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
            stderr=subprocess.PIPE,
        )
        if result.returncode:
            _load_failure_tail().report_cause(result.stderr)
            raise ValueError('library exception label update failed')
        return 0
    elif action == 'publish':
        run_dir = Path(os.environ.get('RUN', source.parent))
        (run_dir / 'named-test-feedback.md').write_text(
            'publish failed\n', encoding='utf-8')
        body = source.read_text(encoding='utf-8')
        plan = json.loads(Path(argv[4]).read_text(encoding='utf-8'))
        rows, has_exception = _parse_admission(plan['library_admission'])
        final_text = _compose_admission_body(
            body, rows, has_exception, 'PR library admission missing')
        final_body = source.with_name('pr-body.final.md')
        final_body.write_text(final_text, encoding='utf-8')
        args = [
            'gh', 'pr', 'create', '-R', os.environ['REPO'], '--draft', '--base', 'main',
            '--head', os.environ['BRANCH'], '--title',
            f"pilot: {os.environ['TITLE']} (#{os.environ['ISSUE']})",
            '--body-file', str(final_body),
        ]
        if os.environ.get('LIB_LABEL'):
            args.extend(['--label', os.environ['LIB_LABEL']])
        _publish_named_test_check(run_dir, _load_library_gate())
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
        print(_compose_admission_body(
            body, rows, has_exception, 'PR library admission missing'))
    elif action == 'label':
        if has_exception:
            label = 'pilot:library-exception'
            repository = argv[4]
            created = subprocess.run(
                ['gh', 'label', 'create', label, '-R', repository, '--color', '5319e7'],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                check=False,
            )
            if created.returncode:
                _load_failure_tail().report_cause(created.stderr)
                viewed = subprocess.run(
                    ['gh', 'label', 'list', '-R', repository, '--search', label,
                     '--json', 'name', '--jq', '.[].name', '--limit', '1000'],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    check=False,
                )
                if viewed.returncode or label not in viewed.stdout.splitlines():
                    _load_failure_tail().report_cause(viewed.stderr)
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


def _load_library_gate():
    spec = importlib.util.spec_from_file_location(
        'library_gate_action', Path(__file__).with_name('library_gate.py'))
    module = importlib.util.module_from_spec(spec)
    return spec.loader.exec_module(module) or module


def _load_failure_tail():
    path = Path(__file__).with_name('failure_tail.py')
    spec = importlib.util.spec_from_file_location('failure_tail_action', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_direct_round_gate():
    path = Path(__file__).with_name('direct_round_gate.py')
    spec = importlib.util.spec_from_file_location('direct_round_gate_action', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _named_test_gate(git_module):
    path = Path(__file__).with_name('tooling_testgate.py')
    spec = importlib.util.spec_from_file_location('tooling_testgate', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.configure_git(git_module._git, git_module._tree_paths)
    return module


def _format_missing(item):
    suffix = f" (expected file: {item['file']})" if item['file'] else ''
    return item['name'] + suffix


def _write_named_test_result(report):
    run = Path(os.environ['RUN'])
    feedback = run / 'named-test-feedback.md'
    missing = report['missing']
    lines = ['Named test gate: ' + report['state']]
    if report.get('refusal_reason'):
        lines.append(report['refusal_reason'])
    lines.extend('- ' + _format_missing(item) for item in missing)
    feedback.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    if report.get('source_table_status') == 'no_named_test_table':
        print('named test gate: no_named_test_table', file=sys.stderr)
    (run / 'named-test-report.json').write_text(
        json.dumps(report, sort_keys=True) + '\n', encoding='utf-8')


def _publish_named_test_check(run, git_module):
    run = Path(run or os.environ.get('RUN', Path.cwd()))
    if os.environ.get('PILOT_REQUIRE_NAMED_TESTS') != '1':
        report = {'state': 'pass', 'source_table_status': 'named_test_gate_disabled',
                  'requirements': [], 'matching_definitions': [], 'missing': []}
        (run / 'named-test-report.json').write_text(
            json.dumps(report, sort_keys=True) + '\n', encoding='utf-8')
        print('named test gate: named_test_gate_disabled', file=sys.stderr)
        return
    report = _named_test_gate(git_module).check(
        Path.cwd(), os.environ['CAP_BASE'], os.environ['PUSH_COMMIT'], run / 'issue.md')
    _write_named_test_result(report)
    if report['state'] == 'refuse':
        names = ', '.join(_format_missing(item) for item in report['missing'])
        reason = report.get('refusal_reason', 'named test requirements missing')
        raise ValueError(reason + (': ' + names if names else ''))


def _admission_headings(tokens, heading='LIBRARY_ADMISSION'):
    return [index for index, token in enumerate(tokens)
            if token.type == 'heading_open' and token.tag == 'h2'
            and token.level == 0
            and index + 2 < len(tokens)
            and tokens[index + 1].type == 'inline'
            and ''.join(child.content for child in (tokens[index + 1].children or [])
                        if child.type in ('text', 'code_inline')) == heading
            and tokens[index + 2].type == 'heading_close']


def _admission_rows(body):
    tokens = MarkdownIt('commonmark').parse(body)
    headings = _admission_headings(tokens)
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


def _has_admission_section(body):
    tokens = MarkdownIt('commonmark').parse(body)
    return bool(_admission_headings(tokens))


def _separate_admission_section(body, section):
    parser = MarkdownIt('commonmark')
    tokens = parser.parse(body)
    trailing = next((token for token in reversed(tokens)
                     if token.type not in ('paragraph_close', 'heading_close', 'blank_line')),
                    None)
    normalized = re.sub(r'\r\n?|\n', '\n', body)
    lines = normalized.split('\n')
    if trailing is not None and trailing.type == 'fence' and trailing.map:
        last_line = lines[trailing.map[1] - 1]
        closing = re.match(r' {0,3}(`+|~+)[ \t]*$', last_line)
        if (closing is None or closing.group(1)[0] != trailing.markup[0]
                or len(closing.group(1)) < len(trailing.markup)):
            body = body.rstrip('\r\n') + '\n' + trailing.markup + '\n'
    elif trailing is not None and trailing.type == 'html_block':
        content = trailing.content
        if content.lstrip().startswith('<!--') and '-->' not in content:
            body = body.rstrip('\r\n') + '\n-->\n\n'
        else:
            body = body.rstrip('\r\n') + '\n\n'
    separator = '' if body.endswith(('\n', '\r')) else '\n'
    final = body + separator + section
    if _admission_rows(final) == []:
        raise ValueError('PR library admission missing')
    return final


def _compose_admission_body(body, rows, has_exception=False,
                            error='plan library admission malformed'):
    _validate_admission_section_size(rows, has_exception, error)
    if _has_admission_section(body):
        final = body
    else:
        section = _render_admission_section(rows, has_exception)
        if _admission_rows(section) != rows:
            raise ValueError(error)
        final = _separate_admission_section(body, section)
    tokens = MarkdownIt('commonmark').parse(final)
    if len(_admission_headings(tokens)) != 1 or _admission_rows(final) != rows:
        raise ValueError(error)
    return final


def _render_admission_section(rows, has_exception=False):
    section = '\n## LIBRARY_ADMISSION\n```text\n' + '\n'.join(rows) + '\n```\n'
    if has_exception:
        section += '\nLIBRARY_ADMISSION_REVIEW: REQUIRED\n'
    return section


def _validate_admission_section_size(
        rows, has_exception=False, error='plan library admission malformed'):
    size = len(_render_admission_section(rows, has_exception))
    if size > MAX_ADMISSION_SECTION:
        raise ValueError(error)
    return size


def planner_schema():
    if (os.environ.get('PILOT_REQUIRE_REQUIRED_LIBRARIES') == '1'
            and os.environ.get('PILOT_REPAIR_PLAN') != '1'):
        return (
            'Return one JSON object with exact keys: files, approach, reuse, tests, '
            'library_admission_receipts. Do not return library_admission rows.\n'
            f'files: 1 to {MAX_ITEMS} unique exact safe repository-relative paths from '
            'Allowed files; reject absolute paths, backslashes, drive prefixes, empty, dot, and dot-dot parts.\n'
            f'approach and reuse: nonempty strings, normalized to at most {PLAN_MAX_FIELD} characters.\n'
            f'tests: 1 to {MAX_ITEMS} nonempty strings.\n'
            'library_admission_receipts is an array with exactly one receipt per '
            'ordinary Required libraries table row, in table order.\n'
            'Each receipt is a single-line string of at most 80 characters in the '
            'form <source and version>, checked <YYYY-MM-DD>.\n'
            'Use [] when there are no ordinary rows.\n'
            'Write literal pipes as \\|. Do not include receipts for exception rows '
            'or the no-generic-logic form.\n'
            f'The complete normalized plan renders to at most {PLAN_MAX_RENDERED} characters.'
        )
    library_format = ' | '.join(f'<{field}>' for field in LIBRARY_ROW_FIELDS)
    exception_format = EXCEPTION_ROW_FIELDS[0] + ' | ' + ' | '.join(
        f'<{field}>' for field in EXCEPTION_ROW_FIELDS[1:])
    none_format = NONE_ROW_FIELDS[0] + ' | ' + ' | '.join(
        f'<{field}>' for field in NONE_ROW_FIELDS[1:])
    return (
        'Return one JSON object with these exact keys and contracts:\n'
        f'- files: nonempty array of 1 to {MAX_ITEMS} unique strings; each string must be '
        'an exact, safe, repository-relative path from the issue Allowed files list '
        '(no absolute paths, backslashes, drive prefixes, empty, dot, or dot-dot path parts).\n'
        f'- approach: nonempty string; normalized text is neutralized and limited to '
        f'{PLAN_MAX_FIELD} characters.\n'
        f'- reuse: nonempty string naming existing code/library, or saying none; '
        f'normalized text is neutralized and limited to {PLAN_MAX_FIELD} characters.\n'
        f'- tests: nonempty array of 1 to {MAX_ITEMS} nonempty strings, each a proposed '
        'test command or test name.\n'
        f'- "{ADMISSION_KEY}": nonempty array of 1 to {MAX_ITEMS} strings; each string '
        'must be exactly one admission row in one of the formats below.\n'
        f'The complete normalized plan must render to at most {PLAN_MAX_RENDERED} characters.\n'
        f'- Library row: {library_format}\n'
        f'  Provider: {LIBRARY_PROVIDER_GUIDANCE}\n'
        f'  Example: {LIBRARY_ROW_EXAMPLE}\n'
        f'- Exception row: {exception_format}\n'
        f'  Example: {EXCEPTION_ROW_EXAMPLE}\n'
        f'- Sole no-generic-logic row: {none_format}\n'
        '  Example: none | no generic logic is added'
    )


def main(argv):
    try:
        return admission_action(['tooling_pilot.py', 'admission', *argv])
    except (OSError, UnicodeError, ValueError, RecursionError) as error:
        print(_load_failure_tail().excerpt(str(error)), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
