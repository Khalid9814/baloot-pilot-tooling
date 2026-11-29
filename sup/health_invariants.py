#!/usr/bin/env python3
"""Owner 2026-11-11 DAILY-POLISH F1/F5 (claude-ledger "OWNER chat DAILY-POLISH"): pilot health invariants (no-change owner escalation writes state).
check() returns {key: (severity, message)} for watchdog.py. Each invariant fails CLOSED: an error while evaluating it is itself an alert.
  F1(a) cloud review dispatch failures: stays in watchdog.py (lesson 282 block), unchanged.
  F1(b) host dependency parity: the required tool set on khalidWorks (sup/host-deps.sh run here) must equal sknana's, which sknana
        writes to baloot-state/host-deps-sknana.txt during every ap3-sync (sknana-tools/cmdlink.sh). Differ -> CRIT; missing/stale -> WARN.
  F1(c) rules/standing-lessons.md: a lesson whose text is only its own number, or shorter than 40 characters -> CRIT.
  F1(d) python3 sup/owner-ledger-chain.py verify must exit 0 -> else CRIT.
  F5    explicit submitted reports remain unread until their exact current revision is delivered and individually acknowledged.
        A missing registry warns for adoption; legacy sup-results-seen timestamps grant no acknowledgement."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import glob, os, re, subprocess, sys, time
import json
import hashlib
import uuid
import shlex
import tempfile
import importlib.util
import signal
import math
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

A = str(Path(__file__).resolve().parent.parent)
S = os.environ.get('BALOOT_STATE', A + "/baloot-state")
TASKS = "/home/khalid/work/codex-tasks"
SKNANA_STALE_S = 45 * 60   # ap3-sync runs every ~5 min; 45 min without a refresh means the sync itself is not running

# fix4/B timings-before-2.jsonl at load 17.86: local readers <= .031 s,
# host-deps .315 s, ledger .110 s, nochange .381 s (network failed).
# These are hang guards, not successful-network latency claims: retain the
# 20/60/60 s subprocess limits plus 5 s cleanup; local readers get >= 96x.
HEALTH_GUARDS = {'host-deps':25, 'lessons-text':3, 'ledger-chain':65,
                 'enforcement-health':3, 'agreement-health':3,
                 'unread-results':3, 'nochange-telemetry':65}  # total 167 s
BREACH_CRIT_COUNT = 3  # tolerate two transient stalls; persistent blindness escalates on tick three
RECOVERY_STARTUP_GRACE_S = 300


sys.path.insert(0, str(Path(__file__).resolve().parent))
from health_parts import recovery as _health_recovery
from health_parts import deadlines as _health_deadlines
from health_parts import selftest as _health_selftest
from health_parts import observations as _health_observations
from health_parts import dependencies as _health_dependencies
from health_parts import lessons as _health_lessons
from health_parts import alerts as _health_alerts
from health_parts import coordination as _health_coordination


def recovery_start_marker(state):
    'Use the pinned install receipt; unlanded callers retain first submission.'
    return _health_recovery.recovery_start_marker(globals(), state)


def recovery_submitted(state):
    # watchdog.sh holds its exclusive lock and calls this BEFORE systemd-run.
    # An installed receipt is already durable. Never renew grace on retries or
    # replace corrupt evidence; the reader reports that observation as unknown.
    return _health_recovery.recovery_submitted(globals(), state)


def recovery_unobserved(state, now):
    return _health_recovery.recovery_unobserved(globals(), state, now)


class ObservationDeadline(BaseException):
    """Bypass semantic-error catches inside readers; handled at their boundary."""


@contextmanager
def observation_deadline(seconds):
    return _health_deadlines.observation_deadline(globals(), seconds)


class DeadlineHistory:
    """Durable per-source streaks, separate from alert-delivery cooldowns."""
    def __init__(self, path):
        self.path = Path(path)
        self.corrupt = False
        try:
            from repair_lifecycle.records import read
            raw = read(self.path, 1024 * 1024, missing=None)
            text = '{}' if raw is None else raw.decode('utf-8')
            self.counts = json.loads(text)
            if (not isinstance(self.counts, dict) or
                    any(not isinstance(k, str) or type(v) is not int or not 1 <= v <= BREACH_CRIT_COUNT
                        for k, v in self.counts.items())):
                raise ValueError('invalid deadline streaks')
        except (OSError, ValueError, UnicodeDecodeError, RecursionError):
            self.counts = {}
            self.corrupt = True

    def finish(self, key, breached):
        if not breached and key not in self.counts and not self.corrupt:
            return 0
        count = min(BREACH_CRIT_COUNT, self.counts.get(key, 0)+1) if breached else 0
        if count:
            self.counts[key] = count
        else:
            self.counts.pop(key, None)
        tmp = self.path.with_suffix('.tmp')
        with tmp.open('w') as out:
            json.dump(self.counts, out)
            out.flush(); os.fsync(out.fileno())
        os.replace(tmp, self.path)
        directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        self.corrupt = False
        return count


def deadline_alert(history, key, error, elapsed, guard):
    return _health_deadlines.deadline_alert(globals(), history, key, error, elapsed, guard)


def selftest_record(state):
    return _health_selftest.selftest_record(globals(), state)


def selftest_due(state, generation, now):
    return _health_selftest.selftest_due(globals(), state, generation, now)


def selftest_transition(state, action, rc=None, now=None):
    return _health_selftest.selftest_transition(globals(), state, action, rc, now)


def selftest_alerts(state, now, generation=None, *, scheduling=False):
    return _health_selftest.selftest_alerts(globals(), state, now, generation, scheduling=scheduling)


def blocker_alerts(state, now):
    return _health_observations.blocker_alerts(globals(), state, now)


def recovery_alerts(state, now):
    'Separate service budget: recovery may read GitHub and mutate custody.'
    return _health_observations.recovery_alerts(globals(), state, now)


class ObservationResult(dict):
    def __init__(self):
        super().__init__()
        self.outcomes = {}


def cached_observation(state, source, reader, now):
    "Only a complete positive observation replaces this source's incidents."
    return _health_observations.cached_observation(globals(), state, source, reader, now)


def previous_observation(state, source):
    return _health_observations.previous_observation(globals(), state, source)


def expected_deps():
    'Read the authoritative inventory, not another independently maintained list.'
    return _health_dependencies.expected_deps(globals())


def parse_deps(text):
    'Parse unique tool observations; malformed or duplicate lines are errors.'
    return _health_dependencies.parse_deps(globals(), text)


def deps_alerts(local_text, remote_text, remote_age_s):
    return _health_dependencies.deps_alerts(globals(), local_text, remote_text, remote_age_s)


def bad_lessons(text):
    "Lessons start at '^<n>. ' with n greater than every earlier lesson number (a numbered list inside a lesson is a continuation).\n    Returns [(n, text)] whose text, without the trailing '(YYYY-MM-DD)', is numeric-only or shorter than 40 characters."
    return _health_lessons.bad_lessons(globals(), text)


def lessons_alerts(path):
    return _health_lessons.lessons_alerts(globals(), path)


def lesson_index_alerts(rules):
    'WARN-only index/selection shadow check; prompt consumers are unchanged.\n\n    Run within the existing lessons-text observation budget. Even dependency,\n    lock, or deadline failures here remain WARN; text-quality CRIT is unchanged.\n    '
    return _health_lessons.lesson_index_alerts(globals(), rules)


def ledger_alerts(run=subprocess.run):
    return _health_alerts.ledger_alerts(globals(), run)


def persisted_alert(path):
    'Validate the publisher contract at the persisted-health boundary.'
    return _health_alerts.persisted_alert(globals(), path)


def plan_alerts(state,plan=None):
    return _health_alerts.plan_alerts(globals(), state, plan)


def results_alerts(tasks_dir, marker):
    return _health_alerts.results_alerts(globals(), tasks_dir, marker)


def nochange_alerts(paths, now, state=None):
    'Keep historical statistics separate from actionable, observed incidents.'
    return _health_alerts.nochange_alerts(globals(), paths, now, state)


def check(now=None,publish=None,*,state=None):
    # A fixture may inject its complete state, including deadline persistence.
    return _health_coordination.check(globals(), now, publish, state=state)


def landed_alerts(deployment=None,tooling=None,live=None):
    'Attest the running alias independently of whether the pilot is running.'
    return _health_coordination.landed_alerts(globals(), deployment, tooling, live)


def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument('--state', default=S)
    p.add_argument('--recover', action='store_true')
    p.add_argument('--recovery-submitted', action='store_true')
    p.add_argument('--selftest', choices=['due', 'begin', 'finish', 'submit-failed', 'health'])
    p.add_argument('--rc', type=int)
    p.add_argument('--reports', choices=['init', 'submit', 'list', 'read', 'ack'])
    p.add_argument('--report-tasks')
    p.add_argument('--report-task')
    p.add_argument('--report-path')
    p.add_argument('--report-generation')
    p.add_argument('--report-id')
    p.add_argument('--report-token')
    a = p.parse_args()
    if not a.reports and any((a.report_tasks,a.report_task,a.report_path,a.report_generation,a.report_id,a.report_token)):
        p.error('report arguments require an explicit --reports operation')
    if a.reports:
        if a.report_tasks is None:a.report_tasks=TASKS
        if a.recover or a.recovery_submitted or a.selftest:
            p.error('report operations cannot be combined with health writers')
        from health_parts.submitted_reports import cli
        try:
            return cli(a, sys.stdout, sys.stderr)
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
            print('report operation refused: '+str(error), file=sys.stderr)
            return 2
    if a.recovery_submitted:
        recovery_submitted(a.state)
        return 0
    if a.selftest and a.selftest != 'health':
        try:
            return selftest_transition(a.state, a.selftest, a.rc)
        except Exception as error:  # Scheduling exceptions must never share "not due" rc=1.
            if a.selftest not in ('due', 'begin'):
                raise
            print(f'selftest scheduling unknown: {error}', file=sys.stderr)
            return 2
    if a.recover:
        from pr_lifecycle import save
        with observation_deadline(55):
            rows = recovery_alerts(a.state, time.time())
        save(Path(a.state)/'health-recovery.json', dict(observed=time.time(), alerts=rows), durable=True)
        return 0
    rows = selftest_alerts(a.state, time.time()) if a.selftest else check(state=a.state)
    for k, (sev, msg) in sorted(rows.items()):
        print(f"{sev} {k}: {msg}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
