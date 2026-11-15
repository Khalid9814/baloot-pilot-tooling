"""Durable creation identity; callers hold the central claim mutex for writes."""
import hashlib
import json
import math
from pathlib import Path
import re
from .records import digest, read

REPO = 'Khalid9814/baloot-platform'
FIELDS = {'task_code', 'task_generation', 'packet_sha256', 'host', 'pid', 'boot', 'created',
          'repo', 'branch', 'head', 'base', 'title', 'body', 'labels'}


def request(value):
    if not isinstance(value, dict) or set(value) != FIELDS:
        raise ValueError('exact fresh creation request fields required')
    row = dict(value)
    if len(json.dumps(row).encode())>256*1024:raise ValueError('bounded creation request required')
    if (row['repo'] != REPO or not isinstance(row['task_code'], str) or
            not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,127}', row['task_code']) or
            not isinstance(row['task_generation'],str) or not re.fullmatch('[0-9a-f]{32}', row['task_generation']) or
            not isinstance(row['packet_sha256'],str) or not re.fullmatch('[0-9a-f]{64}', row['packet_sha256']) or
            not isinstance(row['head'],str) or not re.fullmatch('[0-9a-f]{40}', row['head'])):
        raise ValueError('invalid creation repository/task/generation/head')
    for key in ('branch', 'base'):
        name = row[key]
        if (not isinstance(name, str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._/-]{0,199}', name) or
                any(part in name for part in ('..', '//', '@{')) or name.endswith(('/', '.', '.lock'))):
            raise ValueError('invalid explicit creation branch/base')
    if (row['host'] not in ('khalidWorks', 'sknana') or type(row['pid']) is not int or row['pid'] <= 0 or
            not isinstance(row['boot'], str) or not 1 <= len(row['boot'].encode()) <= 256 or
            type(row['created']) not in (int, float) or not math.isfinite(row['created']) or row['created'] <= 0):
        raise ValueError('exact task process identity required')
    for key, limit in (('title', 1024), ('body', 256 * 1024)):
        if not isinstance(row[key], str) or not row[key].strip() or '\0' in row[key] or len(row[key].encode()) > limit:
            raise ValueError('bounded nonempty creation title/body required')
    if '\n' in row['title'] or '\r' in row['title']:
        raise ValueError('creation title must have one line')
    labels = row['labels']
    if (not isinstance(labels, list) or not 2 <= len(labels) <= 10 or
            any(not isinstance(x, str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9:._/-]{0,63}', x) for x in labels) or len(set(labels)) != len(labels) or
            not {'autopilot', 'autopilot:preparing'} <= set(labels)):
        raise ValueError('explicit bounded pilot labels required')
    return row


def directory(state, name, *, create=False):
    path = Path(state) / name
    if path.is_symlink(): raise ValueError('symlink creation custody directory')
    if create:
        path.mkdir(exist_ok=True)
        import os
        parent=os.open(Path(state),os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(parent)
        finally:os.close(parent)
    if not path.is_dir(): raise ValueError('creation custody directory unavailable')
    return path


def lease(state, req, *, pr=None):
    path = directory(state, 'task-leases') / (req['task_code'] + '.json')
    row = json.loads(read(path, 1024 * 1024) or b'null')
    if not isinstance(row, dict): raise ValueError('actual current task custody required')
    identity = row.get('identity', {})
    if not isinstance(identity,dict):raise ValueError('actual task process identity missing')
    expected = dict(pid=req['pid'], boot=req['boot'], created=req['created'])
    if (row.get('task_code') != req['task_code'] or row.get('generation') != req['task_generation'] or
            row.get('host') != req['host'] or row.get('branch') != req['branch'] or
            any(identity.get(k) != v for k, v in expected.items()) or
            not isinstance(row.get('packet'), str) or
            hashlib.sha256(row['packet'].encode()).hexdigest() != req['packet_sha256']):
        raise ValueError('creation task lease/generation/packet/holder changed')
    bound = row.get('phase') == 'bound' and pr is not None and row.get('pr') == pr
    if not bound and (row.get('phase') not in ('reserved', 'branching', 'recovery-required') or row.get('pr') is not None):
        raise ValueError('task custody is not admitted for fresh creation')
    if req['host']=='khalidWorks':
        import psutil
        try:
            current=psutil.Process(req['pid']).create_time()
            boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        except (OSError,psutil.Error) as error:
            raise ValueError('current task process identity unavailable') from error
        if current!=req['created'] or boot!=req['boot']:
            raise ValueError('current task process identity changed')
    return dict(task_code=row['task_code'], generation=row['generation'], host=row['host'],
                identity=expected, packet_sha256=req['packet_sha256'], branch=row['branch'], run=row.get('run'))


def path(state, req, *, create=False):
    return directory(state, 'pr-creations', create=create) / (req['task_code'] + '-' + req['task_generation'] + '.json')


def load(path):
    raw = read(path)
    return None if raw is None else json.loads(raw)


def save(path, row):
    from pr_lifecycle import save as atomic
    if len(json.dumps(row).encode()) > 4 * 1024 * 1024: raise ValueError('creation record exceeds byte limit')
    atomic(path, row, durable=True)


def validate(row, req):
    if (not isinstance(row, dict) or row.get('schema') != 'repair-creation/v1' or
            row.get('request') != req or row.get('request_sha256') != digest(req) or
            row.get('phase') not in ('sending', 'created', 'verified', 'completed')):
        raise ValueError('creation intent identity differs; preserve custody')
    return row


def history(state, pr):
    state = Path(state)
    names = [f'fixcount-{pr}', f'pr-lifecycle-{pr}.json', f'nochange-count-{pr}',
             f'nochange-real-{pr}', f'nochange-sig-{pr}', f'owner-continue-{pr}',
             f'owner-continue-ask-{pr}', f'writer-verification/{pr}', f'evidence-{pr}.md', f'evidence-{pr}.md.identity.json']
    names += [p.name for p in state.glob(f'ESCALATE-{pr}*')
              if re.fullmatch('ESCALATE-'+str(pr)+r'(?:[.-].*)?',p.name)]
    names += [p.name for pattern in (f'owner-continue-ask-{pr}-*',f'.owner-*-{pr}.json',f'.owner-*-{pr}-*')
              for p in state.glob(pattern)]
    names += [f'.claim-install-{pr}.json']
    for name in names:
        item = state / name
        if '/' in name and item.parent.is_symlink():raise ValueError('symlink repair history directory')
        if item.exists() or item.is_symlink():
            raise ValueError('existing PR repair history requires reviewed adoption')


def initialize(state, pr, row, claim):
    """Only after actual create + exact GET + exact acquired PR claim."""
    from .records import repair_protocol
    actual = repair_protocol(state, pr, claim)
    if read(Path(state) / f'claimlock-{pr}' / 'purpose', 128) != b'repair\n':
        raise ValueError('fresh creation requires the actual repair claim')
    req=row['request']
    if actual['host']!=req['host'] or actual['identity']!=dict(pid=req['pid'],boot=req['boot'],created=req['created']):
        raise ValueError('actual PR claim process differs from original task custody')
    history(state, pr)
    receipt = row['creation_receipt']
    request = dict(inventory={f'fixcount-{pr}': None, f'pr-lifecycle-{pr}.json': None},
                   baseline=0, reason='Actual fresh PR creation with exact provider receipt', token=receipt[:32])
    adoption = dict(request=request, lease=actual, creation_receipt=receipt,
                    creation_source=dict(task_code=row['request']['task_code'],
                                         task_generation=row['request']['task_generation']),
                    legacy_anchor=dict(incident='', checkpoint=0, spent=0))
    value = dict(epoch=0, count=0, signature='', regate='', stopped=False, grant='',
                 rounds=dict(schema='repair-rounds/v1', baseline=0, adoption=adoption, attempts=[], credits=[]))
    save(Path(state) / f'pr-lifecycle-{pr}.json', value)
    return value
