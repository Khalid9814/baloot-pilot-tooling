"""Closed current revisions over the untouched S2 byte certificate."""
import hashlib
import json
import re
from pathlib import Path

ENTRY_HISTORY = 'sup/baloot/history/entry-before-pr83-split-claim.sh.txt'
CLOSURE_HISTORY = 'sup/baloot/history/closure-before-pr83-split-claim.json'
ROLLOUT_HISTORY = 'sup/baloot/history/before-enforcement-rollout-mergegate.sh.txt'
REVIEW_MEMBERS = ('sup/baloot/active-slot.sh', 'sup/baloot/repair.sh',
                  'sup/baloot/review-runtime.sh', 'threads.sh')
FIELDS = {'schema', 'reason', 'base_certificate_sha256', 'historical_entry_sha256',
          'historical_closure_sha256', 'current_entry_sha256', 'current_closure_sha256',
          'external_revision'}
TASK_REVISION = 'sup/baloot/task-effect-revision.json'
RESOURCE_LIFETIME_REVISION = 'sup/baloot/resource-lifetime-revision.json'
RESOURCE_LIFETIME_CLOSURE_HISTORY = 'sup/baloot/history/closure-before-resource-lifetime.json'


def digest(raw):return hashlib.sha256(raw).hexdigest()


def verify_rollout_member(root, boundary, before):
    """Only the exact product repo/PR forwarding delta, never a generic reseal."""
    if (not isinstance(boundary,dict) or set(boundary)!={'schema','reason','member'} or
            boundary['schema']!='baloot-enforcement-rollout/v1' or
            not isinstance(boundary['reason'],str) or not boundary['reason'].strip()):
        raise ValueError('invalid baloot enforcement rollout schema')
    member=boundary['member']
    if (not isinstance(member,dict) or set(member)!={'path','historical_sha256','current_sha256'} or
            member['path']!='mergegate.sh' or any(not isinstance(member[k],str) or
            not re.fullmatch('[0-9a-f]{64}',member[k]) for k in ('historical_sha256','current_sha256'))):
        raise ValueError('invalid baloot enforcement rollout member')
    history=root/ROLLOUT_HISTORY
    if history.is_symlink() or not history.is_file() or history.stat().st_size>262144:
        raise ValueError('invalid baloot enforcement rollout history')
    historical=history.read_bytes()
    if digest(historical)!=member['historical_sha256'] or member['historical_sha256']!=before['files']['mergegate.sh']:
        raise ValueError('enforcement rollout history differs from original closure')
    expected=historical
    for old,new in ((b'python3 - "$D/sup" "$S" <<\'PYMODE\'',
                     b'python3 - "$D/sup" "$S" "$W/repo" "$pr" <<\'PYMODE\''),
                    (b'completion_enforced(sys.argv[2])',
                     b'completion_enforced(sys.argv[2],sys.argv[3],int(sys.argv[4]))')):
        if expected.count(old)!=1:raise ValueError('enforcement rollout historical callsite is not unique')
        expected=expected.replace(old,new,1)
    source=root/'mergegate.sh'
    if source.is_symlink() or not source.is_file() or source.read_bytes()!=expected:
        raise ValueError('mergegate changed beyond exact PR-context wiring')
    if digest(expected)!=member['current_sha256']:
        raise ValueError('enforcement rollout current digest differs')
    before['files']['mergegate.sh']=member['current_sha256']


def verify_task_effect_revision(root, locator, before, expected_entry):
    if not isinstance(locator,dict) or set(locator)!={'path','sha256'} or locator['path']!=TASK_REVISION:
        raise ValueError('invalid Task-effect source revision locator')
    side=root/TASK_REVISION
    if side.is_symlink() or not side.is_file() or side.stat().st_size>32768:
        raise ValueError('invalid bounded Task-effect source revision')
    raw=side.read_bytes()
    if digest(raw)!=locator['sha256']:raise ValueError('Task-effect source revision changed')
    revision=json.loads(raw)
    if (not isinstance(revision,dict) or set(revision)!={'schema','reason','historical_entry','entry_edits','members'} or
            revision['schema']!='baloot-task-effect-revision/v1' or
            not isinstance(revision['reason'],str) or not revision['reason'].strip()):
        raise ValueError('invalid Task-effect source revision schema')
    historical=revision['historical_entry']
    if (not isinstance(historical,dict) or set(historical)!={'path','sha256'} or
            historical['path']!='sup/baloot/history/entry-before-task-effects.sh.txt'):
        raise ValueError('invalid Task-effect historical entry locator')
    history=root/historical['path']
    if history.is_symlink() or not history.is_file() or history.stat().st_size>262144:
        raise ValueError('invalid Task-effect historical entry bytes')
    historical_raw=history.read_bytes()
    if digest(historical_raw)!=historical['sha256'] or historical_raw!=expected_entry:
        raise ValueError('Task-effect entry baseline differs from the existing pinned wiring')
    edits=revision['entry_edits']
    if not isinstance(edits,list) or not 1<=len(edits)<=8:
        raise ValueError('invalid bounded Task-effect entry edits')
    for edit in edits:
        if (not isinstance(edit,dict) or set(edit)!={'before','after'} or
                not isinstance(edit['before'],str) or not edit['before'] or
                not isinstance(edit['after'],str) or not edit['after'] or
                historical_raw.count(edit['before'].encode())!=1):
            raise ValueError('Task-effect entry edit is not uniquely anchored')
        historical_raw=historical_raw.replace(edit['before'].encode(),edit['after'].encode(),1)
    if not isinstance(revision['members'],list) or len(revision['members'])>64:
        raise ValueError('invalid Task-effect source member inventory')
    seen=set();projection={}
    for member in revision['members']:
        if (not isinstance(member,dict) or set(member)!={'path','historical_path','historical_sha256','current_sha256'} or
                not isinstance(member['path'],str) or member['path'] in seen or
                not re.fullmatch(r'(?:sup/baloot/[a-z][a-z0-9-]*\.sh|sup/merge-slot-yield\.sh)',member['path']) or
                any(not isinstance(member[k],str) or not re.fullmatch('[0-9a-f]{64}',member[k])
                    for k in ('historical_sha256','current_sha256'))):
            raise ValueError('invalid or duplicate Task-effect source member')
        seen.add(member['path']);history=root/member['historical_path'];source=root/member['path']
        if (member['historical_path']!='sup/baloot/history/task-effect-before-'+Path(member['path']).name+'.txt' or
                history.is_symlink() or not history.is_file() or history.stat().st_size>262144 or
                digest(history.read_bytes())!=member['historical_sha256'] or
                member['historical_sha256']!=before['files'].get(member['path']) or
                source.is_symlink() or not source.is_file() or digest(source.read_bytes())!=member['current_sha256']):
            raise ValueError('Task-effect source member historical/current bytes differ: '+member['path'])
        before['files'][member['path']]=member['current_sha256']
        if member['path'].startswith('sup/baloot/'):
            # An earlier immutable review-boundary layer may project an older
            # source. Keep that earliest parent projection after validating
            # this exact intermediate (main) revision.
            projection.setdefault(member['path'],history.read_bytes())
    return historical_raw,projection


def task_member_link(root, locator, path, prior_sha, current_sha):
    """Recognize one exact later source layer without skipping its verifier."""
    if not isinstance(locator,dict) or set(locator)!={'path','sha256'} or locator['path']!=TASK_REVISION:
        return False
    side=root/TASK_REVISION
    if side.is_symlink() or not side.is_file() or side.stat().st_size>32768:
        return False
    raw=side.read_bytes()
    if digest(raw)!=locator['sha256']:return False
    row=json.loads(raw)
    if not isinstance(row,dict) or row.get('schema')!='baloot-task-effect-revision/v1':return False
    for member in row.get('members',[]):
        if (isinstance(member,dict) and member.get('path')==path and
                member.get('historical_sha256')==prior_sha and member.get('current_sha256')==current_sha):
            return True
    return False


def resource_lifetime_intermediate(root, locator):
    if (not isinstance(locator,dict) or set(locator)!={'path','sha256'} or
            locator['path']!=RESOURCE_LIFETIME_REVISION):
        raise ValueError('invalid resource-lifetime revision locator')
    side=root/RESOURCE_LIFETIME_REVISION
    if side.is_symlink() or not side.is_file() or side.stat().st_size>16384:
        raise ValueError('invalid bounded resource-lifetime revision')
    raw=side.read_bytes()
    if digest(raw)!=locator['sha256']:
        raise ValueError('resource-lifetime revision digest differs')
    revision=json.loads(raw)
    path=revision.get('historical_closure_path') if isinstance(revision,dict) else None
    if path!=RESOURCE_LIFETIME_CLOSURE_HISTORY:
        raise ValueError('invalid resource-lifetime closure history locator')
    history=root/path
    if history.is_symlink() or not history.is_file() or history.stat().st_size>32768:
        raise ValueError('invalid resource-lifetime closure history')
    history_raw=history.read_bytes()
    expected=revision.get('historical_closure_sha256')
    if not isinstance(expected,str) or digest(history_raw)!=expected:
        raise ValueError('resource-lifetime closure history digest differs')
    return revision,history_raw


def verify_resource_lifetime_revision(root, locator, before, expected_entry):
    """Authorize only the descriptor-removal fix found by hosted qualification."""
    revision,historical_closure=resource_lifetime_intermediate(root,locator)
    required={'schema','reason','historical_path','historical_sha256','current_sha256','replacements'}
    required|={'historical_closure_path','historical_closure_sha256'}
    if (not isinstance(revision,dict) or set(revision)!=required or
            revision['schema']!='baloot-resource-lifetime-revision/v1' or
            not isinstance(revision['reason'],str) or not revision['reason'].strip() or
            revision['historical_path']!='sup/baloot/history/resource-lifetime-before-issue21-ci-fix.sh' or
            any(not isinstance(revision[key],str) or not re.fullmatch('[0-9a-f]{64}',revision[key])
                for key in ('historical_sha256','current_sha256')) or
            not isinstance(revision['historical_closure_sha256'],str) or
            not re.fullmatch('[0-9a-f]{64}',revision['historical_closure_sha256']) or
            not isinstance(revision['replacements'],list) or len(revision['replacements'])!=2):
        raise ValueError('invalid resource-lifetime revision schema')
    if json.loads(historical_closure)!=before:
        raise ValueError('resource-lifetime closure history differs from prior sealed revisions')
    path='sup/resource-lifetime.sh';history=root/revision['historical_path'];source=root/path
    if (history.is_symlink() or not history.is_file() or history.stat().st_size>32768 or
            digest(history.read_bytes())!=revision['historical_sha256'] or
            revision['historical_sha256']!=before['files'].get(path) or
            source.is_symlink() or not source.is_file()):
        raise ValueError('resource-lifetime historical source differs from the sealed closure')
    expected=history.read_bytes()
    for edit in revision['replacements']:
        if (not isinstance(edit,dict) or set(edit)!={'before','after'} or
                not isinstance(edit['before'],str) or not edit['before'] or
                not isinstance(edit['after'],str) or not edit['after'] or
                expected.count(edit['before'].encode())!=1):
            raise ValueError('resource-lifetime edit is not uniquely anchored')
        expected=expected.replace(edit['before'].encode(),edit['after'].encode(),1)
    actual=source.read_bytes()
    if expected!=actual or digest(actual)!=revision['current_sha256']:
        raise ValueError('resource-lifetime changed beyond the exact descriptor fix')
    before['files'][path]=revision['current_sha256']
    old_pin=digest(historical_closure).encode()
    new_pin=digest((root/'sup/baloot/closure.json').read_bytes()).encode()
    if expected_entry.count(old_pin)!=1:
        raise ValueError('resource-lifetime entry pin transition is not unique')
    return expected_entry.replace(old_pin,new_pin,1)


def verify_current_wiring(root, certificate):
    root=Path(root);path=root/'sup/baloot/current-wiring.json'
    entry=(root/'baloot.sh').read_bytes();closure=(root/'sup/baloot/closure.json').read_bytes()
    if not path.exists() and not path.is_symlink():
        for raw,key in ((entry,'entry_sha256'),(closure,'closure_sha256')):
            if digest(raw)!=certificate[key]:raise ValueError('unreviewed extraction wiring: '+key)
        return
    raw=path.read_bytes()
    if len(raw)>16384:raise ValueError('oversized baloot wiring revision')
    row=json.loads(raw)
    optional={'review_boundary','enforcement_rollout','task_revision','resource_lifetime_revision'}
    if (not isinstance(row,dict) or not FIELDS<=set(row) or set(row)-FIELDS-optional or row['schema']!='baloot-current-wiring/v1' or
            not isinstance(row['reason'],str) or not row['reason'].strip()):
        raise ValueError('invalid baloot wiring revision schema')
    for key in FIELDS-{'schema','reason','external_revision'}:
        if not isinstance(row[key],str) or not re.fullmatch('[0-9a-f]{64}',row[key]):
            raise ValueError('invalid baloot wiring revision digest')
    if digest((root/'sup/baloot/extraction.json').read_bytes())!=row['base_certificate_sha256']:
        raise ValueError('original baloot certificate changed')
    original_entry=(root/ENTRY_HISTORY).read_bytes();original_closure=(root/CLOSURE_HISTORY).read_bytes()
    for raw,key,old_key in ((original_entry,'historical_entry_sha256','entry_sha256'),
                            (original_closure,'historical_closure_sha256','closure_sha256')):
        if digest(raw)!=row[key] or row[key]!=certificate[old_key]:
            raise ValueError('original baloot wiring history changed')
    if digest(entry)!=row['current_entry_sha256'] or digest(closure)!=row['current_closure_sha256']:
        raise ValueError('current baloot wiring pin differs')
    oldpin=certificate['closure_sha256'].encode();newpin=row['current_closure_sha256'].encode()
    if (original_entry.count(oldpin)!=1 or
            original_entry.count(b"hexdigest() != '"+oldpin+b"'")!=1 or
            original_entry.replace(oldpin,newpin,1)!=entry and 'task_revision' not in row):
        raise ValueError('baloot entry changed beyond the unique closure pin')
    expected_entry=original_entry.replace(oldpin,newpin,1)
    revision=row['external_revision']
    if (not isinstance(revision,dict) or set(revision)!={'path','before_sha256','after_sha256'} or
            revision['path']!='gate-summary.sh'):
        raise ValueError('only the declared external gate revision is supported')
    before=json.loads(original_closure);after=json.loads(closure)
    if (revision['before_sha256']!=before['files']['gate-summary.sh'] or
            revision['after_sha256']!=digest((root/'gate-summary.sh').read_bytes()) or
            revision['before_sha256']==revision['after_sha256']):
        raise ValueError('external gate revision identity differs')
    before['files']['gate-summary.sh']=revision['after_sha256']
    projection={}
    if 'review_boundary' in row:
        boundary=row['review_boundary']
        if (not isinstance(boundary,dict) or set(boundary)!={'schema','reason','members'} or
                boundary['schema']!='baloot-review-boundary/v1' or
                not isinstance(boundary['reason'],str) or not boundary['reason'].strip() or
                not isinstance(boundary['members'],dict) or set(boundary['members'])!=set(REVIEW_MEMBERS)):
            raise ValueError('invalid baloot review boundary schema')
        for name in REVIEW_MEMBERS:
            member=boundary['members'][name]
            if (not isinstance(member,dict) or set(member)!={'historical_sha256','current_sha256'} or
                    any(not isinstance(v,str) or not re.fullmatch('[0-9a-f]{64}',v) for v in member.values())):
                raise ValueError('invalid baloot review boundary digest')
            history=root/'sup/baloot/history'/('before-review-boundary-'+Path(name).name+'.txt')
            if history.is_symlink() or not history.is_file() or history.stat().st_size>262144:
                raise ValueError('invalid baloot review boundary history')
            historical=history.read_bytes()
            if (digest(historical)!=member['historical_sha256'] or
                    member['historical_sha256']!=before['files'][name]):
                raise ValueError('baloot review boundary history differs from original closure')
            actual=digest((root/name).read_bytes())
            if (actual!=member['current_sha256'] and
                    not task_member_link(root,row.get('task_revision'),name,member['current_sha256'],actual)):
                raise ValueError('baloot closure changed beyond the external gate revision: review member')
            before['files'][name]=member['current_sha256']
            if name.startswith('sup/baloot/'):
                if name not in {r['path'] for r in certificate['ranges']}:
                    raise ValueError('review projection is not an extracted stage')
                projection[name]=historical
    if 'enforcement_rollout' in row:
        verify_rollout_member(root,row['enforcement_rollout'],before)
    if 'task_revision' in row:
        task_entry=expected_entry
        if 'resource_lifetime_revision' in row:
            revision,_=resource_lifetime_intermediate(root,row['resource_lifetime_revision'])
            prior=revision.get('historical_closure_sha256')
            if not isinstance(prior,str) or not re.fullmatch('[0-9a-f]{64}',prior):
                raise ValueError('invalid resource-lifetime intermediate closure digest')
            task_entry=original_entry.replace(oldpin,prior.encode(),1)
        expected_entry,task_projection=verify_task_effect_revision(root,row['task_revision'],before,task_entry)
        for name,value in task_projection.items():projection.setdefault(name,value)
    if 'resource_lifetime_revision' in row:
        expected_entry=verify_resource_lifetime_revision(root,row['resource_lifetime_revision'],before,expected_entry)
    if entry!=expected_entry:raise ValueError('baloot entry changed beyond the exact Task-effect revision')
    if after!=before:raise ValueError('baloot closure changed beyond the external gate revision')
    return projection
