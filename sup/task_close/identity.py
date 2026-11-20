"""Exact terminal identity from retained supervisor binding and fresh provider reads."""
import hashlib
import json
import re
from . import records
from repair_lifecycle.creation_transport import command


def git(repo,*args):
    from resource_lifetime import inherited_fds
    from integration_scope import git as guarded
    return guarded(repo,*args,resource_fds=inherited_fds()).decode()


def observe(repo,pr):
    if type(pr) is not int or pr<=0:raise ValueError('positive terminal PR number required')
    raw=command(['gh','api',f'repos/{records.REPO}/pulls/{pr}'])
    row=json.loads(raw);head=row.get('head');base=row.get('base')
    if (not isinstance(head,dict) or not isinstance(base,dict) or
            not isinstance(head.get('repo'),dict) or not isinstance(base.get('repo'),dict) or
            row.get('number')!=pr or row.get('state')!='closed' or
            head['repo'].get('full_name')!=records.REPO or base['repo'].get('full_name')!=records.REPO or
            not re.fullmatch('[0-9a-f]{40}',str(head.get('sha','')))):
        raise ValueError('exact terminal repository/PR/head/closed identity required')
    terminal='merged' if row.get('merged_at') and row.get('merged') is True else 'closed'
    merged=row.get('merge_commit_sha') if terminal=='merged' else None
    git(repo,'fetch','--no-tags','origin','main')
    local=git(repo,'rev-parse','origin/main')
    remote=git(repo,'ls-remote','origin','refs/heads/main')
    main=local.strip()
    if remote.split()[:1]!=[main] or not re.fullmatch('[0-9a-f]{40}',main):
        raise ValueError('terminal main observation is stale or unreadable')
    if terminal=='merged':
        if not re.fullmatch('[0-9a-f]{40}',str(merged)):raise ValueError('exact terminal merge SHA required')
        git(repo,'merge-base','--is-ancestor',merged,main)
    return dict(pr=row,main=main,terminal=terminal,merge_sha=merged,provider_sha256=hashlib.sha256(raw).hexdigest())


def _creation_admission(state,row,number,pr):
    """Use the immutable successful create receipt for priority Tasks without a roadmap agreement."""
    from repair_lifecycle import creation_records
    from repair_lifecycle.creation_ready import receipt
    from repair_lifecycle.creation_transport import verify
    path=records.member(state,'pr-creations/'+row['task_code']+'-'+row['generation']+'.json')
    intent=records.load(path)
    if not isinstance(intent,dict) or intent.get('phase') not in ('verified','completed'):
        raise ValueError('retained successful Task PR creation required')
    request=creation_records.request(intent.get('request'))
    creation_records.validate(intent,request)
    if (intent.get('creation_receipt')!=receipt(intent) or verify(intent)!=number or
            request.get('repo')!=records.REPO or request.get('task_code')!=row['task_code'] or
            request.get('task_generation')!=row['generation'] or
            request.get('packet_sha256')!=records.packet(row) or request.get('branch')!=row['branch'] or
            request.get('branch')!=pr['head']['ref'] or request.get('base')!=pr['base']['ref']):
        raise ValueError('retained Task creation receipt differs from exact PR/packet/branch/base')
    return dict(kind='retained-task-creation-v1',pr=number,head_ref=request['branch'],
                base_ref=request['base'],head=request['head'],
                admission=dict(slice_id=row['task_code'],packet_sha256=records.packet(row)))


def binding(state,row,observed):
    pr=observed['pr'];number=pr['number'];head=pr['head']['sha']
    if row.get('pr') not in (None,number) or row['branch']!=pr['head']['ref']:
        raise ValueError('terminal PR differs from retained task branch/binding')
    admitted=records.load(records.member(state,f'plan-pr-agreements/{number}.json'))
    if admitted is None:
        admitted=_creation_admission(state,row,number,pr)
    if (not isinstance(admitted,dict) or admitted.get('kind') not in ('plan-pr-agreement-v1','retained-task-creation-v1') or
            admitted.get('pr')!=number or admitted.get('head_ref')!=row['branch'] or
            admitted.get('base_ref')!=pr['base']['ref'] or
            admitted.get('admission',{}).get('slice_id')!=row['task_code'] or
            admitted['admission'].get('packet_sha256')!=records.packet(row)):
        raise ValueError('exact retained task/packet/PR admission required')
    # The original binding stays immutable; an author repair needs an actual
    # retained final-head observation or the existing authored merge record.
    later=records.load(records.member(state,f'plan-pr-agreement-observations/{number}/{head}.json'))
    assessment=records.load(records.member(state,f'merge-records/{number}-{head}.json'))
    known=admitted.get('head')==head or later==dict(admitted,head=head)
    known=known or (isinstance(assessment,dict) and assessment.get('head')==head and
           assessment.get('pr')==number and assessment.get('slice_id')==row['task_code'])
    if not known:raise ValueError('terminal head has no retained publication/merge provenance')
    return admitted


def identify(state,row,observed):
    binding(state,row,observed);pr=observed['pr']
    return dict(repo=records.REPO,task_code=row['task_code'],generation=row['generation'],
                packet_sha256=records.packet(row),pr=pr['number'],branch=row['branch'],head=pr['head']['sha'],
                base_repo=pr['base']['repo']['full_name'],base_ref=pr['base']['ref'],
                terminal=observed['terminal'],merge_sha=observed['merge_sha'])
