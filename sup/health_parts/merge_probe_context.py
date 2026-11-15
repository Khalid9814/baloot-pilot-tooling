"""Current source observation for the supervisor's read-only probe task."""
from pathlib import Path
import json
import os
import socket
import stat
import subprocess
from health_parts.merge_rollout_contract import binding, digest, encoded, hex_value


def require_current_task(context):
    from health_parts.merge_probe_task import Task
    if type(context) is not Task:raise ValueError('supervisor task capability required')
    return context.check()


def git(source, *args):
    from pilot_git import command, environment
    result=subprocess.run(command(['--no-optional-locks','-C',str(source),*args]),env=environment(),capture_output=True,text=True,timeout=30)
    if result.returncode:raise ValueError('probe source Git custody/ancestry refused')
    return result.stdout.strip()


def regular(path):
    """Read one physical file without following links or blocking on a FIFO."""
    path=Path(path).absolute()
    directory=os.open(path.anchor,os.O_RDONLY|os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=directory)
            os.close(directory);directory=child
        fd=os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
        with os.fdopen(fd,'rb') as stream:
            before=os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):raise ValueError('probe source is not a physical regular file')
            raw=stream.read();after=os.fstat(stream.fileno())
            if (before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns):
                raise ValueError('probe source changed during read')
            return raw
    finally:os.close(directory)


def verified_landing(deployment,commit):
    """Keep full landing verification; compare aliases by mounted object identity."""
    from landing import verify_active,ALIAS_DIRS
    deployment=Path(deployment)
    previous=(deployment/'current').resolve(strict=True)
    path=deployment/'receipts'/(previous.name+'.json');raw=regular(path)
    # This initial snapshot is untrusted until the complete verifier returns
    # the same generation and the exact receipt bytes are still present.
    generation=verify_active(deployment,commit,check_aliases=False)
    if generation!=previous or regular(path)!=raw or (deployment/'current').resolve(strict=True)!=previous:
        raise ValueError('landed receipt/pointer changed across full verification')
    aliases=json.loads(raw).get('companion_aliases',{})
    if not isinstance(aliases,dict) or set(aliases)-set(ALIAS_DIRS):
        raise ValueError('invalid landed companion alias inventory')
    for name,source in aliases.items():
        alias=Path(source);target=generation/'codex-tasks'/name
        if not alias.is_symlink() or not os.path.samefile(alias,target):
            raise ValueError('live companion is not the landed generation alias: '+name)
    if regular(path)!=raw or (deployment/'current').resolve(strict=True)!=generation:
        raise ValueError('landed alias receipt/pointer changed during verification')
    return generation


def observe_source(context):
    """Observed data, never authority by itself; task producer binds its custody."""
    from merge_record import api
    from plan_owner import Owner, CHAIN
    base=context.trusted_base;commit=context.tooling_commit
    if not hex_value(base,40) or not hex_value(commit,40) or base==commit:
        raise ValueError('explicit task trusted base and distinct tooling commit required')
    if type(context.pr) is not int or context.pr<=0:
        raise ValueError('exact current task PR required')
    if any(not Path(getattr(context,key)).is_absolute() for key in
           ('source_root','deployment','state','tasks','owner_checkpoint','product_repo','plan')):
        raise ValueError('task custody paths must be explicit absolute paths')
    source=Path(context.source_root).resolve(strict=True)
    if not (source/'.git').exists() or git(source,'rev-parse','HEAD')!=commit or git(source,'status','--porcelain'):
        raise ValueError('probe requires the exact clean supervisor source checkout')
    git(source,'cat-file','-e',base+'^{commit}');git(source,'merge-base','--is-ancestor',base,commit)
    deployment=Path(context.deployment).resolve(strict=True)
    generation=verified_landing(deployment,commit)
    if not os.path.samefile(__file__,generation/'baloot-autopilot3/sup/health_parts/merge_probe_context.py'):
        raise ValueError('probe observer must execute from the attested immutable generation')
    if os.environ.get('AP3_DEPLOYMENT') and not os.path.samefile(os.environ['AP3_DEPLOYMENT'],deployment):
        raise ValueError('inherited landed deployment differs from task custody')
    # The landed generation is already commit + full manifest bound. Do not call
    # source_generation here: its landed branch consults an ambient tooling ref.
    receipt_path=deployment/'receipts'/(generation.name+'.json')
    receipt_raw=regular(receipt_path);receipt=json.loads(receipt_raw)
    if receipt.get('commit')!=commit or receipt.get('generation')!=generation.name:
        raise ValueError('source generation receipt changed')
    state=Path(context.state)
    if not os.path.samefile(state,deployment/'runtime/baloot-state'):
        raise ValueError('probe state differs from attested runtime custody')
    st=state.stat();identity=digest(encoded([st.st_dev,st.st_ino]))
    product=Path(context.product_repo).resolve(strict=True)
    if not (product/'.git').exists() or Path(git(product,'rev-parse','--show-toplevel')).resolve()!=product:
        raise ValueError('explicit supervisor product checkout required')
    product_stat=product.stat()
    pr=api('pulls/'+str(context.pr));main=api('branches/main')['commit']['sha']
    if pr.get('number')!=context.pr or pr.get('state')!='open':
        raise ValueError('probe requires the exact current open PR')
    if pr.get('base',{}).get('ref')!='main':raise ValueError('probe PR does not target main')
    tasks=Path(context.tasks);chain=tasks/'owner-answers.chain.tsv';ledger=tasks/'claude-ledger.md'
    checkpoint=Path(context.owner_checkpoint)
    read_chain=lambda:regular(chain).decode();read_ledger=lambda:regular(ledger).decode()
    owner=Owner(CHAIN.seed_plan(read_chain()),read_ledger,read_chain,
                expected_head=lambda:CHAIN.checkpoint_head(checkpoint,read=regular),state=state)
    head=owner.checkpoint();owner.blocks()
    rows=CHAIN.decode(read_chain())
    if not rows or rows[-1][3]!=head or owner.checkpoint()!=head:
        raise ValueError('probe Owner context is not the latest echoed chain')
    value=binding(dict(repo='Khalid9814/baloot-platform',pr=context.pr,head=pr['head']['sha'],product_base=main,
        trusted_base=base,tooling_commit=commit,generation=generation.name,host=socket.gethostname(),
        boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),state_identity=identity))
    if verified_landing(deployment,commit)!=generation or regular(receipt_path)!=receipt_raw:
        raise ValueError('landed source changed across observation')
    # The full inventory verifier can take time. Recheck live authority/head and
    # lightweight custody after it, rather than returning its earlier snapshot.
    if git(source,'rev-parse','HEAD')!=commit or git(source,'status','--porcelain'):
        raise ValueError('supervisor source checkout changed during verification')
    latest=api('pulls/'+str(context.pr));latest_main=api('branches/main')['commit']['sha']
    if ((latest.get('number'),latest.get('state'),latest.get('base',{}).get('ref'),latest.get('head',{}).get('sha'))!=
            (context.pr,'open','main',value['head']) or latest_main!=main):
        raise ValueError('product head/main changed during source verification')
    owner.blocks()
    if owner.checkpoint()!=head:raise ValueError('Owner checkpoint changed during source verification')
    if (deployment/'current').resolve(strict=True)!=generation or regular(receipt_path)!=receipt_raw:
        raise ValueError('landed pointer/receipt changed during final observation')
    return dict(binding=value,owner_checkpoint=head,source_manifest_sha256=receipt['manifest_sha256'],
                product_repository_identity=[product_stat.st_dev,product_stat.st_ino])


def observe(task):
    return require_current_task(task)
