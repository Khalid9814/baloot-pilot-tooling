"""Persistent all-or-nothing plan locks. Kernel flock serializes every contender.

Lock JSON: path, slice_id, acquired (UTC), pr (null until a PR exists).
Unreadable evidence never releases a lock. Reminders are durable outbox records consumed by plan-reminders.py in watchdog;
locks remain held until the existing recovery/supersession evidence permits release.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import threading
import time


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
    ACQUISITION_BUDGET = 2.0

    def __init__(self, directory, now, open_prs, pr_state, live, decision=lambda row: False,
                 acquisition_budget=ACQUISITION_BUDGET):
        self.root, self.now = Path(os.path.realpath(directory)), now
        self.open = open_prs
        self.pr_state, self.live, self.decision = pr_state, live, decision
        self.log, self.blocked = [], []
        self.waiters={}
        self._depth = 0
        self._thread_lock = threading.RLock()
        self.acquisition_budget = acquisition_budget

    @contextmanager
    def transaction(self):
        with self._thread_lock:
            if self._depth:
                yield
                return
            self.root.mkdir(parents=True, exist_ok=True)
            with (self.root / '.choose.lock').open('a') as fd:
                deadline = time.monotonic() + self.acquisition_budget
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise Refused('publication lock acquisition timed out')
                        time.sleep(min(0.05, remaining))
                self._depth = 1
                try:
                    self._replay()
                    yield
                finally:
                    self._depth = 0

    def _sync(self):
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _save(self, path, row):
        # Existing atomic JSON publication helper uses unique temporary files.
        from merge_record import save
        save(path, row)
        self._sync()

    @staticmethod
    def _check_publications(*values):
        from watchdog_parts import notification_delivery
        limit = notification_delivery.MAX_BYTES
        if any(len(json.dumps(value, sort_keys=True).encode()) > limit for value in values):
            raise Refused('lock publication exceeds shared reader limit; keep locks and reconcile')

    def _validate(self, path, row):
        if (not isinstance(row, dict) or set(row) != {'path','slice_id','acquired','pr'} or
                not all(isinstance(row[k], str) and row[k] for k in ('path','slice_id','acquired')) or
                (row['pr'] is not None and (type(row['pr']) != int or row['pr'] < 1)) or
                self.path(row['path']) != path or epoch(row['acquired']) > self.now):
            raise Refused('unparseable lock: ' + str(path))

    @staticmethod
    def _read_input(path):
        from watchdog_parts import notification_delivery
        try:
            return notification_delivery.read(path)
        except FileNotFoundError:
            raise
        except (ValueError, OSError) as exc:
            raise Refused('unsafe lock input; keep locks and reconcile') from exc

    @staticmethod
    def _parse_input(raw):
        try:
            return json.loads(raw)
        except RecursionError as exc:
            raise Refused('lock JSON nesting limit exceeded; keep locks and reconcile') from exc

    def _replay(self):
        pending = self.root / '.pending'
        try:
            journal = self._parse_input(self._read_input(pending))
        except FileNotFoundError:
            return
        if (not isinstance(journal, dict) or journal.get('version') not in (1,2) or
                set(journal) != ({'version','changes'} if journal.get('version')==1 else {'version','changes','phase'}) or
                (journal.get('version')==2 and journal.get('phase') not in ('prepared','committed')) or
                not isinstance(journal['changes'], list) or not journal['changes']):
            raise Refused('invalid lock transaction; keep locks and reconcile .pending')
        seen = set()
        for change in journal['changes']:
            if not isinstance(change, dict) or set(change) != {'before','after'}:
                raise Refused('invalid lock transaction change')
            row = change['after']
            if not isinstance(row, dict) or not isinstance(row.get('path'), str):
                raise Refused('invalid lock transaction record; keep locks and reconcile')
            path = self.path(row['path'])
            self._validate(path, row)
            if change['before'] is not None:
                self._validate(path, change['before'])
            if path in seen:
                raise Refused('ambiguous lock transaction; keep locks and reconcile')
            seen.add(path)
            try:
                current = self._parse_input(self._read_input(path))
            except FileNotFoundError:
                current = None
            if current != row and current != change['before']:
                raise Refused('lock transaction conflicts with ' + str(path) + '; keep locks and reconcile')
        # Unfinished reservations were never returned to the chooser. Roll back
        # exactly those records; only a committed reservation/binding rolls forward.
        abort = journal.get('phase')=='prepared' or (journal['version']==1 and
            all(c['before'] is None and c['after']['pr'] is None for c in journal['changes']))
        values = [c['before'] if abort else c['after'] for c in journal['changes']]
        self._check_publications(*(value for value in values if value is not None))
        for change in journal['changes']:
            path=self.path(change['after']['path'])
            value=change['before'] if abort else change['after']
            if value is None:path.unlink(missing_ok=True)
            else:self._save(path,value)
        pending.unlink()
        self._sync()

    def _commit(self, changes, reservation=False):
        if changes:
            for change in changes:
                row = change['after']
                self._validate(self.path(row['path']), row)
            if not reservation:
                journal = dict(version=1, changes=changes)
                self._check_publications(journal, *(c['after'] for c in changes))
                self._save(self.root / '.pending', journal)
                self._replay()
                return
            pending=self.root/'.pending'
            journal=dict(version=2,phase='prepared',changes=changes)
            committed=dict(journal,phase='committed')
            self._check_publications(journal, committed, *(c['after'] for c in changes))
            self._save(pending,journal)
            try:
                for change in changes:self._save(self.path(change['after']['path']),change['after'])
                self._save(pending,committed)
                pending.unlink();self._sync()
            except BaseException:
                # Retain rollback intent even if immediate recovery also fails.
                self._save(pending,journal)
                self._replay()
                raise

    def path(self, name):
        return self.root / (hashlib.sha256(name.encode()).hexdigest() + '.json')

    def records(self):
        with self.transaction():
            rows = []
            for path in self.root.glob('*.json'):
                row = self._parse_input(self._read_input(path))
                self._validate(path, row)
                rows.append((path, row))
            return rows

    def recover(self):
        with self.transaction():
            return self._recover()

    def _recover(self):
        if any(p.get('truncated') for p in self.open):
            raise Refused('incomplete open PR files: keep all locks and escalate')
        kept = []
        for path, row in self.records():
            if row['pr'] is None:
                hits = [p for p in self.open if '('+row['slice_id']+')' in p.get('title','')]
                if len(hits) == 1:
                    bound = dict(row, pr=hits[0]['number'])
                    self._commit([dict(before=row, after=bound)])
                    row = bound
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
                self._sync()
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
            changes = [dict(before=None, after=dict(path=name,slice_id=sid,acquired=utc(self.now),pr=None))
                       for name in sorted(set(names))]
            self._commit(changes, reservation=True)
            created = [self.path(change['after']['path']) for change in changes]
        return created

    def bind(self, sid, pr):
        with self.transaction():
            changes = []
            for path, row in self.records():
                if row['slice_id'] == sid:
                    if row['pr'] not in (None, pr):
                        raise Refused('lock already bound to another PR')
                    changes.append(dict(before=row, after=dict(row, pr=pr)))
            self._commit(changes)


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
            if extra is not None and count <= 600 and count + extra > 600:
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
