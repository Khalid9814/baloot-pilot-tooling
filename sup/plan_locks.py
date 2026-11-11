"""Persistent all-or-nothing plan locks. Kernel flock serializes every contender.

Lock JSON: path, slice_id, acquired (UTC), pr (null until a PR exists).
Unreadable evidence never releases a lock. Reminders are durable outbox records consumed by plan-reminders.py in watchdog;
locks remain held until the existing recovery/supersession evidence permits release.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path


class Refused(ValueError):
    pass


def utc(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace('+00:00', 'Z')


def epoch(stamp):
    d = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    if d.tzinfo is None or d.utcoffset().total_seconds() != 0:
        raise Refused('lock time is not UTC')
    return d.timestamp()


class Locks:
    def __init__(self, directory, now, open_prs, pr_state, live, decision=lambda row: False):
        self.root, self.now = Path(directory), now
        self.open = open_prs
        self.pr_state, self.live, self.decision = pr_state, live, decision
        self.log, self.blocked = [], []
        self.waiters={}

    @contextmanager
    def transaction(self):
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / '.choose.lock').open('a') as fd:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield

    def path(self, name):
        return self.root / (hashlib.sha256(name.encode()).hexdigest() + '.json')

    def records(self):
        rows = []
        for path in self.root.glob('*.json'):
            if path.is_symlink():
                raise Refused('symlinked lock: ' + str(path))
            row = json.loads(path.read_text())
            if (not isinstance(row, dict) or set(row) != {'path','slice_id','acquired','pr'} or
                    not all(isinstance(row[k], str) and row[k] for k in ('path','slice_id','acquired')) or
                    (row['pr'] is not None and (type(row['pr']) != int or row['pr'] < 1)) or
                    self.path(row['path']) != path or epoch(row['acquired']) > self.now):
                raise Refused('unparseable lock: ' + str(path))
            rows.append((path, row))
        return rows

    def recover(self):
        if any(p.get('truncated') for p in self.open):
            raise Refused('incomplete open PR files: keep all locks and escalate')
        kept = []
        for path, row in self.records():
            if row['pr'] is None:
                hits = [p for p in self.open if '('+row['slice_id']+')' in p.get('title','')]
                if len(hits) == 1:
                    row['pr'] = hits[0]['number']
                    path.write_text(json.dumps(row)+'\n')
            status = self.pr_state(row['pr']) if row['pr'] else None
            if row['pr'] and status not in ('OPEN','CLOSED','MERGED','BLOCKED','HARD_LIMIT_REACHED'):
                raise Refused('unreadable PR state: keep ' + row['path'])
            age = self.now - epoch(row['acquired'])
            release = status in ('CLOSED','MERGED')
            if not row['pr'] and age > 21600:
                release = not self.live(row['slice_id']) and not any(row['path'] in p['files'] for p in self.open)
            if status in ('BLOCKED','HARD_LIMIT_REACHED'):
                release = self.decision(row) is True
                if not release and age >= 86400:
                    self.blocked.append(row)
                    reminder = self.root / (path.stem + '.reminder')
                    if not reminder.exists() or self.now-reminder.stat().st_mtime >= 86400:
                        reminder.write_text(json.dumps(dict(holder=row, created=utc(self.now), action='publish 24h reminder on #1527 and escalate frozen slices',
                            frozen_path=row['path'],frozen_slices=[s for s in self.waiters.get(row['path'],[]) if s!=row['slice_id']]))+'\n')
                        os.utime(reminder,(self.now,self.now))
            if release:
                path.unlink()
                path.with_suffix('.reminder').unlink(missing_ok=True)
                self.log.append('released ' + row['path'] + ' held by ' + row['slice_id'] + ' (' + str(status or 'stale, no live slot or open writer') + ')')
            else:
                kept.append(row)
        return kept

    def acquire(self, sid, names):
        created = []
        with self.transaction():
            kept = self.recover()
            if any(r['path'] in names for r in kept):
                raise Refused('lock held: ' + ', '.join(r['path'] for r in kept if r['path'] in names))
            if any(p.get('truncated') or set(names) & set(p['files']) for p in self.open):
                raise Refused('open PR holds a requested lock (identity is irrelevant)')
            try:
                for name in sorted(set(names)):
                    path = self.path(name)
                    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                    created.append(path)
                    with os.fdopen(fd, 'w') as out:
                        json.dump(dict(path=name,slice_id=sid,acquired=utc(self.now),pr=None), out)
                        out.flush(); os.fsync(out.fileno())
            except BaseException:
                for path in created:
                    path.unlink()
                raise
        return created

    def bind(self, sid, pr):
        with self.transaction():
            for path, row in self.records():
                if row['slice_id'] == sid:
                    if row['pr'] not in (None, pr):
                        raise Refused('lock already bound to another PR')
                    row['pr'] = pr
                    temp = path.with_suffix('.tmp')
                    with temp.open('x') as out:
                        json.dump(row, out); out.flush(); os.fsync(out.fileno())
                    os.replace(temp, path)


def resolved_problems(plan, slice_, paths, line_counts=None, growth=None):
    known = {p for s in plan['slices'] for p in (s.get('lock_files') or [])}
    declared = set(slice_.get('lock_files') or [])
    problems = ['resolved path needs declared lock: ' + p for p in paths if p in known - declared]
    if line_counts is not None:
        for p in paths:
            count = line_counts(p)
            if count is None:
                continue  # new file, creation cap is validated by the repository gate
            extra = (growth or {}).get(p)
            if count >= 580 and (extra is None or extra > 0):
                problems.append('near-600 path needs a planned split or measured non-growth: ' + p)
            if extra is not None and count + extra > 600:
                problems.append('resolved path would cross 600: ' + p)
    return problems


def slot_live(state,sid,claims):
    import re,subprocess
    for path,text,_ in claims:
        if not re.search(r'(?<![A-Za-z0-9_-])'+re.escape(sid)+r'(?![A-Za-z0-9_-])',text):continue
        match=re.fullmatch(r'slot([1-9][0-9]*)',path.name)
        if not match:return True
        r=subprocess.run(['systemctl','--user','show','baloot-autopilot-prep@'+match[1]+'.service',
                          '--property=ActiveState','--value'],capture_output=True,text=True,timeout=20)
        status=r.stdout.strip()
        if r.returncode or status not in ('active','activating','inactive','failed','deactivating'):
            raise Refused('slot liveness unreadable: keep lock and escalate')
        if status in ('active','activating','deactivating'):return True
    return False
