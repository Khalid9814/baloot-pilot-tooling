"""Agreement provenance dispatch, entered through the existing fenced token CLI."""
import argparse
import json
from pathlib import Path
from plan_next_parts.pr_binding import bind, prepare_body, recovery_body


def main(argv=None):
    p = argparse.ArgumentParser()
    commands=p.add_subparsers(dest='command',required=True)
    prepare=commands.add_parser('prepare-body')
    for name in ('state','slice_id','packet','body'): prepare.add_argument(name)
    recovery=commands.add_parser('prepare-recovery')
    for name in ('state','slice_id','packet','pr_json','head','branch','base'): recovery.add_argument(name)
    recovery.add_argument('pr',type=int); recovery.add_argument('output')
    binding=commands.add_parser('bind')
    for name in ('state', 'slice_id', 'packet', 'pr_json', 'head', 'branch', 'base'):
        binding.add_argument(name)
    binding.add_argument('pr', type=int)
    a = p.parse_args(argv)
    if a.command=='prepare-body':
        prepare_body(a.state,a.slice_id,a.packet,a.body)
    elif a.command=='prepare-recovery':
        print(recovery_body(a.state,a.slice_id,a.packet,a.pr,json.loads(Path(a.pr_json).read_bytes()),a.head,a.branch,a.base,a.output))
    else:
        bind(a.state, a.slice_id, a.packet, a.pr,
             json.loads(Path(a.pr_json).read_bytes()), a.head, a.branch, a.base)
