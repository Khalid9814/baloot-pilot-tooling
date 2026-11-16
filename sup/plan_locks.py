"""Persistent all-or-nothing plan locks. Kernel flock serializes every contender.

Lock JSON includes a unique lock_generation and exact task/packet binding.
Legacy four-field evidence is readable but retained for reconciliation.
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
import re
import uuid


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
    def __init__(self, directory, now, open_prs, pr_state, live, decision=lambda row: False, *, state=None):
        self.root, self.now = Path(directory), now
        self.open = open_prs
        self.pr_state, self.live, self.decision = pr_state, live, decision
        self.log, self.blocked, self.diagnostics = [], [], []
        self.state = state if state is not None else os.environ.get('BALOOT_STATE')
        self.waiters={}
        self._depth = 0
        self._thread_lock = threading.RLock()

    @contextmanager
    def transaction(self):
        with self._thread_lock:
            if self._depth:
                yield
                return
            if self.root.is_symlink():
                raise Refused('symlinked lock directory; keep locks and reconcile')
            self.root.mkdir(parents=True, exist_ok=True)
            lockfd = os.open(self.root / '.choose.lock', os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            with os.fdopen(lockfd, 'a') as fd:
                fcntl.flock(fd, fcntl.LOCK_EX)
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

    def _validate(self, path, row):
        old = {'path', 'slice_id', 'acquired', 'pr'}
        modern = old | {'lock_generation', 'task_generation', 'packet_sha256'}
        if (not isinstance(row, dict) or set(row) not in (old, modern) or
                not all(isinstance(row[k], str) and row[k] for k in ('path', 'slice_id', 'acquired')) or
                (row['pr'] is not None and (type(row['pr']) is not int or row['pr'] < 1)) or
                self.path(row['path']) != path or epoch(row['acquired']) > self.now):
            raise Refused('unparseable lock: ' + str(path))
        if set(row) == modern:
            if not isinstance(row['lock_generation'], str) or not re.fullmatch('[0-9a-f]{32}', row['lock_generation']):
                raise Refused('invalid lock generation: ' + str(path))
            generation, packet = row['task_generation'], row['packet_sha256']
            if ((generation is None) != (packet is None) or
                    (generation is not None and (not isinstance(generation, str) or
                     not re.fullmatch('[0-9a-f]{32}', generation) or not isinstance(packet, str) or
                     not re.fullmatch('[0-9a-f]{64}', packet))) or
                    (row['pr'] is not None and generation is None)):
                raise Refused('invalid task lock binding: ' + str(path))

    def _read(self, path):
        from repair_lifecycle.records import read
        raw = read(path)
        return json.loads(raw) if raw is not None else None

    def _replay_retirement(self, journal):
        from task_close.locks import terminal, matches
        from repair_lifecycle.records import digest
        if (set(journal) != {'version', 'operation', 'state', 'event_id', 'event_sha256', 'changes'} or
                journal.get('operation') != 'retire' or not isinstance(journal.get('state'), str) or
                not isinstance(journal.get('changes'), list) or not journal['changes']):
            raise Refused('invalid retirement transaction; keep locks and reconcile')
        _, event = terminal(journal['state'], journal['event_id'])
        if digest(event) != journal['event_sha256']:
            raise Refused('retirement event changed; keep locks and reconcile')
        seen = set()
        for change in journal['changes']:
            if (not isinstance(change, dict) or set(change) != {'before', 'after', 'lock_generation'} or
                    change['after'] is not None or not isinstance(change['before'], dict) or
                    not isinstance(change['before'].get('path'), str)):
                raise Refused('invalid retirement change')
            row = change['before']; path = self.path(row['path'])
            self._validate(path, row)
            if (path in seen or path.is_symlink() or not matches(row, event) or
                    not row.get('lock_generation') or change['lock_generation'] != row['lock_generation']):
                raise Refused('retirement binding conflict; keep locks and reconcile')
            seen.add(path)
            current = self._read(path)
            if current is not None and current != row:
                raise Refused('retirement CAS conflict: ' + row['path'] + '; replacement preserved')
        # Validate every before-image first; a crash can leave only exact absence.
        for change in journal['changes']:
            self.path(change['before']['path']).unlink(missing_ok=True)
            self._sync()
        (self.root / '.pending').unlink()
        self._sync()

    def _replay(self):
        pending = self.root / '.pending'
        if pending.is_symlink():
            raise Refused('symlinked lock transaction; keep locks and reconcile')
        if not pending.exists():
            return
        journal = self._read(pending)
        if isinstance(journal, dict) and journal.get('version') == 3:
            self._replay_retirement(journal)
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
            if path in seen or path.is_symlink():
                raise Refused('ambiguous lock transaction; keep locks and reconcile')
            seen.add(path)
            current = self._read(path)
            if current != row and current != change['before']:
                raise Refused('lock transaction conflicts with ' + str(path) + '; keep locks and reconcile')
        # Unfinished reservations were never returned to the chooser. Roll back
        # exactly those records; only a committed reservation/binding rolls forward.
        abort = journal.get('phase')=='prepared' or (journal['version']==1 and
            all(c['before'] is None and c['after']['pr'] is None for c in journal['changes']))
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
                self._save(self.root / '.pending', dict(version=1, changes=changes))
                self._replay()
                return
            pending=self.root/'.pending'
            journal=dict(version=2,phase='prepared',changes=changes)
            self._save(pending,journal)
            try:
                for change in changes:self._save(self.path(change['after']['path']),change['after'])
                self._save(pending,dict(journal,phase='committed'))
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
                if path.is_symlink():
                    raise Refused('symlinked lock: ' + str(path))
                row = self._read(path)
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
            if not row.get('lock_generation'):
                self.diagnostics.append(dict(kind='lock-reconciliation-required', path=row['path'], reason='legacy lock has no generation binding'))
                self.log.append('lock-reconciliation-required: legacy lock has no generation binding: ' + row['path'])
                kept.append(row)
                continue
            status = self.pr_state(row['pr']) if row['pr'] else None
            if row['pr'] and status not in ('OPEN','CLOSED','MERGED','BLOCKED','HARD_LIMIT_REACHED'):
                raise Refused('unreadable PR state: keep ' + row['path'])
            age = self.now - epoch(row['acquired'])
            release = False
            if status in ('CLOSED', 'MERGED'):
                self.diagnostics.append(dict(kind='lock-terminal-close-required', path=row['path'], pr=row['pr'], terminal=status))
                self.log.append('lock-terminal-close-required: publisher-safe exact retirement required: ' + row['path'])
                kept.append(row)
                continue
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
            if self.state is not None:
                from task_close.locks import acquiring
                acquiring(self.state, sid)
            kept = self.recover()
            if any(r['path'] in names for r in kept):
                raise Refused('lock held: ' + ', '.join(r['path'] for r in kept if r['path'] in names))
            if any(p.get('truncated') or set(names) & set(p['files']) for p in self.open):
                raise Refused('open PR holds a requested lock (identity is irrelevant)')
            changes = [dict(before=None, after=dict(path=name, slice_id=sid, acquired=utc(self.now), pr=None,
                                lock_generation=uuid.uuid4().hex, task_generation=None, packet_sha256=None))
                       for name in sorted(set(names))]
            self._commit(changes, reservation=True)
            created = [self.path(change['after']['path']) for change in changes]
        return created

    def bind(self, sid, pr, *, state, task_generation, packet_sha256, expected_rows):
        """Bind captured generations only, after checking the canonical task lease."""
        from task_close.locks import binding
        with self.transaction():
            binding(state, sid, pr, task_generation, packet_sha256, expected_rows)
            if not isinstance(expected_rows, list):
                raise Refused('lock-binding-snapshot-required')
            changes = []; seen = set(); bound_rows = []
            for before in expected_rows:
                if not isinstance(before, dict) or not isinstance(before.get('path'), str):
                    raise Refused('lock-binding-invalid-snapshot')
                path = self.path(before['path']); self._validate(path, before)
                if path in seen or not before.get('lock_generation') or before['slice_id'] != sid:
                    raise Refused('lock-binding-reconciliation-required')
                seen.add(path)
                if before['pr'] not in (None, pr) or before.get('task_generation') not in (None, task_generation) or before.get('packet_sha256') not in (None, packet_sha256):
                    raise Refused('lock already bound to another task or PR')
                after = dict(before, pr=pr, task_generation=task_generation, packet_sha256=packet_sha256)
                bound_rows.append(after)
                current = self._read(path)
                if current != before and current != after:
                    raise Refused('lock-binding-CAS-conflict: replacement preserved: ' + before['path'])
                if current != after:
                    changes.append(dict(before=before, after=after))
            binding(state, sid, pr, task_generation, packet_sha256, expected_rows)
            self._commit(changes)
            return bound_rows

    def retire_exact(self, event, expected_rows, *, state):
        from task_close.locks import terminal, matches
        from repair_lifecycle.records import digest
        with self.transaction():
            root, saved = terminal(state, event)
            if not isinstance(expected_rows, list):
                raise Refused('lock-retirement-snapshot-required')
            result = dict(event_id=saved['id'], retired=[], absent=[], replaced=[], held=[])
            changes = []; seen = set()
            for before in expected_rows:
                if not isinstance(before, dict) or not isinstance(before.get('path'), str):
                    raise Refused('lock-retirement-invalid-snapshot')
                path = self.path(before['path']); self._validate(path, before)
                if path in seen:
                    raise Refused('lock-retirement-duplicate-path')
                seen.add(path)
                if not before.get('lock_generation') or not matches(before, saved):
                    result['held'].append(dict(path=before['path'], reason='lock-generation-binding-reconciliation-required'))
                    continue
                current = self._read(path)
                if current is not None and current != before and matches(current, saved):
                    # Only this event's exact captured UUID original or its
                    # exact bound afterimage is owned. Preserve the physical
                    # preimage in the durable deletion intent, never a guessed
                    # title/Task-name or a newly acquired generation.
                    before = current
                if current is None:
                    result['absent'].append(before['path'])
                elif current != before:
                    result['replaced'].append(before['path'])
                else:
                    changes.append(dict(before=before, after=None, lock_generation=before['lock_generation']))
                    result['retired'].append(before['path'])
            if changes:
                # Publication of this versioned deletion intent is the durable
                # commit point. Replay never consumes v1/v2 absence ambiguously.
                journal = dict(version=3, operation='retire', state=str(root), event_id=saved['id'],
                               event_sha256=digest(saved), changes=changes)
                self._save(self.root / '.pending', journal)
                self._replay()
            return result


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
