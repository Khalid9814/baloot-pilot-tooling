"""CLI source adapters scoped to this chooser call, without module-global mutation."""
from pathlib import Path


def tasks_root(args, default):
    # CLI defaults already select TASKS/master-plan-v53.json. An explicit plan
    # selects its sibling sources even without Owner or transport overrides.
    plan = getattr(args, 'plan', None)
    return Path(plan).parent if plan is not None else Path(default)


def executable(api, args, plan, files=None):
    from agreement_producer_parts.input_context import bind, options
    from plan_evidence import Provider
    from plan_next_parts import authority
    file_defaults = {}
    class PreflightProvider(Provider):
        def file(self, path, missing=None):
            file_defaults[str(Path(path))] = missing
            return super().file(path, missing=missing)
    provider = bind(PreflightProvider(plan, args.state, args.repo, merged=[], open_prs=[]), tasks_root(args, api['TASKS']), context=options(args))
    context = dict(api, TASKS=tasks_root(args, api['TASKS']), _source_state=Path(args.state),
                   _source_owner=lambda value: provider.owner, _source_read=provider.read, _source_file=provider.file)
    def invoke(name):
        return lambda *pos: getattr(authority, name)(context, *pos)
    for name in ('adoption_problems', 'owner_start_override', 'report_owner_start_override'):
        context[name] = invoke(name)
    problems = authority.executable_problems(context, plan, args.receipt, files)
    args.authority_inputs = dict(provider.inputs)
    args.authority_file_defaults = file_defaults
    return problems


def provider(args, plan, state, repo, merged, prs, tasks):
    from plan_evidence import Provider
    from agreement_producer_parts.input_context import bind, options
    value = bind(Provider(plan, state, repo, merged, prs), tasks_root(args, tasks), context=options(args))
    from agreement_producer_parts.source_routes import KEY
    files = getattr(args, 'authority_file_defaults', {})
    for key, raw in getattr(args, 'authority_inputs', {}).items():
        if key == KEY:
            if value.inputs[key] != raw: raise ValueError('source routing changed after preflight')
        elif key == 'exclusions-valid':
            if value.inputs[key] != raw: raise ValueError('exclusion state changed after preflight')
        elif key in files and value.file(Path(key),missing=files[key]) != raw:
            raise ValueError('owner authority changed after preflight')
        value.inputs[key] = raw
    return value
