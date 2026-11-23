"""Bounded planning artifact validation for the tooling pilot."""
import json
import re
import subprocess
import sys
from pathlib import Path
from markdown_it import MarkdownIt

MAX_PLAN_BYTES = 65536
MAX_ITEMS = 50
MAX_FIELD = 240
MAX_RENDERED = 4000
MAX_NEEDS_FIX_BYTES = 65536
MAX_NEEDS_FIX_TEXT_BYTES = 4000
BOOTSTRAP_LIBRARIES = {'PyYAML': '6.0.1', 'jsonschema': '4.10.3', 'pyparsing': '3.1.1',
                       'psutil': '5.9.8', 'markdown-it-py': '3.0.0', 'attrs': '23.2.0',
                       'pyrsistent': '0.20.0', 'mdurl': '0.1.2'}


def allowed_paths(text):
    md = MarkdownIt('commonmark')
    tokens = md.parse(text)
    # markdown-it-py 3.0.0 normalizes only CRLF, CR, and LF as line breaks.
    # Keep token.map lookups on that same line model; splitlines() below is
    # deliberately retained only for the historical ambiguity scan.
    source_lines = re.sub(r'\r\n?|\n', '\n', text).split('\n')
    lines = text.splitlines()
    def label(line):
        core = re.sub(r'[\s_-]+', ' ', line.strip().strip('>#*_: \t')).lower()
        return re.fullmatch(r'allowed files?', core) is not None

    headings = [token for token in tokens if token.type == 'heading_open'
                and token.tag == 'h2' and token.map
                and token.map[1] == token.map[0] + 1
                and source_lines[token.map[0]] == '## Allowed files']
    if not headings:
        raise ValueError('allowed-files section missing')
    if len(headings) != 1:
        raise ValueError('allowed-files section not parseable')
    heading_line = headings[0].map[0]
    ambiguous = sum(label(line) for line in lines) != 1
    if ambiguous:
        raise ValueError('allowed-files section not parseable')

    heading_close = next(i for i, token in enumerate(tokens)
                         if token.type == 'heading_close' and token.tag == 'h2'
                         and i > tokens.index(headings[0]))
    first_line = heading_line + 1
    while first_line < len(source_lines) and not source_lines[first_line].strip():
        first_line += 1
    first_list = heading_close + 1
    if first_list >= len(tokens) or tokens[first_list].type != 'bullet_list_open':
        raise ValueError('allowed-files section not parseable')

    # The legacy scanner treats every source line after the heading
    # independently: blank lines are skipped, a non-bullet line ends the
    # section, and a bullet-looking line must be a complete allowed-path item.
    # Use token maps to confirm that a bullet-looking line is a top-level list
    # item, while retaining the legacy start test for the stop/refuse boundary.
    item_lines = {token.map[0] for token in tokens
                  if token.type == 'list_item_open' and token.map and token.level == 1}
    scan_lines = []
    for line_number in range(first_line, len(source_lines)):
        line = source_lines[line_number]
        if not line.strip():
            continue
        if not re.match(r'\s*[-*]\s', line):
            if line.strip() == '`':
                raise ValueError('allowed-files section not parseable')
            break
        if line_number not in item_lines:
            raise ValueError('allowed-files section not parseable')
        scan_lines.append(line_number)
    if not scan_lines:
        raise ValueError('allowed-files section not parseable')
    item_tokens = {token.map[0]: i for i, token in enumerate(tokens)
                   if token.type == 'list_item_open' and token.map and token.level == 1}
    allowed = []
    for item_line in scan_lines:
        idx = item_tokens[item_line]
        item = tokens[idx]
        if item.level != 1 or item.markup not in ('-', '*'):
            raise ValueError('allowed-files section not parseable')
        if (idx + 2 >= len(tokens) or tokens[idx + 1].type != 'paragraph_open'
                or tokens[idx + 2].type != 'inline'):
            raise ValueError('allowed-files section not parseable')
        inline = tokens[idx + 2]
        if not inline.map or inline.map[0] != item_line:
            raise ValueError('allowed-files section not parseable')
        line = source_lines[item_line]
        legacy_lines = line.splitlines()
        if legacy_lines != [line] or not re.match(r'\s*[-*]\s', legacy_lines[0]):
            raise ValueError('allowed-files section not parseable')
        if not line.startswith(item.markup):
            raise ValueError('allowed-files section not parseable')
        children = inline.children or []
        if not children or children[0].type != 'code_inline':
            raise ValueError('allowed-files section not parseable')
        code = children[0]
        if not code.content or '\n' in code.content:
            raise ValueError('allowed-files section not parseable')
        legacy_item = re.fullmatch(
            r'\s*[-*]\s+`([^`\n]+)`(\s+\([^()\n]*\))?\s*', legacy_lines[0])
        if legacy_item is None or legacy_item.group(1) != code.content:
            raise ValueError('allowed-files section not parseable')
        allowed.append(legacy_item.group(1))
    return allowed


def select_needs_fix_candidate(rows, records_dir, label):
    """Return one validated needs-fix PR and SHA, oldest record first."""
    if not isinstance(rows, list) or len(rows) >= 1000:
        raise ValueError('needs-fix candidate list invalid')
    candidates = []
    records = Path(records_dir)
    for row in rows:
        if not isinstance(row, dict) or type(row.get('number')) is not int or row['number'] <= 0:
            raise ValueError('needs-fix candidate list invalid')
        labels = row.get('labels')
        if not isinstance(labels, list) or any(not isinstance(item, dict) for item in labels):
            raise ValueError('needs-fix candidate list invalid')
        if label not in [item.get('name') for item in labels]:
            continue
        sha = row.get('headRefOid')
        if not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{40}', sha):
            candidates.append((0, row['number'], ''))
            continue
        record = records / f'{row["number"]}-{sha}.json'
        if record.is_symlink() or not record.is_file():
            candidates.append((0, row['number'], ''))
            continue
        try:
            waiting_since = record.stat().st_mtime_ns
        except OSError as exc:
            raise ValueError('needs-fix candidate record unreadable') from exc
        candidates.append((waiting_since, row['number'], sha))
    if not candidates:
        return None
    _, number, sha = min(candidates, key=lambda item: (item[0], item[1]))
    return number, sha


def neutralize(value):
    return _neutralize(value, MAX_FIELD)


def _neutralize(value, limit):
    text = ' '.join(str(value).split())
    text = text.replace('`', "'")[:limit]
    closing = re.compile(r'(?i)\b(close[sd]?|fix(e[sd])?|resolve[sd]?)\b\W*((([\w.-]+/[\w.-]+)?\s*(#|gh-)\d)|(https?://)?(www\.)?github\.com/|@)')
    text = closing.sub(lambda m: m.group(0).replace(' ', '\u200b', 1), text)
    text = re.sub(r'#(?=\d)', '#\u200b', text)
    text = re.sub(r'(?i)\b(gh)-(?=\d)', lambda m: m.group(1) + '\u200b-', text)
    text = re.sub(r'(?i)(github)\.com', lambda m: m.group(1) + '\u200b.com', text)
    text = re.sub(r'(?<![\w])@(?=[\w])', '@\u200b', text)
    return text


def _neutralize_rendered(value):
    text = _neutralize(value, len(value))
    return re.sub(r'(?m)(^|\s)(#{1,6})(?=\s)', lambda m: m.group(1) + m.group(2) + '\u200b', text)


def parse_needs_fix_record(raw, expected):
    """Validate bounded needs-fix evidence against its immutable identity."""
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_NEEDS_FIX_BYTES:
        raise ValueError('needs-fix record missing or exceeds size limit')

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate needs-fix record key')
            result[key] = value
        return result

    try:
        record = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError('malformed needs-fix record') from exc
    if not isinstance(record, dict):
        raise ValueError('needs-fix record must be an object')
    if type(record.get('schema')) is not int or record['schema'] != 1:
        raise ValueError('unknown needs-fix schema')
    if not isinstance(expected, dict):
        raise ValueError('expected identity must be an object')
    identity_keys = ('pr', 'sha', 'issue', 'repository')
    optional_keys = {'snapshot_sha256'}
    if not {'schema', 'summary', 'findings', *identity_keys}.issubset(record) or set(record) - {'schema', 'summary', 'findings', *identity_keys} - optional_keys:
        raise ValueError('unknown needs-fix record key')
    if set(expected) != set(identity_keys):
        raise ValueError('invalid expected identity')

    def valid_identity(identity):
        pr = identity.get('pr')
        issue = identity.get('issue')
        repository = identity.get('repository')
        sha = identity.get('sha')
        valid_repository = (isinstance(repository, str)
                            and re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?/[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?', repository)
                            and all(part not in ('.', '..') for part in repository.split('/')))
        return (type(pr) is int and pr > 0 and type(issue) is int and issue > 0
                and valid_repository
                and isinstance(sha, str) and re.fullmatch(r'[0-9a-f]{40}', sha))

    actual = {key: record.get(key) for key in identity_keys}
    if not valid_identity(expected):
        raise ValueError('invalid expected identity')
    if not valid_identity(actual):
        raise ValueError('invalid needs-fix identity')
    for key in identity_keys:
        if actual[key] != expected[key]:
            raise ValueError('needs-fix identity mismatch: ' + key)
    summary = record.get('summary')
    findings = record.get('findings')
    if (not isinstance(summary, str) or len(summary.encode('utf-8')) > MAX_NEEDS_FIX_TEXT_BYTES
            or not isinstance(findings, list) or len(findings) > MAX_ITEMS
            or any(not isinstance(item, str) or len(item.encode('utf-8')) > MAX_NEEDS_FIX_TEXT_BYTES
                   for item in findings)):
        raise ValueError('invalid needs-fix evidence')
    result = {'schema': 1, **actual, 'summary': summary, 'findings': findings}
    digest = record.get('snapshot_sha256')
    if digest is not None:
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('invalid needs-fix snapshot digest')
        result['snapshot_sha256'] = digest
    result['rendered'] = render_needs_fix_evidence(summary, findings)
    return result


def validate_needs_fix_pr(metadata, expected):
    """Validate GitHub PR identity and lifecycle fields for needs-fix intake."""
    if not isinstance(metadata, dict) or not isinstance(expected, dict):
        raise ValueError('invalid pull request metadata')
    issue = metadata.get('issue')
    owner = metadata.get('head_owner')
    repo = metadata.get('head_repository')
    branch = metadata.get('branch')
    sha = metadata.get('sha')
    if (metadata.get('state') != 'OPEN' or type(metadata.get('pr')) is not int
            or metadata['pr'] != expected.get('pr') or type(issue) is not int
            or issue != expected.get('issue') or metadata.get('base') != 'main'
            or metadata.get('repository') != expected.get('repository')
            or repo != expected.get('repository') or not isinstance(owner, str)
            or owner.casefold() != expected.get('repository', '/').split('/')[0].casefold()
            or not isinstance(branch, str)
            or not re.fullmatch(r'pilot/issue-' + str(issue) + r'-[0-9]{8}T[0-9]{6}Z', branch)
            or not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{40}', sha)
            or sha != expected.get('sha')):
        raise ValueError('needs-fix pull request identity or state mismatch')
    return metadata


def validate_snapshot_digest(record, snapshot_bytes):
    """Bind a needs-fix record to the immutable issue snapshot bytes."""
    import hashlib
    if not isinstance(record, dict) or not isinstance(snapshot_bytes, bytes):
        raise ValueError('invalid needs-fix snapshot')
    digest = record.get('snapshot_sha256')
    if not isinstance(digest, str) or hashlib.sha256(snapshot_bytes).hexdigest() != digest:
        raise ValueError('needs-fix snapshot digest mismatch')
    return digest


def append_intake_event(path, pr, issue, sha, record_bytes, timestamp=None):
    """Append one durable intake event per PR/head/record identity."""
    import datetime
    import hashlib
    import json
    from pathlib import Path
    target = Path(path)
    identity = hashlib.sha256(record_bytes).hexdigest()
    if target.exists():
        for line in target.read_text(encoding='utf-8').splitlines():
            try:
                event = json.loads(line)
            except (json.JSONDecodeError, RecursionError) as exc:
                raise ValueError('malformed fixrounds event log') from exc
            if (isinstance(event, dict) and event.get('kind') == 'intake'
                    and event.get('pr') == pr and event.get('head') == sha
                    and event.get('record_sha256') == identity):
                return False
    row = {'kind': 'intake', 'timestamp': timestamp or datetime.datetime.now(
        datetime.timezone.utc).isoformat(), 'pr': pr, 'issue': issue,
        'head': sha, 'record_sha256': identity}
    with target.open('a', encoding='utf-8') as out:
        out.write(json.dumps(row, separators=(',', ':')) + '\n')
        out.flush()
        import os
        os.fsync(out.fileno())
    return True


def parse_fix_count(raw):
    """Parse a durable one-round counter; absence is supplied as empty bytes."""
    if not isinstance(raw, bytes) or raw not in (b'', b'0', b'0\n', b'1', b'1\n'):
        raise ValueError('invalid fixcount')
    return int(raw.strip() or b'0')


def parse_fix_rounds(raw):
    """Validate durable round events and return the number of consumed rounds."""
    if not isinstance(raw, bytes):
        raise ValueError('malformed fixrounds event log')
    attempts = 0
    if not raw:
        return attempts
    try:
        lines = raw.decode('utf-8').splitlines()
        for line in lines:
            event = json.loads(line)
            if not isinstance(event, dict) or event.get('kind') not in ('intake', 'attempt', 'completed'):
                raise ValueError('invalid fixrounds event')
            if type(event.get('pr')) is not int or event['pr'] <= 0:
                raise ValueError('invalid fixrounds PR')
            if event['kind'] == 'intake':
                if (set(event) != {'kind', 'timestamp', 'pr', 'issue', 'head', 'record_sha256'}
                        or type(event.get('issue')) is not int or event['issue'] <= 0
                        or not isinstance(event.get('head'), str)
                        or not re.fullmatch(r'[0-9a-f]{40}', event['head'])
                        or not isinstance(event.get('record_sha256'), str)
                        or not re.fullmatch(r'[0-9a-f]{64}', event['record_sha256'])
                        or not isinstance(event.get('timestamp'), str)):
                    raise ValueError('invalid fixrounds intake event')
            elif event['kind'] == 'attempt':
                if set(event) != {'kind', 'timestamp', 'pr', 'issue', 'head', 'count'}:
                    raise ValueError('invalid fixrounds attempt event')
                if (type(event.get('issue')) is not int or event['issue'] <= 0
                        or type(event.get('count')) is not int or event['count'] != 1
                        or not isinstance(event.get('head'), str)
                        or not re.fullmatch(r'[0-9a-f]{40}', event['head'])
                        or not isinstance(event.get('timestamp'), str)):
                    raise ValueError('invalid fixrounds repair event')
                attempts += 1
            else:
                if set(event) != {'kind', 'timestamp', 'pr', 'issue', 'head', 'commit', 'count'}:
                    raise ValueError('invalid fixrounds completed event')
                if (type(event.get('issue')) is not int or event['issue'] <= 0
                        or type(event.get('count')) is not int or event['count'] != 1
                        or not isinstance(event.get('head'), str)
                        or not re.fullmatch(r'[0-9a-f]{40}', event['head'])
                        or not isinstance(event.get('commit'), str)
                        or not re.fullmatch(r'[0-9a-f]{40}', event['commit'])
                        or not isinstance(event.get('timestamp'), str)):
                    raise ValueError('invalid fixrounds completed event')
                attempts = max(attempts, 1)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError('malformed fixrounds event log') from exc
    return attempts


def repair_event(kind, pr, issue, head, commit=None, timestamp=None):
    """Construct a deterministic, bounded repair event without performing I/O."""
    import datetime
    if kind not in ('attempt', 'completed') or type(pr) is not int or pr <= 0:
        raise ValueError('invalid repair event identity')
    if type(issue) is not int or issue <= 0 or not isinstance(head, str) or not re.fullmatch(r'[0-9a-f]{40}', head):
        raise ValueError('invalid repair event identity')
    row = {'kind': kind, 'timestamp': timestamp or datetime.datetime.now(
        datetime.timezone.utc).isoformat(), 'pr': pr, 'issue': issue, 'head': head, 'count': 1}
    if kind == 'completed':
        if not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{40}', commit):
            raise ValueError('invalid completed commit')
        row['commit'] = commit
    return row


def render_needs_fix_evidence(summary, findings):
    """Render untrusted evidence as neutralized quoted text for prompts/comments."""
    lines = ['## Needs-fix evidence', 'Summary:', '```text', _neutralize_rendered(summary), '```']
    for finding in findings:
        lines.extend(['Finding:', '```text', _neutralize_rendered(finding), '```'])
    return '\n'.join(lines)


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
    if 'library_admission' not in value:
        raise ValueError('plan library admission missing')
    admission = validate_admission(value['library_admission'])
    files = value.get('files')
    tests = value.get('tests')
    if not isinstance(files, list) or not files or len(files) > MAX_ITEMS:
        raise ValueError('files must be a nonempty list of at most 50 paths')
    if not isinstance(tests, list) or not tests or len(tests) > MAX_ITEMS:
        raise ValueError('tests must be a nonempty list of at most 50 items')
    clean_files = []
    for path in files:
        if (not isinstance(path, str) or not path or path.startswith('/') or '\\' in path
                or re.match(r'^[A-Za-z]:', path)):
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
              'reuse': neutralize(value['reuse']), 'tests': [neutralize(x) for x in tests],
              'library_admission': admission}
    rendered = render(result)
    if len(rendered) > MAX_RENDERED:
        raise ValueError('normalized plan exceeds 4000 characters')
    return result


def render(plan):
    return ('Files: ' + ', '.join(plan['files']) + '\nApproach: ' + plan['approach'] +
            '\nReuse: ' + plan['reuse'] + '\nTests: ' + '; '.join(plan['tests']))


def validate_admission(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ITEMS:
        raise ValueError('plan library admission malformed')
    result = []
    for row in rows:
        if (not isinstance(row, str) or len(row) > 300
                or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in row)
                or '`' in row):
            raise ValueError('plan library admission malformed')
        clean = _neutralize(row, 300)
        fields = [part.strip() for part in clean.split('|')]
        if len(fields) == 2 and fields[0] == 'none' and fields[1]:
            if len(rows) != 1:
                raise ValueError('plan library admission malformed')
        elif len(fields) == 5 and fields[0] == 'exception' and all(fields):
            pass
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
    return result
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
    rows = plan.get('library_admission', []) if isinstance(plan, dict) else []
    if action in ('prompt', 'body', 'label'):
        rows = validate_admission(rows)
    marker = any(x.startswith('exception |') for x in rows)
    if action == 'prompt':
        print('\n## Frozen LIBRARY_ADMISSION\n' + '\n'.join(rows))
        print('\nUse CPython 3.12.16 stdlib or an admitted library. Missing packages require DEPENDENCY_REQUEST.')
        if marker:
            print('Exceptions require non-author approval before merge.')
    elif action == 'body':
        body = source.read_text(encoding='utf-8')
        plan = json.loads(Path(argv[4]).read_text(encoding='utf-8'))
        rows = validate_admission(plan['library_admission'])
        if '## LIBRARY_ADMISSION' in body:
            existing = _admission_rows(body)
            if existing != rows:
                raise ValueError('PR library admission missing')
        section = _render_admission_section(rows)
        if marker:
            section += '\nLIBRARY_ADMISSION_REVIEW: REQUIRED\n'
        if len(section) > 10000:
            raise ValueError('plan library admission malformed')
        if not all(row in section for row in rows):
            raise ValueError('PR library admission missing')
        print(body + section)
    elif action == 'label':
        if marker:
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
            if found != plan.get('library_admission'):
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
        if len(argv) > 2 and argv[1] == 'admission':
            return admission_action(argv)
        issue, raw, output = map(Path, argv[1:4])
        plan = normalize(read_plan(raw), allowed_paths(issue.read_text(encoding='utf-8')))
        output.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        message = str(exc)
        if message.startswith('plan library not admitted\nDEPENDENCY_REQUEST: '):
            print('plan library not admitted', file=sys.stderr)
            request = message.split('\n', 1)[1].split(': ', 1)[1]
            bounded = _neutralize(request, 120).encode('utf-8')[:450].decode('utf-8', 'ignore')
            print('DEPENDENCY_REQUEST: ' + bounded, file=sys.stderr)
        else:
            print(neutralize(message)[:500], file=sys.stderr)
        return 1
    return 0

if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
