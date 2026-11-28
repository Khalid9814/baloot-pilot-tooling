# LIBRARY_ADMISSION: Trusted validator loading | importlib.util | spec_from_file_location, module_from_spec |
#   Python 3.12 Library Reference, importlib.util, checked 2026-11-27 | sup/engine/direct_round_gate.py
# LIBRARY_ADMISSION: Candidate Python source inspection | ast |
#   parse, walk, Call, Attribute, Name, ImportFrom, Constant, keyword, literal_eval |
#   Python 3.12 Library Reference, ast, checked 2026-11-27 | sup/engine/direct_round_gate.py
# LIBRARY_ADMISSION: Candidate shell token inspection | shlex | split |
#   Python 3.12 Library Reference, shlex, checked 2026-11-27 | sup/engine/direct_round_gate.py
# LIBRARY_ADMISSION: Shell API token boundary match | re | escape, search |
#   Python 3.12 Library Reference, re, checked 2026-11-27 | sup/engine/direct_round_gate.py
# LIBRARY_ADMISSION: Admission row normalization |
#   repo:sup/engine/tooling_admission.py#normalize_admission_row | normalize_admission_row |
#   source receipt origin/main 4f9a318a, checked 2026-11-27 | sup/engine/direct_round_gate.py
# LIBRARY_ADMISSION: Admission field splitting |
#   repo:sup/engine/tooling_admission.py#split_admission_fields | split_admission_fields |
#   source receipt origin/main 4f9a318a, checked 2026-11-27 | sup/engine/direct_round_gate.py
# LIBRARY_ADMISSION: Named paths | pathlib | Path, Path.with_name |
#   Python 3.12 Library Reference, pathlib, checked 2026-11-27 | sup/engine/direct_round_gate.py
# LIBRARY_ADMISSION: Python source comment and API-field tokenization | tokenize |
#   generate_tokens, COMMENT, NAME, NUMBER, OP, STRING |
#   Python 3.12 Library Reference, tokenize, checked 2026-11-27 | sup/engine/direct_round_gate.py
# LIBRARY_ADMISSION: Python source text stream | io | StringIO |
#   Python 3.12 Library Reference, io, checked 2026-11-27 | sup/engine/direct_round_gate.py
# LIBRARY_ADMISSION: Hardened Git process runner | repo:sup/engine/library_gate.py#_git | _git |
#   source receipt origin/main 4f9a318a, checked 2026-11-27 | sup/engine/direct_round_gate.py

import ast
import argparse
import importlib.util
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import tokenize
from pathlib import Path


# Owner decision 59 waives only these two unchanged legacy rows; remove when
# their comments are corrected. Do not extend without a new owner decision.
LEGACY_PROSE_ROWS = {
    ('sup/add-lesson.sh', 'fixed CLI and lock | Bash@5 | positional checks, flock fd 9 | '
     'Bash Reference positional parameters/conditional (2026-11-24) | sup/add-lesson.sh'),
    ('sup/cmdlink/sync-payload.sh', 'periodic recovery dispatch | Python@3.12 stdlib | '
     'pathlib.Path, flock via helper | Python 3.12 pathlib/fcntl (2026-11-24) | '
     'sup/cmdlink/sync-payload.sh'),
}


def _trusted_helpers():
    path = Path(__file__).with_name('tooling_admission.py')
    spec = importlib.util.spec_from_file_location('direct_round_admission', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, module._load_library_gate()


def _api_requirements(api):
    tokens = list(tokenize.generate_tokens(io.StringIO(api).readline))
    meaningful = [token for token in tokens if token.type not in
                  (tokenize.ENCODING, tokenize.ENDMARKER, tokenize.NL, tokenize.NEWLINE)]
    depth = 0
    required = []
    for index, token in enumerate(meaningful):
        if token.type == tokenize.OP and token.string == '(':
            depth += 1
            continue
        if token.type == tokenize.OP and token.string == ')':
            depth -= 1
            continue
        if depth or token.type != tokenize.NAME:
            continue
        previous = meaningful[index - 1] if index else None
        following = meaningful[index + 1] if index + 1 < len(meaningful) else None
        if following and following.string == '.':
            continue
        called = following is not None and following.string == '('
        attribute = previous is not None and previous.string == '.'
        whole_item = (previous is None or previous.string in (',', ';')) and (
            following is None or following.string in (',', ';'))
        if called or attribute or whole_item:
            required.append((token.string, called))
    return required


def _python_names(tree):
    names = set()
    calls = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)):
            name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr
            calls.setdefault(name, []).append(node)
        if isinstance(node, (ast.Name, ast.Attribute)):
            names.add(node.id if isinstance(node, ast.Name) else node.attr)
        elif isinstance(node, ast.keyword):
            if node.arg:
                names.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update(alias.name.rsplit('.', 1)[-1] for alias in node.names)
            names.update(alias.asname for alias in node.names if alias.asname)
    return names, calls


def _literal_assertions(api):
    tokens = list(tokenize.generate_tokens(io.StringIO(api).readline))
    assertions = []
    for index, token in enumerate(tokens[:-1]):
        if token.type != tokenize.NAME or tokens[index + 1].string != '(':
            continue
        depth = 1
        for cursor, current in enumerate(tokens[index + 2:], index + 2):
            if current.type == tokenize.OP and current.string == '(':
                depth += 1
            elif current.type == tokenize.OP and current.string == ')':
                depth -= 1
                if depth == 0:
                    break
            elif (depth == 1 and current.type == tokenize.NAME and cursor + 3 < len(tokens)
                  and tokens[cursor + 1].string == '=' and
                  (tokens[cursor + 2].type in (tokenize.NUMBER, tokenize.STRING) or
                   (tokens[cursor + 2].type == tokenize.NAME and
                    tokens[cursor + 2].string in ('None', 'True', 'False'))) and
                  tokens[cursor + 3].type == tokenize.OP and
                  tokens[cursor + 3].string in (',', ')')):
                literal_token = tokens[cursor + 2]
                try:
                    value = ast.literal_eval(literal_token.string)
                except (ValueError, SyntaxError):
                    continue
                assertions.append((token.string, current.string, value))
    return assertions


def _python_truth(source, api):
    tree = ast.parse(source)
    names, calls = _python_names(tree)
    for name, called in _api_requirements(api):
        if name not in (calls if called else names):
            return name
    for name, keyword, expected in _literal_assertions(api):
        matched = False
        for call in calls.get(name, []):
            for actual in call.keywords:
                if actual.arg != keyword:
                    continue
                if not isinstance(actual.value, ast.Constant):
                    continue
                try:
                    value = ast.literal_eval(actual.value)
                except (ValueError, TypeError, SyntaxError):
                    continue
                if type(value) is type(expected) and value == expected:
                    matched = True
        if not matched:
            return f'API keyword literal not found: {name}({keyword}={expected!r})'


def _shell_truth(source, api):
    requirements = _shell_requirements(api)
    lines = []
    for line in source.splitlines():
        try:
            lines.append(' '.join(shlex.split(line, comments=True)))
        except ValueError:
            continue
    for name, _called in requirements:
        pattern = r'(?<![A-Za-z0-9_])' + re.escape(name) + r'(?![A-Za-z0-9_])'
        if not any(re.search(pattern, line) for line in lines):
            return name


def _shell_items(api):
    # Split API items at depth 0 only, so call arguments keep their commas.
    items = []
    start = 0
    depth = 0
    for token in tokenize.generate_tokens(io.StringIO(api).readline):
        if token.type != tokenize.OP:
            continue
        if token.string in ('(', '[', '{'):
            depth += 1
        elif token.string in (')', ']', '}'):
            depth -= 1
        elif token.string in (',', ';') and depth == 0:
            items.append(api[start:token.start[1]].strip())
            start = token.end[1]
    items.append(api[start:].strip())
    return items


def _shell_requirements(api):
    requirements = []
    for item in _shell_items(api):
        if len(item.split()) > 1 and '/' not in item:
            requirements.append((' '.join(item.split()), False))
        else:
            requirements.extend(_api_requirements(item))
    return requirements


def _comment_rows(source, path, admission):
    comment_lines = {}
    if path.endswith('.sh'):
        for line_number, line in enumerate(source.splitlines(), 1):
            if line.lstrip().startswith('#'):
                comment_lines[line_number] = line.lstrip()
    else:
        ast.parse(source)
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT and token.line.lstrip().startswith('#'):
                comment_lines[token.start[0]] = token.string
    rows = []
    lines = source.splitlines()
    for line_number, comment in comment_lines.items():
        if 'LIBRARY_ADMISSION:' not in comment:
            continue
        parts = [comment.split('LIBRARY_ADMISSION:', 1)[1].strip()]
        cursor = line_number
        while cursor < len(lines):
            next_line = lines[cursor]
            if not next_line.lstrip().startswith('#'):
                break
            text = next_line.lstrip()[1:].strip()
            if 'LIBRARY_ADMISSION:' in text:
                break
            parts.append(text)
            cursor += 1
        row = admission.normalize_admission_row(' '.join(parts))
        rows.append((row, path))
    return rows


def _row_refusal(root, tree, row, calling_file, admission, git):
    fields = admission.split_admission_fields(row)
    if (len(fields) == 2 and fields[0].strip().lower() == 'none'
            and fields[1].strip() == 'no generic logic is added'):
        return None
    if len(fields) < 3:
        return f'DEPENDENCY_REQUEST: malformed library admission comment row in {calling_file}'
    api = fields[2]
    api_for_checks = api.replace('\\|', '|')
    if fields[0].strip().lower() == 'exception':
        return None
    try:
        requirements = (_shell_requirements(api_for_checks) if calling_file.endswith('.sh')
                        else _api_requirements(api_for_checks))
    except (IndentationError, SyntaxError, tokenize.TokenError):
        return f'DEPENDENCY_REQUEST: library admission API cannot be tokenized: {row}'
    if not calling_file.endswith(('.py', '.sh')):
        return f'DEPENDENCY_REQUEST: unsupported calling file language: {calling_file}'
    try:
        source = git._git(root, 'show', f'{tree}:{calling_file}').decode('utf-8')
    except ValueError:
        return f'DEPENDENCY_REQUEST: calling file missing from candidate tree: {calling_file}'
    except UnicodeDecodeError:
        return f'DEPENDENCY_REQUEST: calling file cannot be parsed: {calling_file}'
    if not requirements:
        return None
    checker = _python_truth if calling_file.endswith('.py') else _shell_truth
    try:
        missing = checker(source, api_for_checks)
    except (SyntaxError, IndentationError):
        return f'DEPENDENCY_REQUEST: calling file cannot be parsed: {calling_file}'
    if missing:
        prefix = f'DEPENDENCY_REQUEST: untrue library admission row: {row} | '
        if missing.startswith('API keyword literal not found: '):
            detail = missing.removeprefix('API keyword literal not found: ')
            return prefix + f'API keyword literal not found in {calling_file}: {detail}'
        return prefix + f'API not found in {calling_file}: {missing}'


def check_admission_truth(root, candidate_tree, body_rows=()):
    admission, git = _trusted_helpers()
    refusals = []
    comment_rows = []
    for path in sorted(git._tree_paths(root, candidate_tree)):
        if not path.endswith(('.py', '.sh')):
            continue
        try:
            raw = git._git(root, 'show', f'{candidate_tree}:{path}')
            source = raw.decode('utf-8')
            comment_rows.extend(_comment_rows(source, path, admission))
        except (ValueError, UnicodeDecodeError, SyntaxError, IndentationError):
            refusals.append(
                f'DEPENDENCY_REQUEST: calling file cannot be parsed: {path}')
    queued_rows = [(row, None) for row in body_rows] + comment_rows
    legacy_skipped = set()
    for row, comment_path in queued_rows:
        normalized = admission.normalize_admission_row(row)
        legacy_key = (comment_path, normalized)
        if (comment_path is not None and legacy_key in LEGACY_PROSE_ROWS
                and comment_path not in legacy_skipped):
            legacy_skipped.add(comment_path)
            continue
        fields = admission.split_admission_fields(normalized)
        calling_file = comment_path or (fields[4] if len(fields) > 4 else '')
        refusal = _row_refusal(root, candidate_tree, normalized, calling_file,
                               admission, git)
        if refusal:
            refusals.append(refusal)
    return refusals


def _parser():
    parser = _DirectRoundParser(prog='tooling_admission.py direct-round')
    parser.add_argument('--checkout', required=True)
    parser.add_argument('--pr', required=True, type=int)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--base', required=True)
    parser.add_argument('--head', required=True)
    parser.add_argument('--issue-body-file')
    parser.add_argument('--pr-body-file')
    return parser


class _DirectRoundParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError('DEPENDENCY_REQUEST: missing or invalid direct-round arguments')


def _gh(argv, checkout, env, refusal):
    result = subprocess.run(argv, cwd=checkout, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, check=False)
    if result.returncode:
        raise ValueError(refusal)
    return result.stdout


def _commit(git, checkout, value, refusal):
    try:
        git._git(checkout, 'cat-file', '-e', value + '^{commit}')
        return git._git(checkout, 'rev-parse', '--verify', value + '^{commit}').decode().strip()
    except (ValueError, UnicodeDecodeError) as error:
        raise ValueError(refusal) from error


def action(argv):
    try:
        return _run_action(argv)
    except (OSError, ValueError) as error:
        message = str(error)
        if not message.startswith('DEPENDENCY_REQUEST:'):
            message = 'DEPENDENCY_REQUEST: direct-round setup failed'
        print(message, file=sys.stderr)
        return 1


def _run_action(argv):
    if sys.version_info[:2] != (3, 12):
        raise ValueError('DEPENDENCY_REQUEST: Python 3.12 required')
    args = _parser().parse_args(argv)
    if args.pr <= 0:
        raise ValueError('DEPENDENCY_REQUEST: PR number must be positive')
    if (args.issue_body_file is None) != (args.pr_body_file is None):
        raise ValueError('DEPENDENCY_REQUEST: body file flags must be supplied together')
    admission, git = _trusted_helpers()
    checkout = str(Path(args.checkout))
    env = os.environ.copy()
    env['PILOT_REQUIRE_REQUIRED_LIBRARIES'] = '1'
    try:
        os.environ['PILOT_REQUIRE_REQUIRED_LIBRARIES'] = '1'
        base = _commit(git, checkout, args.base,
                       'DEPENDENCY_REQUEST: trusted base is not a commit')
        head = _commit(git, checkout, args.head,
                       'DEPENDENCY_REQUEST: pushed head is not a commit')
        if args.issue_body_file:
            issue_body = Path(args.issue_body_file).read_text(encoding='utf-8')
            pr_body = Path(args.pr_body_file).read_text(encoding='utf-8')
        else:
            pr_raw = _gh(['gh', 'pr', 'view', str(args.pr), '-R', args.repo,
                          '--json', 'body,closingIssuesReferences'], checkout, env,
                         'DEPENDENCY_REQUEST: cannot read PR body')
            try:
                pr_data = json.loads(pr_raw)
                refs = pr_data['closingIssuesReferences']
                if not isinstance(refs, list) or len(refs) != 1:
                    raise RuntimeError('DEPENDENCY_REQUEST: expected exactly one linked issue')
                issue_number = refs[0]['number']
                pr_body = pr_data['body']
                if pr_body is None:
                    pr_body = ''
                if not isinstance(pr_body, str):
                    raise ValueError
                if not isinstance(issue_number, int) or issue_number <= 0:
                    raise ValueError
            except RuntimeError as error:
                raise ValueError(str(error)) from error
            except (ValueError, TypeError, KeyError, json.JSONDecodeError) as error:
                raise ValueError('DEPENDENCY_REQUEST: malformed GitHub JSON') from error
            issue_raw = _gh(['gh', 'issue', 'view', str(issue_number), '-R', args.repo,
                             '--json', 'body'], checkout, env,
                            'DEPENDENCY_REQUEST: cannot read issue body')
            try:
                issue_body = json.loads(issue_raw)['body'] or ''
                if not isinstance(issue_body, str) or not isinstance(pr_body, str):
                    raise ValueError
            except (ValueError, TypeError, KeyError, json.JSONDecodeError) as error:
                raise ValueError('DEPENDENCY_REQUEST: malformed GitHub JSON') from error
        tree = git._git(checkout, 'rev-parse', head + '^{tree}').decode().strip()
        failures = []
        with tempfile.TemporaryDirectory() as temporary:
            issue_path = Path(temporary) / 'issue.md'
            plan_path = Path(temporary) / 'plan.json'
            paths_path = Path(temporary) / 'changed-paths'
            issue_path.write_text(issue_body, encoding='utf-8')
            rows = admission._admission_rows(pr_body)
            issue_valid = True
            try:
                git.validate_issue(issue_path)
            except ValueError as error:
                failures.append(str(error))
                issue_valid = False
            if issue_valid:
                try:
                    rows = admission._admission_rows(pr_body)
                except ValueError as error:
                    failures.append(str(error))
                else:
                    plan_path.write_text(json.dumps({'library_admission': rows}), encoding='utf-8')
                    try:
                        git.bind_plan(issue_path, plan_path)
                    except ValueError as error:
                        failures.append(str(error))
            changed = git._git(checkout, 'diff', '--name-only', '--no-renames', '-z',
                               base, head, '--')
            paths_path.write_bytes(changed)
            try:
                git.check_imports(checkout, base, tree, paths_path)
            except ValueError as error:
                failures.append(str(error))
            failures.extend(check_admission_truth(checkout, tree, rows))
        for failure in failures:
            print(failure, file=sys.stderr)
        return int(bool(failures))
    except (OSError, ValueError) as error:
        message = str(error)
        if not message.startswith('DEPENDENCY_REQUEST:'):
            message = 'DEPENDENCY_REQUEST: direct-round setup failed'
        print(message, file=sys.stderr)
        return 1
