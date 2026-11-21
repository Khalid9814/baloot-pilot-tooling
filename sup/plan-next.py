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
                 *[PILOT/'sup/isolate_parts'/name for name in
                   ('__init__.py','commands.py','shadow.py','preflight.py','positions.py','retention.py',
                    'scope_contract.py','scope_runner.py')],
                 *[PILOT/'sup/isolation_audit_parts'/name for name in ('shapes.py',)],
                 PILOT / 'sup/tests/test_packet_agreement.py',
                 *[PILOT/'sup/plan_next_parts'/name for name in
                   ('__init__.py','inputs.py','selection.py','authority.py','github.py','live.py','publication.py',
                    'binding_cli.py','pr_binding.py','action_report.py','admission_snapshot.py','source_context.py')],
                 *[PILOT/'sup'/name for name in
                   ('agreement_producer.py','agreement-producer.py','agreement_inputs.py','agreement_sources.py',
                    'plan_agreement.py','plan_remedy.py','plan_records.py','plan_overlays.py','plan_completion.py',
                    'plan-scope.py','plan_scope.py','plan_scope_resolution.py','pilot_git.py','git_worktree_guard.py')],
                 *[PILOT/'sup/agreement_producer_parts'/name for name in
                   ('__init__.py','evidence.py','input_context.py','monitoring.py','publication.py',
                    'remedy_pressure.py','reporting.py','scheduling.py','source_routes.py','validation.py',
                    'task_context.py','generated_lineage.py')],
                 *[PILOT/'sup/scope_production'/name for name in
                   ('__init__.py', 'adapters.py', 'admission.py', 'authority.py', 'cli.py', 'configuration.py', 'context.py', 'contract.py', 'generation.py', 'git_reads.py', 'overlays.py', 'partitions.py', 'phases.py', 'producer.py', 'proof_policy.py', 'proofs.py', 'provenance.py', 'refusal.py', 'remedy.py', 'requests.py', 'source_context.py', 'storage.py', 'waiting.py')]]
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

from plan_errors import Fatal
from plan_remedy import packet_request
from packet_fields import EXACT_PATH, HEADER, section, parse_expected, pilot_branches

from plan_next_parts import inputs as _plan_next_inputs
from plan_next_parts import selection as _plan_next_selection
from plan_next_parts import authority as _plan_next_authority
from plan_next_parts import github as _plan_next_github
from plan_next_parts import live as _plan_next_live
from plan_next_parts import publication as _plan_next_publication


def token_re(sid):
    return _plan_next_inputs.token_re(globals(), sid)

def titled(titles, code):
    "Merged PRs whose title contains '(<code>)' exactly (parentheses make it an exact token)."
    return _plan_next_inputs.titled(globals(), titles, code)

# ---------------------------------------------------------------- inputs
def load_plan(path):
    return _plan_next_inputs.load_plan(globals(), path)

def load_records(path, ids):
    return _plan_next_inputs.load_records(globals(), path, ids)

from plan_inputs import read_texts, claim_files, queue_files, queue_inventory

def section(lines, name):
    return _plan_next_inputs.section(globals(), lines, name)

from packet_scope import parse_expected

def task_code(text):
    return _plan_next_inputs.task_code(globals(), text)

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
    return _plan_next_selection.evaluate(globals(), plan, records, env, max_reasons, agreement_report)

def sha256_file(p):
    return _plan_next_authority.sha256_file(globals(), p)

def verify_receipt(path, files=None):
    return _plan_next_authority.verify_receipt(globals(), path, files)

def owner_start_override(plan):
    'Lesson 328 waiver binds approved bytes and the latest chained decisions.'
    return _plan_next_authority.owner_start_override(globals(), plan)

def packet_owner_source(plan, source):
    'Owner intent always comes from the existing chained-chat verifier.'
    return _plan_next_authority.packet_owner_source(globals(), plan, source)

def adoption_problems(plan):
    return _plan_next_authority.adoption_problems(globals(), plan)

def executable_problems(plan, receipt, files=None, *, context=None):
    if context is not None:
        from plan_next_parts.source_context import executable
        return executable(globals(), context, plan, files)
    return _plan_next_authority.executable_problems(globals(), plan, receipt, files)


def report_owner_start_override(plan):
    'Lesson 328 is a durable owner decision, reported once per identity.'
    return _plan_next_authority.report_owner_start_override(globals(), plan)

from plan_live_inputs import gh_log, gh, snapshot

def norm_open(prs):
    return _plan_next_github.norm_open(globals(), prs)


def fetch_merged(state, since):
    '(number, title) of merged PRs updated since `since`, via REST (no GraphQL budget).'
    return _plan_next_github.fetch_merged(globals(), state, since)


def merged_commit_index(rows):
    'Validate the complete PR inventory once, then index by immutable merge SHA.'
    return _plan_next_github.merged_commit_index(globals(), rows)


def git_merges_since(repo, base, merged_prs=None, index=None):
    'Count distinct merged PRs, mapping EVERY commit in base..main. Fail closed.'
    return _plan_next_github.git_merges_since(globals(), repo, base, merged_prs, index)


def fetch_all_merged(state):
    'Complete main REST inventory cached outside /tmp by exact main SHA (lesson 349).'
    return _plan_next_github.fetch_all_merged(globals(), state)


def _fetch_all_merged_pages(state,since=None):
    return _plan_next_github._fetch_all_merged_pages(globals(), state, since)


def admission_inputs(a):
    return _plan_next_live.admission_inputs(globals(), a)


def pr_snapshot(prs):
    return _plan_next_live.pr_snapshot(globals(), prs)


def real_env(a):
    return _plan_next_live.real_env(globals(), a)


def write_handoff(directory, admitted, env):
    'Copy the admitted packet unchanged; publish chosen-item only after the packet.'
    return _plan_next_publication.write_handoff(globals(), directory, admitted, env)


def release_attempt(env):
    return _plan_next_publication.release_attempt(globals(), env)


def publish_admission(directory, admitted, env):
    return _plan_next_publication.publish_admission(globals(), directory, admitted, env)


def publish_action(state, plan, out, input_identity=None):
    'Durable, deduplicated supervisor diagnostic; stdout stays NO_TASK.'
    return _plan_next_publication.publish_action(globals(), state, plan, out, input_identity)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('cmd', nargs='?', default='choose', choices=['choose', 'verify-receipt'])
    for k in ('plan', 'state', 'completions', 'receipt', 'repo'):
        ap.add_argument(f'--{k}', default=str(DEF[k]))
    for name in ('ledger', 'chain', 'comment-command-json'):
        ap.add_argument('--'+name)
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
        probs = executable_problems(plan, a.receipt, context=a)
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
            probs = executable_problems(plan, a.receipt, context=a)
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
