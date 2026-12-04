#!/usr/bin/env python3
"""Generate source-backed v53 inputs, with retained versioned refresh on resume.

The pilot may run this before agreement-producer.py with the same --base.
Repository references resolve at that measured commit, never the working tree.
No packet is read and no owner decision is inferred. Acceptance is derived by
the agents during the packet debate, not requested from the owner.
"""
# LIBRARY_ADMISSION: JSON | stdlib json 3.12 | loads/read_bytes | docs receipt 2026-11-24 | agreement_inputs.py
# LIBRARY_ADMISSION: identity | hashlib 3.12 | sha256/encode | docs 2026-11-24 | agreement_inputs.py
# LIBRARY_ADMISSION: path | pathlib 3.12 | PurePath; Path | docs 2026-11-25 | agreement_inputs.py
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
import hashlib
import json
import os
from pathlib import Path, PurePath
import re
import subprocess
import sys
import tempfile

import agreement_sources as sources
from owner_continuation import CONTINUATION_OUTBOX_MAX_BYTES
from plan_owner import CHAIN, Owner, PAIR
from pilot_git import command, environment
from repair_lifecycle.records import read as read_record

ROOT = Path(__file__).resolve().parent.parent
TASKS = sources.TASKS
APPROVAL = 'ledger:2026-11-11T08:05:41Z#L2328'
PATH = r'[A-Za-z0-9_.@\[\]-]+(?:/[A-Za-z0-9_.@\[\]-]+)*'
REFERENCE = re.compile(r'(?<![A-Za-z0-9_./-])(?:(tasks:|codex-tasks/|repo:)('+PATH+r')|((?:docs|apps|packages|scripts|sup)/'+PATH+r'\.[A-Za-z0-9]+))')
LEDGER = re.compile(r'ledger:'+CHAIN.STAMP+r'(?:#L[1-9][0-9]*)?')
POLICY_SECTIONS = {'Scope Control', 'Root-Cause Fixes', 'Library-First Implementation'}


def question_key(sid, question):
    return 'AGREEMENT-INPUTS '+sid+' question='+hashlib.sha256(question.encode()).hexdigest()


def _clarification_state(owner):
    state = getattr(owner, 'state', None)
    if not isinstance(state, (str, PurePath)):
        return {}
    path = Path(str(state)) / 'owner-telegram-state.json'
    reader = getattr(owner, 'read_file', None)
    if reader is None and not path.exists() and not path.is_symlink():
        return {}
    try:
        if reader is not None:
            raw = reader(path, missing=b'{"questions":{}}')
            data = json.loads(raw)
        else:
            raw = read_record(path, CONTINUATION_OUTBOX_MAX_BYTES)
            if raw is None:
                raise FileNotFoundError(path)
            data = json.loads(raw.decode('utf-8'))
        if not isinstance(data, dict) or not isinstance(data.get('questions'), dict):
            raise ValueError('clarification state shape')
        return data['questions']
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None


def answered_inputs(sid, manifest, owner):
    """Carry exact free-text answers through the existing owner verifier.

    Like agreement_debate.selection, select the latest applicable record before
    verifying it. A malformed/revoked latest answer never revives an older one.
    No answer is interpreted as approval or used to fabricate primary evidence.
    """
    questions = manifest['open_questions']
    if not isinstance(questions, list) or not all(isinstance(q, str) for q in questions):
        raise ValueError('open_questions must be a list of strings')
    questions = list(questions)
    try:
        blocks = owner.blocks()  # chain + independently echoed checkpoint
    except (OSError, ValueError, KeyError, TypeError):
        return manifest
    outbox = _clarification_state(owner)
    if outbox is not None:
        for row in outbox.values():
            question = row.get('question') if isinstance(row, dict) else None
            if (isinstance(row, dict) and isinstance(row.get('clarification'), dict) and
                    isinstance(question, str) and row.get('key') == question_key(sid, question) and
                    question not in questions):
                questions.append(question)
    remaining, instructions = [], list(manifest['owner_instructions'])
    for question in questions:
        if outbox is None:
            remaining.append(question)
            continue
        if question.startswith(f'{sid}: [missing-primary-source] '):
            remaining.append(question)
            continue  # An answer cannot substitute for the cited source bytes.
        key = question_key(sid, question)
        parent_rows = [] if outbox is None else [row for row in outbox.values()
            if isinstance(row, dict) and row.get('key') == key and row.get('question') == question]
        clarified = any(isinstance(row.get('clarification'), dict) for row in parent_rows)
        if clarified:
            if len(parent_rows) != 1:
                remaining.append(question)
                continue
            parent = parent_rows[0]
            binding = parent['clarification']
            if (not isinstance(binding, dict) or not isinstance(binding.get('child_key'), str) or
                    not isinstance(binding.get('child_question'), str) or
                    not isinstance(parent.get('receipt'), dict)):
                remaining.append(question)
                continue
            parent_receipt = parent['receipt'].get('reference')
            instructions = [item for item in instructions
                            if not (isinstance(item, dict) and item.get('source') == parent_receipt)]
            child_rows = [row for row in outbox.values() if isinstance(row, dict) and
                row.get('key') == binding.get('child_key') and
                row.get('question') == binding.get('child_question')]
            child_link = child_rows[0].get('clarification_parent') if len(child_rows) == 1 else None
            if (len(child_rows) != 1 or parent.get('id') != binding.get('parent_id') or
                    binding.get('parent_key') != key or binding.get('parent_question') != question or
                    binding.get('parent_question_sha256') != hashlib.sha256(question.encode()).hexdigest() or
                    binding.get('parent_receipt') != parent.get('receipt', {}).get('reference') or
                    binding.get('child_question_sha256') != hashlib.sha256(
                        binding.get('child_question', '').encode()).hexdigest() or
                    binding.get('child_delivery') != 'sent' or child_rows[0].get('status') != 'answered' or
                    not isinstance(child_link, dict) or child_link.get('parent_id') != parent.get('id') or
                    child_link.get('parent_key') != key or child_link.get('parent_receipt') != parent_receipt or
                    child_link.get('parent_question_sha256') != binding.get('parent_question_sha256') or
                    child_link.get('child_key') != binding.get('child_key') or
                    child_link.get('child_question_sha256') != binding.get('child_question_sha256') or
                    not isinstance(child_rows[0].get('receipt'), dict)):
                remaining.append(question)
                continue
            child = child_rows[0]
            child_key = binding['child_key']
            subject = re.compile(r' OWNER chat '+re.escape(child_key)+r'(?= Question:| TELEGRAM |$)')
            child_matches = [(span, block) for span, block in blocks
                             if subject.search(block.split('Answer verbatim:', 1)[0])]
            try:
                if not child_matches:
                    raise ValueError('no child answer')
                span, block = child_matches[-1]
                ref = 'ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
                verified = owner.block(ref)
                pair = PAIR.fullmatch(verified)
                from owner_telegram_parts.clarification import arabic_line
                if (verified != block or not pair or pair[1].split(' TELEGRAM ', 1)[0] != child_key or
                        pair[2] != binding['child_question'] or not arabic_line(pair[3]) or
                        child['receipt'].get('reference') != ref):
                    raise ValueError('child does not bind parent clarification')
                item = dict(source=ref, verbatim=verified)
                if item not in instructions:
                    instructions.append(item)
            except (OSError, ValueError, KeyError, TypeError, AttributeError, UnicodeError):
                remaining.append(question)
            continue
        subject = re.compile(r' OWNER chat '+re.escape(key)+r'(?= Question:| TELEGRAM |$)')
        matches = [(span, block) for span, block in blocks
                   if subject.search(block.split('Answer verbatim:', 1)[0])]
        try:
            if not matches:
                raise ValueError('no owner answer')
            span, block = matches[-1]
            ref = 'ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
            verified = owner.block(ref)  # also checks Telegram channel evidence
            pair = PAIR.fullmatch(verified)
            if (verified != block or not pair or
                    pair[1].split(' TELEGRAM ', 1)[0] != key or
                    pair[2] != question or not pair[3].strip()):
                raise ValueError('owner answer does not bind the exact input question')
            item = dict(source=ref, verbatim=verified)
            if item not in instructions:
                instructions.append(item)
        except (OSError, ValueError, KeyError, TypeError):
            remaining.append(question)
    return dict(manifest, owner_instructions=instructions, open_questions=remaining)


def git(repo, *args):
    return subprocess.check_output(command(['-C', str(repo), *args]), env=environment())


def citations(row):
    """File citations, excluding proposed output paths and candidate packets."""
    outputs = set(row.get('expected_files', []) + row.get('new_files', []))
    refs = set()
    for key, value in row.items():
        if key in {'expected_files', 'new_files', 'rebase_files', 'lock_files'} or key.startswith('packet'):
            continue
        for match in REFERENCE.finditer(json.dumps(value, ensure_ascii=False)):
            prefix, path, bare = match.groups()
            kind = 'tasks' if prefix in {'tasks:', 'codex-tasks/'} else 'repo'
            path = path or bare
            # A prose sentence's final period is not part of a file path.
            path = path.rstrip('.')
            path = re.sub(r'@[0-9a-f]{64}$', '', path)
            if kind == 'repo' and path in outputs:
                continue
            refs.add((kind, path))
    return sorted(refs)


def cited_pin(value, path):
    """Honor a digest already supplied by a citation, rather than re-pin drift."""
    text = json.dumps(value, ensure_ascii=False)
    pins = set(re.findall(r'(?:tasks:|codex-tasks/)'+re.escape(path)+r'@([0-9a-f]{64})(?![0-9a-f])', text))
    def collect(item):
        source = item.get('source', item.get('evidence_url', ''))
        if isinstance(source, str) and source in {'tasks:'+path, 'codex-tasks/'+path}:
            for key in ('sha256', 'evidence_sha256'):
                if key in item:
                    if not isinstance(item[key], str) or not sources.HEX.fullmatch(item[key]):
                        raise ValueError('invalid plan source pin')
                    pins.add(item[key])
        return item
    json.loads(text, object_hook=collect)
    if len(pins) > 1:
        raise ValueError('conflicting plan source pins')
    return next(iter(pins), None)


def instructions(owner, sid, digest, questions):
    rows = []
    try:
        blocks = owner.blocks()
    except (OSError, ValueError, KeyError, TypeError) as error:
        questions.append(f'{sid}: [owner-reserved:missing-owner-authority] supply verified owner ledger/chain evidence ({error}).')
        return rows
    named = re.compile(r'(?<![A-Za-z0-9_.-])'+re.escape(sid)+r'(?![A-Za-z0-9_.-])')
    outbox = _clarification_state(owner)
    child_keys = {row['clarification']['child_key'] for row in (outbox or {}).values()
                  if isinstance(row, dict) and isinstance(row.get('clarification'), dict) and
                  isinstance(row['clarification'].get('child_key'), str)}
    child_subjects = [re.compile(r' OWNER chat '+re.escape(key)+r'(?= Question:| TELEGRAM |$)')
                      for key in child_keys]
    selected = [(span, block) for span, block in blocks
                if (span.split('-')[0] == '2328' or named.search(block)) and
                not any(subject.search(block.split('Answer verbatim:', 1)[0])
                        for subject in child_subjects)]
    # Always verify the fixed approval, even if it was absent from inventory.
    try:
        approval = owner.block(APPROVAL)
        if 'OWNER chat PLAN-APPROVAL v53 ' not in approval or digest not in approval:
            raise ValueError('L2328 does not bind the exact v53 plan bytes')
    except (OSError, ValueError, KeyError, TypeError) as error:
        questions.append(f'{sid}: [owner-reserved:missing-owner-authority] supply the verified PLAN-APPROVAL v53 at L2328 ({error}).')
        approval = None
    for span, block in selected:
        ref = 'ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
        if span.split('-')[0] == '2328' and approval is None:
            continue
        try:
            verified = owner.block(ref)
            if verified != block:
                raise ValueError('owner inventory changed during generation')
            # Match the example: retain the exact exchange, not trailing agent prose.
            exchange = re.search(r' Question: «[^»]+» Answer verbatim: «[^»]+»', block)
            if not exchange:
                raise ValueError('owner block lacks a verbatim question/answer')
            rows.append(dict(source=ref, verbatim=block[:exchange.end()]))
        except (OSError, ValueError, KeyError, TypeError) as error:
            questions.append(f'{sid}: [owner-reserved:missing-owner-authority] verify owner source {ref} ({error}).')
    return rows


def constraints(repo, base, sid, questions):
    rows, found = [], set()
    paths = ['AGENTS.md'] + sorted(git(repo, 'ls-tree', '-r', '--name-only', base, 'docs/agents').decode().splitlines())
    for path in paths:
        if path != 'AGENTS.md' and not path.endswith('.md'):
            continue
        try:
            text = git(repo, 'show', base+':'+path).decode('utf-8')
        except (subprocess.SubprocessError, UnicodeError) as error:
            questions.append(f'{sid}: [missing-primary-source] supply repository policy {path} at {base} ({error}).')
            continue
        for match in re.finditer(r'^## ([^\n]+)\n(.*?)(?=^## |\Z)', text, re.M | re.S):
            if match[1] in POLICY_SECTIONS:
                found.add(match[1])
                rows.append(dict(source='repo:'+path, verbatim=match[0].rstrip('\n')))
        # This canonical scope rule also governs when Scope Control is moved.
        for line in text.splitlines():
            if line.startswith('- Change only EXPECTED_FILES.'):
                found.add('Scope Control')
                rows.append(dict(source='repo:'+path, verbatim=line))
    for title in sorted(POLICY_SECTIONS - found):
        questions.append(f'{sid}: [missing-primary-source] where is the {title} policy at measured base {base}?')
    return rows


def source_context(sid, raw, owner, repo, base, tasks, state, context=None):
    from agreement_producer_parts.input_context import resolve
    return resolve(globals(), sid, raw, owner, repo, base, tasks, state, context)


def build(sid, raw, owner, repo, base, tasks, *, state=ROOT/'baloot-state', context=None):
    plan, row, owner, authority, evidence, _ = source_context(sid, raw, owner, repo, base, tasks, state, context)
    return manifest(sid, raw, owner, repo, base, tasks, plan, row, authority, evidence)


def manifest(sid, raw, owner, repo, base, tasks, plan, row, authority, overlays):
    plan_questions = list(row.get('open_questions') or [])
    questions = list(plan_questions)
    if not all(isinstance(q, str) for q in questions):
        raise ValueError('plan open_questions must contain strings')
    for key in ('owner_gate', 'additional_owner_gates', 'owner_gate_item', 'missing_fact', 'missing_facts'):
        if row.get(key):
            reason = 'missing-primary-source' if key in {'missing_fact', 'missing_facts'} else 'owner-reserved:missing-owner-authority'
            questions.append(f'{sid}: [{reason}] resolve plan {key}: '+json.dumps(row[key], ensure_ascii=False))
    if not row.get('objective'):
        questions.append(f'{sid}: [owner-reserved:missing-owner-authority] what is the owner-approved objective?')
    # New mini-replan objectives are not falsely presented as rows in v53.
    # Their exact chained bundle approval is primary evidence instead.
    if any(r['slice_id'] == sid for r in plan['slices']):
        evidence = [dict(source='tasks:'+sources.V53_FILE, sha256=hashlib.sha256(raw).hexdigest())]
    else:
        try:
            sources.plan_row(row['objective'], raw)
            evidence = [dict(source='tasks:'+sources.V53_FILE, sha256=hashlib.sha256(raw).hexdigest())]
        except ValueError:
            if not authority: raise ValueError('effective objective has no approved primary source')
            evidence = list(authority)
    evidence += [item for item in overlays if item not in evidence]
    for kind, path in citations(row):
        source = kind+':'+path
        try:
            if kind == 'tasks':
                sources.tasks_path(source)
                data = sources.read_regular(tasks, path)
                pin = hashlib.sha256(data).hexdigest()
                prior = cited_pin(row, path)
                if prior is not None:
                    sources.verified(data, prior)
                # Retain any prior plan pin; a changed source is a missing fact.
                if plan.get('owner_decisions_index') == 'codex-tasks/'+path:
                    sources.verified(data, plan.get('owner_decisions_index_sha256'))
                # resolve supplied the canonical reviewed row. Consumers independently
                # verify child declarations before accepting their captured bytes.
                item = dict(source=source, sha256=pin)
            else:
                sources.tasks_path('tasks:'+path)  # same exact-path contract
                data = git(repo, 'show', base+':'+path).decode('utf-8')
                if not data.strip():
                    raise ValueError('empty primary source')
                item = dict(source=source, verbatim=data)
            if item not in evidence:
                evidence.append(item)
        except (OSError, ValueError, UnicodeError, subprocess.SubprocessError) as error:
            questions.append(f'{sid}: [missing-primary-source] supply cited source {source} at '+(base if kind == 'repo' else 'its plan pin')+f' ({error}).')
    for ref in sorted({m[0] for m in LEDGER.finditer(json.dumps(row))}):
        try:
            block = owner.block(ref)
            evidence.append(dict(source=ref, verbatim=block))
        except (OSError, ValueError, KeyError, TypeError) as error:
            questions.append(f'{sid}: [owner-reserved:missing-owner-authority] supply verified cited owner source {ref} ({error}).')
    owners = instructions(owner, sid, hashlib.sha256(raw).hexdigest(), questions)
    owners += [item for item in authority if item not in owners]
    scope = constraints(repo, base, sid, questions) + [sources.acceptance_constraint()]
    manifest = answered_inputs(sid, dict(owner_instructions=owners, primary_evidence=evidence,
                                        scope_constraints=scope, open_questions=list(dict.fromkeys(questions))), owner)
    # Preserve exact legacy question bindings before adding a reason class. The
    # adopted plan's explicit decision gaps remain reserved; do not infer new ones.
    manifest['open_questions'] = [f'{sid}: [owner-reserved:plan-decision] {q}'
                                  if q in plan_questions else q for q in manifest['open_questions']]
    return answered_inputs(sid, manifest, owner)


def generate(sid, *, tasks=TASKS, repo=Path('/home/khalid/work/baloot-platform'),
             base=None, output_dir=None, state=ROOT/'baloot-state', owner=None, refresh=False,
             context=None, _refresh_lock_held=False):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', sid):
        raise ValueError('slice id must be a single safe filename')
    tasks = Path(tasks)
    output_dir = Path(output_dir) if output_dir is not None else tasks/'agreement-inputs'
    target = output_dir/(sid+'.json')
    if refresh:
        return refresh_inputs(sid, tasks, repo, base, output_dir, state, owner, context)
    # lexists preserves even a dangling link; no existing input is ever replaced.
    if os.path.lexists(target):
        return dict(status='existing', path=str(target))
    raw = sources.read_regular(tasks, sources.V53_FILE)
    plan = json.loads(sources.verified(raw, sources.V53_SHA256))
    base = git(repo, 'rev-parse', (base or 'origin/main')+'^{commit}').decode().strip()
    if not re.fullmatch('[0-9a-f]{40}', base):
        raise ValueError('base must resolve to a full commit')
    if owner is None or any((context or {}).get(k) is not None for k in ('ledger', 'chain')):
        from agreement_producer_parts.input_context import current_owner
        owner = current_owner(plan, state, tasks, owner, context)
    manifest = build(sid, raw, owner, repo, base, tasks, state=state, context=context)
    data = (json.dumps(manifest, ensure_ascii=False, indent=2)+'\n').encode('utf-8')
    from agreement_producer_parts.input_context import publish
    status = publish(output_dir, sid, data, manifest, base, _refresh_lock_held)
    return dict(status=status, path=str(target), base=base, open_questions=manifest['open_questions'])


def refresh_inputs(sid, tasks, repo, base, directory, state, owner, context=None):
    """Version 2 refresh: generated projection changes; additions stay in custody.

    Content-addressed provenance is published before the atomic manifest switch.
    A crash leaves either version readable, with its original bytes retained.
    Legacy adoption removes only the exact obsolete generator question; all other
    unclassified content is an addition and must still validate at consumption.
    """
    from agreement_producer import atomic_json
    directory.mkdir(parents=True, exist_ok=True)
    target = directory/(sid+'.json')
    with os.fdopen(os.open(directory/('.'+sid+'.refresh.lock'),
                           os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        created = not os.path.lexists(target)
        if created:
            generate(sid, tasks=tasks, repo=repo, base=base, output_dir=directory, state=state, owner=owner,
                     context=context, _refresh_lock_held=True)
        raw = sources.read_regular(directory, target.name)
        try:
            old = json.loads(raw)
        except ValueError:
            return dict(status='existing', path=str(target))
        keys = ('owner_instructions', 'primary_evidence', 'scope_constraints', 'open_questions')
        if (not isinstance(old, dict) or set(old) != set(keys) or
                not all(isinstance(old[k], list) for k in keys) or
                (dict(source='tasks:'+sources.V53_FILE, sha256=sources.V53_SHA256) not in old['primary_evidence'] and
                 not any(isinstance(r, dict) and r.get('source') == APPROVAL for r in old['owner_instructions']))):
            return dict(status='existing', path=str(target))
        plan_raw = sources.verified(sources.read_regular(tasks, sources.V53_FILE), sources.V53_SHA256)
        plan = json.loads(plan_raw)
        history = directory/'.history'/sid
        if history.is_symlink() or history.parent.is_symlink(): raise ValueError('symlinked input history')
        prior_name = hashlib.sha256(raw).hexdigest()+'.generated.json'
        prior = {}
        if history.exists():
            try:
                try:
                    record = json.loads(sources.read_regular(history, prior_name))
                except FileNotFoundError:
                    # An authorized addition changes manifest bytes, but does
                    # not turn the previous generated projection into additions.
                    record = json.loads(sources.read_regular(history, 'current.generated.json'))
                if record['version'] != 2: raise ValueError('unknown input refresh version')
                prior = record['generated']
            except FileNotFoundError:
                pass
        base = git(repo, 'rev-parse', (base or 'origin/main')+'^{commit}').decode().strip()
        if not re.fullmatch('[0-9a-f]{40}', base): raise ValueError('base must resolve to a full commit')
        if owner is None or any((context or {}).get(k) is not None for k in ('ledger', 'chain')):
            from agreement_producer_parts.input_context import current_owner
            owner = current_owner(plan, state, tasks, owner, context)
        plan, row, owner, authority, overlays, artifact_read = source_context(sid, plan_raw, owner, repo, base, tasks, state, context)
        obsolete = (sid+': what measurable acceptance or cited primary source establishes completion of objective '+
                    json.dumps(row['objective'], ensure_ascii=False)+'?')
        fresh = manifest(sid, plan_raw, owner, repo, base, tasks, plan, row, authority, overlays)
        # Resolve the old exact question before retiring it, retaining its verified
        # answer even when the new policy no longer asks that question.
        answered = answered_inputs(sid, old, owner)
        merged = {k:list(fresh[k]) for k in keys}
        for key in keys:
            for item in answered[key]:
                if key == 'open_questions' and item == obsolete: continue
                if item not in prior.get(key, []) and item not in merged[key]:
                    merged[key].append(item)
        # Retained additions cannot bypass current authority/source verification.
        def read(source, digest=None):
            if source.startswith('ledger:'): return owner.block(source)
            if source.startswith('tasks:'):
                return sources.verified(sources.read_regular(tasks, sources.tasks_path(source)), digest)
            if source.startswith('repo:'): return git(repo, 'show', base+':'+source[5:]).decode()
            if artifact_read is not None and source.startswith('https://github.com/'):
                return artifact_read(source).decode()
            return sources.primary_special(source, digest)
        if artifact_read is not None:
            from agreement_producer_parts.task_context import VerifiedPrimary
            read = VerifiedPrimary(read, artifact_read.provider, sid, base)
        generated = dict(fresh, open_questions=list(fresh['open_questions']))
        for key in keys[:-1]:
            for item in merged[key]:
                try:
                    if key == 'owner_instructions' and not item['source'].startswith('ledger:'):
                        raise ValueError('owner instruction must cite chained owner chat')
                    sources.validate_row(key, item, row['objective'], read)
                except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
                    reason = 'owner-reserved:missing-owner-authority' if key == 'owner_instructions' else 'missing-primary-source'
                    question = f'{sid}: [{reason}] retained {key} requires reconciliation: {error}'
                    merged['open_questions'].append(question)
                    generated['open_questions'].append(question)
        merged['open_questions'] = list(dict.fromkeys(merged['open_questions']))
        data = (json.dumps(merged, ensure_ascii=False, indent=2)+'\n').encode()
        if history.is_symlink() or history.parent.is_symlink(): raise ValueError('symlinked input history')
        history.mkdir(parents=True, exist_ok=True)
        archive = history/(hashlib.sha256(raw).hexdigest()+'.json')
        # No-replace retention; verify any existing copy instead of overwriting it.
        try:
            with archive.open('xb') as stream:
                stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        except FileExistsError:
            if sources.read_regular(history, archive.name) != raw: raise ValueError('input archive changed')
        record = dict(version=2, base=base, generated=generated)
        atomic_json(history/(hashlib.sha256(data).hexdigest()+'.generated.json'), record)
        if sources.read_regular(directory, target.name) != raw: raise ValueError('inputs changed during refresh')
        if data != raw:
            with tempfile.NamedTemporaryFile(dir=directory, prefix='.'+sid+'-', delete=False) as stream:
                temp = Path(stream.name)
                stream.write(data); stream.flush(); os.fsync(stream.fileno())
            try: os.replace(temp, target)
            finally: temp.unlink(missing_ok=True)
        atomic_json(history/'current.generated.json', record)
        return dict(status='created' if created else 'refreshed', version=2, path=str(target), base=base,
                    archive=str(archive), open_questions=merged['open_questions'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--slice-id', required=True)
    parser.add_argument('--tasks', type=Path, default=TASKS)
    parser.add_argument('--repo', type=Path, default=Path('/home/khalid/work/baloot-platform'))
    parser.add_argument('--base', help='measured producer base; defaults to local origin/main')
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--state', type=Path, default=ROOT/'baloot-state')
    parser.add_argument('--refresh', action='store_true', help='refresh generated inputs, retaining additions and old bytes')
    for name in ('plan', 'ledger', 'chain', 'completions'):
        parser.add_argument('--'+name, type=Path)
    parser.add_argument('--comment-command-json')
    args = parser.parse_args(argv)
    try:
        from agreement_producer_parts.input_context import options
        result = sources.generate_inputs(args.slice_id, tasks=args.tasks, repo=args.repo,
                                        base=args.base, output_dir=args.output_dir, state=args.state, refresh=args.refresh, context=options(args))
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print('AGREEMENT INPUTS: '+str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
