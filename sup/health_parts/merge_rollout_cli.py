"""Explicit supervisor entry; importing this module never probes or activates."""
import argparse
import json
import secrets
import sys
from health_parts.merge_rollout_contract import encoded,question,proposal
from health_parts.merge_rollout_store import regular


def main(argv=None):
    parser=argparse.ArgumentParser()
    commands=parser.add_subparsers(dest='command',required=True)
    declare=commands.add_parser('proposal')
    declare.add_argument('purpose',choices=('staged','activate'))
    declare.add_argument('--issued-at',required=True)
    declare.add_argument('--expires-at',required=True)
    declare.add_argument('--probe-sha256')
    for name in ('stage','activate'):
        command=commands.add_parser(name)
        command.add_argument('--proposal',required=True)
        command.add_argument('--owner-receipt',required=True)
        if name=='activate':command.add_argument('--probe-nonce',required=True)
    commands.add_parser('probe');commands.add_parser('status')
    args=parser.parse_args(argv)
    from health_parts import merge_rollout_runtime as runtime
    try:
        if args.command=='proposal':
            current=runtime.observe()
            value=proposal(dict(schema=1,purpose=args.purpose,binding=current.value['binding'],
                owner_anchor=current.value['owner_checkpoint'],issued_at=args.issued_at,
                expires_at=args.expires_at,nonce=secrets.token_hex(32),probe_sha256=args.probe_sha256))
            raw=encoded(value)
            print(json.dumps(dict(proposal=raw.decode(),question=question(raw)),ensure_ascii=False))
        elif args.command=='probe':
            from health_parts.merge_probe_task import publish_task,read_descriptor
            from health_parts.merge_probe_run import run
            from health_parts.merge_probe_receipt import read_observation
            with publish_task() as task:
                run(task)
                _,descriptor=read_descriptor(task.descriptor)
                result=read_observation(task,descriptor['nonce'])
                print(json.dumps(dict(status='observed',nonce=descriptor['nonce'],
                    receipt_sha256=result['receipt_sha256'],activation_authorized=False)))
        elif args.command=='status':
            current=runtime.observe()
            from health_parts.merge_mode import effective_enforcement_mode,plan_state
            context=current.context
            print(json.dumps(effective_enforcement_mode(context.state,plan_state(context.plan,context.state),
                               repo=context.product_repo,pr=context.pr),ensure_ascii=False))
        else:
            raw=regular(args.proposal);receipt=json.loads(regular(args.owner_receipt))
            identity=(runtime.install_stage(raw,receipt) if args.command=='stage' else
                      runtime.activate(raw,receipt,args.probe_nonce))
            print(json.dumps(dict(status='installed',purpose=args.command,record_sha256=identity)))
        return 0
    except (OSError,ValueError,KeyError,TypeError) as error:
        print('merge rollout held: '+str(error),file=sys.stderr)
        return 1
