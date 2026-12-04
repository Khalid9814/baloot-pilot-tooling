#!/usr/bin/env python3
"""SSH entry for cmdlink: rebuild landed custody before any sync operation.

The incoming command is from the authenticated supervisor/worker channel. Only
reviewed sync operations are admitted; the sender's Python payload is matched
against the pinned companion before execution. No arbitrary shell entry.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json
import math
# LIBRARY_ADMISSION: remote command tokenization | shlex | shlex.split |
# Python 3.12 shlex documentation checked 2026-11-28 | sup/sync_dispatch.py
# LIBRARY_ADMISSION: subprocess admission | subprocess | subprocess.run(argv, shell=False, check=False) |
# Python 3.12 subprocess documentation checked 2026-11-28 | sup/sync_dispatch.py
# LIBRARY_ADMISSION: exact token validation | re | re.fullmatch |
# Python 3.12 re documentation checked 2026-11-28 | sup/sync_dispatch.py
# LIBRARY_ADMISSION: exact command dispatch precedent | repo:sup/sync_dispatch.py#dispatch |
# exact-list match and subprocess.run | main cde1e50d, sup/sync_dispatch.py:263-280,
# checked 2026-11-28 | sup/sync_dispatch.py
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

# LIBRARY_ADMISSION: ingress process | subprocess |
#     subprocess.run(argv, input=..., stdout=..., stderr=..., check=False, shell=False) |
#     Python 3.12 subprocess docs checked 2026-11-27 | sup/sync_dispatch.py

MAX_RUNTIME_LOG_BYTES = 8 * 1024 * 1024
MAX_RUNTIME_JSON_BYTES = 1 * 1024 * 1024
MAX_HOST_DEPS_BYTES = 64 * 1024


def _read_host_deps(stream):
    raw = stream.read(MAX_HOST_DEPS_BYTES + 1)
    if len(raw) > MAX_HOST_DEPS_BYTES:
        raise ValueError('host dependency input exceeds byte limit')
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError as error:
        raise ValueError('invalid host dependency encoding') from error
    from health_parts.dependencies import parse_deps
    if not parse_deps({'re': re}, text):
        raise ValueError('empty host dependency input')
    return raw

EXACT_SAVE_PY = '''import argparse
import fcntl
import json
# LIBRARY_ADMISSION: shape | jsonschema@4.10.3 | Draft202012Validator.validate | docs 2026-11-26 | sync_dispatch.py
# LIBRARY_ADMISSION: argv grammar | argparse@3.12 | ArgumentParser(exit_on_error=False), add_argument(type=) |
#     Python 3.12 argparse docs checked 2026-11-25 | sup/sync_dispatch.py
# LIBRARY_ADMISSION: token grammar | re@3.12 | re.fullmatch |
#     Python 3.12 re docs checked 2026-11-25 | sup/sync_dispatch.py
# LIBRARY_ADMISSION: duplicate keys | json@3.12 | loads/object_pairs_hook |
#     Python 3.12 json docs checked 2026-11-25 | sup/sync_dispatch.py
import jsonschema
import os
from pathlib import Path
import sys
from pr_lifecycle import save
from state_generation import state_root, checked_member
from sync_result import transported, validate_central_exception

class Arguments(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)

def checked(pattern, message):
    def validate(value):
        import re
        if re.fullmatch(pattern, value):
            return value
        raise argparse.ArgumentTypeError(message)
    return validate

parser = Arguments(exit_on_error=False)
parser.add_argument('pr', type=checked(r'[1-9][0-9]*', 'invalid PR'))
parser.add_argument('revision', type=checked(r'[0-9a-f]{64}', 'invalid revision'))
parser.add_argument('generation', type=checked(r'[0-9a-f]{64}', 'invalid generation'))
try:
    args = parser.parse_args()
except argparse.ArgumentError as error:
    raise ValueError(str(error)) from error
except SystemExit as error:
    raise ValueError('invalid exact sync receipt arguments') from error
data = sys.stdin.buffer.read(1024 * 1024 + 1)
if len(data) > 1024 * 1024:
    raise ValueError('sync receipt exceeds byte limit')
def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result
row = json.loads(data.decode('utf-8'), object_pairs_hook=unique_object)
receipt_schema = {
    'type': 'object',
    'required': ['version', 'attempt', 'status', 'transport', 'converged', 'deferred_names',
                 'unresolved_prs', 'installation', 'observed_hashes', 'observed',
                 'code_generation', 'state_revision', 'pr_revisions', 'reason'],
    'properties': {
        'version': {'const': 1},
        'attempt': {'type': 'string', 'pattern': '^[0-9a-f]{32}$'},
        'status': {'enum': ['ok', 'deferred', 'expected-quarantine']},
        'transport': {'enum': ['complete']},
        'converged': {'type': 'boolean'},
        'deferred_names': {'type': 'array', 'items': {'type': 'string'}},
        'unresolved_prs': {'type': 'array', 'items': {'type': 'string'}},
        'installation': {'type': 'object'},
        'observed_hashes': {'type': 'object'},
        'observed': {'type': 'number'},
        'code_generation': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
        'state_revision': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
        'pr_revisions': {
            'type': 'object',
            'propertyNames': {'pattern': '^[1-9][0-9]*$'},
            'additionalProperties': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
        },
        'reason': {'type': 'string'},
        'expected_quarantines': {
            'type': 'object',
            'propertyNames': {'pattern': '^[1-9][0-9]*$'},
            'additionalProperties': {
                'type': 'object',
                'required': ['version', 'pr', 'basis', 'hold_sha256', 'worker_hashes', 'central_hashes'],
                'properties': {
                    'version': {'const': 1},
                    'pr': {'type': 'string', 'pattern': '^[1-9][0-9]*$'},
                    'basis': {'const': 'central-owner-hold'},
                    'hold_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
                    'worker_hashes': {
                        'type': 'object',
                        'additionalProperties': {
                            'anyOf': [
                                {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
                                {'type': 'null'},
                            ],
                        },
                    },
                    'central_hashes': {
                        'type': 'object',
                        'additionalProperties': {
                            'anyOf': [
                                {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
                                {'type': 'null'},
                            ],
                        },
                    },
                },
                'additionalProperties': False,
            },
        },
        'pr': {'anyOf': [{'type': 'string', 'pattern': '^[1-9][0-9]*$'}, {'type': 'null'}]},
        'requested_revision': {
            'anyOf': [{'type': 'string', 'pattern': '^[0-9a-f]{64}$'}, {'type': 'null'}],
        },
        'previous': {'type': 'string', 'pattern': '^(|[0-9a-f]{64})$'},
        'supersedes': {'type': 'array', 'items': {'type': 'string'}},
        'overflow_resolves': {'type': 'array', 'items': {'type': 'string'}},
        'chain_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
        'history': {
            'type': 'object',
            'required': ['version', 'rows'],
            'properties': {
                'version': {'const': 1},
                'rows': {
                    'type': 'array',
                    'items': {
                        'type': 'object',
                        'required': ['attempt', 'reason', 'previous', 'chain_sha256'],
                        'properties': {
                            'attempt': {'type': 'string'},
                            'kind': {'enum': ['legacy', 'periodic', 'pr', 'overflow']},
                            'status': {'enum': ['failed', 'deferred', 'ok', 'expected-quarantine']},
                            'reason': {'type': 'string'},
                            'pr': {
                                'anyOf': [{'type': 'string', 'pattern': '^[1-9][0-9]*$'}, {'type': 'null'}],
                            },
                            'requested_revision': {
                                'anyOf': [{'type': 'string', 'pattern': '^[0-9a-f]{64}$'}, {'type': 'null'}],
                            },
                            'supersedes': {'type': 'array', 'items': {'type': 'string'}},
                            'omitted_failures': {
                                'type': 'array',
                                'items': {
                                    'type': 'object',
                                    'required': ['attempt', 'pr', 'requested_revision'],
                                    'properties': {
                                        'attempt': {'type': 'string'},
                                        'kind': {'enum': ['legacy', 'periodic', 'pr']},
                                        'pr': {
                                            'anyOf': [
                                                {'type': 'string', 'pattern': '^[1-9][0-9]*$'},
                                                {'type': 'null'},
                                            ],
                                        },
                                        'requested_revision': {
                                            'anyOf': [
                                                {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
                                                {'type': 'null'},
                                            ],
                                        },
                                    },
                                    'additionalProperties': False,
                                },
                            },
                            'coverage_required': {'type': 'boolean'},
                            'previous': {'type': 'string', 'pattern': '^(|[0-9a-f]{64})$'},
                            'chain_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
                        },
                        'additionalProperties': False,
                    },
                },
            },
            'additionalProperties': False,
        },
    },
    'additionalProperties': False,
}
try:
    jsonschema.Draft202012Validator(receipt_schema).validate(row)
except jsonschema.ValidationError as error:
    raise ValueError('invalid sync receipt') from error
if row['code_generation'] != args.generation:
    raise ValueError('sync receipt differs from exact request')
pr_revisions = row['pr_revisions']
if pr_revisions.get(args.pr) != args.revision:
    raise ValueError('sync receipt differs from exact request')
if not transported(row, args.generation):
    raise ValueError('invalid transported sync receipt')
root = Path('/home/khalid/work')
state = state_root(os.environ.get('BALOOT_STATE', str(root / 'baloot-autopilot3/baloot-state')))
with checked_member(state, state / '.claimlock.mutex', 'state mutex').open('a') as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    if row['status'] == 'expected-quarantine':
        validate_central_exception(state, row)
    save(checked_member(state, state / 'sync-result.json', 'sync result'), row)
print('SYNC-RESULT-SAVED')
'''


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError('invalid JSON constant: ' + value)


def _validate_heartbeat(raw):
    value = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_object,
                       parse_constant=_invalid_constant)
    if not isinstance(value, dict) or set(value) != {'schema', 'complete', 'generated', 'boot', 'processes'}:
        raise ValueError('invalid heartbeat fields')
    if type(value['schema']) is not int or value['schema'] != 1 or value['complete'] is not True:
        raise ValueError('invalid heartbeat header')
    generated = value['generated']
    if type(generated) not in (int, float) or generated <= 0 or (type(generated) is float and not math.isfinite(generated)):
        raise ValueError('invalid heartbeat generation time')
    if not isinstance(value['boot'], str) or not value['boot']:
        raise ValueError('invalid heartbeat boot ID')
    processes = value['processes']
    if not isinstance(processes, dict):
        raise ValueError('invalid heartbeat processes')
    for pid, created in processes.items():
        if not pid.isascii() or not pid.isdigit() or pid.startswith('0') or not pid:
            raise ValueError('invalid heartbeat PID')
        if type(created) not in (int, float) or created <= 0 or (type(created) is float and not math.isfinite(created)):
            raise ValueError('invalid heartbeat process time')


def dispatch(command):
    words=shlex.split(command)
    pilot=Path(__file__).resolve().parents[1]
    root=Path('/home/khalid/work')
    owner_dispatch = str(root/'baloot-autopilot3/sup/sync_dispatch.py')
    if words[:3] == ['python3', owner_dispatch, 'pack-release']:
        if (len(words) != 7 or words[3] != str(root) or
                not re.fullmatch(r'[1-9][0-9]*', words[4]) or
                not re.fullmatch(r'[0-9a-f]{64}', words[5]) or
                not re.fullmatch(r'[0-9a-f]{64}', words[6])):
            raise ValueError('unreviewed remote sync payload operation')
        argv = [sys.executable, '-B', str(pilot/'sup/release_bundle/pack_release.py'),
                'pack-release', str(root), *words[4:]]
        result = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 shell=False, check=False)
        if result.returncode:
            reason = result.stderr.decode('utf-8', errors='replace').strip()
            raise ValueError(reason or 'pack-release failed with status ' + str(result.returncode))
        sys.stdout.buffer.write(result.stdout)
        return 0
    if words in (["python3", owner_dispatch, 'owner-pending-fetch'],
                 ["python3", owner_dispatch, 'owner-worker-submit'],
                 ["python3", owner_dispatch, 'owner-worker-reconcile']):
        operation = words[2]
        limit = 20 * 1024 * 1024 + 1
        reads_payload = operation in ('owner-worker-submit', 'owner-worker-reconcile')
        payload = sys.stdin.buffer.read(limit) if reads_payload else b''
        try:
            result = subprocess.run(
                [sys.executable, '-B', str(pilot/'sup/owner_worker/ingress.py'), operation],
                input=payload, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                check=False, shell=False, timeout=120)
        except subprocess.TimeoutExpired as error:
            raise ValueError('owner ingress refused') from error
        if result.returncode:
            allowed = {
                'duplicate worker response quarantined',
                'worker response is not for one pending central request',
                'worker response differs from pending central request',
                'conflicting worker response quarantined', 'worker envelope schema refused',
                'worker envelope malformed JSON', 'worker envelope exceeds byte limit',
                'worker evidence source head differs', 'worker evidence has no worker-origin row',
                'worker envelope differs from validated worker answer',
                'worker receipt reconciliation failed',
            }
            prefix = 'owner ingress refused: '
            try:
                detail = result.stderr.decode('utf-8').strip()
            except UnicodeDecodeError:
                detail = ''
            if detail.startswith(prefix) and detail[len(prefix):] in allowed:
                raise ValueError(prefix + detail[len(prefix):])
            raise ValueError('owner ingress refused')
        sys.stdout.buffer.write(result.stdout)
        return 0
    # Materialized worker rewrites this literal, as for all qualified helpers.
    if len(words)==2 and words[0]=='runtime-put' and words[1] in ('sknana-log.txt','sknana-working.json'):
        import tempfile
        directory=Path(os.environ.get('BALOOT_STATE',str(root/'baloot-autopilot3/baloot-state')))
        limit=MAX_RUNTIME_JSON_BYTES if words[1].endswith('.json') else MAX_RUNTIME_LOG_BYTES
        raw=sys.stdin.buffer.read(limit+1)
        if len(raw)>limit:raise ValueError('runtime input exceeds byte limit')
        if words[1].endswith('.json'):_validate_heartbeat(raw)
        fd,name=tempfile.mkstemp(dir=directory,prefix='.cmdlink-')
        try:
            with os.fdopen(fd,'wb') as out:out.write(raw);out.flush();os.fsync(out.fileno())
            os.replace(name,directory/words[1])
        finally:
            if os.path.exists(name):os.unlink(name)
        return 0
    if words[:2]==['python3','-c']:
        from cmdlink.source import read_cmdlink
        source=read_cmdlink(pilot/'sup/cmdlink-worker.sh')
        payloads=[source.split(name+"=$(cat <<'PY'\n",1)[1].split('\nPY\n)',1)[0]
                  for name in ('AP3_SYNC_PY','AP3_CAPACITY_PY')]
        if words[2] in payloads:
            # Direction belongs to this transport route, never submitted argv.
            state=str(root/'baloot-autopilot3/baloot-state')
            permitted=(words[2]==payloads[0] and words[3:]==['pack',str(root)] or
                       words[2]==payloads[1] and words[3:] in (['read',state,'khalidWorks'],['write',state,'sknana']))
            if not permitted:raise ValueError('unreviewed remote sync payload operation')
            sys.argv=['sync-remote',*words[3:]]
            exec(compile(words[2],'<reviewed cmdlink sync>','exec'),{'__name__':'__main__'})
            return 0
        if words[2] == EXACT_SAVE_PY:
            if len(words) != 6:
                raise ValueError('invalid exact sync receipt arguments')
            sys.argv = ['-c', *words[3:]]
            try:
                exec(compile(EXACT_SAVE_PY, '<reviewed exact sync save>', 'exec'), {'__name__': '__main__'})
            except SystemExit as error:
                raise ValueError('invalid exact sync receipt arguments') from error
            return 0
        if 'from pr_lifecycle import save;save(Path(' in words[2]:
            # Result is data on stdin; never execute the submitted save program.
            from pr_lifecycle import save
            from sync_result import transported
            row=json.load(sys.stdin)
            if not isinstance(row,dict) or row.get('status') not in ('ok','deferred','expected-quarantine','failed'):
                raise ValueError('invalid sync receipt')
            if row['status'] in ('ok','deferred','expected-quarantine'):
                from code_generation import source_generation
                if not transported(row,source_generation(root)['generation']):raise ValueError('sync receipt differs from active source')
            from state_generation import state_root,checked_member
            import fcntl
            state=state_root(os.environ.get('BALOOT_STATE',str(root/'baloot-autopilot3/baloot-state')))
            with checked_member(state,state/'.claimlock.mutex','state mutex').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                if row['status']=='expected-quarantine':
                    from sync_result import validate_central_exception
                    validate_central_exception(state,row)
                save(checked_member(state,state/'sync-result.json','sync result'),row)
            print('SYNC-RESULT-SAVED')
            return 0
        raise ValueError('unreviewed sync Python payload')
    if words and words[0]=='python3' and len(words)>2:
        path=Path(words[1]);allowed={'state_generation.py','sync_result.py','decision_inventory.py'}
        if path.name in allowed and path.parent==root/'baloot-autopilot3/sup':
            operations={'state_generation.py':{'snapshot','receive','revision','escalation-revision'},
                        'sync_result.py':{'export-exact','verify'}, 'decision_inventory.py':{'snapshot','verify'}}
            if words[2] not in operations[path.name]:
                raise ValueError('unreviewed remote sync operation: '+path.name+' '+words[2])
            return subprocess.call([sys.executable,'-B',str(pilot/'sup'/path.name),*words[2:]])
    # host-deps used to send a shell redirection outside the landed namespace.
    # Admit just its exact fixed destination and consume bytes without a shell.
    state=str(root/'baloot-autopilot3/baloot-state')
    expected=f'cat > {state}/host-deps-sknana.txt.tmp && mv {state}/host-deps-sknana.txt.tmp {state}/host-deps-sknana.txt'
    if command==expected:
        directory = Path(os.environ.get('BALOOT_STATE', state))
        temporary = directory / 'host-deps-sknana.txt.tmp'
        raw = _read_host_deps(sys.stdin.buffer)
        temporary.write_bytes(raw)
        os.replace(temporary, directory / 'host-deps-sknana.txt')
        return 0
    raise ValueError('unreviewed sync operation: '+repr(words[:2]))


if __name__=='__main__':
    from landed_entry import fence
    fence(__file__)
    try:sys.exit(dispatch(sys.argv[1]))
    except (OSError,ValueError,IndexError,RecursionError) as error:
        print('REFUSE sync: '+str(error),file=sys.stderr);sys.exit(1)
