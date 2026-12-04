"""Case-a admission. Markdown artifacts start with one fenced JSON metadata record.

The launcher proves access, not originality of prose. Similar positions, textual
path mentions and their creation order never determine contamination.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import agreement_sources as sources
import hashlib
import io
import json
import os
from pathlib import Path
import re
from repair_lifecycle.records import read
from isolation_audit import verify
from packet_fields import COMPLETE, POSITION_KEYS, section, position_template, position_contract, position_content, validate_position
from isolation_policy import POSITION_HOSTS, surface

HEX = re.compile(r'[0-9a-f]{64}')
ATTESTATION = 'written from inputs.md only; I have not read any packet'


def failure_reason(error):
    """Subprocess exception strings omit stderr, including isolation refusals."""
    stderr = getattr(error, 'stderr', None)
    if isinstance(stderr, bytes):
        stderr = stderr.decode('utf-8', errors='replace')
    return str(error) + ('\n'+stderr if stderr else '')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def retain_rejected(answer, destination):
    """Keep raw rejected bytes as read-only evidence, never as a position artifact."""
    answer, destination = Path(answer), Path(destination)
    if answer.is_symlink() or not answer.is_file():
        return None
    raw = answer.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if os.path.lexists(destination):
        # Repeated failures in the same round must never replace earlier evidence.
        destination = destination.with_name(destination.stem+'-'+digest+destination.suffix)
    if destination.is_file() and not destination.is_symlink() and destination.read_bytes() == raw:
        destination.chmod(0o444)
        return destination
    with destination.open('xb') as out:
        os.fchmod(out.fileno(), 0o444)
        out.write(raw)
    return destination


class MissingAgreementArtifact(ValueError):
    reason_code='AGREEMENT_MISSING'
    def __init__(self,path):
        self.artifact=Path(path)
        super().__init__('missing agreement artifact: '+str(path))


def document(path):
    path = Path(path)
    if not path.is_symlink() and not path.exists():raise MissingAgreementArtifact(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError('missing/non-regular agreement artifact: ' + str(path))
    raw = read(path, 262144)
    if raw is None:
        raise FileNotFoundError(path)
    text = io.TextIOWrapper(io.BytesIO(raw), encoding='utf-8', newline=None).read()
    match = re.match(r'\A```json\n(.*?)\n```(?:\n|$)', text, re.S)
    if not match:
        raise ValueError(path.name + ': missing metadata record')
    def unique(pairs):
        data = {}
        for key, value in pairs:
            if key in data:
                raise ValueError(path.name + ': duplicate metadata key ' + key)
            data[key] = value
        return data
    data = json.loads(match[1], object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise ValueError(path.name + ': metadata must be an object')
    return data, text[match.end():]


def require(condition, reason):
    if not condition:
        raise ValueError('packet agreement: ' + reason)


def complete_packet(text, sid):
    lines = text.splitlines()
    for key in COMPLETE:
        found = [i for i,line in enumerate(lines) if line.startswith(key+':')]
        require(len(found) == 1, 'final/position packet missing or duplicate ' + key)
        require(bool(section(lines, key).strip()), 'final/position packet empty ' + key)
    require(re.search(r'^TASK_CODE: ' + re.escape(sid) + r'$', text, re.M), 'packet task code differs')


def check(directory, sid, packet, base, comment, owner_source, require_candidate=False, primary_source=None, slice_intent=None, candidate_source=None, surface_check=surface, owner=None):
    """Callbacks read authoritative GitHub/owner records; no network inside positions.

    The caller controls the evidence directory and comment acquisition. Never
    trust a comment URL alone, nor agent-written local copies of a posted assent.
    """
    from agreement_debate import position_directory
    directory, packet = Path(directory), Path(packet)
    require(not directory.is_symlink(), 'agreement directory is a symlink')
    inputs, body = document(directory / 'inputs.md')
    ih = sha(directory / 'inputs.md')
    require(inputs.get('base') == base, 'inputs base differs from packet base')
    allowed = {'base', 'owner_instructions', 'roadmap_row', 'objective_intent', 'primary_evidence',
               'scope_constraints', 'open_questions', 'provenance'}
    require(set(inputs) == allowed, 'inputs fields must exclude packet expected_files and approach')
    require(inputs['provenance'] == 'owner/roadmap/primary evidence only; no packet-derived scope or approach',
            'inputs packet-derived provenance')
    for key in ('roadmap_row','objective_intent','primary_evidence','scope_constraints'):
        require(bool(inputs[key]), 'inputs missing ' + key)
    require(isinstance(inputs['owner_instructions'], list) and inputs['owner_instructions'],
            'inputs missing verbatim owner instructions')
    for row in inputs['owner_instructions']:
        require(set(row) == {'source', 'verbatim'} and bool(row['verbatim']), 'owner instruction malformed')
        require(row['verbatim'] in owner_source(row['source']), 'owner instructions not verbatim in cited source')
    if slice_intent is not None:
        require(inputs['objective_intent'] == slice_intent['objective'], 'inputs objective intent differs from plan')
        require(inputs['roadmap_row'] == {k:slice_intent.get(k) for k in ('slice_id','row','title')},
                'inputs roadmap row must contain only the authoritative row identity/title')
    primary_source = primary_source or owner_source
    for key in ('primary_evidence','scope_constraints'):
        require(isinstance(inputs[key], list) and inputs[key], 'missing source-backed '+key)
        for row in inputs[key]:
            sources.validate_row(key, row, inputs['objective_intent'], primary_source)
    require(sources.issue_constraint() in inputs['scope_constraints'], 'inputs missing plan issue constraint')
    # An untyped body could smuggle an existing packet past the provenance check.
    require(not body.strip(), 'inputs content must be in the typed provenance record')
    agreement, _ = document(directory / 'agreement.md')
    require(agreement.get('slice_id') == sid and agreement.get('inputs_sha256') == ih, 'agreement inputs/slice differs')
    final = directory / 'packet.md'
    ph = sha(final)
    require(sha(packet) == ph == agreement.get('packet_sha256'), 'final/installed packet sha256 differs')
    complete_packet(final.read_text(), sid)
    lines = final.read_text().splitlines()
    require('OBJECTIVE: '+inputs['objective_intent'] in lines, 'final objective differs from owner plan intent')
    if slice_intent is not None and slice_intent.get('title') is not None:
        require('TASK_TITLE: '+slice_intent['title'] in lines, 'final task title differs from plan')
    require(section(final.read_text().splitlines(), 'ISSUE_NUMBER').strip() == sources.PLAN_ISSUE,
            'final issue differs from plan administrative constraint')
    sources.check_evidence(directory, inputs, final.read_text())
    comparison, reconciliation = document(directory / 'comparison.md')
    require(sha(directory/'comparison.md') == agreement.get('comparison_sha256'), 'comparison hash differs')
    require(comparison.get('inputs_sha256') == ih and comparison.get('packet_sha256') == ph,
            'comparison input/final hash differs')
    require(bool(reconciliation.strip()), 'missing reconciliation record')
    expected_compared = {}
    run_ids, instances = set(), set()
    for agent in ('Claude', 'Codex'):
        name = agent.lower() + '-position.md'
        work = position_directory(directory, agent, 1)
        position, text = document(work / name)
        expected_compared[name] = sha(work / name)
        require(position.get('author') == agent and position.get('fresh') is True,
                'position must be fresh and authored by ' + agent)
        require(position.get('role') == 'independent-position' and position.get('attestation') == ATTESTATION,
                'supervisor/candidate cannot be a position')
        require(position.get('inputs_sha256') == ih, 'position inputs sha256 differs')
        require(position.get('instance_id') and position.get('time'), 'position missing instance/time')
        require(position['instance_id'] not in instances, 'positions share an instance')
        instances.add(position['instance_id'])
        evidence = work / (agent.lower() + '-isolation')
        receipt = verify(evidence)
        cfg = json.loads((evidence / 'config.json').read_text())
        require(receipt['run_id'] == position.get('run_id') and receipt['run_id'] not in run_ids,
                'position creating run id differs or reused')
        run_ids.add(receipt['run_id'])
        require(isinstance(cfg.get('position_time'), str) and
                re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z', cfg['position_time']) and
                position.get('time') == cfg['position_time'], 'position time not bound to pilot clock')
        require(cfg.get('position_agent') == agent and cfg.get('instance_id') == position['instance_id'],
                'position agent/instance not bound to launcher')
        require(cfg.get('profile') == 'position' and cfg.get('purpose','packet-position') == 'packet-position' and
                cfg.get('position') == dict(base=base, inputs_sha256=ih),
                'position isolation profile/inputs differs')
        require(cfg.get('extra_mounts', []) == [], 'position has extra readable paths')
        require(set(cfg['hosts']) <= POSITION_HOSTS | {'mcp.context7.com', 'api.anthropic.com'}, 'position has GitHub/undeclared network')
        require(surface_check(cfg) == {k: cfg[k] for k in ('mounts','skeleton_dirs')}, 'position surface differs from policy')
        require((evidence/'answer.sha256').read_text().strip() == sha(work/name), 'position output not bound to creating run')
        require(comparison.get('positions', {}).get(name) == expected_compared[name], 'comparison omits/changes a position')
        if agent == 'Codex':
            require('dry_run' not in position, 'model dry_run assertions are forbidden; pilot final-packet receipt is authoritative')
        validate_position(text)
    candidate = directory / 'candidate-packet.md'
    require(not require_candidate or candidate.is_file(), 'existing/queue packet needs a candidate')
    if candidate.exists():
        expected_compared[candidate.name] = sha(candidate)
        if candidate_source is not None:
            original = directory/'original-packet.md'
            original = original if original.exists() else candidate
            require(bool(original.read_text().strip()) and original.read_text().strip() in candidate_source(),
                    'original candidate is not the plan-referenced packet')
            if original != candidate:
                require(comparison.get('original_packet_sha256') == sha(original), 'original packet evidence hash differs')
    require(comparison.get('compared') == expected_compared, 'comparison must cover both positions and candidate')
    require(comparison.get('resolution') in ('consensus', 'owner'), 'unresolved disagreement')
    require(not slice_intent or slice_intent.get('packet_state') != 'EXISTING_NEEDS_AMEND' or
            comparison.get('debate_sha256') is not None,
            'amendment requires a plan-bound debate and exact-byte assents')
    if comparison.get('debate_sha256') is not None:
        from agreement_debate import verify_audit
        from plan_scope import effective_expected_files
        require(sha(directory/'debate.json') == comparison['debate_sha256'], 'debate audit hash differs')
        audit = json.loads((directory/'debate.json').read_text())
        require(slice_intent is not None and audit['slice'] == slice_intent, 'debate slice differs from plan')
        scope = effective_expected_files(slice_intent, owner)
        require(not scope['error'], 'debate scope verification failed')
        decision = verify_audit(directory, sid, base, scope, final.read_text(), owner)
        require(comparison['resolution'] == ('owner' if decision else 'consensus'), 'debate resolution differs')
        require(comparison.get('owner_selection') == decision, 'owner selection receipt differs')
        for agent in ('Codex', 'Claude'):
            assent, _ = document(directory/(agent.lower()+'-assent.md'))
            require(assent.get('author') == agent and assent.get('verdict') == 'agree' and
                    assent.get('packet_sha256') == ph and assent.get('questions') == [] and assent.get('reason'),
                    'invalid exact-byte assent')
    elif comparison['resolution'] == 'owner':
        source = comparison.get('owner_resolution', {})
        owner_text = owner_source(source.get('source',''))
        require(source.get('verbatim') and source['verbatim'] in owner_text and
                re.search(r'(?<![A-Za-z0-9_.-])'+re.escape(sid)+r'(?![A-Za-z0-9_.-])', owner_text),
                'disagreement has no owner resolution for this slice')
    assents = agreement.get('assents')
    require(isinstance(assents, list) and all(isinstance(a,str) for a in assents) and
            sorted(assents) == ['Claude: agree', 'Codex: agree'], 'both explicit assents required')
    url = agreement.get('posted_comment_url', '')
    m = re.fullmatch(r'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-([0-9]+)',url)
    require(m, 'agreement was not posted on #1527')
    posted = comment(int(m[1]))
    require(posted.get('issue_url') == 'https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527',
            'agreement comment is on another issue')
    require((directory/'agreement.md').read_text().strip() in posted.get('body',''), 'posted agreement differs')
    return dict(packet_sha256=ph, agreement_sha256=sha(directory/'agreement.md'), inputs_sha256=ih, agreement_url=url)
