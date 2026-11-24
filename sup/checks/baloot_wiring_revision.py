"""Closed current revisions over the untouched S2 byte certificate."""
# LIBRARY_ADMISSION: hashing | Python 3.12 stdlib hashlib | hashlib.sha256(raw).hexdigest() |
#   Python 3.12 Library Reference, hashlib, checked 2026-11-24 | sup/checks/baloot_wiring_revision.py
# LIBRARY_ADMISSION: JSON parsing | Python 3.12 stdlib json |
#   json.loads(raw); validate shapes before use and preserve RecursionError refusal |
#   Python 3.12 Library Reference, json, checked 2026-11-24 | sup/checks/baloot_wiring_revision.py
# LIBRARY_ADMISSION: bounded paths and file reads | Python 3.12 stdlib pathlib |
#   Path, is_symlink, is_file, stat, read_bytes; retain 262144-byte bound |
#   Python 3.12 Library Reference, pathlib, checked 2026-11-24 | sup/checks/baloot_wiring_revision.py
import hashlib
import json
import re
from pathlib import Path

ENTRY_HISTORY = 'sup/baloot/history/entry-before-pr83-split-claim.sh.txt'
CLOSURE_HISTORY = 'sup/baloot/history/closure-before-pr83-split-claim.json'
ROLLOUT_HISTORY = 'sup/baloot/history/before-enforcement-rollout-mergegate.sh.txt'
SOURCES_HISTORY = 'sup/baloot/history/before-review-batch-sources-review-batch.sh.txt'
LEDGER_HISTORY = 'sup/baloot/history/before-review-batch-ledger-review-batch.sh.txt'
LEDGER_COMPLETE_HISTORY = 'sup/baloot/history/before-review-findings-ledger-review-batch.sh.txt'
REVIEW_MEMBERS = ('sup/baloot/active-slot.sh', 'sup/baloot/repair.sh',
                  'sup/baloot/review-runtime.sh', 'threads.sh')
CHAINED_REVIEW_MEMBERS = {'gate.sh', 'sup/primary-evidence.sh', 'sup/review-batch.sh'}
FIELDS = {'schema', 'reason', 'base_certificate_sha256', 'historical_entry_sha256',
          'historical_closure_sha256', 'current_entry_sha256', 'current_closure_sha256',
          'revisions'}
REVISION_MEMBERS = {'gate-summary.sh', *REVIEW_MEMBERS, *CHAINED_REVIEW_MEMBERS,
                    'mergegate.sh',
                    'sup/review-batch.sh', 'sup/review_batch/sources.py',
                    'sup/review_batch/findings.py'}
REVISION_POLICIES = {'external', 'review', 'rollout', 'sources', 'ledger', 'helper',
                     'review_batch_ledger_complete'}
NESTED_DECLARATION_POLICIES = {'sources', 'ledger', 'review_batch_ledger_complete'}
EXACT_REWRITES = {
    'mergegate.sh': ((b'python3 - "$D/sup" "$S" <<\'PYMODE\'',
                      b'python3 - "$D/sup" "$S" "$W/repo" "$pr" <<\'PYMODE\''),
                     (b'completion_enforced(sys.argv[2])',
                      b'completion_enforced(sys.argv[2],sys.argv[3],int(sys.argv[4]))')),
    'sup/review-batch.sh': (
        (b'  touch "$S/rbchk-$pr-$h"; return 0\n}\nrb_combine() {',
         b'  touch "$S/rbchk-$pr-$h"; return 0\n}\nrb_source() { # pr head source cap < complete text; retain locally beside evidence\n  python3 "$(dirname "${BASH_SOURCE[0]}")/review_batch/sources.py" "$S" "$1" "$2" "$3" "$4"\n}\nrb_combine() {'),
        (b"sed 's/!\\[P\\([0-9]\\) Badge\\]([^)]*)/P\\1/g' | head -c 12000)",
         b"sed 's/!\\[P\\([0-9]\\) Badge\\]([^)]*)/P\\1/g' | rb_source \"$pr\" \"$h\" bot 12000) || return 1"),
        (b'printf \'%s\\n\' "${pre:-(pre-review output unavailable)}" | head -c 12000',
         b'printf \'%s\\n\' "${pre:-(pre-review output unavailable)}" | rb_source "$pr" "$h" pre 12000 || return 1'),
        (b'printf \'%s\\n\' "${luna:-(not run for this diff, or no output)}" | head -c 6000',
         b'printf \'%s\\n\' "${luna:-(not run for this diff, or no output)}" | rb_source "$pr" "$h" luna 6000 || return 1'))}


def digest(raw):return hashlib.sha256(raw).hexdigest()


def verify_nested_revision_binding(root, record, declaration):
    member=declaration['member']
    if (record['source_sha256']!=member['historical_sha256'] or
            record['destination_sha256']!=member['current_sha256']):
        raise ValueError('declared revision hash mismatch')
    history_path=record['history_path']
    history_sha256=record['history_sha256']
    if not isinstance(history_path,str) or not isinstance(history_sha256,str):
        raise ValueError('declared revision history missing or changed')
    history=root/history_path
    if history.is_symlink() or not history.is_file() or history.stat().st_size>262144:
        raise ValueError('declared revision history missing or changed')
    if (history_sha256!=member['historical_sha256'] or
            digest(history.read_bytes())!=history_sha256):
        raise ValueError('declared revision history missing or changed')


def helper_tip_is_companion(records, tip, path, sha256):
    helper=next((item for item in records if item.get('id')==tip),None)
    return (helper is not None and helper.get('policy')=='helper' and
            helper.get('member')==path and helper.get('source_sha256')==sha256 and
            helper.get('destination_sha256')==sha256)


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
    for old,new in EXACT_REWRITES['mergegate.sh']:
        if expected.count(old)!=1:raise ValueError('enforcement rollout historical callsite is not unique')
        expected=expected.replace(old,new,1)
    source=root/'mergegate.sh'
    if source.is_symlink() or not source.is_file() or source.read_bytes()!=expected:
        raise ValueError('mergegate changed beyond exact PR-context wiring')
    if digest(expected)!=member['current_sha256']:
        raise ValueError('enforcement rollout current digest differs')
    before['files']['mergegate.sh']=member['current_sha256']


def verify_review_batch_sources(root, boundary, before, is_tip=True, helper_is_tip=True):
    """Allow only the exact source-retention callsites and their helper."""
    if (not isinstance(boundary,dict) or set(boundary)!={'schema','reason','member','helper'} or
            boundary['schema']!='baloot-review-batch-sources/v1' or
            not isinstance(boundary['reason'],str) or not boundary['reason'].strip()):
        raise ValueError('invalid baloot review batch sources schema')
    member=boundary['member']
    helper=boundary['helper']
    if (not isinstance(member,dict) or set(member)!={'path','historical_sha256','current_sha256'} or
            member['path']!='sup/review-batch.sh' or any(not isinstance(member[k],str) or
            not re.fullmatch('[0-9a-f]{64}',member[k]) for k in ('historical_sha256','current_sha256'))):
        raise ValueError('invalid baloot review batch sources member')
    if (not isinstance(helper,dict) or set(helper)!={'path','sha256'} or
            helper['path']!='sup/review_batch/sources.py' or not isinstance(helper['sha256'],str) or
            not re.fullmatch('[0-9a-f]{64}',helper['sha256'])):
        raise ValueError('invalid baloot review batch sources member')
    history=root/SOURCES_HISTORY
    if history.is_symlink() or not history.is_file() or history.stat().st_size>262144:
        raise ValueError('invalid baloot review batch sources history')
    historical=history.read_bytes()
    if (digest(historical)!=member['historical_sha256'] or
            member['historical_sha256']!=before['files']['sup/review-batch.sh']):
        raise ValueError('review batch sources history differs from original closure')
    expected=historical
    for old,new in EXACT_REWRITES['sup/review-batch.sh']:
        if expected.count(old)!=1:raise ValueError('review batch sources historical callsite is not unique')
        expected=expected.replace(old,new,1)
    source=root/'sup/review-batch.sh'
    if is_tip and (source.is_symlink() or not source.is_file() or source.read_bytes()!=expected):
        raise ValueError('review-batch.sh changed beyond exact review source retention')
    if digest(expected)!=member['current_sha256']:
        raise ValueError('review batch sources current digest differs')
    helper_path=root/helper['path']
    if (helper_path.parent.is_symlink() or helper_path.is_symlink() or not helper_path.is_file() or
            helper_path in (root/p for p in before['files'])):
        raise ValueError('invalid review batch sources helper')
    if helper_is_tip and digest(helper_path.read_bytes())!=helper['sha256']:
        raise ValueError('invalid review batch sources helper')
    before['files']['sup/review-batch.sh']=member['current_sha256']
    before['files'][helper['path']]=helper['sha256']


def verify_review_batch_ledger(root, boundary, before, is_tip=True, helper_is_tip=True):
    """Declare the exact ledger helper and unchanged post-source script baseline."""
    if (not isinstance(boundary,dict) or set(boundary)!={'schema','reason','member','helper'} or
            boundary['schema']!='baloot-review-batch-ledger/v1' or
            not isinstance(boundary['reason'],str) or not boundary['reason'].strip()):
        raise ValueError('invalid review batch ledger schema')
    member=boundary['member']
    helper=boundary['helper']
    if (not isinstance(member,dict) or set(member)!={'path','historical_sha256','current_sha256'} or
            member['path']!='sup/review-batch.sh' or any(not isinstance(member[k],str) or
            not re.fullmatch('[0-9a-f]{64}',member[k]) for k in ('historical_sha256','current_sha256'))):
        raise ValueError('invalid review batch ledger member')
    if (not isinstance(helper,dict) or set(helper)!={'path','sha256'} or
            helper['path']!='sup/review_batch/findings.py' or not isinstance(helper['sha256'],str) or
            not re.fullmatch('[0-9a-f]{64}',helper['sha256'])):
        raise ValueError('invalid review batch ledger helper')
    history=root/LEDGER_HISTORY
    if history.is_symlink() or not history.is_file() or history.stat().st_size>262144:
        raise ValueError('invalid review batch ledger history')
    historical=history.read_bytes()
    if (digest(historical)!=member['historical_sha256'] or
            member['historical_sha256']!=before['files']['sup/review-batch.sh']):
        raise ValueError('review batch ledger history differs from source revision')
    source=root/'sup/review-batch.sh'
    if (member['current_sha256']!=digest(historical) or
            (is_tip and (source.is_symlink() or not source.is_file() or source.read_bytes()!=historical))):
        raise ValueError('review-batch.sh changed beyond exact review batch ledger delta')
    helper_path=root/helper['path']
    if (helper_path.parent.is_symlink() or helper_path.is_symlink() or not helper_path.is_file() or
            helper['path'] in before['files']):
        raise ValueError('invalid review batch ledger helper')
    if helper_is_tip and digest(helper_path.read_bytes())!=helper['sha256']:
        raise ValueError('invalid review batch ledger helper')
    before['files']['sup/review-batch.sh']=member['current_sha256']
    before['files'][helper['path']]=helper['sha256']


def verify_review_batch_ledger_complete(root, boundary, before, is_tip=True, helper_tips=None,
                                        history_path=LEDGER_COMPLETE_HISTORY):
    if (not isinstance(boundary,dict) or set(boundary)!={'schema','reason','member','helpers'} or
            boundary['schema']!='baloot-review-batch-ledger-complete/v1' or
            not isinstance(boundary['reason'],str) or not boundary['reason'].strip()):
        raise ValueError('invalid review batch ledger complete history')
    member=boundary['member']
    if (not isinstance(member,dict) or set(member)!={'path','historical_sha256','current_sha256'} or
            member['path']!='sup/review-batch.sh' or
            any(not isinstance(member[k],str) or not re.fullmatch('[0-9a-f]{64}',member[k])
                for k in ('historical_sha256','current_sha256'))):
        raise ValueError('invalid review batch ledger complete history')
    history=root/history_path
    if history.is_symlink() or not history.is_file() or history.stat().st_size>262144:
        raise ValueError('invalid review batch ledger complete history')
    historical=history.read_bytes()
    if (digest(historical)!=member['historical_sha256'] or
            member['historical_sha256']!=before['files']['sup/review-batch.sh']):
        raise ValueError('invalid review batch ledger complete history')
    source=root/'sup/review-batch.sh'
    if (is_tip and (source.is_symlink() or not source.is_file() or
                    digest(source.read_bytes())!=member['current_sha256'])):
        raise ValueError('review-batch.sh changed beyond declared review batch ledger transition')
    if not isinstance(boundary['helpers'],list):
        raise ValueError('invalid review batch ledger complete helper')
    seen=set()
    for helper in boundary['helpers']:
        if (not isinstance(helper,dict) or set(helper)!={'path','sha256'} or
                helper.get('path') not in ('sup/review_batch/findings.py','sup/review_batch/ledger.py') or
                not isinstance(helper.get('sha256'),str) or
                not re.fullmatch('[0-9a-f]{64}',helper['sha256']) or helper['path'] in seen):
            raise ValueError('invalid review batch ledger complete helper')
        path=helper['path']
        file=root/path
        if (path=='sup/review_batch/ledger.py' and path in before['files']) or file.is_symlink() or not file.is_file():
            raise ValueError('invalid review batch ledger complete helper')
        helper_is_tip = True if helper_tips is None else helper_tips.get(path, True)
        if helper_is_tip and digest(file.read_bytes())!=helper['sha256']:
            raise ValueError('invalid review batch ledger complete helper')
        before['files'][path]=helper['sha256']
        seen.add(path)
    before['files']['sup/review-batch.sh']=member['current_sha256']


def verify_current_wiring(root, certificate):
    root=Path(root)
    path=root/'sup/baloot/current-wiring.json'
    entry=(root/'baloot.sh').read_bytes()
    closure=(root/'sup/baloot/closure.json').read_bytes()
    if not path.exists() and not path.is_symlink():
        for raw,key in ((entry,'entry_sha256'),(closure,'closure_sha256')):
            if digest(raw)!=certificate[key]:raise ValueError('unreviewed extraction wiring: '+key)
        return
    raw=path.read_bytes()
    if len(raw)>16384:raise ValueError('oversized baloot wiring revision')
    try:row=json.loads(raw)
    except RecursionError as exc:raise ValueError('invalid baloot wiring revision schema') from exc
    if (not isinstance(row,dict) or set(row)!=FIELDS or row['schema']!='baloot-current-wiring/v1' or
            not isinstance(row['reason'],str) or not row['reason'].strip()):
        raise ValueError('invalid baloot wiring revision schema')
    for key in FIELDS-{'schema','reason','revisions'}:
        if not isinstance(row[key],str) or not re.fullmatch('[0-9a-f]{64}',row[key]):
            raise ValueError('invalid baloot wiring revision digest')
    if digest((root/'sup/baloot/extraction.json').read_bytes())!=row['base_certificate_sha256']:
        raise ValueError('original baloot certificate changed')
    original_entry=(root/ENTRY_HISTORY).read_bytes()
    original_closure=(root/CLOSURE_HISTORY).read_bytes()
    for raw,key,old_key in ((original_entry,'historical_entry_sha256','entry_sha256'),
                            (original_closure,'historical_closure_sha256','closure_sha256')):
        if digest(raw)!=row[key] or row[key]!=certificate[old_key]:
            raise ValueError('original baloot wiring history changed')
    if digest(entry)!=row['current_entry_sha256'] or digest(closure)!=row['current_closure_sha256']:
        raise ValueError('current baloot wiring pin differs')
    oldpin=certificate['closure_sha256'].encode()
    newpin=row['current_closure_sha256'].encode()
    if (original_entry.count(oldpin)!=1 or
            original_entry.count(b"hexdigest() != '"+oldpin+b"'")!=1 or
            entry!=original_entry.replace(oldpin,newpin,1)):
        raise ValueError('baloot entry changed beyond the unique closure pin')
    before=json.loads(original_closure)
    after=json.loads(closure)
    projection={}
    records=row['revisions']
    if not isinstance(records,list) or not records:
        raise ValueError('invalid declared revision records')
    tips={}
    for item in records:
        tips[item.get('member')]=item.get('id')
        declaration=item.get('declaration',{})
        if item.get('policy') in NESTED_DECLARATION_POLICIES and isinstance(declaration,dict):
            helper=declaration.get('helper')
            if isinstance(helper,dict):
                tips[helper.get('path')]=item.get('id')
            helpers=declaration.get('helpers',[])
            if isinstance(helpers,list):
                for helper in helpers:
                    if isinstance(helper,dict):
                        tips[helper.get('path')]=item.get('id')
    seen=set(); current={}; prior={}
    for record in records:
        if not isinstance(record,dict) or set(record)!={'id','policy','member','source_sha256','destination_sha256','reason','parent','history_path','history_sha256','declaration'}:
            raise ValueError('invalid declared revision record')
        name=record['member']; policy=record['policy']; ident=record['id']
        if not isinstance(name,str) or name not in REVISION_MEMBERS:
            raise ValueError('unknown declared revision member')
        if (not isinstance(ident,str) or not ident or ident in seen or
                not isinstance(policy,str) or policy not in REVISION_POLICIES):
            raise ValueError('invalid declared revision record')
        allowed={'external':{'gate-summary.sh'},
                 'review':set(REVIEW_MEMBERS) | CHAINED_REVIEW_MEMBERS,
                 'rollout':{'mergegate.sh'},'sources':{'sup/review-batch.sh'},
                 'ledger':{'sup/review-batch.sh'},
                 'helper':{'sup/review_batch/sources.py','sup/review_batch/findings.py'},
                 'review_batch_ledger_complete':{'sup/review-batch.sh'}}
        if name not in allowed[policy]:
            raise ValueError('unknown declared revision member')
        if not isinstance(record['reason'],str) or not record['reason'].strip():
            raise ValueError('invalid declared revision record')
        source=record['source_sha256']; destination=record['destination_sha256']
        for value in (source,destination):
            if not isinstance(value,str) or not re.fullmatch('[0-9a-f]{64}',value):
                raise ValueError('declared revision hash mismatch')
        parent=record['parent']
        if parent is not None and not isinstance(parent,str):
            raise ValueError('invalid declared revision chain')
        if parent is None:
            pinned=before['files'].get(name)
        else:
            if parent not in prior or name not in prior[parent]:
                raise ValueError('invalid declared revision chain')
            pinned=prior[parent][name]
        if (pinned != source or
                (name not in before['files'] and parent is None and policy!='helper')):
            raise ValueError('declared revision hash mismatch')
        if name in current and current[name] != source:
            raise ValueError('invalid declared revision chain')
        declaration=record['declaration']
        if not isinstance(declaration,dict):raise ValueError('invalid declared revision record')
        history_path=record['history_path']
        legacy_history = 'sup/baloot/history/before-review-boundary-'+Path(name).name+'.txt'
        keyed_history = ('sup/baloot/history/revision-'+name.replace('/', '-')+'-'+source+'.txt'
                         if policy=='review' else None)
        expected_history = (legacy_history if policy=='review' and parent is None and
                            name in REVIEW_MEMBERS else
                            keyed_history if policy=='review' else
                            ROLLOUT_HISTORY if policy=='rollout' else
                            SOURCES_HISTORY if policy=='sources' else
                            LEDGER_HISTORY if policy=='ledger' else
                            LEDGER_COMPLETE_HISTORY if policy=='review_batch_ledger_complete' else None)
        if (policy=='review_batch_ledger_complete' and
                isinstance(record['history_sha256'],str) and
                re.fullmatch('[0-9a-f]{64}',record['history_sha256'])):
            keyed_history=('sup/baloot/history/review-batch-ledger-complete-'+
                           record['history_sha256']+'.txt')
        keyed_only = name in CHAINED_REVIEW_MEMBERS
        legacy_only = name in REVIEW_MEMBERS and parent is None
        if (history_path!=expected_history and
                not (policy=='review_batch_ledger_complete' and keyed_history is not None and
                     history_path==keyed_history)):
            raise ValueError('invalid declared revision history reference')
        if policy=='review' and (keyed_only or not legacy_only) and history_path!=keyed_history:
            raise ValueError('invalid declared revision history reference')
        if policy=='external':
            if name!='gate-summary.sh' or record['history_path'] is not None or record['history_sha256'] is not None or set(declaration):
                raise ValueError('invalid declared revision record')
            if source==destination or digest((root/name).read_bytes())!=destination:
                raise ValueError('declared revision hash mismatch')
        elif policy=='review':
            if (name not in set(REVIEW_MEMBERS) | CHAINED_REVIEW_MEMBERS or
                    set(declaration)!={'schema','reason'} or
                    declaration['schema']!='baloot-review-boundary/v1' or
                    declaration['reason']!=record['reason']):
                raise ValueError('invalid declared revision record')
            if not isinstance(record['history_path'],str):
                raise ValueError('declared revision history missing or changed')
            history=root/record['history_path']
            if history.is_symlink() or not history.is_file() or history.stat().st_size>262144:
                raise ValueError('declared revision history missing or changed')
            raw_history=history.read_bytes()
            if digest(raw_history)!=record['history_sha256'] or record['history_sha256']!=source:
                raise ValueError('declared revision history missing or changed')
            if (tips.get(name)==ident and digest((root/name).read_bytes())!=destination):
                raise ValueError('declared revision hash mismatch')
            if name.startswith('sup/baloot/'):
                if name not in {r['path'] for r in certificate['ranges']}:
                    raise ValueError('review projection is not an extracted stage')
                if name not in projection:
                    projection[name]=raw_history
        else:
            if policy not in ('rollout','sources','ledger','helper','review_batch_ledger_complete'):
                raise ValueError('invalid declared revision record')
            # Existing exact rewrite and helper checks remain the byte authority.
            payload=declaration
            if (policy in ('rollout','sources','ledger') and isinstance(payload.get('member'),dict) and
                    payload['member'].get('path')!=name):
                raise ValueError('unknown declared revision member')
            try:
                if policy=='rollout':verify_rollout_member(root,payload,before)
                elif policy=='sources':
                    helper_path=payload['helper']['path']
                    helper_tip=tips.get(helper_path)
                    companion=helper_tip_is_companion(
                        records,helper_tip,helper_path,payload['helper']['sha256'])
                    verify_review_batch_sources(root,payload,before,tips.get(name)==ident,
                                                helper_tip==ident or companion)
                elif policy=='ledger':
                    helper_path=payload['helper']['path']
                    helper_tip=tips.get(helper_path)
                    companion=helper_tip_is_companion(
                        records,helper_tip,helper_path,payload['helper']['sha256'])
                    verify_review_batch_ledger(root,payload,before,tips.get(name)==ident,
                                               helper_tip==ident or companion)
                elif policy=='review_batch_ledger_complete':
                    helper_tips={helper['path']:tips.get(helper['path'])==ident
                                 for helper in payload.get('helpers',[]) if isinstance(helper,dict)}
                    verify_review_batch_ledger_complete(root,payload,before,tips.get(name)==ident,
                                                        helper_tips,history_path)
                elif policy=='helper':
                    path=root/name
                    if declaration:
                        raise ValueError('invalid declared revision record')
                    if (record['history_path'] is not None or record['history_sha256'] is not None or
                            path.is_symlink() or not path.is_file() or
                            (tips.get(name)==ident and digest(path.read_bytes())!=destination)):
                        raise ValueError('declared revision hash mismatch')
                    before['files'][name]=destination
            except ValueError as exc:
                if str(exc) in ('enforcement rollout history differs from original closure',
                                 'review batch sources history differs from original closure',
                                 'review batch ledger history differs from source revision'):
                    raise ValueError('declared revision hash mismatch') from exc
                raise
            if policy in ('rollout','sources','ledger','review_batch_ledger_complete'):
                verify_nested_revision_binding(root,record,payload)
        if policy in ('external','review'):
            before['files'][name]=destination
        advanced={name:destination}
        if policy in ('sources','ledger'):
            helper=declaration['helper']
            advanced[helper['path']]=helper['sha256']
        elif policy=='review_batch_ledger_complete':
            advanced.update({helper['path']:helper['sha256'] for helper in declaration['helpers']})
        current.update(advanced)
        prior[ident]=advanced
        seen.add(ident)
    if after!=before:raise ValueError('baloot closure changed beyond the external gate revision')
    return projection
