#!/usr/bin/env python3
"""Offline install adapters and bounded Vitest commands for workflow plans.

shlex supplies shell tokenization; policy accepts only simple install commands
and pure && chains. Other shell scripts retain their original bytes.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import sys
import time

from lane_workflow import LaneError
import wt


def planned_install(worktree):
    return {'exit_code': 0, 'plan_only': True, 'log_path': 'PLAN_ONLY',
            'packages': [dict(package_dir=str(lock.parent.resolve()),
                              lockfile_sha256=wt.sha256_file(lock),
                              node_modules_present=(lock.parent/'node_modules').is_dir())
                         for _, lock in wt.lockfiles(worktree)]}


def install(worktree, log_path):
    if worktree.resolve() == Path('/home/khalid/work/baloot-platform').resolve():
        raise LaneError('refusing dependency installation in owner checkout')
    from lane_admission import require_admission
    require_admission()
    started = time.monotonic()
    receipt = planned_install(worktree)
    receipt.pop('plan_only')
    receipt.update(log_path=str(log_path), worktree=str(worktree), install_count=1)
    node, npm = wt.node_toolchain()
    hashes = [p['lockfile_sha256'] for p in receipt['packages']]
    receipt['runtime_env'] = dict(npm_config_offline='true', XDG_CACHE_HOME=str(
        Path.home()/'.cache/baloot-prisma'/wt.prisma_cache_key(hashes,node,npm,wt.platform_key())))
    # Redirect OS descriptors too: npm children must share the install log.
    with Path(log_path).open('w') as log:
        saved = [os.dup(1), os.dup(2)]
        try:
            sys.stdout.flush()
            sys.stderr.flush()
            os.dup2(log.fileno(), 1)
            os.dup2(log.fileno(), 2)
            wt.install_worktree(worktree)
        except Exception as exc:
            receipt.update(exit_code=getattr(exc, 'returncode', 2), error=str(exc))
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
            os.dup2(saved[0], 1)
            os.dup2(saved[1], 2)
            for fd in saved:
                os.close(fd)
    receipt['duration_seconds'] = round(time.monotonic()-started, 3)
    for package in receipt['packages']:
        package['node_modules_present'] = (Path(package['package_dir'])/'node_modules').is_dir()
    return receipt


def tokens(command, name):
    try:
        return shlex.split(command, comments=True)
    except ValueError as exc:
        raise LaneError(f'{name}: unparsable command: {exc}') from exc


def simple(command, name):
    # Reject operators before shlex removes quote provenance. Conservative by
    # design: install/chain forms with quoted shell operators are unsupported.
    if any(char in command for char in [';', '|', '&', '<', '>', '(', ')', '`', '#']) or '$(' in command:
        raise LaneError(f'{name}: unsupported mixed install/Vitest command')
    return tokens(command, name)


WRAPPER_SHELLS = {'bash', 'sh'}


def shell_wrapper(command, name):
    """Split one simple command that delegates to `bash|sh -c '<script>'`.

    Returns (outer_argv, script), or None when no shell -c is present. The script must be a literal
    single-quoted argument (no expansion, exact bytes) that appears once; every
    byte outside it must still pass simple(), so unquoted operators, command
    substitution and comments keep failing closed. The script itself is then
    audited line by line with the same install and Vitest policy.
    """
    lexer = shlex.shlex(command, posix=True, punctuation_chars=';&|<>()')
    lexer.whitespace_split = True
    lexer.commenters = ''
    try:
        argv = list(lexer)
    except ValueError:
        return None
    for index in range(len(argv) - 2):
        if Path(argv[index]).name in WRAPPER_SHELLS and argv[index+1] == '-c':
            script = argv[index+2]
            quoted = "'" + script + "'"
            if "'" in script or command.count(quoted) != 1:
                # A shell -c script whose exact bytes are not provable would
                # otherwise hide its commands inside one opaque token.
                raise LaneError(f'{name}: nested shell script must be one literal single-quoted argument')
            outer = simple(command.replace(quoted, 'LOCALCI_NESTED_SCRIPT', 1), name)
            if any(a == 'vitest' or a.endswith('/vitest/vitest.mjs') or Path(a).name in {'npm', 'npx', 'pnpm', 'yarn'}
                   for a in outer):
                raise LaneError(f'{name}: unsupported package manager or Vitest outside nested shell script')
            return outer, script
    return None


def npm_command(argv, cwd, name):
    """Resolve --prefix in either documented npm option position."""
    args = list(argv[1:])
    directory = cwd
    if '--prefix' in args:
        index = args.index('--prefix')
        if index+1 >= len(args) or args.count('--prefix') != 1:
            raise LaneError(f'{name}: ambiguous npm --prefix')
        directory = (cwd/args[index+1]).resolve()
        del args[index:index+2]
    if any(a.startswith('--prefix=') for a in args):
        raise LaneError(f'{name}: unrecognised npm --prefix form')
    return args, directory


def install_adapter(command, cwd, name, receipt):
    argv = simple(command, name)
    if not argv or argv[0] != 'npm':
        raise LaneError(f'{name}: unsupported install command')
    args, directory = npm_command(argv, cwd, name)
    if not args or args[0] not in {'ci', 'install', 'i'} or any(not a.startswith('--') for a in args[1:]):
        raise LaneError(f'{name}: unrecognised npm install form')
    if not receipt or receipt.get('exit_code') != 0:
        raise LaneError(f'{name}: no successful lane install receipt')
    evidence = next((p for p in receipt['packages'] if Path(p['package_dir']) == directory), None)
    if not evidence or not (directory/'package-lock.json').is_file():
        raise LaneError(f'{name}: install directory was not covered by wt.lockfiles(): {directory}')
    if evidence['lockfile_sha256'] != wt.sha256_file(directory/'package-lock.json'):
        raise LaneError(f'{name}: installed lockfile changed')
    if not receipt.get('plan_only') and not (directory/'node_modules').is_dir():
        raise LaneError(f'{name}: installed node_modules missing')
    return dict(local_adapter='dependencies installed once in actual lane worktree before namespace entry',
                install_evidence={**evidence, 'install_log_path': receipt['log_path']})


def has_install(command, name):
    """Conservative policy classification over shlex argv, including options.

    This is not a package-manager option parser: unsupported managers fail
    closed unless an explicit non-install operation is proven. Scanning every
    manager token also catches wrappers and operators; exact adaptation still
    requires a simple npm command at argv[0].
    """
    if not re.search(r'\b(?:npm|npx|pnpm|yarn)\b', command):
        return False
    lexer = shlex.shlex(command, posix=True, punctuation_chars=';&|<>()')
    lexer.whitespace_split = True
    try:
        argv = list(lexer)
    except ValueError as exc:
        raise LaneError(f'{name}: unparsable command: {exc}') from exc
    install_words = {'ci', 'install', 'i', 'add', 'clean-install', 'ic',
                     'install-clean', 'isntall', 'instal'}
    for index, token in enumerate(argv):
        # A `bash|sh -c` script is one token here; audit its commands too.
        if index >= 2 and argv[index-1] == '-c' and Path(argv[index-2]).name in WRAPPER_SHELLS:
            if has_install(token, name):
                return True
            continue
        manager = Path(token).name
        if manager not in {'npm', 'npx', 'pnpm', 'yarn'}:
            continue
        rest = []
        for arg in argv[index+1:]:
            if arg in {';', '&&', '||', '|', '&', '>', '<', '(', ')'}:
                break
            rest.append(arg)
        if any(arg in install_words for arg in rest):
            return True
        if manager in {'pnpm', 'yarn'}:
            # Unknown/options-only argv can mean the implicit install command.
            raise LaneError(f'{name}: unsupported package manager {manager}')
        if manager == 'npm':
            args, _ = npm_command([token, *rest], Path('.'), name)
            if not args or args[0] not in {'run', 'run-script', 'test', '--version', '-v'}:
                raise LaneError(f'{name}: unrecognised npm command')
    return False


RELEVANT = re.compile(r'\b(?:npm|npx)\s|\bvitest(?:/vitest\.mjs)?\s+run\b')
ASSIGNMENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*=')


def strip_env_prefix(args, name):
    """Remove an `env [-u NAME|--unset=NAME]... [NAME=value]...` launcher."""
    if not args or Path(args[0]).name != 'env':
        return args
    index = 1
    while index < len(args):
        arg = args[index]
        if arg == '-u':
            if index+1 >= len(args) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', args[index+1]):
                raise LaneError(f'{name}: ambiguous env -u')
            index += 2
        elif arg.startswith('--unset=') or ASSIGNMENT.match(arg):
            index += 1
        elif arg.startswith('-'):
            raise LaneError(f'{name}: unsupported env option {arg}')
        else:
            break
    return args[index:]


def nested_script(command, script, cwd, name):
    """Apply the install and Vitest policy to a literal `bash -c` script.

    The working directory inside the script is not provable (it may cd or
    run in another root), so npm forms there fail closed via cwd=None.
    Rewrites append ' --maxWorkers=2', which contains no single quote, so the
    re-quoted script keeps its exact bytes otherwise.
    """
    if has_install(script, name):
        raise LaneError(f'{name}: install inside nested shell script is unsupported')
    rewritten, states, changed = [], [], False
    for line in logical_lines(script):
        if RELEVANT.search(line) and not line.lstrip().startswith(('#', 'node -e ', 'TESTED=', 'GENAT=')):
            after, state = cap_command(line, None, name)
            if state:
                states.append(state)
            changed = changed or after != line
            rewritten.append(after)
        else:
            rewritten.append(line)
    if not states:
        return command, None
    if not changed:
        return command, 'nested shell script: ' + '; '.join(states)
    new_script = '\n'.join(rewritten)
    if script.endswith('\n'):
        new_script += '\n'
    after = command.replace("'" + script + "'", "'" + new_script + "'", 1)
    return after, 'nested shell script: ' + '; '.join(states)


def cap_command(command, cwd, name):
    wrapped = shell_wrapper(command, name)
    if wrapped:
        return nested_script(command, wrapped[1], cwd, name)
    argv = simple(command, name)
    offset = 0
    while offset < len(argv) and ASSIGNMENT.match(argv[offset]):
        offset += 1
    args = strip_env_prefix(argv[offset:], name)
    script_args = []
    is_script = False
    if args and args[0] == 'npm':
        if cwd is None:
            raise LaneError(f'{name}: cannot prove npm working directory inside nested shell script')
        npm_args, directory = npm_command(args, cwd, name)
        if npm_args[:1] == ['test']:
            script, extra = 'test', npm_args[1:]
        elif len(npm_args) > 1 and npm_args[0] in {'run', 'run-script'}:
            script, extra = npm_args[1], npm_args[2:]
        else:
            return command, None
        try:
            package = json.loads((directory/'package.json').read_text())
            body = package['scripts'][script]
        except (OSError, ValueError, KeyError) as exc:
            raise LaneError(f'{name}: cannot prove npm script {script!r}') from exc
        # Hooks can introduce extra test runners; unsupported hooks fail closed.
        bodies = [body, *(package['scripts'].get(prefix+script, '') for prefix in ['pre', 'post'])]
        if not any(re.search(r'\bvitest\b', b) for b in bodies):
            return command, None
        if any(package['scripts'].get(prefix+script) for prefix in ['pre', 'post']):
            raise LaneError(f'{name}: npm script has unsupported hooks')
        script_args = simple(body, name)
        if script_args[:2] == ['vitest', 'run']:
            pass
        elif script_args[:3] == ['npx', 'vitest', 'run']:
            pass
        elif len(script_args) >= 3 and script_args[0] == 'node' and script_args[1].endswith('/vitest/vitest.mjs') and script_args[2] == 'run':
            pass
        else:
            raise LaneError(f'{name}: npm script is not a single vitest run')
        if extra and extra[0] != '--':
            raise LaneError(f'{name}: ambiguous npm script arguments')
        is_script = True
    elif args[:3] == ['npx', 'vitest', 'run']:
        pass
    elif len(args) >= 3 and args[0] == 'node' and args[1].endswith('/vitest/vitest.mjs') and args[2] == 'run':
        pass
    else:
        if any(a == 'vitest' or a.endswith('/vitest/vitest.mjs') for a in args):
            raise LaneError(f'{name}: unsupported Vitest invocation')
        return command, None
    all_args = [*args, *script_args]
    for index, arg in enumerate(all_args):
        if arg == '--maxWorkers':
            if index+1 == len(all_args) or not all_args[index+1].isdigit() or int(all_args[index+1]) < 1:
                raise LaneError(f'{name}: invalid --maxWorkers')
            return command, 'existing --maxWorkers'
        if arg.startswith('--maxWorkers='):
            if not arg.split('=', 1)[1].isdigit() or int(arg.split('=', 1)[1]) < 1:
                raise LaneError(f'{name}: invalid --maxWorkers')
            return command, 'existing --maxWorkers'
        if arg == '--no-file-parallelism':
            return command, 'existing --no-file-parallelism'
    separator = ' --' if is_script and '--' not in args else ''
    return command + separator + ' --maxWorkers=2', 'appended --maxWorkers=2'


def logical_lines(command):
    """Keep multiline quoted shell data intact; shlex validates quote balance."""
    pending = ''
    for line in command.replace('\\\n', ' ').splitlines():
        pending += ('\n' if pending else '') + line
        try:
            shlex.split(pending, comments=True)
        except ValueError as exc:
            if 'No closing quotation' in str(exc):
                continue
            raise
        yield pending
        pending = ''
    if pending:
        yield pending  # relevant malformed commands fail in cap_command


def adapt_step(item, receipt):
    name, command = item['name'], item.get('run', '')
    from lane_runtime import _validate_condition
    _validate_condition(item.get('condition'))
    if item.get('shell') not in {None, 'bash', 'sh', 'bash -e {0}'}:
        raise LaneError(f'{name}: unsupported workflow shell {item["shell"]!r}')
    if item.get('local_adapter') or item.get('uses') or item.get('lane_cleanup'):
        return [item]
    cwd = Path(item['cwd'])
    normalized = command.replace('\\\n', ' ')
    # Only a whole run string that is a pure chain is decomposed.
    if '&&' in normalized and (has_install(normalized, name) or RELEVANT.search(normalized)):
        if '\n' in normalized or any(x in normalized for x in ['||', ';', '|', '<', '>', '(', ')', '`', '$(']):
            raise LaneError(f'{name}: unsupported mixed install/Vitest command')
        lexer = shlex.shlex(normalized, posix=True, punctuation_chars='&')
        lexer.whitespace_split = True
        try:
            parts = list(lexer)
        except ValueError as exc:
            raise LaneError(f'{name}: unparsable chain: {exc}') from exc
        if any(p != '&&' and '&' in p for p in parts):
            raise LaneError(f'{name}: unsupported chain operator')
        # Preserve shell expansion/quoting in each original segment.
        segments = normalized.split('&&')
        if len(segments)-1 != parts.count('&&') or any(not s.strip() for s in segments):
            raise LaneError(f'{name}: ambiguous chain')
        rows = []
        for index, segment in enumerate(segments):
            argv = simple(segment.strip(), name)
            if not argv or ASSIGNMENT.match(argv[0]) or argv[0] in {'cd', 'export', 'unset', 'set', 'eval', 'exec', 'source', '.', 'if', 'for', 'while', 'until', 'case', 'return', 'exit', 'break', 'continue', 'read', 'pushd', 'popd', 'umask', 'trap', 'wait', 'declare', 'local', 'readonly', 'shift', 'getopts'}:
                raise LaneError(f'{name}: unsupported chain-local shell semantics')
            row = {**item, 'run': segment.strip(), 'chain_id': item['original_step'],
                   'chain_index': index, 'chain_last': index == len(segments)-1}
            rows.extend(adapt_step(row, receipt))
        return rows
    if has_install(normalized, name):
        return [{**item, **install_adapter(normalized, cwd, name, receipt)}]
    rewritten, states, changes = [], [], []
    for line in logical_lines(command):
        if RELEVANT.search(line) and not line.lstrip().startswith(('#', 'node -e ', 'TESTED=', 'GENAT=')):
            after, state = cap_command(line, cwd, name)
            if state:
                states.append(state)
            if after != line:
                changes.append(dict(before=line, after=after))
            rewritten.append(after)
        else:
            rewritten.append(line)
    row = {**item, 'run': '\n'.join(rewritten)}
    if states:
        row['vitest_policy'] = states
    if changes:
        row['command_rewrites'] = [dict(before=command, after=row['run'])]
    return [row]


def validate_plan(steps):
    """Audit the final executable rows independently of adaptation success."""
    for row in steps:
        command, name = row.get('run', ''), row['name']
        if has_install(command, name):
            if not row.get('local_adapter') or not row.get('install_evidence'):
                raise LaneError(f'{name}: residual bare install in final plan')
        for line in logical_lines(command):
            if RELEVANT.search(line) and not line.lstrip().startswith(('#', 'node -e ', 'TESTED=', 'GENAT=')):
                after, state = cap_command(line, Path(row['cwd']), name)
                if after != line:
                    raise LaneError(f'{name}: residual uncapped Vitest in final plan')


def selected_lanes(worktree, base, forced):
    from lane_workflow import discover_lanes, _diff_base, select_lanes
    lanes = discover_lanes(worktree)
    unknown = set(forced)-{lane.lane_id for lane in lanes}
    if unknown:
        raise LaneError(f'unknown --lane values: {sorted(unknown)}')
    _, merge_base, changed = _diff_base(worktree, base)
    selected = lanes if merge_base is None else select_lanes(lanes, changed)[0]
    ids = {lane.lane_id for lane in selected} | set(forced)
    return [lane for lane in lanes if lane.lane_id in ids]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('worktree', type=Path)
    parser.add_argument('--plan-only', action='store_true', required=True)
    parser.add_argument('--base', default='origin/main')
    parser.add_argument('--lane', action='append', default=[])
    args = parser.parse_args(argv)
    from lane_execute import _workflow_steps
    try:
        receipt = planned_install(args.worktree.resolve())
        for lane in selected_lanes(args.worktree.resolve(), args.base, args.lane):
            steps = _workflow_steps(lane, args.worktree.resolve(), receipt)
            validate_plan(steps)
            print(json.dumps(dict(lane=lane.lane_id, steps=[dict(name=s['name'], command=s.get('run', ''),
                adapter=s.get('local_adapter'), maxWorkers=s.get('vitest_policy', [])) for s in steps])))
        return 0
    except (LaneError, OSError, ValueError, wt.ToolError) as exc:
        print(f'lane_install_policy: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
