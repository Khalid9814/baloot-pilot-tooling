"""Explicit child options; a receipt catalog is replay-only, never a model escape hatch."""
import json
from pathlib import Path

ADAPTERS=('position_command_json','review_command_json','publish_command_json','comment_command_json',
          'dry_run_command_json','plan_next_command_json')


def read_config(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>256*1024:
        raise ValueError('scope/parent configuration must be bounded and regular')
    value=json.loads(path.read_bytes())
    if not isinstance(value,dict):raise ValueError('configuration must be an object')
    return value


def values(a):
    result=dict(codex_model='gpt-6-luna',claude_model='sonnet',proof_catalog=None)
    config=getattr(a,'config',None)
    if config:
        source=read_config(config)
        if set(source)-set(result):raise ValueError('scope config accepts only models and verified proof catalog')
        result.update(source)
    for key in result:
        value=getattr(a,key,None)
        if value is not None:result[key]=value
    if getattr(a,'comment_command_json',None) is not None and result['proof_catalog'] is None:
        raise ValueError('scope source adapter requires explicit proof catalog; no live model fallback')
    if result['proof_catalog'] is not None:
        result['proof_catalog']=str(Path(result['proof_catalog']).absolute())
    return result


def child_options(a):
    from types import SimpleNamespace
    scope=SimpleNamespace(config=getattr(a,'scope_config',None),proof_catalog=getattr(a,'scope_proof_catalog',None),
                          codex_model=getattr(a,'codex_model',None),claude_model=getattr(a,'claude_model',None))
    effective=values(scope)
    parent=read_config(a.config) if getattr(a,'config',None) and Path(a.config).exists() else {}
    injected=any(getattr(a,key,None) is not None or parent.get(key) is not None or
                 parent.get(key.removesuffix('_json')) is not None for key in ADAPTERS)
    if injected and effective['proof_catalog'] is None:
        raise ValueError('packet/chooser adapters require explicit scope proof catalog; no live scope fallback')
    result=[]
    if scope.config:result+=['--config',str(Path(scope.config).absolute())]
    for key,value in effective.items():
        if value is not None:result+=['--'+key.replace('_','-'),str(value)]
    return result


def remedy_arguments(argv,root,tasks,description):
    """Preserve existing remedy CLI defaults while adding explicit scope options."""
    import argparse
    p=argparse.ArgumentParser(description=description)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--selection');p.add_argument('--chooser-rc',type=int)
    p.add_argument('--scope-config',type=Path);p.add_argument('--scope-proof-catalog',type=Path)
    p.add_argument('--codex-model');p.add_argument('--claude-model')
    defaults=dict(root=root,state=root/'baloot-state',plan=tasks/'master-plan.json',
                  repo=Path('/home/khalid/work/baloot-platform'),completions=tasks/'plan-completions.tsv',
                  agreements=tasks/'packet-agreements',evidence_dir=tasks/'agreement-inputs',
                  ledger=tasks/'claude-ledger.md',chain=tasks/'owner-answers.chain.tsv')
    for key,default in defaults.items():p.add_argument('--'+key.replace('_','-'),type=Path,default=default)
    return p.parse_args(argv)
