"""Plan chooser validation; explicit call-time context preserves public dependency seams."""


def chooser(_module_context, /):
    from importlib.util import spec_from_file_location, module_from_spec
    spec = spec_from_file_location('agreement_plan_next', _module_context['Path'](_module_context['__file__']).with_name('plan-next.py'))
    module = module_from_spec(spec); spec.loader.exec_module(module)
    return module


def headers(_module_context, /, body):
    """Use the chooser's existing section reader, including duplicate rejection."""
    keys = set(_module_context['re'].findall(r'^([A-Z][A-Z0-9_ -]*):', body, _module_context['re'].M))
    return {key:_module_context['chooser']().section(body.splitlines(), key) for key in keys}


def exact_files(_module_context, /, body):
    paths, bad = _module_context['chooser']().parse_expected(body.splitlines())
    if paths is None or bad or not paths:
        raise ValueError('EXPECTED_FILES header missing or not an exact list: '+ '; '.join(bad or ['nonempty exact file set required']))
    return set(paths)


def position_checks(_module_context, /, directory, base, number, reject):
    """Verify launcher proof before any reconciliation; full check runs before posting."""
    ih = _module_context['pa'].sha(directory/'inputs.md'); runs = set(); instances = set(); bodies = {}
    for agent in ('Codex', 'Claude'):
        work = _module_context['debate'].position_directory(directory, agent, number)
        name = agent.lower()+'-position.md'
        try:
            raw_revision = (_module_context['debate'].capture_receipt(work/'revision.json')
                            if number > 1 else None)
            meta, body = _module_context['pa'].document(work/name)
            ev = work/(agent.lower()+'-isolation')
            snapshots = {}
            receipt = _module_context['verify'](ev, snapshots=snapshots)
            cfg = snapshots['config.json']
            _module_context['pa'].require(meta.get('author') == agent and meta.get('fresh') is True and
                       meta.get('role') == ('independent-position' if number == 1 else 'revised-position') and
                       meta.get('attestation') == (_module_context['pa'].ATTESTATION if number == 1 else _module_context['debate'].REVISION_ATTESTATION) and
                       'dry_run' not in meta,
                       'fresh independent position required')
            _module_context['pa'].require(meta.get('inputs_sha256') == ih and cfg.get('position') == dict(base=base, inputs_sha256=ih, **({} if number == 1 else
                           dict(round=number, revision_sha256=_module_context['hashlib'].sha256(raw_revision).hexdigest()))),
                       'position inputs/base differs')
            _module_context['pa'].require(meta.get('run_id') == receipt['run_id'] and receipt['run_id'] not in runs,
                       'position run reused/differs')
            _module_context['pa'].require(meta.get('instance_id') and meta['instance_id'] not in instances and
                       cfg.get('instance_id') == meta['instance_id'] and cfg.get('position_agent') == agent,
                       'position instance/agent differs')
            _module_context['pa'].require(cfg.get('profile') == 'position' and cfg.get('purpose','packet-position') == 'packet-position' and cfg.get('extra_mounts', []) == [] and
                       set(cfg['hosts']) <= _module_context['POSITION_HOSTS'] | {'mcp.context7.com', 'api.anthropic.com'} and
                       _module_context['surface'](cfg) == {k:cfg[k] for k in ('mounts', 'skeleton_dirs')}, 'position surface differs')
            answer_digest = snapshots['answer.sha256'].decode().strip()
            _module_context['pa'].require(meta.get('time') == cfg.get('position_time') and
                       _module_context['re'].fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z', meta.get('time', '')) and
                       answer_digest == _module_context['pa'].sha(work/name), 'position output/time differs')
            try:
                _module_context['pa'].validate_position(body)
            except ValueError as error:
                raise ValueError(agent+' malformed position: '+str(error)) from error
            if work != directory:
                try:
                    _module_context['debate'].check_revision(meta, body, _module_context['debate'].parse_receipt(raw_revision), agent)
                except (AttributeError, RecursionError, KeyError, TypeError):
                    raise ValueError('packet agreement: malformed receipt') from None
            if _module_context['sources'].packet_evidence(body):
                raise ValueError('EVIDENCE_FILE is supplied by the pilot only')
            measured = _module_context['headers'](body)
            if 'MEASURED_BASE' in measured and (measured['MEASURED_BASE'] is None or measured['MEASURED_BASE'].strip() != base):
                raise ValueError('position measured base differs')
            runs.add(receipt['run_id']); instances.add(meta['instance_id']); bodies[agent] = body
        except (OSError, ValueError, KeyError, TypeError):
            rejected = _module_context['pa'].retain_rejected(work/name, work/(agent.lower()+'-position.rejected.md')) if reject else None
            if rejected is not None:
                (work/name).unlink()
            raise
    return bodies
