"""Explicit source paths recorded for replay; no executable adapters in snapshots."""
import json
from pathlib import Path

KEY = 'input-source-context'


def route(tasks, context, owner=None):
    from plan_owner import CHAIN
    tasks = Path(tasks); context = context or {}
    chain = Path(context.get('chain', tasks/'owner-answers.chain.tsv'))
    ledger = Path(context.get('ledger', tasks/'claude-ledger.md'))
    checkpoint = CHAIN.checkpoint_path(chain)
    if owner is not None:
        selected = [getattr(callback, '_input_path', None)
                    for callback in (owner.ledger, owner.chain, owner.expected_head)]
        if any(not isinstance(path,Path) for path in selected):
            raise ValueError('bound owner routing requires its recorded source paths')
        ledger,chain,checkpoint = selected
    return dict(version=1, artifact_context_reader=context.get('comment_command_json') is not None, tasks=str(tasks), ledger=str(ledger),
                chain=str(chain), checkpoint=str(checkpoint),
                plan=str(context.get('plan', tasks/'master-plan-v53.json')),
                completions=str(context.get('completions', tasks/'plan-completions.tsv')))


def record(provider, tasks, context):
    from agreement_sources import read_regular, tasks_path, verified
    paths = route(tasks, context, provider.owner)
    provider.inputs[KEY] = json.dumps(paths, sort_keys=True).encode()
    def read_task(source):
        path = tasks_path(source); raw = read_regular(Path(paths['tasks']), path)
        # Record the descriptor-validated bytes; never reopen through file().
        provider.inputs[str(Path(paths['tasks'])/path)] = raw
        return raw
    provider._task_source_reader = read_task
    def task_document(source, digest):
        raw = read_task(source)
        provider.inputs['task-source:'+source] = raw
        return verified(raw, digest)
    provider.task_document = task_document
    return paths


def restore(provider, raw):
    """Restore only recorded paths; read from Replay.file, never live defaults."""
    from plan_owner import Owner, CHAIN
    paths = json.loads(raw)
    if (not isinstance(paths, dict) or set(paths) != {'version','artifact_context_reader','tasks','ledger','chain','checkpoint','plan','completions'}
            or paths['version'] != 1 or type(paths['artifact_context_reader']) is not bool
            or any(not isinstance(v, str) or not v for k,v in paths.items() if k not in ('version','artifact_context_reader'))):
        raise ValueError('invalid input source routing snapshot')
    provider.inputs[KEY] = raw
    from agreement_sources import tasks_path
    provider._task_source_reader = lambda source: provider.file(Path(paths['tasks'])/tasks_path(source))
    provider.owner = Owner(provider.plan, lambda: provider.file(Path(paths['ledger'])).decode(),
                           lambda: provider.file(Path(paths['chain'])).decode(),
                           expected_head=lambda: CHAIN.checkpoint_head(Path(paths['checkpoint']), provider.file),
                           state=provider.state, read_file=provider.file)
    if paths['artifact_context_reader']:
        from agreement_sources import artifact_source
        def blob(commit, path):
            result=provider.git('show',commit+':'+path)
            if result.returncode:raise ValueError('artifact missing at cited commit')
            return result.stdout
        provider.read=lambda url: artifact_source(url,blob,lambda n:provider.api('issues/comments/'+str(n))).encode()
    return paths


def capture_task(provider, source):
    """Use a code-bound live/replay reader, never a serialized dispatch flag."""
    provider.inputs[KEY]  # Require explicit routing, including in fixture adapters.
    reader = getattr(provider, '_task_source_reader', None)
    if not callable(reader):raise ValueError('task source requires a bound capture reader')
    return reader(source)
