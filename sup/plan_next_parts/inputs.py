"""Plan chooser inputs; explicit call-time context preserves public dependency seams."""


def token_re(_module_context, /, sid):
    return _module_context['re'].compile(r'(?<![A-Za-z0-9_.-])' + _module_context['re'].escape(sid) + r'(?![A-Za-z0-9_-]|\.[A-Za-z0-9])')


def titled(_module_context, /, titles, code):
    """Merged PRs whose title contains '(<code>)' exactly (parentheses make it an exact token)."""
    return [n for n, t in titles if f'({code})' in t]


def load_plan(_module_context, /, path):
    try:
        raw = _module_context['Path'](path).read_bytes()
        plan = _module_context['json'].loads(raw.decode('utf-8'))
    except (OSError, ValueError) as exc:
        raise _module_context['Fatal'](f'plan unreadable: {exc}')
    try: from jsonschema import Draft7Validator
    except ImportError as exc: raise _module_context['Fatal']("plan schema validator unavailable: jsonschema") from exc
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
        raise _module_context['Fatal']('plan shape at '+'.'.join(map(str,error.absolute_path))+': '+error.message)
    if isinstance(plan,dict):plan['_source_sha256']=_module_context['hashlib'].sha256(raw).hexdigest()
    slices = plan.get('slices') if isinstance(plan, dict) else None
    if not isinstance(slices, list) or not slices:
        raise _module_context['Fatal']('plan has no slices list')
    ids, orders = set(), set()
    for s in slices:
        if not isinstance(s, dict):
            raise _module_context['Fatal']('plan slice is not an object')
        sid, order, kind = s.get('slice_id'), s.get('order'), s.get('kind')
        if not isinstance(sid, str) or not _module_context['re'].fullmatch(_module_context['ID'], sid) or sid in ids:
            raise _module_context['Fatal'](f'bad or duplicate slice_id {sid!r}')
        if (not isinstance(order, (int, float)) or isinstance(order, bool) or
                (isinstance(order, float) and not _module_context['math'].isfinite(order)) or order in orders):
            raise _module_context['Fatal'](f'bad or duplicate order for {sid}')
        if kind not in ('PR', 'CHECK', 'OWNER'):
            raise _module_context['Fatal'](f'bad kind {kind!r} for {sid}')
        ids.add(sid)
        orders.add(order)
    return plan


def load_records(_module_context, /, path, ids):
    p = _module_context['Path'](path)
    if not p.exists():
        return []
    try:
        text = p.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError) as exc:
        raise _module_context['Fatal'](f'{p} unreadable: {exc}')
    if any(line.startswith('row_id\t') or len(line.split('\t'))==10 for line in text.splitlines() if line.strip()):
        from plan_records import read_records
        return read_records(text,ids)
    recs = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith('#') or line.split('\t')[0].strip() == 'slice_id':
            continue
        cols = [c.strip() for c in line.split('\t')]
        if len(cols) not in (4, 5, 6) or not all(cols):
            raise _module_context['Fatal'](f'{p}:{n}: expected 4-6 non-empty tab-separated columns')
        sid, date, ev, who = cols[:4]
        kind = cols[4] if len(cols) >= 5 else 'COMPLETION'
        if kind not in _module_context['KINDS']:
            raise _module_context['Fatal'](f'{p}:{n}: unknown kind {kind!r}')
        if sid not in ids:
            raise _module_context['Fatal'](f'{p}:{n}: {sid!r} is not a plan slice')
        if not _module_context['DATE'].fullmatch(date):
            raise _module_context['Fatal'](f'{p}:{n}: date {date!r} is not a UTC date')
        recs.append(dict(sid=sid, date=date, evidence=ev, who=who, kind=kind,
                         outcome=cols[5] if len(cols) == 6 else '', line=n,
                         owner=bool(_module_context['OWNER_EVIDENCE'].fullmatch(ev)), url=bool(_module_context['URL'].fullmatch(ev))))
    return recs


def section(_module_context, /, lines, name):
    idx = [i for i, l in enumerate(lines) if l.startswith(name + ':')]
    if len(idx) != 1:
        return None
    i = idx[0]
    body = [lines[i][len(name) + 1:]]
    for l in lines[i + 1:]:
        if _module_context['HEADER'].match(l) or _module_context['re'].match(r'^#{1,6}\s', l):
            break
        body.append(l)
    return '\n'.join(body)


def task_code(_module_context, /, text):
    m = _module_context['re'].search(r'^TASK_CODE:\s*(\S+)', text, _module_context['re'].M)
    return m.group(1) if m else None
