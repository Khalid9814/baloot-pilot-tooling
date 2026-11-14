"""Timestamped supervisor dispositions and later task evidence."""
from __future__ import annotations

import getpass
import re
from pathlib import Path

from common import ClosedError, atomic_json, load_json, lock, safe, stamp
from tracker import comment_refs


def canonical(identifier):
    return re.sub(r'^(?:result|scope|decision|silent|owner|feed)-', '', identifier)


def read_dispositions(directory):
    records = load_json(Path(directory) / 'dispositions.json', {})
    if not isinstance(records, dict):
        raise ClosedError('invalid dispositions.json: expected ID mapping')
    for identifier, record in records.items():
        try:
            if not isinstance(record, dict) or not all(record.get(key) for key in ('at', 'by', 'note')):
                raise ValueError()
            stamp(record['at'])
        except (ValueError, TypeError, AttributeError) as exc:
            raise ClosedError(f'invalid disposition record: {safe(identifier)}') from exc
    return records


def record_disposition(directory, identifier, note):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]*', identifier) or not note.strip():
        raise ClosedError('disposition requires a task/action ID and a nonempty note')
    directory = Path(directory)
    with lock(directory / 'dispositions.lock', blocking=True):
        records = read_dispositions(directory)
        at = stamp().isoformat(timespec='microseconds').replace('+00:00', 'Z')
        records[canonical(identifier)] = dict(at=at, by=getpass.getuser(), note=safe(note))
        atomic_json(directory / 'dispositions.json', records)


def recorded(records, identifier, after=0):
    for key in (identifier, canonical(identifier)):
        record = records.get(key)
        if record and stamp(record['at']).timestamp() >= stamp(after).timestamp():
            return True
    return False


def task_evidence(root):
    """Only actual task packets and delivery artifacts can supersede a task."""
    evidence, continuations = {}, {}
    for path in root.glob('*.md'):
        if path.name.endswith(('-result.md', '-last.md')):
            if path.stat().st_size:
                name = re.sub(r'-(?:result|last)$', '', path.stem)
                evidence[name] = max(evidence.get(name, 0), path.stat().st_mtime)
            continue
        with path.open(errors='replace') as file:
            text = file.read(3000)
        if not re.search(r'(?m)^TASK\s', text):
            continue
        evidence[path.stem] = max(evidence.get(path.stem, 0), path.stat().st_mtime)
        previous = re.search(r'(?i)continuation of\s+`?([a-z0-9-]+)', text)
        if previous:
            continuations[previous[1]] = max(continuations.get(previous[1], 0), path.stat().st_mtime)
    return evidence, continuations


def successor(task, candidate, evidence):
    if candidate == task:
        return False
    if re.fullmatch(re.escape(task) + r'(?:[a-z]|-split(?:[2-9][0-9]*)?)', candidate):
        return True
    if not task[-1].isdigit() and re.fullmatch(re.escape(task) + r'[2-9][0-9]*', candidate):
        return True
    revision = re.fullmatch(r'(.+)([a-z])', task)
    if revision and (revision[1][-1].isdigit() or revision[1] in evidence):
        return bool(re.fullmatch(re.escape(revision[1]) + '[' + chr(ord(revision[2]) + 1) + '-z]', candidate)) if revision[2] != 'z' else False
    return False


def dispositioned(task, path, records, evidence, continuations, comments, owner):
    modified = path.stat().st_mtime
    if recorded(records, task, modified) or continuations.get(task, 0) > modified:
        return True
    if any(at > modified and successor(task, name, evidence) for name, at in evidence.items()):
        return True
    text = path.read_text(errors='replace')
    request = text.splitlines()[0] if text else ''
    cited = comment_refs(request)
    for comment in comments:
        body = comment.get('body') or ''
        heading = re.sub(r'^[\s*#]+', '', body)
        if comment.get('user', {}).get('login') != owner or stamp(comment['created_at']).timestamp() <= modified:
            continue
        if not re.match(r'(?i)(?:Supervisor (?:decisions?|dispositions?)|OWNER DECISIONS?|Claude agreement|Claude (?:supervisor )?decisions?)\b', heading):
            continue
        references = set(re.findall(r'(?:issuecomment-|\bc)(\d+)\b', body))
        named = re.search(r'(?<![\w-])' + re.escape(task) + r'(?![\w-])', body)
        if (cited and cited.intersection(references)) or named:
            return True
    return False


def starts(root):
    result = {}
    path = root / 'feeder.log'
    if path.exists():
        with path.open('rb') as file:
            file.seek(max(0, path.stat().st_size - 524288))
            text = file.read().decode(errors='replace')
        for line in text.splitlines():
            match = re.match(r'(\S+Z) ([a-z0-9-]+) started (\d+)', line)
            if match:
                result[match[2]] = (stamp(match[1]), int(match[3]))
    return result


def delivered(config, task, started):
    root = Path(config['paths']['tasks'])
    artifacts = [root / f'{task}-{suffix}.md' for suffix in ('result', 'last')]
    artifacts += [root / name for name in config['detection'].get('result_artifacts', {}).get(task, [])]
    return any(path.exists() and path.stat().st_size and path.stat().st_mtime >= stamp(started).timestamp() for path in artifacts)
