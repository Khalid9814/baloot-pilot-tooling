"""Plan chooser evidence; explicit call-time context preserves public dependency seams."""


def build_inputs(_module_context, /, s, evidence, base, owner_source, primary_source):
    if not _module_context['re'].fullmatch(r'[0-9a-f]{40}', base):
        raise ValueError('base must be a full repository commit identity')
    if not evidence:
        raise ValueError('missing owner intent/source-backed evidence')
    if set(evidence) != _module_context['EVIDENCE_KEYS']:
        raise ValueError('inputs must exclude packet fields; supply only typed evidence')
    if not isinstance(s.get('objective'), str) or not s['objective'].strip():
        raise ValueError('missing owner intent/objective')
    for key in ('owner_instructions', 'primary_evidence', 'scope_constraints'):
        rows = evidence[key]
        if not isinstance(rows, list) or not rows:
            raise ValueError('missing owner intent/evidence: '+key)
        source = owner_source if key == 'owner_instructions' else primary_source
        for row in rows:
            if key=='primary_evidence' and isinstance(row,dict) and isinstance(row.get('source'),str) and row['source'].startswith('tasks:'):
                from agreement_inputs import cited_pin
                pin=cited_pin(s,_module_context['sources'].tasks_path(row['source']))
                if pin is not None and row.get('sha256')!=pin:
                    raise ValueError('primary task source differs from the approved slice pin')
            _module_context['sources'].validate_row(key, row, s['objective'], source)
            if 'verbatim' in row and _module_context['PACKET_HEADER'].search(row['verbatim']):
                raise ValueError('packet leaked into inputs')
    # The same recorded administrative default is consumed by prep.sh. It is
    # scope evidence, never inferred from a roadmap row or an agent's position.
    evidence = dict(evidence, scope_constraints=list(evidence['scope_constraints']))
    if _module_context['sources'].issue_constraint() not in evidence['scope_constraints']:
        evidence['scope_constraints'].append(_module_context['sources'].issue_constraint())
    questions = evidence['open_questions']
    if not isinstance(questions, list) or not all(isinstance(q, str) for q in questions):
        raise ValueError('open_questions must be a list of strings')
    if any(_module_context['PACKET_HEADER'].search(q) for q in questions) or _module_context['PACKET_HEADER'].search(s['objective']):
        raise ValueError('packet leaked into inputs')
    return dict(base=base, roadmap_row={k:s.get(k) for k in ('slice_id', 'row', 'title')},
                objective_intent=s['objective'], provenance=_module_context['PROVENANCE'], **evidence)


def approved_evidence(_module_context, /, s, plan_path, owner, primary_source):
    """Bootstrap from a hash-bound approved plan, never from a candidate packet.

    A later/edited plan without its own chained approval does not inherit intent.
    Explicit per-slice manifests can supply additional primary/owner extracts.
    """
    raw = _module_context['Path'](plan_path).read_bytes(); digest = _module_context['hashlib'].sha256(raw).hexdigest()
    saved = _module_context['json'].loads(raw)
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
    cited = set(_module_context['re'].findall(r'ledger:('+CHAIN.STAMP+r')', _module_context['json'].dumps(s)))
    for span, block in blocks:
        ts = CHAIN.OWNER.match(block)[1]
        if ts in cited or _module_context['re'].search(r'(?<![A-Za-z0-9_.-])'+_module_context['re'].escape(s['slice_id'])+r'(?![A-Za-z0-9_.-])', block):
            if (span, block) not in selected: selected.append((span, block))
    instructions = []
    for span, block in selected:
        owner.block('ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0])
        words = _module_context['re'].search(r' Question: «[^»]+» Answer verbatim: «[^»]+»', block)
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
    for name in _module_context['re'].findall(r'codex-tasks/([A-Za-z0-9_.-]+\.md)', s['objective']):
        if saved.get('owner_decisions_index') != 'codex-tasks/'+name or not saved.get('owner_decisions_index_sha256'):
            questions.append('Owner must supply a sha256-pinned tasks:'+name+' source document.')
            continue
        row = dict(source='tasks:'+name, sha256=saved['owner_decisions_index_sha256'])
        raw = _module_context['sources'].validate_row('primary_evidence', row, s['objective'], primary_source)
        documents.append(row)
        cited_lines.update(int(n) for n in _module_context['re'].findall(r'claude-ledger\.md:([0-9]+)', raw.decode('utf-8')))
    primary = []
    for span, block in blocks:
        start, end = map(int, span.split('-'))
        if not any(start <= line <= end for line in cited_lines): continue
        words = _module_context['re'].search(r' Question: «[^»]+» Answer verbatim: «[^»]+»', block)
        if words:
            owner.block('ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+str(start))
            primary.append(dict(source='ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+str(start),
                                verbatim=block[:words.end()]))
    readme = primary_source('repo:README.md')
    agents = primary_source('repo:AGENTS.md')
    match = _module_context['re'].search(r'^## Scope Control\n.*?(?=^## |\Z)', agents, _module_context['re'].M | _module_context['re'].S)
    if not match:
        match = _module_context['re'].search(r'^.*(?:Change only EXPECTED_FILES|Only files listed in EXPECTED_FILES).*$' , agents, _module_context['re'].M)
    if not match: raise ValueError('missing repository scope constraints at the base')
    return dict(owner_instructions=instructions,
                primary_evidence=primary+[dict(source='repo:README.md', verbatim='\n\n'.join(readme.split('\n\n')[:2])),
                                  dict(source='repo:AGENTS.md', verbatim=agents.split('\n\n', 1)[0])]+documents,
                scope_constraints=[dict(source='repo:AGENTS.md', verbatim=match[0].rstrip())],
                open_questions=questions)
