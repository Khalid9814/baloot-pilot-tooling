"""Identified diagnostic JOURNAL snapshots; never scope/Owner authority."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import sys
import time
import uuid

MAX_SOURCE = 16 * 1024 * 1024
READ_SECONDS = 3
VIEW_BYTES = 8192


def encoded(row):
    return json.dumps(row, sort_keys=True, separators=(',', ':')).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def observation(row):
    return dict(device=row.st_dev, inode=row.st_ino, uid=row.st_uid, mode=row.st_mode,
                bytes=row.st_size, mtime_ns=row.st_mtime_ns, ctime_ns=row.st_ctime_ns)


def directory(path):
    """Open a physical directory chain, including protection against races."""
    path = Path(os.path.abspath(path));fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd);fd = child
        return fd
    except BaseException:
        os.close(fd);raise


def read_regular(path, limit=MAX_SOURCE):
    parent = directory(path.parent)
    try:
        fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
        with os.fdopen(fd, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > limit:raise ValueError('unsafe journal artifact')
            raw = stream.read(limit+1);after = os.fstat(stream.fileno())
            current = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            if (len(raw) != before.st_size or observation(before) != observation(after) or
                    observation(after) != observation(current)):raise ValueError('journal artifact changed')
            return raw
    finally:os.close(parent)


@contextmanager
def read_budget():
    # A dedicated CLI owns its timer. Do not silently replace a caller's alarm.
    if signal.getitimer(signal.ITIMER_REAL)[0]:raise ValueError('journal reader timer already in use')
    def expired(*_):raise TimeoutError('journal source read deadline')
    previous = signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, READ_SECONDS)
    try:yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0);signal.signal(signal.SIGALRM, previous)


def source_capture(state, stage):
    result = dict(status='unavailable', reason='unreadable', logical_source=str(state/'JOURNAL.md'),
                  actual_source=None, observed=None, full=False, artifact=None, artifact_sha256=None,
                  artifact_bytes=0, captured_at_ns=time.time_ns())
    parent = None;source = None;partial = stage/'JOURNAL.partial'
    try:
        # Existing v2 runtime aliases may select the code-owned state root.
        # Pin that actual object once; never follow the JOURNAL leaf itself.
        actual = state.resolve(strict=True);parent = directory(actual)
        root = os.fstat(parent);result['actual_source'] = str(actual/'JOURNAL.md')
        info = os.stat('JOURNAL.md', dir_fd=parent, follow_symlinks=False)
        result['observed'] = observation(info)
        if not stat.S_ISREG(info.st_mode):result['reason'] = 'nonregular';return result
        if info.st_size > MAX_SOURCE:result['reason'] = 'size_limit';return result
        fd = os.open('JOURNAL.md', os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
        source = os.fdopen(fd, 'rb', buffering=0)
        if observation(os.fstat(fd)) != observation(info):raise ValueError('changed')
        with partial.open('xb') as out, read_budget():
            remaining = info.st_size
            while remaining:
                raw = source.read(min(65536, remaining))
                if not raw:raise ValueError('changed')
                out.write(raw);remaining -= len(raw)
            if source.read(1):raise ValueError('changed')
            if (observation(os.fstat(fd)) != observation(info) or
                    observation(os.stat('JOURNAL.md', dir_fd=parent, follow_symlinks=False)) != observation(info) or
                    (state.stat().st_dev, state.stat().st_ino) != (root.st_dev, root.st_ino)):
                raise ValueError('changed')
            out.flush();os.fsync(out.fileno())
        source.close();source = None
        partial.rename(stage/'JOURNAL.raw');result.update(full=True, artifact='JOURNAL.raw')
        raw = read_regular(stage/'JOURNAL.raw')
        try:text = raw.decode('utf-8')
        except UnicodeError:result['reason'] = 'invalid_encoding'
        else:result.update(status='available' if text.strip('\ufeff \t\r\n') else 'empty', reason=None)
    except FileNotFoundError:
        result.update(status='unavailable' if result['observed'] else 'missing',
                      reason='changed' if result['observed'] else 'missing')
    except TimeoutError:result['reason'] = 'time_limit'
    except (OSError, ValueError) as error:
        result['reason'] = 'changed' if isinstance(error, ValueError) else 'unreadable'
    finally:
        if source is not None:source.close()
        if parent is not None:os.close(parent)
        artifact = stage/result['artifact'] if result['artifact'] else partial
        if artifact.exists():
            raw = read_regular(artifact)
            result.update(artifact=artifact.name, artifact_sha256=digest(raw), artifact_bytes=len(raw))
    return result


def view(record, raw):
    available = record['status'] == 'available'
    known = record['full'] and record['status'] in ('available', 'empty')
    lines = raw.decode('utf-8').splitlines() if known else []
    total = len(lines) if known else None
    pr = record['pr'];matches = []
    if pr is not None:
        pattern = re.compile(r'(?<![\w])#'+str(pr)+r'(?![\w])|https://github\.com/Khalid9814/baloot-platform/pull/'+str(pr)+r'(?=$|[/?#\s)])')
        matches = [i for i,line in enumerate(lines) if pattern.search(line)]
    selected = sorted(set(matches[-20:] + list(range(max(0, len(lines)-(10 if pr else 30)), len(lines))))) if available else []
    body = [];included = [];remaining = VIEW_BYTES-1024;clipped = False
    for index in selected:
        text = re.sub(r'\[([^]]*)\]\([^)]*\)', r'\1', lines[index])
        item = ('L'+str(index+1)+': '+text+'\n').encode()
        if len(item) > remaining:
            marker = b' [excerpt; see full raw line]\n'
            if remaining <= len(marker):break
            item = item[:remaining-len(marker)].decode('utf-8', errors='ignore').encode()+marker;clipped = True
        body.append(item);included.append(index+1);remaining -= len(item)
    pointer = '../supervisor-journal/'+record['capture']+'/'+record['artifact'] if record['artifact'] else '(none)'
    header = ('# Supervisor journal context\nStatus: '+record['status']+'; reason: '+str(record['reason'])+'\n'
              'Source: declared baloot-state/JOURNAL.md; captured snapshot, NOT complete history.\n'
              'Capture: '+record['capture']+'; captured_at_ns: '+str(record['captured_at_ns'])+'\n'
              'Artifact: '+pointer+'; full: '+str(record['full'])+'\n'
              'SHA256: '+str(record['artifact_sha256'])+'; bytes: '+str(record['artifact_bytes'])+'\n'
              'PR: '+(str(pr) if pr else '(none; recent global context)')+'; total lines: '+str(total)+
              '; exact PR matches: '+str(len(matches) if known else None)+'; shown: '+str(len(included))+'\n'
              'Diagnostic history only; grants no scope/Owner authority. Missing/empty/unavailable means no usable history; '
              'never infer an incident resolved or history complete. Full original bytes remain at the identified artifact.\n\n').encode()
    if len(header) > 1024:raise ValueError('journal context header exceeds reserved budget')
    return header+b''.join(body), dict(total_lines=total, matched=len(matches) if known else None, selected=included,
                                    omitted=total-len(included) if known else None, clipped=clipped, complete_history=False)


def run_paths(work):
    work = Path(os.path.abspath(work));fd = directory(work)
    try:
        if os.fstat(fd).st_uid != os.getuid():raise ValueError('unowned journal run')
    finally:os.close(fd)
    for path in (work/'repo', work/'repo/.autopilot'):
        fd = directory(path);os.close(fd)
    return work


def durable(path, raw):
    with path.open('xb') as out:out.write(raw);out.flush();os.fsync(out.fileno())
    path.chmod(0o400)


def capture(state, work, pr=None):
    work = run_paths(work);base = work/'supervisor-journal';base.mkdir(exist_ok=True)
    fd = directory(base);os.close(fd)
    identity = uuid.uuid4().hex;stage = base/('.'+identity);stage.mkdir(mode=0o700)
    record = dict(schema=1, capture=identity, pr=pr, **source_capture(Path(state), stage))
    raw = read_regular(stage/record['artifact']) if record['artifact'] else b''
    context, selection = view(record, raw);record.update(selection=selection, view_sha256=digest(context))
    durable(stage/'context.md', context);manifest = encoded(record);durable(stage/'capture.json', manifest)
    for path in stage.iterdir():path.chmod(0o400)
    stage.chmod(0o500);stage.rename(base/identity)
    # No stale view may be silently replaced, even if it came from another run.
    durable(work/'repo/.autopilot/supervisor-journal.md', context)
    return identity+':'+digest(manifest)


def render(work, token):
    work = run_paths(work)
    if not re.fullmatch('[0-9a-f]{32}:[0-9a-f]{64}', token):raise ValueError('invalid journal capture token')
    identity, expected = token.split(':');base = work/'supervisor-journal'/identity
    manifest = read_regular(base/'capture.json')
    if digest(manifest) != expected:raise ValueError('journal manifest tampered')
    record = json.loads(manifest)
    if record['schema'] != 1 or record['capture'] != identity:raise ValueError('journal capture binding differs')
    name = record['artifact']
    if name not in (None, 'JOURNAL.raw', 'JOURNAL.partial'):raise ValueError('unsafe journal artifact name')
    raw = read_regular(base/name) if name else b''
    if name and (digest(raw) != record['artifact_sha256'] or len(raw) != record['artifact_bytes']):
        raise ValueError('journal raw artifact tampered')
    context, selection = view(record, raw)
    if (record['selection'] != selection or digest(context) != record['view_sha256'] or
            read_regular(base/'context.md', VIEW_BYTES) != context or
            read_regular(work/'repo/.autopilot/supervisor-journal.md', VIEW_BYTES) != context):
        raise ValueError('journal view tampered')
    return context


def main():
    parser = argparse.ArgumentParser(description=__doc__);commands = parser.add_subparsers(dest='command', required=True)
    create = commands.add_parser('capture');create.add_argument('state');create.add_argument('work');create.add_argument('pr', nargs='?', default='')
    read = commands.add_parser('render');read.add_argument('work');read.add_argument('token')
    args = parser.parse_args()
    try:
        if args.command == 'capture':
            if args.pr and not re.fullmatch('[1-9][0-9]*', args.pr):raise ValueError('invalid selected journal PR')
            print(capture(args.state, args.work, int(args.pr) if args.pr else None))
        else:sys.stdout.buffer.write(render(args.work, args.token))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        print('journal context refused: '+str(error), file=sys.stderr);return 1


if __name__ == '__main__':sys.exit(main())
