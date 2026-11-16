"""Fixture failure projection: types/locations/event counts, never input bytes."""
from collections import Counter
import json
from pathlib import Path
import re

MEMBERS = ('failure.json', 'worker-failure.json', 'execution.json')
EVENTS = {'dry-run','completion','installed-executable','installed-environment',
          'producer-returned','writer-returned','merge-entry','GET','process',
          'local-object-fetch','REST-main-read','scope-git-read','child-output',
          'refused-process','refused-io','refused-api','refused-output'}
IO_EVENTS = {'open','os.open','os.listdir','os.scandir','os.remove','os.rmdir',
             'os.mkdir','os.chmod','os.utime','os.rename','os.link','os.symlink',
             'os.system','os.exec','os.posix_spawn','socket.connect','socket.bind'}


def diagnostic(value):
    if not isinstance(value,dict):
        return None
    kind = value.get('type')
    if not isinstance(kind,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,99}',kind):
        return None
    frames = []
    for frame in value.get('frames',[])[:32]:
        if not isinstance(frame,dict):
            continue
        name = Path(str(frame.get('file',''))).name
        function = frame.get('function')
        line = frame.get('line')
        if (re.fullmatch(r'[A-Za-z_][A-Za-z_0-9.-]{0,99}\.py',name) and
                isinstance(function,str) and re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,99}',function) and
                type(line) is int and 0 < line < 100000):
            frames.append(dict(file=name,function=function,line=line))
    return dict(type=kind,frames=frames)


def archive(state):
    """Only closed fixture members; no copied state/tasks, raw output or paths."""
    result = []
    root = Path(state)/'.merge-probe-runs'
    for directory in sorted(root.glob('*'))[:32]:
        if directory.is_symlink() or not directory.is_dir():
            continue
        row = {}
        for name in MEMBERS:
            path = directory/name
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024*1024:
                continue
            try:
                value = json.loads(path.read_bytes())
            except (OSError,ValueError):
                continue
            if name == 'execution.json' and isinstance(value,dict):
                row['execution_status'] = value.get('status') if value.get('status') in ('completed','refused') else 'invalid'
                row['events'] = dict(Counter(event['kind'] for event in value.get('events',[])
                    if isinstance(event,dict) and event.get('kind') in EVENTS))
                value = value.get('failure')
            projected = diagnostic(value)
            if projected is not None:
                row[name] = projected
        transport = directory/'transport.jsonl'
        if not transport.is_symlink() and transport.is_file() and transport.stat().st_size <= 1024*1024:
            kinds = Counter();io_events = Counter()
            for line in transport.read_bytes().splitlines():
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(event,dict):
                    continue
                if event.get('kind') in EVENTS:
                    kinds[event['kind']] += 1
                if event.get('kind')=='refused-io' and event.get('event') in IO_EVENTS:
                    io_events[event['event']] += 1
            row['transport_events'] = dict(kinds)
            row['refused_io_events'] = dict(io_events)
        if row:
            result.append(row)
    return result
