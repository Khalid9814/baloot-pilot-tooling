"""Verified input source routing; supplied paths/transports never replace approval."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


def options(args):
    return {name: getattr(args, name) for name in ('plan', 'ledger', 'chain', 'completions', 'comment_command_json')
            if getattr(args, name, None) is not None}


def arguments(context):
    result = []
    for name, value in (context or {}).items():
        if name not in ('plan', 'ledger', 'chain', 'completions', 'comment_command_json'):
            raise ValueError('input source has no CLI representation: '+name)
        result += ['--'+name.replace('_', '-'), str(value)]
    return result


def chooser_arguments(args):
    return arguments({k:v for k,v in options(args).items() if k in ('ledger', 'chain', 'comment_command_json')})


def read_path(path):
    from agreement_sources import read_regular
    path = Path(path)
    return read_regular(path.parent, path.name)


def current_owner(plan, state, tasks, owner=None, context=None, read_file=None):
    """Keep the selected owner sources, with every explicit path replayable."""
    from plan_owner import Owner, CHAIN
    context = context or {}; tasks = Path(tasks)
    def captured(path):
        raw = read_path(path)
        if read_file is not None and read_file(Path(path)) != raw:
            raise ValueError('owner source changed while recording snapshot')
        return raw
    def reader(name, default):
        callback = getattr(owner, name, None) if owner is not None else None
        path = context.get(name)
        if path is None and callback is not None:
            path = getattr(callback, '_input_path', getattr(callback, '__self__', None))
            if not isinstance(path, Path): path = None
        if path is None and owner is None: path = tasks/default
        if path is None:
            if read_file is not None:
                raise ValueError('replayable current owner source path required: '+name)
            if not callable(callback): raise ValueError('current owner source lacks '+name)
            return callback
        path = Path(path)
        def read():
            raw = captured(path).decode()
            if callback is not None and callback() != raw:
                raise ValueError('current owner source differs from recorded path')
            return raw
        read._input_path = path
        return read
    chain_reader = reader('chain', 'owner-answers.chain.tsv')
    chain_path = getattr(chain_reader, '_input_path', None)
    checkpoint_path = CHAIN.checkpoint_path(chain_path) if chain_path is not None else None
    if checkpoint_path is not None:
        def checkpoint():
            actual = CHAIN.checkpoint_head(checkpoint_path, captured)
            if owner is not None and owner.checkpoint() != actual:
                raise ValueError('current owner checkpoint differs from recorded path')
            return actual
        checkpoint._input_path = checkpoint_path
    else:
        checkpoint = getattr(owner, 'expected_head', None)
        if checkpoint is None: raise ValueError('current owner source lacks echoed checkpoint')
    return Owner(plan, reader('ledger', 'claude-ledger.md'), chain_reader,
                 expected_head=checkpoint, state=state, read_file=read_file)


def bind(provider, tasks, owner=None, context=None):
    from agreement_sources import artifact_source
    context = context or {}
    provider.owner = current_owner(provider.plan, provider.state, tasks, owner, context, provider.file)
    from agreement_producer_parts.source_routes import record
    record(provider, tasks, context)
    command = context.get('comment_command_json')
    if command is not None:
        argv = json.loads(command) if isinstance(command, str) else command
        if not isinstance(argv, list) or not argv or not all(isinstance(s, str) and s for s in argv):
            raise ValueError('comment adapter requires nonempty argv')
        def comment(number):
            result = subprocess.run(argv, input=json.dumps(dict(comment_id=number)), capture_output=True,
                                    text=True, timeout=120, check=True)
            from agreement_sources import verified_comment
            row = verified_comment(json.loads(result.stdout), number)
            provider.inputs['github:issues/comments/'+str(number)] = result.stdout.encode()
            return row
        def blob(commit, path):
            result = provider.git('show', commit+':'+path)
            if result.returncode: raise ValueError('artifact missing at cited commit')
            return result.stdout
        previous_api = provider.api
        def api(path, pages=False, fresh=False):
            match = re.fullmatch(r'issues/comments/([1-9][0-9]*)', path)
            return comment(int(match[1])) if match and not pages else previous_api(path, pages=pages, fresh=fresh)
        provider.api = api
        provider.read = lambda url: artifact_source(url, blob, comment).encode()
    return provider


def publish(directory, sid, data, manifest, base, lock_held=False):
    """Publish projection and target under the same refresh reservation.

    The current projection precedes the first manifest publication, allowing an
    owner addition before first refresh without reviving retired generated data.
    """
    from agreement_producer import atomic_json
    directory.mkdir(parents=True, exist_ok=True); target = directory/(sid+'.json')
    projected = any(r['source'].startswith(('https://github.com/', 'scope-artifact:')) for r in manifest['primary_evidence'])
    lock = None
    try:
        if projected and not lock_held:
            lock = os.fdopen(os.open(directory/('.'+sid+'.refresh.lock'), os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW, 0o600), 'w')
            fcntl.flock(lock, fcntl.LOCK_EX)
        if os.path.lexists(target): return 'existing'
        if projected:
            history = directory/'.history'/sid
            if history.is_symlink() or history.parent.is_symlink(): raise ValueError('symlinked input history')
            history.mkdir(parents=True, exist_ok=True)
            record = dict(version=2, base=base, generated=manifest)
            atomic_json(history/(hashlib.sha256(data).hexdigest()+'.generated.json'), record)
            atomic_json(history/'current.generated.json', record)
        with tempfile.NamedTemporaryFile(dir=directory, prefix='.'+sid+'-', delete=False) as stream:
            temp = Path(stream.name); stream.write(data); stream.flush(); os.fsync(stream.fileno())
        try:
            try: os.link(temp, target)
            except FileExistsError: return 'existing'
        finally: temp.unlink()
        return 'created'
    finally:
        if lock is not None: lock.close()


def resolve(api, sid, raw, owner, repo, base, tasks, state, context=None):
    """Resolve identities from the pinned root and verified chooser overlays.

    A caller's effective plan and candidate packets never supply new authority.
    Dynamic identities retain the current owner callbacks and explicit paths.
    """
    sources, APPROVAL = api['sources'], api['APPROVAL']
    context = context or {}
    plan = json.loads(sources.verified(raw, sources.V53_SHA256))
    if context.get('plan') is not None:
        sources.verified(read_path(context['plan']), hashlib.sha256(raw).hexdigest())
    matches = [r for r in plan['slices'] if r['slice_id'] == sid]
    if plan.get('version') != 'v53' or len(matches) > 1:
        raise ValueError('unknown/ambiguous v53 slice: '+sid)
    try:
        text = read_path(context.get('completions', tasks/'plan-completions.tsv')).decode()
    except FileNotFoundError:
        text = ''
    overlays = any(any((Path(state)/name).glob('*.json')) for name in ('plan-scopes', 'plan-amendments', 'plan-splits'))
    if matches and not text.strip() and not overlays:
        return plan, matches[0], owner, [], [], None
    from plan_evidence import Provider
    from plan_overlays import apply
    from plan_completion import Completion
    from plan_records import read_records, artifact
    from plan_scope import effective_expected_files
    from plan_scope_resolution import concrete
    plan['_source_sha256'] = hashlib.sha256(raw).hexdigest()
    provider = Provider(plan, state, repo, merged=[], open_prs=[])
    # Queue packets can register unrelated identities, not approve plan children.
    provider.queue_tasks = lambda: {}
    bind(provider, tasks, owner, context)
    completion_path = Path(context.get('completions', tasks/'plan-completions.tsv'))
    if provider.file(completion_path, missing=b'').decode() != text:
        raise ValueError('completion source changed while recording snapshot')
    if provider.file(tasks/sources.V53_FILE) != raw:
        raise ValueError('approved root changed while recording snapshot')
    if context.get('plan') is not None and provider.file(Path(context['plan'])) != raw:
        raise ValueError('explicit plan changed while recording snapshot')
    owner = provider.owner
    approval = owner.block(APPROVAL)
    if 'OWNER chat PLAN-APPROVAL v53 ' not in approval or plan['_source_sha256'] not in approval:
        raise ValueError('L2328 does not bind the exact v53 plan bytes')
    owner.current('PLAN-APPROVAL', {}, approval, {})
    records = read_records(text, {s['slice_id'] for s in plan['slices']} | set(plan.get('ext_sources', {})))
    effective = apply(plan, records, provider)
    matches = [r for r in effective['slices'] if r['slice_id'] == sid]
    if len(matches) != 1:
        raise ValueError('unknown/ambiguous approved effective-plan slice: '+sid)
    row = matches[0]
    if effective.get('scope_resolution_problems', {}).get(sid):
        raise ValueError(effective['scope_resolution_problems'][sid])
    records = read_records(text, {s['slice_id'] for s in effective['slices']} | set(effective.get('ext_sources', {})))
    engine = Completion(effective, records, provider)
    authority, evidence, seen, current = [], [dict(source=APPROVAL, verbatim=approval)], set(), row
    def keep(reference):
        data = sources.verified(provider.read(reference['evidence_url']), reference['evidence_sha256'])
        item = dict(source=reference['evidence_url'], verbatim=data.decode())
        if item not in evidence: evidence.append(item)
        return json.loads(data)
    def approved(name, reference):
        answer = owner.approved(name, reference)
        item = dict(source=answer['source'], verbatim=answer['block'])
        if item not in authority: authority.append(item)
    def approved_projection(item):
        marker=item.get('split_children')
        if marker:
            for proposal in provider.split_proposals():
                children=proposal.get('children',[])
                if (proposal.get('parent')!=item['slice_id'] or not children or
                        sorted(child['slice_id'] for child in children)!=marker):continue
                if not all(provider.pure_split(child) for child in children):
                    raise ValueError('split ancestor has no verified subdivision')
                ref=proposal['supervisor_receipt']
                keep(dict(evidence_url=ref['url'],evidence_sha256=ref['sha256']))
                return {key:value for key,value in item.items() if key!='split_children'}
        return item
    # Carry the exact owner approval of every mini-replan in a split's lineage.
    # Pure subdivisions retain their parent's objective and scope authority.
    while current['slice_id'] not in {s['slice_id'] for s in plan['slices']}:
        name = current['slice_id']
        if name in seen: raise ValueError('cyclic effective-plan provenance')
        seen.add(name)
        if current.get('scope_resolution_problem'):
            raise ValueError(current['scope_resolution_problem'])
        if current.get('scope_resolution', {}).get('base', base) != base:
            raise ValueError('effective-plan scope resolution measured base differs')
        current=approved_projection(current)
        gen = current.get('mini_replan') or current.get('generated_by')
        decision = engine.deciding(gen, 'MINI-REPLAN-APPROVED') if gen else None
        if decision and current in artifact(decision, provider.read).get('slices', []):
            payload = keep(decision)
            for ref in payload['reviews']: keep(ref)
            approved(gen, payload['owner'])
            current = engine.slices[gen]
        else:
            parents = {p['parent'] for p in provider.split_proposals() if current in p.get('children', [])}
            if len(parents) != 1 or not provider.pure_split(current):
                raise ValueError('effective-plan child has no verified ancestry')
            parent = parents.pop()
            proposal = next(p for p in provider.split_proposals() if p['parent'] == parent and current in p.get('children', []))
            ref = proposal['supervisor_receipt']
            keep(dict(evidence_url=ref['url'], evidence_sha256=ref['sha256']))
            current = engine.slices[parent]
    if current.get('scope_resolution_problem'):
        raise ValueError(current['scope_resolution_problem'])
    if current.get('scope_resolution', {}).get('base', base) != base:
        raise ValueError('effective-plan scope resolution measured base differs')
    seen.add(current['slice_id'])
    owner.plan = effective
    # Retain exact authority for every ancestor, not only the final child's id.
    for record in provider.amendment_proposals():
        ref = record.get('proposal') if isinstance(record, dict) else None
        if not isinstance(ref, dict) or ref.get('evidence_sha256') not in effective.get('applied_amendments', []): continue
        payload = artifact(ref, provider.read)
        if seen.intersection(payload['acceptance']):
            keep(ref)
            for ref in record['reviews']: keep(ref)
            approved(payload['owner'], record['owner'])
    for name in sorted(seen):
        ancestor = engine.slices[name]
        if ancestor.get('scope_resolution'):
            for record in provider.scope_proposals():
                if record.get('proposal', {}).get('evidence_sha256') == ancestor['scope_resolution']['evidence_sha256']:
                    keep(record['proposal'])
                    for ref in record['reviews']: keep(ref)
        scope = effective_expected_files(ancestor, owner)
        if scope['error'] or (name == sid and row.get('kind') == 'PR' and not concrete(scope['expected_files'])):
            raise ValueError(scope['error'] or 'effective-plan child requires concrete approved scope')
        if scope.get('evidence_url'):
            item = dict(source=scope['evidence_url'], verbatim=owner.block(scope['evidence_url']))
            if item not in authority: authority.append(item)
    def artifact_read(source): return provider.read(source)
    artifact_read.provider = provider
    return plan, row, owner, authority, evidence, artifact_read
