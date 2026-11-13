#!/usr/bin/env python3
"""plan-next.py - deterministic master-plan chooser for the Baloot autopilot (no LLM).

Prints ONE JSON object (or with --slice-id, one slice id or NO_TASK) describing the next eligible slice of
the supplied master plan, or why there is none.
Policy is split into domain modules; incomplete inputs fail closed.
Exit: 0 ADMIT, 1 NONE / PACKET_REQUEST, 2 ERROR (fail closed), 4 NOT_EXECUTABLE.
gh is used only as the binary (`command gh` semantics): one cached `gh pr list --json
number,title,headRefName,files` (GraphQL) and REST for merged PRs; every call is logged in
baloot-state/gh-calls.log like sup/ghwrap.sh.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
import fnmatch
import fcntl
from contextlib import contextmanager, nullcontext
import hashlib
import json
import math
import signal
import os
import re
import subprocess
import sys
import time
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from plan_locks import resolved_problems, Refused as LockRefused
from plan_freeze import problem as freeze_problem

REPO = 'Khalid9814/baloot-platform'
PILOT = Path('/home/khalid/work/baloot-autopilot3')
TASKS = Path('/home/khalid/work/codex-tasks')
DEF = dict(plan=TASKS / 'master-plan.json', state=PILOT / 'baloot-state',
           completions=TASKS / 'plan-completions.tsv', receipt=TASKS / 'plan-enforcement-receipt.md',
           repo=Path('/home/khalid/work/baloot-platform'), overlap=TASKS / 'devtools' / 'overlapcheck.py',
           packet_hash=PILOT / 'sup' / 'packet-hash.sh')
RECEIPT_FILES = [PILOT / 'sup' / 'plan-next.py', PILOT / 'sup' / 'plan-regate-check.py',
                 PILOT / 'sup' / 'tests' / 'test_plan_enforcement.py',
                 *[PILOT / 'sup' / name for name in ('packet_agreement.py','isolate.py',
                    'isolation_policy.py','isolation_flows.py','isolation_audit.py',
                    'isolation_proxy.py','isolation_guard.py','isolation_claude.py')],
                 PILOT / 'sup/tests/test_packet_agreement.py']
CASES = 'ABCDEFGH'
MAX_PACKET_MERGES = 20
STALE_CLAIM_S = 6 * 3600
ID = r'[A-Za-z0-9][A-Za-z0-9._-]*'
HEX40 = re.compile(r'[0-9a-f]{40}')
DATE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T[0-9]{2}:[0-9]{2}(?::[0-9]{2})?Z)?')
OWNER_EVIDENCE = re.compile(
    r'https://github\.com/Khalid9814/baloot-platform/issues/(?:1527|929)#issuecomment-[0-9]+'
    r'|(?:claude-ledger\.md|ledger):? [0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2})?Z OWNER: \S.{2,}')
URL = re.compile(r'https://\S+')
KINDS = ('COMPLETION', 'OWNER-GATE-MET', 'MINI-REPLAN-APPROVED')
GENERATED_KEYS = ('generated_by', 'mini_replan', 'added_via')
PACKET_STATES = ('EXISTING', 'TO_WRITE', 'EXISTING_NEEDS_AMEND')
LOOSE_PATH = re.compile(r'[A-Za-z0-9_.@*-]+(?:/[A-Za-z0-9_.@*-]+)+/?|[A-Za-z0-9_@-][A-Za-z0-9_.@-]*\.[A-Za-z0-9]+')

from plan_errors import Fatal
from packet_fields import EXACT_PATH, HEADER, section, parse_expected, pilot_branches

def token_re(sid):
    return re.compile(r'(?<![A-Za-z0-9_.-])' + re.escape(sid) + r'(?![A-Za-z0-9_-]|\.[A-Za-z0-9])')

def titled(titles, code):
    """Merged PRs whose title contains '(<code>)' exactly (parentheses make it an exact token)."""
    return [n for n, t in titles if f'({code})' in t]

# ---------------------------------------------------------------- inputs
def load_plan(path):
    try:
        raw = Path(path).read_bytes()
        plan = json.loads(raw.decode('utf-8'))
    except (OSError, ValueError) as exc:
        raise Fatal(f'plan unreadable: {exc}')
    try: from jsonschema import Draft7Validator
    except ImportError as exc: raise Fatal("plan schema validator unavailable: jsonschema") from exc
    arrays = {key: {'type': ['array', 'null'], 'items': {'type': 'string'}} for key in
              ('expected_files','depends_on','depends_on_resolved','serialized_after','lock_files','rebase_files')}
    objects = {key: {'type': 'object'} for key in
               ('execution_policy','authority','ext_sources','deferral_sets')}
    schema = {'type': 'object', 'properties': dict(objects, slices={'type': 'array', 'items': {
        'type': 'object', 'properties': dict(arrays, dependency_kinds={'type': 'object'},
            path_growth={'type': ['object','null'], 'additionalProperties': {'type': 'number'}},
            objective={'type': 'string'}, title={'type': 'string'},
            packet_source={'type': ['string','null']}, packet_ref={'type': ['string','boolean','null']})}})}
    schema['properties']['execution_policy']['properties'] = {key: {'type': 'object'} for key in
        ('enforcement_acceptance','audit_scope_slices','file_budgets','scheduled_jobs','terminal_items',
         'deferral_effects','ext_merge_prerequisites','ext_completion_extras')}
    error = next(Draft7Validator(schema).iter_errors(plan), None)
    if error is not None:
        raise Fatal('plan shape at '+'.'.join(map(str,error.absolute_path))+': '+error.message)
    if isinstance(plan,dict):plan['_source_sha256']=hashlib.sha256(raw).hexdigest()
    slices = plan.get('slices') if isinstance(plan, dict) else None
    if not isinstance(slices, list) or not slices:
        raise Fatal('plan has no slices list')
    ids, orders = set(), set()
    for s in slices:
        if not isinstance(s, dict):
            raise Fatal('plan slice is not an object')
        sid, order, kind = s.get('slice_id'), s.get('order'), s.get('kind')
        if not isinstance(sid, str) or not re.fullmatch(ID, sid) or sid in ids:
            raise Fatal(f'bad or duplicate slice_id {sid!r}')
        if (not isinstance(order, (int, float)) or isinstance(order, bool) or
                (isinstance(order, float) and not math.isfinite(order)) or order in orders):
            raise Fatal(f'bad or duplicate order for {sid}')
        if kind not in ('PR', 'CHECK', 'OWNER'):
            raise Fatal(f'bad kind {kind!r} for {sid}')
        ids.add(sid)
        orders.add(order)
    return plan

def load_records(path, ids):
    p = Path(path)
    if not p.exists():
        return []
    try:
        text = p.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError) as exc:
        raise Fatal(f'{p} unreadable: {exc}')
    if any(line.startswith('row_id\t') or len(line.split('\t'))==10 for line in text.splitlines() if line.strip()):
        from plan_records import read_records
        return read_records(text,ids)
    recs = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith('#') or line.split('\t')[0].strip() == 'slice_id':
            continue
        cols = [c.strip() for c in line.split('\t')]
        if len(cols) not in (4, 5, 6) or not all(cols):
            raise Fatal(f'{p}:{n}: expected 4-6 non-empty tab-separated columns')
        sid, date, ev, who = cols[:4]
        kind = cols[4] if len(cols) >= 5 else 'COMPLETION'
        if kind not in KINDS:
            raise Fatal(f'{p}:{n}: unknown kind {kind!r}')
        if sid not in ids:
            raise Fatal(f'{p}:{n}: {sid!r} is not a plan slice')
        if not DATE.fullmatch(date):
            raise Fatal(f'{p}:{n}: date {date!r} is not a UTC date')
        recs.append(dict(sid=sid, date=date, evidence=ev, who=who, kind=kind,
                         outcome=cols[5] if len(cols) == 6 else '', line=n,
                         owner=bool(OWNER_EVIDENCE.fullmatch(ev)), url=bool(URL.fullmatch(ev))))
    return recs

from plan_inputs import read_texts, claim_files, queue_files

def section(lines, name):
    idx = [i for i, l in enumerate(lines) if l.startswith(name + ':')]
    if len(idx) != 1:
        return None
    i = idx[0]
    body = [lines[i][len(name) + 1:]]
    for l in lines[i + 1:]:
        if HEADER.match(l) or re.match(r'^#{1,6}\s', l):
            break
        body.append(l)
    return '\n'.join(body)

from packet_scope import parse_expected

def task_code(text):
    m = re.search(r'^TASK_CODE:\s*(\S+)', text, re.M)
    return m.group(1) if m else None

class Env:
    """Every live input. main() fills it from GitHub, git and disk; tests inject fakes."""

    def __init__(self, state, open_prs, merged_titles, merged_number, merges_since, packet_hash, overlap, now=None):
        self.state = Path(state)
        self.open_prs = open_prs          # [{number,title,headRefName,files:[...],truncated}]
        self.merged_titles = merged_titles  # [(number, title)]
        self.merged_number = merged_number  # n -> bool
        self.merges_since = merges_since    # base sha -> int, or None when not an ancestor of origin/main
        self.packet_hash = packet_hash      # path -> normalized sha256 (sup/packet-hash.sh)
        self.overlap = overlap              # (slice_id, [paths]) -> (rc, output)
        self.now = now if now is not None else time.time()
        self.agreement = None
        self.agreement_context = {}
        self.locks = None
        self.reserve = False  # JSON inspection is read-only; main opts in for an actual admission.
        self.acquired = []
        self.input_identity = None
        self.revalidate = lambda: None
        self.publication = nullcontext
        self.line_counts = None
        self.started = set()
        self.freeze_exception = lambda sid: False
        self.round3_failed = False
        self.claim_live = lambda sid: False

def evaluate(plan, records, env, max_reasons=80, agreement_report=False):
    slices = sorted(plan['slices'], key=lambda s: s['order'])
    by_id = {s['slice_id']: s for s in slices}
    titles = env.merged_titles
    strict=bool(plan.get('execution_policy',{}).get('completion_records'))
    completion=getattr(env,'completion',None)
    if strict and completion is None:raise Fatal('v53 completion verifier unavailable')
    if strict:records=[]  # strict records are consumed only by the type-dispatched engine
    done_check = {r['sid'] for r in records if r['kind'] == 'COMPLETION' and r['url'] and r['outcome']}
    done_owner = {r['sid'] for r in records if r['kind'] == 'COMPLETION' and r['owner']}
    gate_met = {r['sid'] for r in records if r['kind'] == 'OWNER-GATE-MET' and r['owner']}
    replan_ok = {r['sid'] for r in records if r['kind'] == 'MINI-REPLAN-APPROVED' and r['owner']}
    ignored = [f"plan-completions.tsv line {r['line']} ({r['sid']}, {r['kind']}) ignored: "
               + ('evidence does not cite the owner' if r['kind'] != 'COMPLETION' or by_id[r['sid']]['kind'] == 'OWNER'
                  else 'CHECK completion needs an https evidence URL and an outcome')
               for r in records
               if (r['kind'] != 'COMPLETION' and not r['owner'])
               or (r['kind'] == 'COMPLETION' and by_id[r['sid']]['kind'] == 'OWNER' and not r['owner'])
               or (r['kind'] == 'COMPLETION' and by_id[r['sid']]['kind'] == 'CHECK' and not (r['url'] and r['outcome']))]

    claims, lock_recovery = [], []
    for p, text, mtime in read_texts(claim_files(env.state)):
        if (p.parent.name == 'claims' and env.now - mtime > STALE_CLAIM_S and
                not any(token_re(sid).search(text) and (env.claim_live(sid) or any(token_re(sid).search(pr['title'] + ' ' + pr.get('headRefName','')) for pr in env.open_prs))
                        for sid in by_id) and not (env.state / 'current').is_file()):
            lock_recovery.append(f'stale claim {p.name} ({int((env.now - mtime) / 3600)} h old, no live slot): its locks are released')
            continue
        claims.append((p, text))
    claimed = {sid for sid in by_id if any(token_re(sid).search(t) for _, t in claims)}
    queue = read_texts(queue_files(env.state))
    ambiguous = []

    def is_done(s):
        if strict:return completion.done(s['slice_id'])
        sid = s['slice_id']
        if s['kind'] == 'PR':
            hits = titled(titles, sid)
            if len(hits) > 1:
                ambiguous.append(f'{sid}: {len(hits)} merged PRs carry ({sid}): ' + ', '.join(f'#{n}' for n in hits))
            return len(hits) == 1
        return sid in (done_check if s['kind'] == 'CHECK' else done_owner)

    def open_pr_for(sid):
        t, low = token_re(sid), token_re(sid.lower())
        return [pr['number'] for pr in env.open_prs
                if f'({sid})' in pr['title'] or t.search(pr['title']) or low.search(pr.get('headRefName', '').lower())]

    def dep_problem(dep):
        if strict:return None if completion.dependency(dep) else dep+': not complete per v53 evidence'
        if not isinstance(dep, str):
            return f'malformed dependency {dep!r}'
        m = re.fullmatch(r'merged:#([0-9]+)', dep)
        if m:
            n = int(m.group(1))
            return None if any(x == n for x, _ in titles) or env.merged_number(n) else f'{dep}: PR #{n} is not merged'
        m = re.fullmatch(r'EXT:(' + ID + ')', dep)
        if m:
            hits = titled(titles, m.group(1))
            if len(hits) == 1:
                return None
            return f'{dep}: ' + (f'{len(hits)} merged PRs titled ({m.group(1)}) (ambiguous)' if hits
                                 else f'queue task not merged (no merged PR titled ({m.group(1)}))')
        d = by_id.get(dep)
        if d is None:
            return f'unknown dependency {dep!r}'
        if is_done(d):
            return None
        if d['kind'] == 'PR':
            hits = titled(titles, dep)
            if len(hits) > 1:
                return f'{dep} (PR): ambiguous, {len(hits)} merged PRs carry ({dep})'
            op = open_pr_for(dep)
            return f'{dep} (PR) not merged' + (f' (open PR #{op[0]})' if op else '')
        if d['kind'] == 'CHECK':
            return f'{dep} (CHECK) has no plan-completions.tsv line with evidence URL + outcome'
        return f'{dep} (OWNER) has no plan-completions.tsv line citing the owner'

    def deps(s):
        raw = []
        for key in (('depends_on',) if plan.get('execution_policy',{}).get('completion_records') else ('depends_on','depends_on_resolved','serialized_after')):
            v = s.get(key)
            if v is None:
                continue
            if not isinstance(v, list):
                return None
            for x in v:
                raw.append(x.split()[0] if key == 'serialized_after' and isinstance(x, str) and x.split() else x)
        return list(dict.fromkeys(raw)) if all(isinstance(x, str) for x in raw) else None

    # Maintenance must run even when every eligible slice waits on an open holder.
    if env.locks is not None and env.reserve and not agreement_report:
        try:
            if any(signal.getitimer(signal.ITIMER_REAL)):raise LockRefused('maintenance timer already in use')
            def expired(*_):raise LockRefused('lock maintenance deadline exhausted')
            handler=signal.signal(signal.SIGALRM,expired)
            try:
                signal.setitimer(signal.ITIMER_REAL,1)
                with env.locks.transaction():env.locks.recover()
            finally:
                signal.setitimer(signal.ITIMER_REAL,0);signal.signal(signal.SIGALRM,handler)
            lock_recovery += env.locks.log + ['blocked lock: '+r['path']+' held by '+r['slice_id'] for r in env.locks.blocked]
        except (LockRefused, OSError, ValueError) as error:
            lock_recovery.append('lock maintenance unavailable: '+str(error))
    # lock holders over all open PRs and live claims (case f); two holders of one lock = ambiguous
    lock_holders = {}
    for s in slices:
        for lf in s.get('lock_files') or []:
            lock_holders.setdefault(lf, set())
    for pr in env.open_prs:
        for lf in lock_holders:
            if lf in pr['files'] or pr.get('truncated'):
                lock_holders[lf].add(f'open PR #{pr["number"]}' + (' (file list truncated: fail closed)' if pr.get('truncated') and lf not in pr['files'] else ''))
    claimed_lock_owner = {}
    for cid in claimed:
        for lf in by_id[cid].get('lock_files') or []:
            claimed_lock_owner.setdefault(lf, set()).add(cid)
            lock_holders.setdefault(lf, set()).add(f'claimed slice {cid}')
    lock_violations = [f'{lf}: {len(h)} holders ({", ".join(sorted(h))}) - at most one allowed; new admissions refused'
                       for lf, h in sorted(lock_holders.items()) if len(h) > 1]

    def packet_check(s):
        sid, ps = s['slice_id'], s.get('packet_state')
        if ps not in PACKET_STATES:
            return None, dict(request='PLAN_FIX', why=f'packet_state {ps!r} is not one of {PACKET_STATES}')
        src = s.get('packet_source')
        if src:
            if not isinstance(src, str) or not src.startswith('baloot-state/') or '..' in src:
                return None, dict(request='PLAN_FIX', why=f'packet_source {src!r} is not under baloot-state/')
            path = env.state / src[len('baloot-state/'):]
        else:
            path = env.state / 'plan-packets' / f'{sid}.md'
        if not path.is_file():
            return None, dict(request='WRITE' if ps == 'TO_WRITE' else 'MATERIALIZE', packet=str(path),
                              why=('no packet file; run AGREEMENT (absent-only agreement_inputs, then Claude–Codex debate; '
                                   'agreement producer writes the agreed packet and runs sup/packet-dryrun.sh)'
                                   if ps == 'TO_WRITE' else
                                   'no packet file; write it (exact fields), then run sup/packet-dryrun.sh'))
        try:
            text = path.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError) as exc:
            return None, dict(request='REWRITE', packet=str(path), why=f'packet unreadable: {exc}')
        lines = text.splitlines()
        problems, stale = [], []
        tcs = [l for l in lines if l.startswith('TASK_CODE:')]
        if len(tcs) != 1 or tcs[0][len('TASK_CODE:'):].strip() != sid:
            problems.append(f'TASK_CODE must be exactly one line equal to {sid}')
        for key, value in pilot_branches(sid).items():
            if section(lines, key) != ' '+value:
                problems.append(f'{key} must be exactly one line equal to {value} (pilot-derived from TASK_CODE)')
        obj = s.get('objective')
        objs = [l for l in lines if l.startswith('OBJECTIVE:')]
        if not isinstance(obj, str) or not obj or '\n' in obj:
            problems.append('plan objective is empty or multi-line (plan fix needed)')
        elif len(objs) != 1 or objs[0] != 'OBJECTIVE: ' + obj:
            problems.append('OBJECTIVE line does not equal the plan objective exactly')
        from plan_scope import effective_expected_files
        scope = effective_expected_files(s,completion.provider.owner if completion else None)
        plan_ef = scope['expected_files']
        ef, bad = parse_expected(lines)
        if scope['error']:
            problems.append(scope['error'])
        elif not isinstance(plan_ef, list) or not plan_ef or any(
                not isinstance(p, str) or not EXACT_PATH.fullmatch(p) for p in plan_ef):
            problems.append('plan expected_files is empty or not an exact path set (placeholder); re-measure the plan row')
        elif ef is None or bad:
            problems.append('packet EXPECTED_FILES not exact paths: ' + ', '.join((bad or [])[:5] or ['missing']))
        elif set(ef) != set(plan_ef):
            problems.append('EXPECTED_FILES set differs from the plan: missing ' + str(sorted(set(plan_ef) - set(ef)))
                            + ' extra ' + str(sorted(set(ef) - set(plan_ef))))
        if ps == 'EXISTING_NEEDS_AMEND' and f'AMENDED_FOR_PLAN: {sid}' not in lines:
            problems.append(f'packet_state EXISTING_NEEDS_AMEND: no AMENDED_FOR_PLAN: {sid} line (amend not done)')
        bases = [l[len('MEASURED_BASE:'):].strip() for l in lines if l.startswith('MEASURED_BASE:')]
        if len(bases) != 1 or not HEX40.fullmatch(bases[0]):
            stale.append('MEASURED_BASE must be exactly one 40-hex sha')
        else:
            n = env.merges_since(bases[0])
            if n is None:
                stale.append(f'MEASURED_BASE {bases[0][:8]} is not on origin/main')
            elif n > MAX_PACKET_MERGES:
                stale.append(f'packet base {bases[0][:8]} is {n} merges old (> {MAX_PACKET_MERGES})')
        if problems or stale:
            req = ('AMEND' if ps == 'EXISTING_NEEDS_AMEND' else 'WRITE' if ps == 'TO_WRITE' else 'REWRITE') if problems else 'REMEASURE'
            return None, dict(request=req, packet=str(path), why='; '.join(problems + stale), plan_scope=scope)
        h = env.packet_hash(path)
        resolution=s.get('scope_resolution')
        if resolution and (hashlib.sha256(path.read_bytes()).hexdigest()!=resolution['packet_sha256'] or bases[0]!=resolution['base']):
            return None,dict(request='REWRITE',packet=str(path),why='packet differs from reviewed scope resolution')
        if not h or not re.fullmatch(r'[0-9a-f]{64}', h) or not (env.state / 'packet-ok' / h).is_file():
            return None, dict(request='DRY_RUN', packet=str(path), why=f'no dry-run receipt packet-ok/{h}; run sup/packet-dryrun.sh')
        agreement = None
        if plan.get('execution_policy', {}).get('packet_agreement'):
            if env.agreement is None:
                return None, dict(request='AGREEMENT', packet=str(path), why='packet agreement verifier unavailable')
            try:
                agreement = env.agreement(s, path, bases[0])
                env.agreement_context[sid] = (dict(s), bases[0])
            except (OSError, ValueError, KeyError, TypeError, Fatal) as error:
                return None, dict(request='AGREEMENT', packet=str(path), why=str(error))
        return dict(path=path, paths=sorted(set(ef)), hash=h, agreement=agreement, plan_scope=scope), None

    def overlap_holders(s, packet):
        sid, own = s['slice_id'], packet['path']
        rebase = set(s.get('rebase_files') or [])
        check = [p for p in packet['paths'] if p not in rebase]
        holders = []
        for qp, qtext, _ in queue:
            if qp.resolve() == own.resolve() or task_code(qtext) == sid:
                continue  # the slice's own queue packet (case c iii)
            sec = section(qtext.splitlines(), 'EXPECTED_FILES')
            if sec is None:
                holders.append(f'queued packet {qp.name} has no single EXPECTED_FILES section (ownership unknown)')
                continue
            pats = LOOSE_PATH.findall(sec)
            for p in check:
                if any(p == q or (q.endswith('/') and p.startswith(q)) or ('*' in q and fnmatch.fnmatchcase(p, q)) for q in pats):
                    holders.append(f'{p} <- queued task {task_code(qtext) or "?"} ({qp.name})')
        if holders or not check:
            return holders
        rc, out = env.overlap(sid, check)
        if rc == 0 and 'RESULT: CLEAR' in out:
            return []
        if rc == 3:
            return [l[len('CONFLICT'):].strip() for l in out.splitlines() if l.startswith('CONFLICT')] or ['overlapcheck CONFLICT']
        raise Fatal(f'overlapcheck --self-task {sid} failed (rc={rc}): {out.strip()[-300:]}')

    skipped, packet_requests, waiting_owner, checks_ready, lock_waits = [], [], [], [], []
    admit = None
    agreement_ready = []

    def skip(sid, why):
        skipped.append(dict(slice_id=sid, reason=why))

    for s in slices:
        sid, kind = s['slice_id'], s['kind']
        if kind!='OWNER' and hasattr(env,'terminal_problem'):
            terminal=env.terminal_problem(sid)
            if terminal:skip(sid,terminal);continue
        if s.get('scope_resolution_problem'):
            skip(sid,s['scope_resolution_problem'])
            continue
        if s.get('split_children'):
            skip(sid, 'SPLIT_AGGREGATE: only validated children are executable')
            continue
        if s.get('status') not in ('TODO', 'QUEUED'):
            skip(sid, f'status {s.get("status")}')
            continue
        if is_done(s):
            skip(sid, 'DONE')
            continue
        if strict and kind!='OWNER':
            problem=completion.admission_problem(s,new_admission=True,started=env.started | claimed)
            if problem:skip(sid,problem);continue
        gen = [k for k in GENERATED_KEYS if k in s]
        if gen:
            src = s.get('generated_by') or s.get('mini_replan')
            if (strict and not completion.generated(s)) or (not strict and (not isinstance(src,str) or src not in replan_ok)):
                skip(sid, f'generated slice ({gen[0]}={s.get(gen[0])!r}): no MINI-REPLAN-APPROVED line citing the owner')
                continue
        dl = deps(s)
        if dl is None:
            skip(sid, 'malformed dependency fields')
            continue
        if plan.get('execution_policy',{}).get('completion_records'):
            from owner_requests import conditional_dependencies
            dl = conditional_dependencies(s, getattr(env,'point_answer',lambda sid,point:None))
        unmet = [p for p in (None if s.get('dependency_kinds',{}).get(d)=='READY_FOR_OWNER_MERGE' and
                 getattr(env,'ready_for_owner',lambda sid:False)(d) else dep_problem(d) for d in dl) if p]
        if kind == 'OWNER':
            if not unmet:
                waiting_owner.append(dict(slice_id=sid, title=s.get('title', '')))
            skip(sid, 'OWNER item: never chosen for implementation' + (f' (unmet: {unmet[0]})' if unmet else ' (waiting for the owner)'))
            continue
        if kind == 'CHECK':
            if not unmet:
                checks_ready.append(dict(slice_id=sid, title=s.get('title', '')))
            skip(sid, 'CHECK item: not a PR implementation')
            continue
        op = open_pr_for(sid)
        if op:
            skip(sid, f'open as PR #{op[0]}')
            continue
        if sid in claimed:
            skip(sid, 'claimed by a slot')
            continue
        og = s.get('owner_gate')
        if og and not strict and sid not in gate_met:
            skip(sid, 'owner_gate unmet (no OWNER-GATE-MET line citing the owner)')
            continue
        if unmet:
            skip(sid, 'dependency: ' + '; '.join(unmet))
            continue
        lf = s.get('lock_files') or []
        if not isinstance(lf, list) or not all(isinstance(x, str) for x in lf):
            skip(sid, 'malformed lock_files')
            continue
        held = [f'{x} <- {h}' for x in lf for h in sorted(lock_holders.get(x, ()))]
        if held:
            lock_waits.append(dict(slice_id=sid,holders=held))
            skip(sid, 'lock held: ' + '; '.join(held))
            continue
        packet, req = packet_check(s)
        if req:
            req['slice_id'] = sid
            packet_requests.append(req)
            skip(sid, f'packet {req["request"]}: {req["why"]}')
            continue
        problems = resolved_problems(plan, s, packet['paths'], env.line_counts, s.get('path_growth'))
        frozen = freeze_problem(plan, sid, env.started | claimed, lambda x: x in by_id and is_done(by_id[x]),
                                env.freeze_exception(sid), env.round3_failed)
        holders = problems + ([frozen] if frozen else []) + overlap_holders(s, packet)
        if not holders and env.locks is not None:
            try:
                if env.reserve and not agreement_report:
                    paths = env.locks.acquire(sid, lf)
                    env.acquired = [(path, sid, env.locks.now) for path in paths]
                elif any(row['path'] in lf for _, row in env.locks.records()):
                    holders.append('lock held; actual admission must recover/release it before reservation')
            except (LockRefused, OSError, ValueError) as error:
                holders.append('lock acquisition refused/escalate: ' + str(error))
        if holders:
            skip(sid, 'overlap: ' + '; '.join(holders))
            continue
        if agreement_report:
            agreement_ready.append(dict(slice_id=sid, request='READY'))
            continue  # advisory only: retain read-only lock checks, never reserve or admit
        admit = dict(slice_id=sid, order=s['order'], title=s.get('title', ''), packet=str(packet['path']),
                     packet_hash=packet['hash'], agreement=packet.get('agreement'), expected_files=packet['paths'], lock_files=lf,
                     plan_scope=packet['plan_scope'],
                     rebase_files=s.get('rebase_files') or [], packet_state=s.get('packet_state'),
                     packet_ref=s.get('packet_ref'), risk=s.get('risk'), admission_gate=s.get('admission_gate'),
                     migration=s.get('migration'),
                     claim_line=f'{sid}: {s.get("title", "")}'[:300])
        break

    out = dict(lock_waits=lock_waits[:max(1,max_reasons)],lock_wait_total=len(lock_waits),skipped=skipped[:max_reasons], skipped_total=len(skipped), packet_requests=packet_requests,
               waiting_for_owner=waiting_owner, checks_ready=checks_ready, lock_violations=lock_violations,
               lock_recovery=lock_recovery, ambiguous_completions=sorted(set(ambiguous)), ignored_records=ignored, completion_problems=completion.problems if strict else {},
               completion_scope_receipts=completion.scope_receipts if strict else {},
               deferral_effects=completion.deferral_effects() if strict else {})
    if agreement_report:
        order = {s['slice_id']: s['order'] for s in slices}
        pending = sorted(packet_requests + agreement_ready, key=lambda r: order[r['slice_id']])
        out.update(result='AGREEMENT_REPORT', ready=agreement_ready, first_executable=pending[0] if pending else None)
    elif admit:
        out.update(result='ADMIT', slice=admit)
    elif packet_requests:
        out.update(result='PACKET_REQUEST', slice_id=packet_requests[0]['slice_id'])
    else:
        out.update(result='NONE')
    return out

def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def verify_receipt(path, files=None):
    try:
        if Path(path).read_text().lstrip().startswith('{'):
            from plan_receipt import verify, inventory
            from plan_evidence import Provider
            provider=object.__new__(Provider);provider.inputs={};provider.memo={};provider.repo=DEF['repo']
            return verify(path,files or inventory(PILOT,RECEIPT_FILES),provider.read)
    except OSError:pass
    from plan_legacy_receipt import verify_receipt as legacy_verify
    return legacy_verify(path,files or RECEIPT_FILES,CASES)

def owner_start_override(plan):
    """Lesson 328 waiver binds approved bytes and the latest chained decisions."""
    from plan_receipt import APPROVED
    from plan_owner import Owner
    if plan.get('_source_sha256') != APPROVED:
        return False
    try:
        stamp = (PILOT / 'baloot-state' / 'plan-start-override').read_text().split()[0]
        owner = Owner(plan, (TASKS / 'claude-ledger.md').read_text,
                      (TASKS / 'owner-answers.chain.tsv').read_text)
        # Two actual OWNER records share this timestamp. Select the exact
        # approval header from the verified blocks rather than an ambiguous ts.
        approvals = [b for _, b in owner.blocks() if b.startswith(
            '- 2026-11-11T08:05:41Z OWNER chat PLAN-APPROVAL v53 ')]
        if (len(approvals) != 1 or APPROVED not in approvals[0] or
                'Answer verbatim: «اعتمد الخطة»' not in approvals[0]):
            return False
        owner.current('PLAN-APPROVAL', {}, approvals[0], {})
        block = owner.block('ledger:' + stamp)
        owner.current('PLAN-START-WITHOUT-RECEIPT', {}, block, {})
        return bool(re.fullmatch(r'- ' + re.escape(stamp) +
            r' OWNER chat PLAN-START-WITHOUT-RECEIPT Question: «[^»]+» Answer verbatim: «نعم»', block))
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return False

def packet_owner_source(plan, source):
    """Owner intent always comes from the existing chained-chat verifier."""
    if not isinstance(source, str) or not source.startswith('ledger:'):
        raise Fatal('owner instruction/resolution must cite chained owner chat; GitHub comments are context only')
    from plan_owner import Owner
    return Owner(plan, (TASKS/'claude-ledger.md').read_text,
                 (TASKS/'owner-answers.chain.tsv').read_text).block(source)

def adoption_problems(plan):
    if (TASKS/'ADOPTION-IN-PROGRESS').exists() or (TASKS/'ADOPTION-IN-PROGRESS').is_symlink():
        return ['ADOPTION-IN-PROGRESS: supervisor must finish or recover the plan/roadmap transaction']
    if not plan.get('execution_policy', {}).get('roadmap_adoption'):
        return []
    digest = plan.get('roadmap_sha256')
    try:
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            return ['adopted roadmap digest missing or invalid']
        if sha256_file(TASKS/'roadmap-current.json') != digest:
            return ['installed roadmap-current.json does not match the adopted roadmap digest']
    except OSError as error:
        return ['installed roadmap unreadable: '+str(error)]
    return []

def executable_problems(plan, receipt, files=None):
    adoption = adoption_problems(plan)
    if adoption:
        return adoption
    if owner_start_override(plan):
        report_owner_start_override(plan)
        return []
    (PILOT/'baloot-state/plan-start-override-status.json').unlink(missing_ok=True)
    # An installed plan cannot select its own trust policy by changing version,
    # receipt_range or receipt syntax. Legacy receipts are inspection fixtures;
    # only the pinned owner-approved contract can authorize actual execution.
    from plan_receipt import executable, inventory, APPROVED
    if plan.get('_source_sha256')!=APPROVED:
        probs=['plan bytes differ from owner-approved v53']
        auth=plan.get('authority');status=auth.get('status') if isinstance(auth,dict) else None
        if not (isinstance(status,str) and status.startswith('APPROVED')):
            probs.append(f'authority.status is not APPROVED ({str(status)[:60]!r})')
        if plan.get('enforcement_status')!='VERIFIED':
            probs.append(f'enforcement_status is {plan.get("enforcement_status")!r}, not VERIFIED')
        return probs
    try:Path(receipt).read_bytes()
    except OSError as error:return ['receipt unreadable: '+str(error)]
    from plan_owner import Owner
    from plan_evidence import Provider
    owner=Owner(plan,(TASKS/'claude-ledger.md').read_text,(TASKS/'owner-answers.chain.tsv').read_text)
    provider=object.__new__(Provider);provider.inputs={};provider.memo={};provider.repo=DEF['repo']
    return executable(plan,receipt,files or inventory(PILOT,RECEIPT_FILES),owner,provider.read,
        lambda commit:subprocess.run(['git','--git-dir=/home/khalid/work/ap3-tooling.git','cat-file','-e',commit+'^{commit}'],capture_output=True).returncode==0)


def report_owner_start_override(plan):
    """Lesson 328 is a durable owner decision, reported once per identity."""
    state = PILOT/'baloot-state'
    stamp = (state/'plan-start-override').read_text().split()[0]
    identity = dict(owner_decision=stamp, plan_sha256=plan['_source_sha256'])
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    reason = ('PLAN_STARTED_BY_OWNER_OVERRIDE: no a-z enforcement receipt '
              '(owner 2026-11-11, lesson 328) identity='+key)
    path = state/'plan-start-override-status.json'
    with (state/'.plan-start-override-status.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            previous = json.loads(path.read_text())
        except (OSError, ValueError):
            previous = {}
        if isinstance(previous, dict) and previous.get('identity') == key:
            return
        fd, tmp = tempfile.mkstemp(prefix='.plan-start-override-', dir=state)
        try:
            with os.fdopen(fd, 'w') as target:
                json.dump(dict(identity=key, severity='WARN', reason=reason, **identity), target)
                target.write('\n'); target.flush(); os.fsync(target.fileno())
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
        print('WARN '+reason, file=sys.stderr)

from plan_live_inputs import gh_log, gh, snapshot

def norm_open(prs):
    if not isinstance(prs, list):
        raise Fatal('open PR list is not a list')
    if len(prs) >= 200:
        raise Fatal('200+ open PRs: list may be truncated')
    out = []
    for pr in prs:
        if not isinstance(pr,dict) or type(pr.get('number')) is not int or pr['number']<=0 or not isinstance(pr.get('title'),str):raise Fatal('malformed open PR row')
        if 'files' in pr and not isinstance(pr['files'],list):raise Fatal('malformed open PR files')
        if isinstance(pr.get('files'),list) and any(not isinstance(f,str) and (not isinstance(f,dict) or not isinstance(f.get('path'),str)) for f in pr['files']):raise Fatal('malformed open PR file row')
        files = [f['path'] if isinstance(f, dict) else f for f in pr.get('files') or []]
        out.append(dict(number=int(pr['number']), title=str(pr['title']), headRefName=str(pr.get('headRefName', '')),
                        files=files, truncated=not isinstance(pr.get('files'),list) or len(files)>=100, headRefOid=pr.get('headRefOid')))
    return out


def fetch_merged(state, since):
    """(number, title) of merged PRs updated since `since`, via REST (no GraphQL budget)."""
    out, page = {}, 1
    while True:
        raw = gh(state, ['api', f'repos/{REPO}/pulls?state=closed&sort=updated&direction=desc&per_page=100&page={page}'],
                 cache=f'merged-p{page}')
        items = json.loads(raw)
        if not isinstance(items,list) or any(not isinstance(it,dict) or not isinstance(it.get('updated_at'),str) or type(it.get('number')) is not int or not isinstance(it.get('title'),str) for it in items):raise Fatal('malformed merged PR update page')
        for it in items:
            if it.get('merged_at'):
                out[it['number']] = it['title']
        if len(items) < 100 or min(it['updated_at'] for it in items) < since:
            return sorted(out.items())
        page += 1
        if page > 30:
            raise Fatal('merged PR history longer than 30 pages since the floor date')


def merged_commit_index(rows):
    """Validate the complete PR inventory once, then index by immutable merge SHA."""
    mapping, numbers = {}, set()
    for row in rows:
        if not isinstance(row,dict):raise Fatal('malformed merged-PR row')
        n, sha = row.get('number'), row.get('merge_commit_sha')
        if type(n) is not int or n <= 0 or n in numbers or not isinstance(sha, str) or not HEX40.fullmatch(sha):
            raise Fatal('malformed or duplicate merged-PR row')
        numbers.add(n)
        mapping.setdefault(sha, set()).add(n)
    return mapping


def git_merges_since(repo, base, merged_prs=None, index=None):
    """Count distinct merged PRs, mapping EVERY commit in base..main. Fail closed."""
    def git(*args):
        return subprocess.run([sys.executable, str(Path(__file__).with_name('pilot_git.py')), '-C', str(repo), *args], capture_output=True, text=True, timeout=120)
    ancestry = git('merge-base', '--is-ancestor', base, 'origin/main')
    if ancestry.returncode:
        return None
    if index is None:
        if merged_prs is None:
            raise Fatal('packet freshness requires a complete merged-PR listing')
        index = merged_commit_index(merged_prs)
    revs = git('rev-list', f'{base}..origin/main')
    if revs.returncode:
        raise Fatal('packet freshness rev-list failed')
    commits = set(revs.stdout.split())
    # rev-list established these objects exist. Historical objects outside this
    # range cannot affect packet age, so there is no per-old-PR cat-file process.
    if commits - index.keys():
        raise Fatal('packet base..main contains unmappable commits')
    if any(len(index[sha]) != 1 for sha in commits):
        raise Fatal('multiple PRs map to one merge commit')
    return len({number for sha in commits for number in index[sha]})


def fetch_all_merged(state):
    """Complete main REST inventory cached outside /tmp by exact main SHA (lesson 349)."""
    head = gh(state, ['api', f'repos/{REPO}/branches/main', '--jq', '.commit.sha']).strip()
    if not re.fullmatch(r'[0-9a-f]{40}', head):
        raise Fatal('main head unreadable for the merged-PR listing')
    from merged_inventory import inventory
    try:return inventory(Path.home()/'.cache/baloot-merged',head,lambda since:_fetch_all_merged_pages(state,since))
    except (ValueError,KeyError,TypeError) as error:raise Fatal('merged inventory malformed: '+str(error)) from error


def _fetch_all_merged_pages(state,since=None):
    rows, page = [], 1
    while True:
        items = json.loads(gh(state, ['api', f'repos/{REPO}/pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100&page={page}']))
        if not isinstance(items, list) or len(items) > 100:
            raise Fatal('incomplete/malformed merged-PR listing')
        for row in items:
            if not isinstance(row, dict) or not {'number','title','merged_at','merge_commit_sha','base'} <= row.keys():
                raise Fatal('incomplete merged-PR row')
            if not isinstance(row['base'],dict) or row['base'].get('ref') != 'main':
                raise Fatal('merged-PR listing has another base')
            rows.append(row)
        if len(items) < 100 or (since and min(row['updated_at'] for row in items)<since):
            return rows
        page += 1
        if page > 10000:
            raise Fatal('incomplete merged-PR listing (pagination bound)')


def admission_inputs(a):
    state = Path(a.state)
    paths = {Path(getattr(a, name)) for name in ('plan', 'completions', 'receipt') if getattr(a, name, None)}
    paths.update({
             TASKS/'roadmap-current.json', TASKS/'ADOPTION-IN-PROGRESS',
             TASKS/'claude-ledger.md', TASKS/'owner-answers.chain.tsv',
             state/'plan-admissions.jsonl', state/'heavy-gate-pass.tsv',
             state/'no-light-gate-codes', state/'sup-reviewed', state/'owner-request.json',
             state/'audit-binding-invalid', state/'slot-merged-heads', state/'merge-observed-main',
             state/'plan-observed-main', state/'current', state/'merged'})
    paths.update(claim_files(state)); paths.update(queue_files(state));paths.update((state/'task-terminal').glob('*.json'))
    paths.update((state/'plan-packets').glob('*.md'))
    paths.update((state/'plan-scopes').glob('*.json'))
    from plan_owner import CHAIN
    paths.add(CHAIN.checkpoint_path(TASKS/'owner-answers.chain.tsv'))
    paths.update(state.glob('owner-*'))
    agreements = Path(getattr(a, 'agreements', TASKS/'packet-agreements'))
    if agreements.is_dir():
        paths.update(path for path in agreements.rglob('*') if path.is_file())
    return {str(path): sha256_file(path) if path.is_file() else None for path in sorted(paths)}


def pr_snapshot(prs):
    return sorted((row['number'], row['title'], row['headRefName'], row['headRefOid'],
                   sorted(row['files']), row['truncated']) for row in norm_open(prs))


def real_env(a):
    state, repo = Path(a.state), Path(a.repo)
    initial_inputs = getattr(a, 'input_snapshot', None) or admission_inputs(a)
    digest = a.plan_obj.get('_source_sha256')
    if digest and initial_inputs.get(str(Path(a.plan))) != digest:
        raise Fatal('plan changed after parsing; retry selection')

    def git(*args):
        return subprocess.run([sys.executable, str(Path(__file__).with_name('pilot_git.py')), '-C', str(repo), *args], capture_output=True, text=True, timeout=120)

    local = git('rev-parse', 'origin/main').stdout.strip()
    remote = git('ls-remote', 'origin', 'refs/heads/main').stdout.split()
    if not HEX40.fullmatch(local) or not remote or remote[0] != local:
        raise Fatal(f'origin/main in {repo} is not the live main (fetch first): local {local[:8]} remote {(remote or ["?"])[0][:8]}')
    prs = snapshot(a.prs_json) if a.prs_json else json.loads(gh(state, [
        'pr', 'list', '-R', REPO, '--state', 'open', '--limit', '200', '--json', 'number,title,headRefName,headRefOid,files']))
    plan_date = a.merged_since
    merged_rows = snapshot(a.merged_json) if a.merged_json else fetch_all_merged(state)
    if not isinstance(merged_rows, list) or any(not isinstance(r, dict) for r in merged_rows):
        raise Fatal('merged snapshot must be the complete merged-PR records')
    merged = [(r['number'], r['title']) for r in merged_rows]
    mcache = Path.home() / '.cache' / 'baloot-plan-next'

    plan_numbers = sorted({int(m) for s in a.plan_obj['slices'] for k in ('depends_on', 'depends_on_resolved')
                           for d in (s.get(k) or []) if isinstance(d, str)
                           for m in re.findall(r'^merged:#([0-9]+)$', d)})
    known = {}

    def merged_number(n):
        """merged:#N: ONE GraphQL query (aliases) for every merged:#N of the plan, terminal results cached on disk."""
        if (mcache / f'merged-{n}').exists():
            return True
        if not known:
            want = [x for x in plan_numbers if not (mcache / f'merged-{x}').exists()] or [n]
            if n not in want:
                want.append(n)
            q = 'query{repository(owner:"Khalid9814",name:"baloot-platform"){' + ' '.join(
                f'p{x}:pullRequest(number:{x}){{merged}}' for x in want) + '}}'
            data = json.loads(gh(state, ['api', 'graphql', '-f', f'query={q}']))['data']['repository']
            mcache.mkdir(parents=True, exist_ok=True)
            for x in want:
                v = (data.get(f'p{x}') or {}).get('merged') is True
                known[x] = v
                if v:
                    (mcache / f'merged-{x}').write_text('merged\n')
        if n not in known:
            raise Fatal(f'merged state of PR #{n} unknown')
        return known[n]

    age_cache = {}
    commit_index = merged_commit_index(merged_rows)
    def merges_since(base):
        if base not in age_cache:
            age_cache[base] = git_merges_since(repo, base, index=commit_index)
        return age_cache[base]

    def packet_hash(p):
        r = subprocess.run(['bash', str(DEF['packet_hash']), str(p)], capture_output=True, text=True, timeout=30)
        return r.stdout.strip() if r.returncode == 0 else ''

    def overlap(sid, paths):
        try:
            r = subprocess.run(['/usr/bin/python3', str(DEF['overlap']), '--self-task', sid, *paths],
                               cwd=str(repo), capture_output=True, text=True, timeout=300)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return 2, str(exc)
        return r.returncode, r.stdout + r.stderr

    env = Env(state, norm_open(prs), merged, merged_number, merges_since, packet_hash, overlap)
    env.input_identity = hashlib.sha256(json.dumps(dict(main=local, open=pr_snapshot(prs), files=initial_inputs), sort_keys=True).encode()).hexdigest()
    from packet_agreement import check as check_agreement
    def comment(n):
        return json.loads(gh(state, ['api', f'repos/{REPO}/issues/comments/{n}']))
    def owner_source(source):
        return packet_owner_source(a.plan_obj, source)
    def agreement(s, path, base):
        def primary_source(source, sha256=None):
            from agreement_sources import primary_special
            if source.startswith('tasks:') or source == 'pilot:plan-administration':
                return primary_special(source, sha256)
            if source.startswith('repo:'):
                path = source[5:]
                if not EXACT_PATH.fullmatch(path) or '..' in path.split('/'):
                    raise Fatal('primary evidence path is not exact')
                result = git('show', base+':'+path)
                if result.returncode:
                    raise Fatal('primary evidence missing at base: '+path)
                return result.stdout
            # Comments remain useful primary context; they never authorize owner intent.
            match = re.fullmatch(r'https://github.com/Khalid9814/baloot-platform/issues/(1527|929)#issuecomment-([0-9]+)', source)
            if match:
                row = comment(int(match[2]))
                if row.get('issue_url') != f'https://api.github.com/repos/{REPO}/issues/{match[1]}':
                    raise Fatal('primary comment belongs to another issue')
                return row['body']
            return owner_source(source)
        candidate_source = None
        if s.get('packet_state') == 'EXISTING':
            ref = re.fullmatch(r'#1527 c([0-9]+)', s.get('packet_ref') or '')
            if not ref:
                raise Fatal('EXISTING packet needs an exact #1527 comment reference')
            def candidate_source():
                row = comment(int(ref[1]))
                if row.get('issue_url') != f'https://api.github.com/repos/{REPO}/issues/1527':
                    raise Fatal('candidate source is not on #1527')
                return row['body']
        return check_agreement(Path(a.agreements) / s['slice_id'], s['slice_id'], path, base,
                               comment, owner_source, require_candidate=s.get('packet_state') != 'TO_WRITE' or bool(s.get('packet_source')),
                               primary_source=primary_source, slice_intent=s, candidate_source=candidate_source,
                               owner=__import__('plan_owner').Owner(a.plan_obj,
                                   lambda: (TASKS/'claude-ledger.md').read_text(),
                                   lambda: (TASKS/'owner-answers.chain.tsv').read_text(), state=state))
    env.agreement = agreement
    from plan_locks import Locks
    def pr_state(n):
        return __import__('plan_live_status').pr_state(json.loads(gh(state, ['api', f'repos/{REPO}/pulls/{n}']))) if n else None
    def live(sid):
        from plan_locks import slot_live
        return slot_live(state,sid,read_texts(claim_files(state)))
    env.claim_live=live
    env.locks = Locks(TASKS/'locks', env.now, env.open_prs, pr_state, live)
    env.locks.waiters={p:[s['slice_id'] for s in a.plan_obj['slices'] if p in (s.get('lock_files') or [])] for s in a.plan_obj['slices'] for p in (s.get('lock_files') or [])}
    def line_counts(p):
        r = git('show', 'origin/main:'+p)
        return len(r.stdout.splitlines()) if r.returncode == 0 else None
    env.line_counts = line_counts
    history = state/'plan-admissions.jsonl'
    if history.exists():
        env.started = {json.loads(line)['slice_id'] for line in history.read_text().splitlines()}
    if a.plan_obj.get('execution_policy',{}).get('completion_records'):
        from plan_evidence import Provider
        from plan_completion import Completion,identity_ids
        from plan_records import read_records
        provider=Provider(a.plan_obj,state,repo,merged_rows,prs);provider.agreements=Path(a.agreements);env.agreement=provider.check_agreement;env.locks.decision=provider.lock_decision
        text=Path(a.completions).read_text() if Path(a.completions).exists() else ''
        provider.inputs['plan']=Path(a.plan).read_bytes()
        provider.inputs['completions']=text.encode()
        provider.inputs['merged']=json.dumps(merged_rows).encode();provider.inputs['open']=json.dumps(prs).encode()
        initial=read_records(text,identity_ids(a.plan_obj,provider))
        from plan_overlays import apply as apply_overlays
        env.effective_plan=apply_overlays(a.plan_obj,initial,provider);a.plan_obj=env.effective_plan;provider.plan=a.plan_obj
        env.completion=Completion(a.plan_obj,read_records(text,identity_ids(a.plan_obj,provider)),provider)
        env.point_answer=env.completion.point_answer;env.ready_for_owner=env.completion.ready_for_owner;env.freeze_exception=env.completion.freeze_exception
        last=env.completion.deciding('LR130-REAUDIT-3');env.round3_failed=bool(last and last['outcome']=='FAIL')
        env.started|={s['slice_id'] for s in a.plan_obj['slices'] if any('('+s['slice_id']+')' in p['title'] for p in prs)}
    def local_check():
        if git('rev-parse', 'origin/main').stdout.strip() != local or admission_inputs(a) != initial_inputs:
            raise Fatal('admission inputs changed during collection; retry selection')
    def revalidate():
        remote_now = git('ls-remote', 'origin', 'refs/heads/main').stdout.split()
        fresh_prs = json.loads(gh(state, ['pr', 'list', '-R', REPO, '--state', 'open', '--limit', '200',
                                        '--json', 'number,title,headRefName,headRefOid,files']))
        if not remote_now or remote_now[0] != local or pr_snapshot(fresh_prs) != pr_snapshot(prs):
            raise Fatal('main/open PR snapshot moved during admission; retry selection')
        local_check()
    @contextmanager
    def publication():
        # The merge slot uses this existing mutex. Never wait for it or hold it
        # while querying remote evidence; a busy lane only defers this candidate.
        with (state.parent/'.baloot.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Fatal('merge slot busy at admission publication; retry selection')
            local_check()
            yield
    env.revalidate, env.publication = revalidate, publication
    return env


def write_handoff(directory, admitted, env):
    """Copy the admitted packet unchanged; publish chosen-item only after the packet."""
    directory = Path(directory)
    if not directory.is_dir():
        raise Fatal('handoff directory is missing')
    sid = admitted['slice_id']
    if not re.fullmatch(ID, sid) or sid == 'NO_TASK':
        raise Fatal('invalid admitted slice id')
    packet = Path(admitted['packet'])
    data = packet.read_bytes()
    if env.packet_hash(packet) != admitted['packet_hash'] or packet.read_bytes() != data:
        raise Fatal('packet changed after admission')
    if admitted.get('agreement') is not None:
        from packet_agreement import sha
        context = env.agreement_context.get(sid)
        if not context or env.agreement is None or env.agreement(context[0], packet, context[1]) != admitted['agreement']:
            raise Fatal('agreement changed after admission')
        if sha(packet) != admitted['agreement']['packet_sha256']:
            raise Fatal('packet changed after agreement')
    receipt = env.state / 'packet-ok' / admitted['packet_hash']
    if receipt.is_symlink() or not receipt.is_file():
        raise Fatal('pilot final-packet dry-run receipt missing at handoff')
    env.revalidate()  # agreement reads can be slow; check freshness after them
    title = admitted['title'].replace('\n', ' ').replace('\r', ' ')
    from agreement_sources import handoff_evidence
    evidence_bodies = handoff_evidence(data.decode('utf-8'))
    bodies = [*evidence_bodies, ('task-packet.md', data), ('chosen-item.txt', f'{sid}\n{title}\n'.encode('utf-8'))]
    with env.publication():
        originals = {name: (directory/name).read_bytes() if (directory/name).exists() else None for name, _ in bodies}
        changed = []
        try:
            for name, body in bodies:
                fd, tmp = tempfile.mkstemp(prefix='.plan-handoff-', dir=directory)
                try:
                    with os.fdopen(fd, 'wb') as out:
                        out.write(body); out.flush(); os.fsync(out.fileno())
                    os.replace(tmp, directory/name)
                    changed.append(name)
                finally:
                    if os.path.exists(tmp): os.unlink(tmp)
        except BaseException:
            for name in reversed(changed):
                if originals[name] is None: (directory/name).unlink(missing_ok=True)
                else: (directory/name).write_bytes(originals[name])
            raise


def release_attempt(env):
    if env is None or not env.acquired or env.locks is None:
        return
    from plan_locks import utc
    with env.locks.transaction():
        for path, sid, acquired in env.acquired:
            if not path.exists() or path.is_symlink(): continue
            row = json.loads(path.read_text())
            if not isinstance(row, dict):
                raise ValueError('attempt lock replaced by an unreadable record: '+str(path))
            # Never release an older or subsequently bound/replaced holder.
            if row.get('slice_id') == sid and row.get('acquired') == utc(acquired) and row.get('pr') is None:
                path.unlink()
    env.acquired = []


def publish_admission(directory, admitted, env):
    directory = Path(directory) if directory else None
    from agreement_sources import packet_evidence
    names = ('task-packet.md', 'chosen-item.txt',
             *(Path(row['path']).name for row in packet_evidence(Path(admitted['packet']).read_text())))
    originals = {name: (directory/name).read_bytes() if (directory/name).exists() else None for name in names} if directory else {}
    try:
        if directory:
            write_handoff(directory, admitted, env)
        else:
            env.revalidate()
        # A failed durable history append must restore a published handoff as
        # well as releasing the exact attempt locks in main's finally block.
        with env.publication():
            with (env.state/'plan-admissions.jsonl').open('a') as log:
                fcntl.flock(log, fcntl.LOCK_EX)
                offset = log.tell()
                try:
                    log.write(json.dumps(dict(slice_id=admitted['slice_id'], utc=time.time()))+'\n')
                    log.flush(); os.fsync(log.fileno())
                except BaseException:
                    log.seek(offset); log.truncate(); log.flush()
                    raise
    except BaseException:
        if directory:
            for name, body in originals.items():
                if body is None: (directory/name).unlink(missing_ok=True)
                else: (directory/name).write_bytes(body)
        raise


def publish_action(state, plan, out, input_identity=None):
    """Durable, deduplicated supervisor diagnostic; stdout stays NO_TASK."""
    path = Path(state)/'plan-next-action.json'
    actionable = out.get('result') in ('ERROR', 'NOT_EXECUTABLE') or any(out.get(key) for key in
        ('packet_requests', 'checks_ready', 'waiting_for_owner', 'completion_problems', 'lock_violations', 'lock_wait_total', 'ambiguous_completions'))
    actionable = actionable or any(any(word in item.get('reason', '') for word in ('lock acquisition refused', 'evidence unresolved', 'malformed', 'lock held:')) for item in out.get('skipped', []))
    actionable = actionable or any(r.startswith(('blocked lock:', 'lock maintenance unavailable:')) for r in out.get('lock_recovery', []))
    if not actionable:
        path.unlink(missing_ok=True)
        return
    identity = hashlib.sha256(json.dumps(dict(plan=plan.get('_source_sha256'), details=out), sort_keys=True).encode()).hexdigest()
    remedies = [f"{r['slice_id']}: {r['request']}: {r['why']}" for r in out.get('packet_requests', [])[:3]]
    remedies += [key+': '+json.dumps(out[key], ensure_ascii=False, sort_keys=True)[:300] for key in
                 ('checks_ready', 'waiting_for_owner', 'completion_problems', 'lock_violations', 'reason', 'reasons') if out.get(key)]
    reason = '; '.join(remedies) or json.dumps(out, ensure_ascii=False, sort_keys=True)
    payload = dict(identity=identity, input_sha256=input_identity, plan_sha256=plan.get('_source_sha256'), severity='CRIT', reason='plan-next action required: '+reason[:1400], details=out)
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)+'\n'
    if path.is_file() and path.read_text() == raw:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.plan-action-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as target:
            target.write(raw); target.flush(); os.fsync(target.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('cmd', nargs='?', default='choose', choices=['choose', 'verify-receipt'])
    for k in ('plan', 'state', 'completions', 'receipt', 'repo'):
        ap.add_argument(f'--{k}', default=str(DEF[k]))
    ap.add_argument('--agreement-report', action='store_true', help='advisory packet requests across executable slices; never acquire locks or admit')
    ap.add_argument('--slice-id', action='store_true', help='stdout is exactly one admitted slice id or NO_TASK')
    ap.add_argument('--agreements', default=str(TASKS / 'packet-agreements'))
    ap.add_argument('--handoff-dir', help='with --slice-id, atomically copy the admitted packet and chosen-item.txt here')
    ap.add_argument('--prs-json', help='fresh (<120 s) snapshot of gh pr list --json number,title,headRefName,files')
    ap.add_argument('--merged-json', help='fresh (<120 s) snapshot of COMPLETE merged-PR REST records (all pages)')
    ap.add_argument('--merged-since', help='floor date for the merged-PR scan (default: plan generated - 3 days)')
    ap.add_argument('--max-reasons', type=int, default=80)
    a = ap.parse_args(argv)
    env, committed, plan = None, False, {}
    try:
        if a.agreement_report and (a.slice_id or a.handoff_dir):
            raise Fatal('--agreement-report cannot admit a slice or write a handoff')
        if a.handoff_dir and not a.slice_id:
            raise Fatal('--handoff-dir requires --slice-id')
        plan = load_plan(a.plan)
        if a.cmd == 'verify-receipt':
            probs = verify_receipt(a.receipt)
            print(json.dumps(dict(result='RECEIPT_OK' if not probs else 'RECEIPT_REFUSED', problems=probs), indent=1))
            return 0 if not probs else 1
        # The global precondition is checked BEFORE live inputs or any evaluation.
        # There is no fallback to a lifecycle/roadmap choice when it refuses.
        probs = executable_problems(plan, a.receipt)
        if probs:
            if a.slice_id:
                publish_action(a.state, plan, dict(result='NOT_EXECUTABLE', reasons=probs))
                print('NO_TASK')
                print('plan-next: ' + '; '.join(probs), file=sys.stderr)
            else:
                print(json.dumps(dict(result='NOT_EXECUTABLE', reasons=probs), indent=1))
            return 4
        if not a.merged_since:
            g = datetime.strptime(str(plan.get('generated')), '%Y-%m-%d').replace(tzinfo=timezone.utc)
            a.merged_since = (g - timedelta(days=3)).strftime('%Y-%m-%dT%H:%M:%SZ')
        a.input_snapshot = admission_inputs(a)
        records = load_records(a.completions, {s['slice_id'] for s in plan['slices']})
        a.plan_obj = plan
        env = real_env(a)
        env.reserve = a.slice_id
        plan=getattr(env,'effective_plan',plan)
        out = evaluate(plan, records, env, a.max_reasons, agreement_report=a.agreement_report)
        if a.slice_id:
            publish_action(a.state, plan, out, env.input_identity)
            if out['result'] != 'ADMIT':
                print('NO_TASK')
                print('plan-next: ' + json.dumps(out, ensure_ascii=False, sort_keys=True), file=sys.stderr)
                return 1
            sid = out['slice']['slice_id']
            if not re.fullmatch(ID, sid) or sid == 'NO_TASK':
                raise Fatal('invalid admitted slice id')
            # Refuse a receipt that changed during live-input collection.
            probs = executable_problems(plan, a.receipt)
            if probs:
                raise Fatal('; '.join(probs))
            publish_admission(a.handoff_dir, out['slice'], env)
            committed = True
            print(sid)
        else:
            print(json.dumps(out, indent=1))
        for r in out['lock_recovery']:
            print(f'plan-next: {r}', file=sys.stderr)
        return 0 if out['result'] in ('ADMIT', 'AGREEMENT_REPORT') else 1
    except (Fatal, ValueError, KeyError, TypeError, AttributeError, IndexError, OSError, UnicodeError, subprocess.SubprocessError) as exc:
        reason = f'{type(exc).__name__}: {exc}'
        try:
            if a.slice_id:
                publish_action(a.state, plan, dict(result='ERROR', reason=reason), getattr(env, 'input_identity', None))
        except OSError as error:
            print('plan-next action publication failed: '+str(error), file=sys.stderr)
        if a.slice_id:
            print('NO_TASK')
            print('plan-next: ' + reason, file=sys.stderr)
        else:
            print(json.dumps(dict(result='ERROR', reason=reason)))
        return 2
    finally:
        if not committed:
            try:
                release_attempt(env)
            except (OSError, ValueError, TypeError) as error:
                print('plan-next attempt lock cleanup failed: '+str(error), file=sys.stderr)


if __name__ == '__main__':
    sys.exit(main())
