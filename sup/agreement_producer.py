"""Packet agreement production. All admission remains in packet_agreement.check.

Round 1 remains independent and immutable. Later isolated revisions consume both
latest positions in turn. Only strict-field consensus or a verified owner
selection proceeds to two explicit assents to identical final bytes and publication.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import hashlib
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import uuid

import packet_agreement as pa
import agreement_sources as sources
from plan_errors import Fatal
from isolation_audit import verify
from isolation_policy import surface, POSITION_HOSTS
import agreement_debate as debate
from packet_fields import pilot_branches

ISSUE_URL = 'https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527'
COMMENT_URL = 'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-'
PROVENANCE = 'owner/roadmap/primary evidence only; no packet-derived scope or approach'
EVIDENCE_KEYS = {'owner_instructions', 'primary_evidence', 'scope_constraints', 'open_questions'}
# Reject packet blocks even inside an otherwise correctly typed extract.
PACKET_HEADER = re.compile(r'(?m)^\s*(?:ISSUE_NUMBER|TASK_CODE|TASK_TITLE|EXPECTED_FILES|APPROACH|WORK_BRANCH|PR_BODY|MEASURED_BASE):')


def fixed_text(path, text):
    """Resume immutable outputs only when they equal their rederived bytes."""
    path = Path(path)
    if path.exists():
        if path.is_symlink() or path.read_text() != text:
            raise ValueError('fixed finalization output differs: '+path.name)
    else:
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.fixed-')
        try:
            with os.fdopen(fd, 'w') as out:
                out.write(text); out.flush(); os.fsync(out.fileno())
            os.link(tmp, path)
        finally:
            Path(tmp).unlink(missing_ok=True)


def write_doc(path, metadata, body=''):
    fixed_text(path, '```json\n'+json.dumps(metadata, ensure_ascii=False, indent=2)+'\n```\n'+body)


def atomic_json(path, data):
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.'+path.name+'-')
    try:
        with os.fdopen(fd, 'w') as out:
            json.dump(data, out, ensure_ascii=False, indent=2); out.write('\n')
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def publish_github(directory, metadata, request):
    """Reconcile uncertain comment allocation before another POST."""
    intent = directory/'publication-intent.json'
    allocation = directory/'publication.json'
    if not intent.exists(): atomic_json(intent, dict(marker='<!-- agreement-operation:'+uuid.uuid4().hex+' -->',
                                                    legacy_allocation=allocation.exists()))
    operation = json.loads(intent.read_text()); marker = operation['marker']
    if allocation.exists():
        row = json.loads(allocation.read_text())
    else:
        pages = json.loads(request(['api', 'repos/Khalid9814/baloot-platform/issues/1527/comments', '--paginate', '--slurp']))
        matches = [r for page in pages for r in page if marker in r.get('body', '')]
        if len(matches) > 1: raise ValueError('ambiguous publication allocation')
        row = matches[0] if matches else json.loads(request(['api', '--method', 'POST',
                  'repos/Khalid9814/baloot-platform/issues/1527/comments', '-f', 'body='+marker]))
        atomic_json(allocation, row)
    if row.get('issue_url') != ISSUE_URL or row.get('html_url') != COMMENT_URL+str(row['id']):
        raise ValueError('publication allocation is not on #1527')
    expected = dict(metadata, posted_comment_url=row['html_url'])
    if (directory/'agreement.md').exists():
        if pa.document(directory/'agreement.md')[0] != expected:
            raise ValueError('fixed publication metadata differs')
    else:
        write_doc(directory/'agreement.md', expected, marker+'\n')
    body = (directory/'agreement.md').read_text()
    current = json.loads(request(['api', 'repos/Khalid9814/baloot-platform/issues/comments/'+str(row['id'])]))
    if current.get('body') != body:
        legacy_pending = operation.get('legacy_allocation') and current.get('body') == row.get('body')
        if marker not in current.get('body', '') and not legacy_pending:
            raise ValueError('publication operation marker differs')
        atomic_json(directory/'publication-body.json', dict(body=body))
        request(['api', '--method', 'PATCH', 'repos/Khalid9814/baloot-platform/issues/comments/'+str(row['id']),
                 '--input', str(directory/'publication-body.json')])
    current = json.loads(request(['api', 'repos/Khalid9814/baloot-platform/issues/comments/'+str(row['id'])]))
    if current.get('body') != body or current.get('issue_url') != ISSUE_URL:
        raise ValueError('publication readback differs')


def build_inputs(s, evidence, base, owner_source, primary_source):
    if not re.fullmatch(r'[0-9a-f]{40}', base):
        raise ValueError('base must be a full repository commit identity')
    if not evidence:
        raise ValueError('missing owner intent/source-backed evidence')
    if set(evidence) != EVIDENCE_KEYS:
        raise ValueError('inputs must exclude packet fields; supply only typed evidence')
    if not isinstance(s.get('objective'), str) or not s['objective'].strip():
        raise ValueError('missing owner intent/objective')
    for key in ('owner_instructions', 'primary_evidence', 'scope_constraints'):
        rows = evidence[key]
        if not isinstance(rows, list) or not rows:
            raise ValueError('missing owner intent/evidence: '+key)
        source = owner_source if key == 'owner_instructions' else primary_source
        for row in rows:
            sources.validate_row(key, row, s['objective'], source)
            if 'verbatim' in row and PACKET_HEADER.search(row['verbatim']):
                raise ValueError('packet leaked into inputs')
    # The same recorded administrative default is consumed by prep.sh. It is
    # scope evidence, never inferred from a roadmap row or an agent's position.
    evidence = dict(evidence, scope_constraints=list(evidence['scope_constraints']))
    if sources.issue_constraint() not in evidence['scope_constraints']:
        evidence['scope_constraints'].append(sources.issue_constraint())
    questions = evidence['open_questions']
    if not isinstance(questions, list) or not all(isinstance(q, str) for q in questions):
        raise ValueError('open_questions must be a list of strings')
    if any(PACKET_HEADER.search(q) for q in questions) or PACKET_HEADER.search(s['objective']):
        raise ValueError('packet leaked into inputs')
    return dict(base=base, roadmap_row={k:s.get(k) for k in ('slice_id', 'row', 'title')},
                objective_intent=s['objective'], provenance=PROVENANCE, **evidence)


def approved_evidence(s, plan_path, owner, primary_source):
    """Bootstrap from a hash-bound approved plan, never from a candidate packet.

    A later/edited plan without its own chained approval does not inherit intent.
    Explicit per-slice manifests can supply additional primary/owner extracts.
    """
    raw = Path(plan_path).read_bytes(); digest = hashlib.sha256(raw).hexdigest()
    saved = json.loads(raw)
    original = next((row for row in saved['slices'] if row['slice_id'] == s['slice_id']), None)
    if original != s: raise ValueError('slice differs from the owner-approved plan')
    from plan_owner import CHAIN
    blocks = owner.blocks()
    approvals = [(span, block) for span, block in blocks if 'OWNER chat PLAN-APPROVAL' in block and digest in block]
    if len(approvals) != 1: raise ValueError('missing unambiguous hash-bound owner plan intent')
    stamp = CHAIN.OWNER.match(approvals[0][1])[1]
    owner.approved('PLAN-APPROVAL', dict(evidence_url='ledger:'+stamp+'#L'+approvals[0][0].split('-')[0]))
    selected = [approvals[0]]
    # Only the slice's explicit references/named owner records are included.
    cited = set(re.findall(r'ledger:('+CHAIN.STAMP+r')', json.dumps(s)))
    for span, block in blocks:
        ts = CHAIN.OWNER.match(block)[1]
        if ts in cited or re.search(r'(?<![A-Za-z0-9_.-])'+re.escape(s['slice_id'])+r'(?![A-Za-z0-9_.-])', block):
            if (span, block) not in selected: selected.append((span, block))
    instructions = []
    for span, block in selected:
        owner.block('ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0])
        words = re.search(r' Question: «[^»]+» Answer verbatim: «[^»]+»', block)
        if not words: raise ValueError('referenced OWNER record has no verbatim question/answer')
        # Keep the record identity and owner's exact exchange; agent annotations
        # following the answer are not instructions to a position writer.
        instructions.append(dict(source='ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0],
                                 verbatim=block[:words.end()]))
    # Referenced transcriptions are indexes, never authority. Use their ledger
    # citations to retrieve actual chained OWNER exchanges, excluding agent prose
    # and all packet/scope suggestions in the transcription itself.
    cited_lines = set()
    documents, questions = [], list(s.get('open_questions', []))
    for name in re.findall(r'codex-tasks/([A-Za-z0-9_.-]+\.md)', s['objective']):
        if saved.get('owner_decisions_index') != 'codex-tasks/'+name or not saved.get('owner_decisions_index_sha256'):
            questions.append('Owner must supply a sha256-pinned tasks:'+name+' source document.')
            continue
        row = dict(source='tasks:'+name, sha256=saved['owner_decisions_index_sha256'])
        raw = sources.validate_row('primary_evidence', row, s['objective'], primary_source)
        documents.append(row)
        cited_lines.update(int(n) for n in re.findall(r'claude-ledger\.md:([0-9]+)', raw.decode('utf-8')))
    primary = []
    for span, block in blocks:
        start, end = map(int, span.split('-'))
        if not any(start <= line <= end for line in cited_lines): continue
        words = re.search(r' Question: «[^»]+» Answer verbatim: «[^»]+»', block)
        if words:
            owner.block('ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+str(start))
            primary.append(dict(source='ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+str(start),
                                verbatim=block[:words.end()]))
    readme = primary_source('repo:README.md')
    agents = primary_source('repo:AGENTS.md')
    match = re.search(r'^## Scope Control\n.*?(?=^## |\Z)', agents, re.M | re.S)
    if not match:
        match = re.search(r'^.*(?:Change only EXPECTED_FILES|Only files listed in EXPECTED_FILES).*$' , agents, re.M)
    if not match: raise ValueError('missing repository scope constraints at the base')
    return dict(owner_instructions=instructions,
                primary_evidence=primary+[dict(source='repo:README.md', verbatim='\n\n'.join(readme.split('\n\n')[:2])),
                                  dict(source='repo:AGENTS.md', verbatim=agents.split('\n\n', 1)[0])]+documents,
                scope_constraints=[dict(source='repo:AGENTS.md', verbatim=match[0].rstrip())],
                open_questions=questions)


@lru_cache(maxsize=1)
def chooser():
    from importlib.util import spec_from_file_location, module_from_spec
    spec = spec_from_file_location('agreement_plan_next', Path(__file__).with_name('plan-next.py'))
    module = module_from_spec(spec); spec.loader.exec_module(module)
    return module


def headers(body):
    """Use the chooser's existing section reader, including duplicate rejection."""
    keys = set(re.findall(r'^([A-Z][A-Z0-9_ -]*):', body, re.M))
    return {key:chooser().section(body.splitlines(), key) for key in keys}


def exact_files(body):
    paths, bad = chooser().parse_expected(body.splitlines())
    if paths is None or bad or not paths:
        raise ValueError('EXPECTED_FILES header missing or not an exact list: '+ '; '.join(bad or ['nonempty exact file set required']))
    return set(paths)


def position_checks(directory, base, number=1, reject=True):
    """Verify launcher proof before any reconciliation; full check runs before posting."""
    ih = pa.sha(directory/'inputs.md'); runs = set(); instances = set(); bodies = {}
    for agent in ('Codex', 'Claude'):
        work = debate.position_directory(directory, agent, number)
        name = agent.lower()+'-position.md'
        try:
            meta, body = pa.document(work/name)
            ev = work/(agent.lower()+'-isolation'); receipt = verify(ev)
            cfg = json.loads((ev/'config.json').read_text())
            pa.require(meta.get('author') == agent and meta.get('fresh') is True and
                       meta.get('role') == ('independent-position' if number == 1 else 'revised-position') and
                       meta.get('attestation') == (pa.ATTESTATION if number == 1 else debate.REVISION_ATTESTATION) and
                       'dry_run' not in meta,
                       'fresh independent position required')
            pa.require(meta.get('inputs_sha256') == ih and cfg.get('position') == dict(base=base, inputs_sha256=ih, **({} if number == 1 else
                           dict(round=number, revision_sha256=pa.sha(work/'revision.json')))),
                       'position inputs/base differs')
            pa.require(meta.get('run_id') == receipt['run_id'] and receipt['run_id'] not in runs,
                       'position run reused/differs')
            pa.require(meta.get('instance_id') and meta['instance_id'] not in instances and
                       cfg.get('instance_id') == meta['instance_id'] and cfg.get('position_agent') == agent,
                       'position instance/agent differs')
            pa.require(cfg.get('profile') == 'position' and cfg.get('extra_mounts', []) == [] and
                       set(cfg['hosts']) <= POSITION_HOSTS | {'mcp.context7.com', 'api.anthropic.com'} and
                       surface(cfg) == {k:cfg[k] for k in ('mounts', 'skeleton_dirs')}, 'position surface differs')
            pa.require(meta.get('time') == cfg.get('position_time') and
                       re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z', meta.get('time', '')) and
                       (ev/'answer.sha256').read_text().strip() == pa.sha(work/name), 'position output/time differs')
            try:
                pa.validate_position(body)
            except ValueError as error:
                raise ValueError(agent+' malformed position: '+str(error)) from error
            if work != directory:
                debate.check_revision(meta, body, json.loads((work/'revision.json').read_text()), agent)
            if sources.packet_evidence(body):
                raise ValueError('EVIDENCE_FILE is supplied by the pilot only')
            measured = headers(body)
            if 'MEASURED_BASE' in measured and (measured['MEASURED_BASE'] is None or measured['MEASURED_BASE'].strip() != base):
                raise ValueError('position measured base differs')
            runs.add(receipt['run_id']); instances.add(meta['instance_id']); bodies[agent] = body
        except (OSError, ValueError, KeyError, TypeError):
            rejected = pa.retain_rejected(work/name, work/(agent.lower()+'-position.rejected.md')) if reject else None
            if rejected is not None:
                (work/name).unlink()
            raise
    return bodies


class Disagreement(ValueError):
    pass


class PublicationPending(Exception):
    pass


class Producer:
    def __init__(self, state, agreements, base, owner_source, primary_source,
                 launch, review, publish, comment, dry_run, candidate_source=None, owner=None, ask_owner=None):
        self.state, self.agreements, self.base = Path(state), Path(agreements), base
        self.owner_source, self.primary_source = owner_source, primary_source
        self.launch, self.review, self.publish = launch, review, publish
        self.comment, self.dry_run, self.candidate_source = comment, dry_run, candidate_source
        self.owner = owner
        self.ask_owner = ask_owner

    def validate(self, directory, s, packet, comment=None):
        # Scope authority is needed for production/admission, not health telemetry.
        from plan_scope import effective_expected_files
        scope = effective_expected_files(s,self.owner)
        if scope['error']:raise ValueError(scope['error'])
        if scope['expected_files'] and exact_files(Path(packet).read_text()) != set(scope['expected_files']):
            raise ValueError('packet files differ from effective plan scope: '+json.dumps(scope))
        recorded = pa.document(Path(directory)/'agreement.md')[0].get('plan_scope')
        if (recorded is not None or scope['evidence_url']) and recorded != scope:
            raise ValueError('agreement plan-scope receipt differs from current owner decision')
        if s.get('scope_resolution'):
            from packet_agreement import sha
            if sha(packet)!=s['scope_resolution']['packet_sha256'] or self.base!=s['scope_resolution']['base']:
                raise ValueError('agreement packet differs from reviewed scope resolution')
        return pa.check(directory, s['slice_id'], packet, self.base, comment or self.comment,
                        self.owner_source, require_candidate=s.get('packet_state') != 'TO_WRITE' or bool(s.get('packet_source')),
                        primary_source=self.primary_source, slice_intent=s,
                        candidate_source=self.candidate_source if s.get('packet_state') == 'EXISTING' else None, owner=self.owner)

    def local_validate(self, directory, s, metadata):
        # The unchanged validator checks ALL local evidence before the first API
        # write. The sentinel callback refuses publication; it never attests a post.
        with tempfile.TemporaryDirectory(prefix='agreement-preflight-') as tmp:
            d = Path(tmp)/'round'; shutil.copytree(directory, d)
            (d/'agreement.md').unlink(missing_ok=True)
            write_doc(d/'agreement.md', dict(metadata, posted_comment_url=COMMENT_URL+'0'))
            def pending(_): raise PublicationPending()
            try:
                self.validate(d, s, d/'packet.md', pending)
            except PublicationPending:
                return
            raise ValueError('publication preflight did not reach the authoritative comment read')

    def produce(self, s, evidence, retry=False, candidate=None, original=None):
        sid = s['slice_id']
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', sid):
            raise ValueError('unsafe slice id')
        if s.get('kind') != 'PR' or s.get('status') not in ('TODO', 'QUEUED'):
            raise ValueError('slice is not an executable PR')
        self.state.mkdir(parents=True, exist_ok=True); self.agreements.mkdir(parents=True, exist_ok=True)
        rounds = self.agreements/'.rounds'/sid; rounds.mkdir(parents=True, exist_ok=True)
        # Scope authority is needed for production/admission, not health telemetry.
        from plan_scope import effective_expected_files
        scope = effective_expected_files(s,self.owner)
        signature = hashlib.sha256(json.dumps(dict(slice=s, evidence=evidence, base=self.base, plan_scope=scope), sort_keys=True).encode()).hexdigest()
        current = self.agreements/sid
        if current.is_symlink(): raise ValueError('agreement directory is a symlink')
        installed = self.packet_path(s)
        if (current/'agreement.md').is_file():
            try:
                self.validate(current, s, installed)
                if pa.document(current/'inputs.md')[0] == build_inputs(s, evidence, self.base, self.owner_source, self.primary_source):
                    # Installation may have committed before the process died,
                    # leaving only completion bookkeeping to reconcile.
                    saved = rounds/'last.json'
                    row = json.loads(saved.read_text()) if saved.exists() else {}
                    if row.get('signature') == signature:
                        row.update(status='agreed'); row.pop('reason', None)
                        directory = Path(row['directory'])
                        if directory.parent != rounds or directory.is_symlink():
                            raise ValueError('unsafe completed debate directory')
                        atomic_json(directory/'status.json', row)
                        atomic_json(current/'status.json', row); atomic_json(saved, row)
                        (self.state/('ESCALATE-agreement-'+sid)).unlink(missing_ok=True)
                    return dict(status='agreed', directory=str(current), reused=True, plan_scope=scope)
            except (OSError, ValueError, KeyError, TypeError):
                pass
        last = rounds/'last.json'
        previous = json.loads(last.read_text()) if last.exists() else None
        same = bool(previous and previous['signature'] == signature)
        consensus_resume = bool(same and (Path(previous['directory'])/'debate.json').is_file() and
                                ((previous['status'] in ('failed', 'agreed') and previous.get('rounds') and
                                  previous['rounds'][-1]['status'] == 'agreed') or
                                 previous.get('finalizing') or (Path(previous['directory'])/'finalization.json').exists()))
        resume = bool(same and previous['status'] == 'owner-decision') or consensus_resume
        if previous and not retry and previous['signature'] == signature and previous['status'] == 'escalated':
            return previous
        directory = Path(previous['directory']) if resume else rounds/('round-'+uuid.uuid4().hex)
        if resume and (directory.parent != rounds or directory.is_symlink() or
                       not re.fullmatch(r'round-[0-9a-f]{32}', directory.name)):
            raise ValueError('unsafe saved debate directory')
        if not resume: directory.mkdir()
        status = dict(previous) if resume else dict(status='failed', directory=str(directory), signature=signature,
                                                   slice_id=sid, plan_scope=scope, rounds=[])
        active = directory
        awaiting_owner = resume and not consensus_resume
        try:
            if scope['error']: raise Disagreement(scope['error'])
            inputs = build_inputs(s, evidence, self.base, self.owner_source, self.primary_source)
            if not scope['expected_files']:
                raise Disagreement('pilot requires effective expected_files before debate')
            if resume:
                audit = json.loads((directory/'debate.json').read_text())
                awaiting_owner = False
                pa.require(audit['slice'] == s and audit['rounds'] == status['rounds'] and
                           pa.document(directory/'inputs.md')[0] == inputs, 'saved debate inputs/slice/rounds differ')
                bodies = debate.verify_audit(directory, sid, self.base, scope, None)
                decision = None
                if consensus_resume:
                    if audit['resolution'] == 'owner':
                        decision = debate.selection(self.owner, sid, directory)
                        pa.require(decision == audit['owner_selection'], 'saved owner selection differs')
                else:
                    awaiting_owner = True
                    decision = debate.selection(self.owner, sid, directory)
                    if decision is None:
                        self.queue_owner(directory, sid, status)
                        atomic_json(directory/'status.json', status); atomic_json(last, status)
                        return status
                    awaiting_owner = False
            else:
                write_doc(directory/'inputs.md', inputs)
                sources.snapshot_evidence(directory, inputs, self.primary_source)
                for number in range(1, debate.MAX_ROUNDS+1):
                    active = directory if number == 1 else directory/f'round-{number}'
                    if number > 1:
                        active.mkdir()
                        shutil.copyfile(directory/'inputs.md', active/'inputs.md')
                        sources.snapshot_evidence(active, inputs, self.primary_source)
                        with (active/'revision.json').open('x') as out:
                            json.dump(dict(round=number, positions=bodies, pilot_scope=scope), out, ensure_ascii=False, indent=2)
                    # Round 1 has no peer context. Revisions are sequential so
                    # reciprocal adoption cannot just swap two different texts.
                    fixed = debate.inventory(directory)
                    for agent in ('Codex', 'Claude'):
                        work = active
                        if number > 1:
                            work = active/agent.lower(); work.mkdir()
                            shutil.copyfile(active/'inputs.md', work/'inputs.md')
                            sources.snapshot_evidence(work, inputs, self.primary_source)
                            latest = dict(bodies)
                            if agent == 'Claude':
                                latest['Codex'] = pa.document(debate.position_directory(active, 'Codex', number)/'codex-position.md')[1]
                            atomic_json(work/'revision.json', dict(round=number, positions=latest, pilot_scope=scope))
                        try:
                            self.launch(work, agent)
                        except (OSError, ValueError, KeyError, TypeError, RuntimeError, Fatal, subprocess.SubprocessError):
                            position = work/(agent.lower()+'-position.md')
                            rejected = pa.retain_rejected(position, work/(agent.lower()+'-position.rejected.md'))
                            if rejected is not None: position.unlink()
                            raise
                        for name, digest in fixed.items():
                            if pa.sha(directory/name) != digest:
                                raise ValueError('fixed debate file changed during launch: '+name)
                        # The second launcher cannot change the first launcher's answer/evidence.
                        fixed = debate.inventory(directory)
                    bodies = position_checks(active, self.base, number)
                    d = directory/f'round-{number}'
                    if number == 1:
                        shutil.copytree(directory, d, ignore=shutil.ignore_patterns('round-*'))
                    delta = debate.differences(bodies, scope)
                    row = dict(round=number, status='agreed' if not delta and debate.resolved(bodies, scope) else 'disagreed',
                               differences=delta, files=debate.inventory(d))
                    status['rounds'].append(row)
                    atomic_json(d/'status.json', row)
                    audit = dict(slice=s, rounds=status['rounds'], resolution='consensus', protocol=debate.CONVERGENCE_PROTOCOL)
                    atomic_json(directory/'debate.json', audit)
                    if inputs['open_questions']:
                        raise Disagreement('open owner intent/game-rule questions: '+repr(inputs['open_questions']))
                    if row['status'] == 'agreed': break
                decision = None
                if status['rounds'][-1]['status'] != 'agreed':
                    for choice, agent in (('A', 'Codex'), ('B', 'Claude')):
                        text = debate.proposal(s, scope, bodies[agent], self.base, inputs)
                        with (directory/('owner-'+choice+'.md')).open('x') as out: out.write(text)
                    atomic_json(directory/'owner-candidates.json', dict(slice_id=sid, base=self.base,
                                inputs_sha256=pa.sha(directory/'inputs.md'),
                                packets={c:pa.sha(directory/('owner-'+c+'.md')) for c in ('A', 'B')}))
                    audit['resolution'] = 'owner-decision'
                    atomic_json(directory/'debate.json', audit)
                    status.update(status='owner-decision', reason='no agreement after round 5')
                    self.owner_question(directory, sid, bodies, scope)
                    self.queue_owner(directory, sid, status)
                    atomic_json(directory/'status.json', status); atomic_json(last, status)
                    return status
            chosen = bodies['Codex'] if decision is None else bodies[{'A':'Codex', 'B':'Claude'}[decision['choice']]]
            if not debate.resolved(bodies, scope, legacy=audit.get('protocol') is None):
                raise Disagreement('latest positions have unresolved owner/game questions')
            audit.update(resolution='owner' if decision else 'consensus')
            if decision: audit['owner_selection'] = decision
            atomic_json(directory/'debate.json', audit)
            status.update(status='failed', finalizing=True)
            atomic_json(last, status)  # durable resume intent precedes the first final output
            # Candidates enter only AFTER both isolated positions have been fixed.
            if candidate is not None:
                fixed_text(directory/'candidate-packet.md', Path(candidate).read_text())
            if original is not None:
                fixed_text(directory/'original-packet.md', original)
            proposal = debate.proposal(s, scope, chosen, self.base, inputs, legacy=audit.get('protocol') is None)
            pa.complete_packet(proposal, sid)
            debate.verify_audit(directory, sid, self.base, scope, proposal, self.owner)
            proposed = directory/'proposed-packet.md'; fixed_text(proposed, proposal)
            binding = dict(signature=signature, proposal_sha256=pa.sha(proposed),
                           debate_sha256=pa.sha(directory/'debate.json'))
            fixed_text(directory/'finalization.json', json.dumps(binding, sort_keys=True))
            status['status'] = 'failed'
            atomic_json(last, status)  # intent survives process death at any later boundary
            before = {str(p.relative_to(directory)):pa.sha(p) for p in directory.rglob('*') if p.is_file()}
            reviews = []
            for agent in ('Codex', 'Claude'):
                assent = directory/(agent.lower()+'-assent.md')
                review = pa.document(assent)[0] if assent.exists() else self.review(directory, agent, proposed)
                write_doc(assent, review)
                reviews.append(review)
            if any(pa.sha(directory/name) != digest for name, digest in before.items()):
                raise ValueError('fixed positions/proposal changed during reconciliation')
            for agent, review in zip(('Codex', 'Claude'), reviews):
                if (review.get('author') != agent or review.get('packet_sha256') != pa.sha(proposed) or
                        review.get('verdict') != 'agree' or review.get('questions') != [] or not review.get('reason')):
                    raise Disagreement(agent+' did not explicitly assent to the final bytes: '+json.dumps(review))
            # No final exists until both fixed positions and explicit assents exist.
            fixed_text(directory/'packet.md', proposal)
            compared = {agent+'-position.md': pa.sha(debate.position_directory(directory, agent, 1)/(agent+'-position.md'))
                        for agent in ('codex', 'claude')}
            if (directory/'candidate-packet.md').exists():
                compared['candidate-packet.md'] = pa.sha(directory/'candidate-packet.md')
            comparison = dict(inputs_sha256=pa.sha(directory/'inputs.md'), packet_sha256=pa.sha(proposed),
                              positions={k:v for k,v in compared.items() if k != 'candidate-packet.md'},
                              compared=compared, resolution='owner' if decision else 'consensus', reviews=reviews,
                              debate_sha256=pa.sha(directory/'debate.json'))
            if decision:
                comparison['owner_selection'] = decision
            if original is not None: comparison['original_packet_sha256'] = pa.sha(directory/'original-packet.md')
            write_doc(directory/'comparison.md', comparison, 'Both fixed positions and any candidate were compared against the proposed final.\n'+
                      '\n'.join(r['author']+': '+r['reason'] for r in reviews)+'\n')
            metadata = dict(slice_id=sid, inputs_sha256=comparison['inputs_sha256'], packet_sha256=pa.sha(proposed),
                            comparison_sha256=pa.sha(directory/'comparison.md'), assents=['Codex: agree', 'Claude: agree'],
                            plan_scope=scope)
            self.local_validate(directory, s, metadata)
            dry_receipt = directory/'final-dry-run.json'
            dry_binding = json.dumps(binding, sort_keys=True)
            if not dry_receipt.exists(): self.dry_run(directory/'packet.md')
            fixed_text(dry_receipt, dry_binding)
            self.publish(directory, metadata)
            self.validate(directory, s, directory/'packet.md')
            # Publish a flat non-symlink projection for the existing validator. Old
            # projections are moved intact, never written over a position.
            staging = Path(tempfile.mkdtemp(dir=self.agreements, prefix='.publish-'))
            shutil.copytree(directory, staging, dirs_exist_ok=True)
            if current.exists(): current.rename(rounds/('previous-'+uuid.uuid4().hex))
            staging.rename(current)
            installed.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=installed.parent, prefix='.agreement-packet-')
            try:
                with os.fdopen(fd, 'wb') as out: out.write((directory/'packet.md').read_bytes())
                os.replace(tmp, installed)
            finally:
                Path(tmp).unlink(missing_ok=True)
            self.validate(current, s, installed)
            status['status'] = 'agreed'
            status.pop('reason', None)
            (self.state/('ESCALATE-agreement-'+sid)).unlink(missing_ok=True)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, Fatal, subprocess.SubprocessError) as error:
            input_error = not (directory/'inputs.md').exists() and isinstance(error, (ValueError, KeyError, TypeError, Fatal))
            reason = pa.failure_reason(error)
            status.update(status='escalated' if isinstance(error, Disagreement) or input_error else 'failed', reason=reason)
            if resume and awaiting_owner:
                status['status'] = 'owner-decision'
            elif active == directory and not (directory/'round-1').exists():
                d = directory/'round-1'
                shutil.copytree(directory, d, ignore=shutil.ignore_patterns('round-*'))
                row = dict(round=1, status='failed', differences=[], reason=reason, files=debate.inventory(d))
                status['rounds'].append(row)
                atomic_json(d/'status.json', row)
            elif active != directory and len(status['rounds']) < int(active.name.split('-')[-1]):
                row = dict(round=int(active.name.split('-')[-1]), status='failed', differences=[], reason=reason,
                           files=debate.inventory(active))
                status['rounds'].append(row)
                atomic_json(active/'status.json', row)
            escalation = self.state/('ESCALATE-agreement-'+sid)
            if resume:
                with escalation.open('a') as out: out.write('\nSelection refused: '+reason+'\n')
                atomic_json(directory/'status.json', status); atomic_json(last, status)
                return status
            parts = [sid+' '+status['status']+': '+reason, 'Round: '+str(directory)]
            for agent in ('Codex', 'Claude'):
                p = debate.position_directory(directory, agent, 1)/(agent.lower()+'-position.md')
                parts.append('\n## '+agent+' position\n'+(p.read_text() if p.exists() else 'Not available; no position was invented.'))
            escalation.write_text('\n'.join(parts)+'\n')
        status['rejected_answers'] = {str(p.relative_to(directory)): pa.sha(p) for p in sorted(directory.rglob('*-position.rejected*.md'))
                                      if p.is_file() and not p.is_symlink() and ('round-1' not in p.relative_to(directory).parts)}
        atomic_json(directory/'status.json', status); atomic_json(last, status)
        if status['status'] == 'agreed': atomic_json(current/'status.json', status)
        return status

    def queue_owner(self, directory, sid, status):
        if status.get('owner_question_queued'): return
        try:
            if self.ask_owner is None: raise ValueError('owner Telegram outbox callback unavailable')
            self.ask_owner(debate.selection_key(sid, pa.sha(directory/'owner-candidates.json')), debate.selection_question(sid))
            status['owner_question_queued'] = True
            status.pop('owner_delivery_error', None)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            status['owner_delivery_error'] = str(error)

    def owner_question(self, directory, sid, bodies, scope):
        labels = dict(APPROACH='النهج', RISKS='المخاطر', SAFETY_CHECK='فحص السلامة', VERIFICATION='التحقق',
                      UNRESOLVED_QUESTIONS='أسئلة لم تحسم', README_IMPACT='أثر README',
                      README_IMPACT_REASON='سبب أثر README', LIBRARY_ADMISSION='قبول المكتبات',
                      MEASURED_SIZE='حجم التغيير', COMMIT_MESSAGE='رسالة الحفظ', PR_TITLE='عنوان الطلب',
                      PR_BODY='وصف الطلب', MERGE_POLICY='سياسة الدمج', NEXT_TASK='المهمة التالية')
        fields = {agent:debate.normalized(body, scope) for agent, body in bodies.items()}
        parts = [debate.selection_question(sid), 'الاختلافات بعد خمس جولات؛ اختر الحزمة A أو B.',
                 'Candidates: '+str(directory/'owner-candidates.json'),
                 '| الحقل | Codex (A) | Claude (B) |', '| --- | --- | --- |']
        for key in debate.differences(bodies, scope):
            def brief(agent): return fields[agent][key].replace('|', '&#124;')[:240]
            parts.append('| اختلاف في '+labels.get(key, key)+' | '+brief('Codex')+' | '+brief('Claude')+' |')
        for agent, body in bodies.items(): parts.append('\n## '+agent+' latest position\n'+body)
        (self.state/('ESCALATE-agreement-'+sid)).write_text('\n'.join(parts)+'\n')

    def packet_path(self, s):
        src = s.get('packet_source')
        if src:
            if not src.startswith('baloot-state/') or '..' in Path(src).parts:
                raise ValueError('unsafe packet source')
            return self.state/src[len('baloot-state/'):]
        return self.state/'plan-packets'/(s['slice_id']+'.md')


def observe_wait(state, report, now=None):
    now = time.time() if now is None else now; path = Path(state)/'agreement-wait.json'
    requests = report.get('packet_requests', [])
    first = report.get('first_executable') if report.get('result') == 'AGREEMENT_REPORT' else requests[0] if requests else None
    # Chooser requests precede any ADMIT in plan order; it stops at ADMIT.
    waiting = first and first.get('request') == 'AGREEMENT'
    if waiting:
        previous = json.loads(path.read_text()) if path.exists() else {}
        since = previous.get('since', now) if previous.get('slice_id') == first['slice_id'] else now
        atomic_json(path, dict(slice_id=first['slice_id'], since=since, observed=now))
    else:
        path.unlink(missing_ok=True)


def wait_alerts(state, now=None):
    now = time.time() if now is None else now; state = Path(state); alerts = {}
    try:
        path = state/'agreement-wait.json'
        if path.exists():
            row = json.loads(path.read_text())
            if now-row['since'] > 30*60:
                alerts['agreement-wait'] = ('WARN', f"{row['slice_id']} first executable slice waiting on AGREEMENT for {int((now-row['since'])/60)} min")
        failure = state/'agreement-producer-alert.json'
        if failure.exists(): alerts['agreement-producer'] = ('WARN', json.loads(failure.read_text())['reason'])
    except (OSError, ValueError, KeyError, TypeError) as error:
        alerts['agreement-producer'] = ('WARN', 'agreement telemetry unreadable: '+str(error))
    return alerts
