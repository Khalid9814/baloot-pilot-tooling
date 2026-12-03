#!/usr/bin/env python3
"""Check issue specs before they are added to the pilot queue."""
import importlib.util
import json
import os
import sys
from pathlib import Path
from contextlib import contextmanager
from unittest.mock import patch


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@contextmanager
def _module_path(path):
    sys.path.insert(0, str(path))
    try:
        yield
    finally:
        sys.path.pop(0)


_HERE = Path(__file__).resolve().parent
tooling_pilot = _load('spec_preflight_tooling_pilot', _HERE / 'tooling_pilot.py')
library_gate = _load('spec_preflight_library_gate', _HERE / 'library_gate.py')
tooling_admission = _load('spec_preflight_tooling_admission', _HERE / 'tooling_admission.py')
tooling_testgate = _load('spec_preflight_tooling_testgate', _HERE / 'tooling_testgate.py')
with _module_path(_HERE.parent / 'checks'):
    size_guard = _load('spec_preflight_size_guard', _HERE.parent / 'checks' / 'size_guard.py')

# Digest-only pins have no quoted entry path for the record scan below.
_ENTRY_CERTIFICATES = {
    'baloot-autoreview-cloud.sh': ('sup/cloud_review/extraction.json',),
    'baloot.sh': ('sup/baloot/extraction.json', 'sup/baloot/closure.json',
                  'sup/baloot/current-wiring.json'),
    'sup/cmdlink-worker.sh': ('sup/cmdlink/extraction.json',),
    'prep.sh': ('sup/prep/extraction.json', 'sup/prep/closure.json',
                'sup/prep/behavior-revisions.json',
                'sup/prep/history/s1-extraction.json'),
    'sup/agreement_producer.py': ('sup/agreement_producer_parts/extraction.json',),
    'sup/health_invariants.py': ('sup/health_parts/extraction.json',),
    'sup/isolate.py': ('sup/isolate_parts/extraction.json',),
    'sup/landing.py': ('sup/landing_parts/extraction.json',),
    'sup/owner_telegram.py': ('sup/owner_telegram_parts/extraction.json',),
    'sup/plan_evidence.py': ('sup/plan_evidence_parts/extraction.json',),
    'sup/plan-next.py': ('sup/plan_next_parts/extraction.json',),
    'sup/state_generation.py': ('sup/state_generation_parts/extraction.json',
                                'sup/state_generation_parts/custody-extraction.json'),
    'watchdog.py': ('sup/watchdog_parts/extraction.json',),
}

_MANIFEST_BOOTSTRAPS = {
    'sup/prep/closure.json': 'prep.sh',
    'sup/baloot/closure.json': 'baloot.sh',
}


def _tokens(text):
    return tooling_testgate._markdown_with_raw_cell_counts().parse(text)


def _section_rows(tokens, heading):
    matches = tooling_admission._admission_headings(tokens, heading)
    if len(matches) != 1:
        raise ValueError(heading.lower().replace(' ', '-') + ' section missing or duplicated')
    index = matches[0] + 3
    while index < len(tokens) and tokens[index].type == 'blank_line':
        index += 1
    end = next((i for i in range(index, len(tokens))
                if tokens[i].type == 'heading_open' and tokens[i].tag == 'h2'), len(tokens))
    return tokens[index:end]


def _table_data(tokens, heading):
    section = _section_rows(tokens, heading)
    if sum(token.type == 'table_open' for token in section) != 1:
        raise ValueError(heading.lower().replace(' ', '-') + ' table missing')
    table = next(i for i, token in enumerate(section) if token.type == 'table_open')
    rows, _, _ = tooling_testgate._table_rows(section, table + 1)
    table_token = next(token for token in section if token.type == 'table_open')
    counts = table_token.meta.get('raw_cell_counts', [])
    if counts and any(count != counts[0] for count in counts[1:]):
        raise ValueError(heading.lower().replace(' ', '-') + ' row malformed')
    return rows


def _allowed(text):
    try:
        return tooling_pilot.allowed_paths(text), []
    except ValueError as error:
        return None, [str(error)]


def _libraries(text):
    tokens = _tokens(text)
    headings = tooling_admission._admission_headings(tokens, 'LIBRARY_ADMISSION')
    if len(headings) != 1:
        raise ValueError('LIBRARY_ADMISSION section missing or duplicated')
    receipts = []
    with patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
        section_end = next((i for i in range(headings[0] + 3, len(tokens))
                            if tokens[i].type == 'heading_open' and tokens[i].tag == 'h2'),
                           len(tokens))
        fence = next((token for token in tokens[headings[0] + 3:section_end]
                      if token.type == 'fence' and token.info.strip() == 'text'), None)
        admission_rows = []
        if fence is not None:
            rows = fence.content.rstrip('\n').split('\n')
            try:
                admission_rows = tooling_admission.validate_admission(rows)
            except ValueError as error:
                for line in rows:
                    if not line.strip():
                        continue
                    fields = tooling_admission.split_admission_fields(line)
                    if (fields and fields[0].strip().casefold() not in {'none', 'exception'}
                            and len(fields) != 5):
                        raise ValueError(
                            'DEPENDENCY_REQUEST: malformed Required libraries') from error
                admission_rows = []
        for line in admission_rows:
            fields = tooling_admission.split_admission_fields(line)
            if fields and fields[0].strip().casefold() not in {'none', 'exception'}:
                receipts.append(fields[3])
        derived = library_gate.derive_plan_rows(text, receipts)
    normalized = [tooling_admission.normalize_admission_row(line)
                  for line in admission_rows]
    if derived != normalized:
        raise ValueError('library admission rows differ from Required libraries')


def _named_tests(root, ref, path, text):
    parsed = tooling_testgate.parse_requirements(text)
    if parsed['status'] == 'no_named_test_table':
        raise ValueError('named test table missing')
    tooling_testgate.configure_git(library_gate._git, library_gate._tree_paths)
    report = tooling_testgate.check(root, ref, ref, path)
    if report.get('refusal_reason'):
        raise ValueError(report['refusal_reason'])
    missing = [item['name'] for item in report['missing'] if item['existing']]
    if missing:
        raise ValueError('existing named test not found: ' + ', '.join(missing))


def _budgets(tokens, allowed, root, ref):
    rows = _table_data(tokens, 'File budgets')
    if not rows or [cell.casefold() for cell in rows[0]] != ['file', 'current lines', 'added lines']:
        raise ValueError('file budgets table missing')
    budgets = {}
    for row in rows[1:]:
        if (len(row) != 3 or not row[0].strip()
                or not _ascii_digits(row[1]) or not _ascii_digits(row[2])):
            raise ValueError('file budgets row malformed: ' + ' | '.join(row))
        name = row[0].strip().strip('`')
        if not name or name in budgets:
            raise ValueError('file budgets row malformed: ' + ' | '.join(row))
        budgets[name] = (int(row[1]), int(row[2]))
    for name in sorted(set(budgets) - set(allowed)):
        raise ValueError('budget file not in allowed files: ' + name)
    for name in sorted(set(allowed) - set(budgets)):
        raise ValueError('allowed file missing from budget: ' + name)
    paths = library_gate._tree_paths(root, ref)
    production = tests = total = 0
    for name in allowed:
        current, added = budgets[name]
        actual = size_guard.count(library_gate._git(root, 'show', f'{ref}:{name}')) if name in paths else 0
        if current != actual:
            raise ValueError(f'budget current lines differ: {name} declared {current} actual {actual}')
        if current + added > 600:
            raise ValueError(f'budget exceeds 600 lines: {name} {current + added}')
        if name.startswith('sup/tests/'):
            tests += added
        elif name.endswith(('.py', '.sh')):
            production += added
        total += added
    if production > 400:
        raise ValueError(f'budget production added lines exceed 400: {production}')
    if tests > 800:
        raise ValueError(f'budget test added lines exceed 800: {tests}')
    if total >= 1500:
        raise ValueError(f'budget total added lines reach 1500: {total}')


def _sealed(tokens, allowed, root, ref):
    files = library_gate._tree_paths(root, ref)
    records = {name for name in files if name.endswith('extraction.json')
               or name in {'sup/prep/closure.json', 'sup/baloot/closure.json'}
               or name == 'companion/manifest.json'
               or name.startswith('sup/checks/') and name.endswith('.json')}
    frozen = {'companion/manifest.json', 'sup/tests/runtime-entry-inventory.json',
              'sup/checks/other-text-debt.json'}
    owners = {name: [] for name in allowed}
    for record in sorted(records):
        raw = library_gate._git(root, 'show', f'{ref}:{record}').decode('utf-8')
        if record == 'companion/manifest.json':
            manifest = json.loads(raw)
            if not isinstance(manifest, dict):
                raise ValueError('companion manifest root is not an object')
            members = manifest.get('files', {})
            for name in allowed:
                if name.startswith('companion/') and name[10:] in members:
                    owners[name].append(record)
            continue
        for name in allowed:
            if json.dumps(name) in raw:
                owners[name].append(record)
    for name in allowed:
        for record in _ENTRY_CERTIFICATES.get(name, ()):
            if record in files and record not in owners[name]:
                owners[name].append(record)
        bootstrap = _MANIFEST_BOOTSTRAPS.get(name)
        if bootstrap in files and bootstrap not in owners[name]:
            owners[name].append(bootstrap)
    for name in allowed:
        if name in frozen or 'sup/checks/other-text-debt.json' in owners[name]:
            raise ValueError('frozen file in allowed files: ' + name)
    headings = tooling_admission._admission_headings(tokens, 'Sealed files')
    if not headings:
        declared = []
    elif len(headings) > 1:
        raise ValueError('sealed-files section not parseable')
    else:
        declared, errors = _allowed(_section_text(tokens, 'Sealed files'))
        if errors:
            raise ValueError(errors[0].replace('allowed-files', 'sealed-files'))
    for name in allowed:
        if owners[name] and name not in declared:
            raise ValueError('sealed file not declared: ' + name)
    for name in declared:
        if name not in set(allowed):
            raise ValueError('declared sealed file not allowed: ' + name)
        if not owners[name]:
            raise ValueError('declared sealed file is not pinned: ' + name)


def _section_text(tokens, heading):
    matches = tooling_admission._admission_headings(tokens, heading)
    if not matches:
        raise ValueError(heading.lower().replace(' ', '-') + ' section missing')
    start = matches[0] + 3
    end = next((i for i in range(start, len(tokens))
                if tokens[i].type == 'heading_open' and tokens[i].tag == 'h2'), len(tokens))
    selected = tokens[start:end]
    lines = []
    in_top_level_list = False
    for token in selected:
        if token.type == 'bullet_list_open' and token.level == 0:
            in_top_level_list = True
            continue
        if token.type == 'bullet_list_close' and token.level == 0:
            in_top_level_list = False
            continue
        if token.type != 'inline' or not token.children:
            continue
        if in_top_level_list and token.level == 3:
            children = token.children
            rendered = ''.join(
                '`' + child.content + '`' if child.type == 'code_inline' else child.content
                for child in children)
            lines.append('- ' + rendered)
        elif (not in_top_level_list and len(token.children) == 1
              and token.children[0].type == 'code_inline'):
            lines.append('- `' + token.children[0].content + '`')
    return '## Allowed files\n' + '\n'.join(lines)


def _ascii_digits(value):
    return bool(value) and all('0' <= character <= '9' for character in value)


def check(path, root, ref='HEAD'):
    spec = Path(path)
    messages = []
    if not spec.is_file():
        return ['spec file is not a regular file']
    try:
        raw = spec.read_bytes()
    except OSError:
        return ['spec file is not a regular file']
    if len(raw) > 65536:
        return ['spec file exceeds 65536 bytes']
    try:
        text = raw.decode('utf-8', errors='strict')
    except UnicodeDecodeError:
        return ['spec file is not UTF-8']
    try:
        paths = library_gate._tree_paths(root, ref)
    except ValueError as error:
        return [tooling_pilot.neutralize(error)]
    allowed, errors = _allowed(text)
    messages.extend(errors)
    if errors:
        return [tooling_pilot.neutralize(item) for item in messages]
    stages = [lambda: _libraries(text), lambda: _named_tests(root, ref, path, text),
              lambda: _budgets(_tokens(text), allowed, root, ref),
              lambda: _sealed(_tokens(text), allowed, root, ref)]
    for stage in stages:
        try:
            stage()
        except ValueError as error:
            messages.append(str(error))
            break
    return [tooling_pilot.neutralize(item) for item in messages]


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if not args or len(args) > 3:
        print('spec check: usage: spec_preflight.py SPEC [ROOT [REF]]')
        return 2
    root = args[1] if len(args) > 1 else '.'
    ref = args[2] if len(args) > 2 else 'HEAD'
    try:
        messages = check(args[0], root, ref)
    except IndexError:
        print('spec check: internal error: IndexError')
        return 1
    if not messages:
        print('spec check: ok')
        return 0
    for message in messages:
        print('spec check: ' + message)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
