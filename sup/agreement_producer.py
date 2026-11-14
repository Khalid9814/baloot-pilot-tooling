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


from agreement_producer_parts import publication as _agreement_producer_publication
from agreement_producer_parts import evidence as _agreement_producer_evidence
from agreement_producer_parts import validation as _agreement_producer_validation
from agreement_producer_parts import monitoring as _agreement_producer_monitoring


def fixed_text(path, text):
    'Resume immutable outputs only when they equal their rederived bytes.'
    return _agreement_producer_publication.fixed_text(globals(), path, text)


def write_doc(path, metadata, body=''):
    return _agreement_producer_publication.write_doc(globals(), path, metadata, body)


def atomic_json(path, data):
    return _agreement_producer_publication.atomic_json(globals(), path, data)


def publish_github(directory, metadata, request):
    'Reconcile uncertain comment allocation before another POST.'
    return _agreement_producer_publication.publish_github(globals(), directory, metadata, request)


def build_inputs(s, evidence, base, owner_source, primary_source):
    return _agreement_producer_evidence.build_inputs(globals(), s, evidence, base, owner_source, primary_source)


def approved_evidence(s, plan_path, owner, primary_source):
    'Bootstrap from a hash-bound approved plan, never from a candidate packet.\n\n    A later/edited plan without its own chained approval does not inherit intent.\n    Explicit per-slice manifests can supply additional primary/owner extracts.\n    '
    return _agreement_producer_evidence.approved_evidence(globals(), s, plan_path, owner, primary_source)


@lru_cache(maxsize=1)
def chooser():
    return _agreement_producer_validation.chooser(globals())


def headers(body):
    "Use the chooser's existing section reader, including duplicate rejection."
    return _agreement_producer_validation.headers(globals(), body)


def exact_files(body):
    return _agreement_producer_validation.exact_files(globals(), body)


def position_checks(directory, base, number=1, reject=True):
    'Verify launcher proof before any reconciliation; full check runs before posting.'
    return _agreement_producer_validation.position_checks(globals(), directory, base, number, reject)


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
        authority = debate.AuthorityContext(s, self.base, self.owner)
        scope = authority.validate_scope(directory)
        if scope['expected_files'] and exact_files(Path(packet).read_text()) != set(scope['expected_files']):
            raise ValueError('packet files differ from effective plan scope: '+json.dumps(scope))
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
        authority = debate.AuthorityContext(s, self.base, self.owner)
        scope = authority.scope()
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
                bodies = debate.verify_audit(directory, sid, self.base, scope, None, self.owner)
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
                    fixed_text(active/'position-layout.json', json.dumps(debate.position_layout(number), sort_keys=True))
                    # Round 1 has no peer context. Revisions are sequential so
                    # reciprocal adoption cannot just swap two different texts.
                    fixed = debate.inventory(directory)
                    for agent in ('Codex', 'Claude'):
                        work = debate.position_directory(active, agent, number)
                        if number > 1:
                            work.mkdir()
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
        from owner_telegram_parts.selection_context import load, serialized, digest
        try:
            key, question, context = load(directory, sid)
            context_sha = digest(serialized(context))
            if status.get('owner_question_queued') and status.get('owner_context_sha256') == context_sha: return
            if self.ask_owner is None: raise ValueError('owner Telegram outbox callback unavailable')
            self.ask_owner(key, question, context=context)
            status.update(owner_question_queued=True, owner_context_sha256=context_sha)
            status.pop('owner_delivery_error', None)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            status['owner_question_queued'] = False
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
        from owner_telegram_parts.selection_context import load, render
        parts.append(render(load(directory, sid)[2]))
        (self.state/('ESCALATE-agreement-'+sid)).write_text('\n'.join(parts)+'\n')

    def packet_path(self, s):
        src = s.get('packet_source')
        if src:
            if not src.startswith('baloot-state/') or '..' in Path(src).parts:
                raise ValueError('unsafe packet source')
            return self.state/src[len('baloot-state/'):]
        return self.state/'plan-packets'/(s['slice_id']+'.md')


def observe_wait(state, report, now=None):
    return _agreement_producer_monitoring.observe_wait(globals(), state, report, now)


def wait_alerts(state, now=None):
    return _agreement_producer_monitoring.wait_alerts(globals(), state, now)
