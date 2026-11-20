"""Produced review schema, collector publication custody and input freshness.

Publisher configuration is attribution, not signing (owner deferred). Only a
locally retained deployment and collector receipt establish an accepted review.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
import ast
import hashlib
import json
import os
import re
import stat
from pathlib import Path
import sys
from agreement_producer import atomic_json

SUP=Path(__file__).resolve().parent
class StaleInputs(ValueError):pass

COVERAGE={'complete diff','scope','size','required checks','CI consumer coverage','freshness','safety','governance','threads'}
MAX_DEPLOYMENT_BYTES=64*1024
DEPLOYMENT_REFUSAL='review deployment record refused: unsafe or oversized input'


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def identity(body,name,pattern):
    values=re.findall(r'^'+re.escape(name)+r': (.+)$',body,re.M)
    if len(values)!=1 or not re.fullmatch(pattern,values[0]):raise ValueError('review '+name+' missing/ambiguous')
    return values[0]


def record(comment,head):
    body=comment.get('body','')
    rows=re.findall(r'^REVIEW-RECORD: (.+)$',body,re.M)
    if len(rows)!=1:raise ValueError('one structured REVIEW-RECORD is mandatory')
    r=json.loads(rows[0])
    if (not isinstance(r,dict) or r.get('version')!=1 or r.get('head')!=head or
        not re.fullmatch('[0-9a-f]{40}',r.get('base','')) or r.get('surface')!='Claude Code cloud session' or
        not isinstance(r.get('coverage'),list) or not all(isinstance(x,str) for x in r['coverage']) or
        not COVERAGE<=set(r['coverage']) or not isinstance(r.get('limitations'),list) or
        not all(isinstance(x,str) and x.strip() for x in r['limitations']) or
        not isinstance(r.get('ci_execution'),list) or not isinstance(r.get('ci_applicability'),list) or
        not isinstance(r.get('task_required_contexts'),list) or not all(isinstance(x,str) and x for x in r['task_required_contexts']) or
        not isinstance(r.get('findings'),list) or not isinstance(r.get('commands'),list) or not r['commands']):
        raise ValueError('review coverage/identity/results/limitations incomplete')
    for c in r['commands']:
        if (not isinstance(c,dict) or not isinstance(c.get('command'),str) or not c['command'].strip() or
            type(c.get('exit_code'))!=int or not isinstance(c.get('result'),str) or not c['result'].strip()):
            raise ValueError('review command requires command, exit_code and result')
    verdict=re.findall(r'^Claude review (PASS|CHANGES REQUESTED) at head '+re.escape(head)+r'\b',body,re.M)
    if len(verdict)!=1:raise ValueError('review verdict missing/ambiguous')
    if verdict[0]=='PASS' and (r['findings'] or any(c['exit_code']!=0 for c in r['commands'])):
        raise ValueError('PASS contradicts findings/command failures')
    return r


def eligible(comment,read=None):
    path=SUP/'review_publishers.py'
    source=read(path) if read else path.read_bytes()
    tree=ast.parse(source)
    assignments=[n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='ELIGIBLE_PUBLISHERS' for t in n.targets)]
    if len(assignments)!=1:raise ValueError('publisher configuration is missing/ambiguous')
    value=assignments[0].value
    if not isinstance(value,ast.Call) or not isinstance(value.func,ast.Name) or value.func.id!='frozenset' or len(value.args)!=1 or value.keywords:
        raise ValueError('publisher configuration must be a literal frozenset')
    publishers=ast.literal_eval(value.args[0])
    if not isinstance(publishers,(set,list,tuple)) or not publishers or not all(isinstance(x,str) and x for x in publishers):raise ValueError('publisher configuration unreadable')
    return comment.get('user',{}).get('login') in publishers


def review_output(body):
    if re.search(r'(?m)^Claude review (?:PASS|CHANGES REQUESTED) at head |^REVIEWER RECEIPT |^REVIEW-ATTEMPT:',body):return True
    try:value=json.loads(body)
    except (ValueError,TypeError):return False
    return isinstance(value,dict) and (value.get('kind') in ('pilot-review-decision','pilot-merge-decision') or
        {'source_decisions','source_independent_review','author_assessment','agreement'}<=value.keys())


def task_body(body):
    # This line is emitted after review by the merge-record publisher. Authored
    # MERGE_ASSESSMENT/packet/owner-decision bytes remain substantive inputs.
    body=re.sub(r'^MERGE_RECORD:.*(?:\n|$)','',body or '',flags=re.M)
    def authored(match):
        try:value=json.loads(match[1])
        except (ValueError,TypeError):return match[0]
        if not isinstance(value,dict):return match[0]
        # These coordinates/digests are populated from the review output itself.
        # Hashing them into REVIEW-INPUT would demand a hash fixed point. Keep
        # the author's assessment, scope, agreement and owner authorities intact.
        for key in ('finding_sha256','decisions','independent_review','source_decisions','source_independent_review'):
            value.pop(key,None)
        return 'MERGE_ASSESSMENT: '+json.dumps(value,sort_keys=True,separators=(',',':'))
    return re.sub(r'^MERGE_ASSESSMENT: (\{.*\})$',authored,body,flags=re.M).rstrip()


def record_output(state,pr,head,attempt,kind,block,source_id=None):
    if kind not in ('evidence','guidance') or not block:raise ValueError('review output kind/bytes missing')
    root=Path(state)
    sources=[]
    for path in (root/'review-publications').glob('*.json'):
        try:
            receipt=json.loads(path.read_bytes())
            if (receipt.get('pr')==pr and receipt.get('head')==head and receipt.get('deployment',{}).get('attempt')==attempt and
                (source_id is None or receipt.get('reference',[None,None])[1]==source_id)):
                sources.append(receipt)
        except (OSError,ValueError,KeyError,TypeError,AttributeError):continue
    if len(sources)!=1:raise ValueError('review output requires one owned publication receipt')
    source=sources[0];sha=hashlib.sha256(block.encode()).hexdigest()
    record=dict(version=1,pr=pr,head=head,attempt=attempt,kind=kind,block=block,block_sha256=sha,
                source_id=source['reference'][1],source_sha256=source['comment_sha256'])
    directory=root/'review-output-blocks';directory.mkdir(exist_ok=True)
    atomic_json(directory/f'{pr}-{attempt}-{kind}-{sha}.json',record)
    return record


def normalize_output(raw,kind,state,pr,read=None,inventory=None):
    root=Path(state)
    paths=(root/'review-output-blocks').glob('*.json') if inventory is None else [Path(p) for p in inventory if Path(p).parent.name=='review-output-blocks']
    for path in paths:
        try:
            output=json.loads(read(path) if read else path.read_bytes())
            if output.get('version')!=1 or output.get('pr')!=pr or output.get('kind')!=kind:continue
            if (type(output.get('source_id'))!=int or output['source_id']<=0 or
                not re.fullmatch('[0-9a-f]{40}',output.get('head','')) or
                not re.fullmatch('[A-Za-z0-9_-]{1,128}',output.get('attempt',''))):continue
            block=output['block'].encode()
            if not block or hashlib.sha256(block).hexdigest()!=output.get('block_sha256'):continue
            source_path=root/'review-publications'/f'{output["source_id"]}.json'
            source=json.loads(read(source_path) if read else source_path.read_bytes())
            if (source.get('pr')!=pr or source.get('head')!=output.get('head') or
                source.get('deployment',{}).get('attempt')!=output.get('attempt') or
                source.get('comment_sha256')!=output.get('source_sha256') or source.get('reference',[None,None])[1]!=output['source_id']):continue
            raw=raw.replace(block,b'')
        except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError):continue  # Unowned bytes remain substantive.
    return raw


def snapshot(state,pr,comments=None,api=None,read=None,packet_inventory=None):
    from merge_slot import run,REPO,pages
    root=Path(state)
    if api is None:
        api=lambda endpoint,pages=False: __import__('merge_slot').pages(endpoint) if pages else json.loads(run(['gh','api',f'repos/{REPO}/'+endpoint]))
    p=api(f'pulls/{pr}')
    comments=api(f'issues/{pr}/comments?per_page=100',pages=True) if comments is None else comments
    # Reviewer outputs, collector receipts and thread resolution bookkeeping are
    # effects of collection, never dependencies. Owner decisions and task/body
    # edits remain inputs. Keep bot findings via their original review threads.
    discussion=[dict(id=c['id'],body=c.get('body',''),updated_at=c.get('updated_at')) for c in comments
                if not review_output(c.get('body',''))]
    # REST inline comments retain substantive findings/replies without mutable
    # resolution flags. Reviewer resolution annotations are output bookkeeping.
    thread_inputs=[dict(id=c['id'],body=c.get('body',''),updated_at=c.get('updated_at'))
        for c in api(f'pulls/{pr}/comments?per_page=100',pages=True)
        if not c.get('body','').startswith('Addressed at ')]
    decisions=[]
    for cid in sorted(set(re.findall(r'https://github.com/'+re.escape(REPO)+r'/issues/1527#issuecomment-([0-9]+)',task_body(p.get('body'))))):
        decisions.append(api(f'issues/comments/{cid}'))
    inventory=None if packet_inventory is None else packet_inventory() if callable(packet_inventory) else packet_inventory
    files={}
    evidence=root/f'evidence-{pr}.md'
    raw=read(evidence) if read else evidence.read_bytes() if evidence.exists() else b''
    raw=normalize_output(raw,'evidence',state,pr,read,inventory)
    files[evidence.name]=hashlib.sha256(raw).hexdigest()
    guidance_paths=[root/f'guidance-{pr}.md',*(root.glob(f'guidance-used-{pr}-*.md') if inventory is None else [Path(p) for p in inventory if Path(p).name.startswith(f'guidance-used-{pr}-')])]
    guidance=set()
    for path in guidance_paths:
        raw=read(path) if read else path.read_bytes() if path.exists() else b''
        # Collector appends its own review outputs. Renaming consumed guidance
        # preserves the same substantive dependency, without hashing bookkeeping.
        raw=normalize_output(raw,'guidance',state,pr,read,inventory)
        if raw:guidance.add(hashlib.sha256(raw).hexdigest())
    files['guidance']=sorted(guidance)
    path=root/f'required-{pr}.txt'
    raw=read(path) if read else path.read_bytes() if path.exists() else b''
    files[path.name]=hashlib.sha256(raw).hexdigest()
    codes=set(re.findall(r'\(([A-Z][A-Z0-9_.-]*)\)',p['title']))
    if inventory is None:
        paths=[*root.glob('priority-task*.md'),*root.glob('plan-packets/*.md'),*root.glob('priority-queue/*.md'),*root.glob('dedicated-queue/*.md')]
    else:paths=inventory
    packets=set()
    for path in paths:
        raw=read(Path(path)) if read else Path(path).read_bytes()
        text=raw.decode()
        markers=re.findall(r'^TASK_CODE:[ \t]*(.*?)$',text,re.M)
        if codes.intersection(markers):
            if len(markers)!=1:raise ValueError('ambiguous review task packet')
            packets.add(hashlib.sha256(raw).hexdigest())
    policy={}
    for path in (SUP.parent/'autoreview/cloud/system.md',SUP.parent/'rules/standing-lessons.md',SUP/'review_publishers.py'):
        raw=read(path) if read else path.read_bytes() if path.exists() else b''
        policy[path.name]=hashlib.sha256(raw).hexdigest()
    return digest(dict(pr=pr,title=p['title'],body=task_body(p.get('body')),base=p['base']['sha'],head=p['head']['sha'],
                       discussion=sorted(discussion,key=lambda c:c['id']),threads=thread_inputs,decisions=decisions,files=files,packets=sorted(packets),policy=policy))


def deployment_path(state,attempt):return Path(state)/'review-deployments'/(attempt+'.json')


def _parse_deployment(raw):
    try:
        value=json.loads(raw.decode('utf-8') if isinstance(raw,bytes) else raw)
    except (UnicodeError,ValueError,RecursionError) as error:
        raise ValueError(DEPLOYMENT_REFUSAL) from error
    if not isinstance(value,dict):raise ValueError(DEPLOYMENT_REFUSAL)
    return value


def read_deployment_json(path,*,state=None,attempt=None):
    """Read one small regular deployment record without following its leaf."""
    path=Path(path)
    if state is None:
        try:
            os.fspath(path).encode('utf-8')
            dir_fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        except (OSError,UnicodeError,ValueError) as error:
            raise ValueError(DEPLOYMENT_REFUSAL) from error
        leaf=path.name
    else:
        if not isinstance(attempt,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',attempt):
            raise ValueError(DEPLOYMENT_REFUSAL)
        try:
            os.fspath(Path(state)).encode('utf-8')
            state_fd=os.open(state,os.O_RDONLY|os.O_DIRECTORY)
        except (OSError,UnicodeError,ValueError) as error:
            raise ValueError(DEPLOYMENT_REFUSAL) from error
        try:
            dir_fd=os.open('review-deployments',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=state_fd)
        except OSError as error:
            os.close(state_fd)
            raise ValueError(DEPLOYMENT_REFUSAL) from error
        os.close(state_fd)
        leaf=attempt+'.json'
    try:
        try:fd=os.open(leaf,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=dir_fd)
        except OSError as error:raise ValueError(DEPLOYMENT_REFUSAL) from error
    finally:
        os.close(dir_fd)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size>MAX_DEPLOYMENT_BYTES:
            raise ValueError(DEPLOYMENT_REFUSAL)
        raw=os.read(fd,MAX_DEPLOYMENT_BYTES+1)
    except OSError as error:
        raise ValueError(DEPLOYMENT_REFUSAL) from error
    finally:
        os.close(fd)
    if len(raw)>MAX_DEPLOYMENT_BYTES:raise ValueError(DEPLOYMENT_REFUSAL)
    return _parse_deployment(raw)


def required_contexts():
    from merge_slot import run,REPO
    contexts=json.loads(run(['gh','api','--jq','[.[] | select(.type=="required_status_checks") | .parameters.required_status_checks[].context] | unique',f'repos/{REPO}/rules/branches/main']))
    if not isinstance(contexts,list) or not contexts or not all(isinstance(x,str) and x for x in contexts):raise ValueError('review CI required contexts unreadable')
    return set(contexts)


def publish(state,pr,head,comment,deployment):
    from merge_slot import review_reference
    reference=list(review_reference(comment,pr))
    if not eligible(comment):raise ValueError('review publisher is not eligible')
    r=record(comment,head)
    attempt=identity(comment['body'],'REVIEW-ATTEMPT','[A-Za-z0-9_-]{1,128}')
    inputs=identity(comment['body'],'REVIEW-INPUT','[0-9a-f]{64}')
    saved=read_deployment_json(deployment_path(state,attempt),state=state,attempt=attempt)
    if (saved!=deployment or deployment.get('pr')!=pr or deployment.get('head')!=head or
        deployment.get('base')!=r['base'] or deployment.get('attempt')!=attempt or
        deployment.get('input_sha256')!=inputs or not deployment.get('session') or
        any(not re.fullmatch('[0-9a-f]{64}',deployment.get(k,'')) for k in ('policy_sha256','lessons_sha256'))):
        raise ValueError('review deployment/attempt differs')
    required=required_contexts()
    required.update(r['task_required_contexts'])
    if any(not any(x.get('context')==context or x.get('context','').endswith(' / '+context) for x in r['ci_execution']) for context in required):
        raise ValueError('review must produce execution steps for every required context')
    if any(any(x.get('context')==context or x.get('context','').endswith(' / '+context) for context in required) for x in r['ci_applicability']):
        raise ValueError('required context cannot be declared inapplicable')
    if snapshot(state,pr)!=inputs:raise StaleInputs('review inputs changed; fresh review required')
    receipt=dict(version=1,pr=pr,head=head,reference=reference,publisher=comment['user']['login'],
                 comment_sha256=digest(comment['body']),deployment=deployment,record=r)
    path=Path(state)/'review-publications'/(str(comment['id'])+'.json');path.parent.mkdir(exist_ok=True)
    from ci_contract import publish_contract
    # A receipt is authoritative only after the entire produced schema passes.
    publish_contract(state,pr,head,r,reference,inputs)
    atomic_json(path,receipt)
    return receipt


def accepted(state,pr,head,comment,comments=None,api=None,read=None,packet_inventory=None):
    from merge_slot import review_reference
    try:
        path=Path(state)/'review-publications'/(str(comment['id'])+'.json')
        receipt=json.loads(read(path) if read else path.read_bytes())
        r=record(comment,head);attempt=identity(comment['body'],'REVIEW-ATTEMPT','[A-Za-z0-9_-]{1,128}')
        inputs=identity(comment['body'],'REVIEW-INPUT','[0-9a-f]{64}')
        path=deployment_path(state,attempt)
        deployment=_parse_deployment(read(path)) if read else read_deployment_json(path,state=state,attempt=attempt)
        return (eligible(comment,read) and receipt.get('version')==1 and receipt.get('pr')==pr and receipt.get('head')==head and
                receipt.get('reference')==list(review_reference(comment,pr)) and receipt.get('record')==r and
                receipt.get('publisher')==comment['user']['login'] and receipt.get('comment_sha256')==digest(comment['body']) and
                receipt.get('deployment')==deployment and deployment.get('attempt')==attempt and deployment.get('pr')==pr and
                deployment.get('head')==head and deployment.get('input_sha256')==inputs and snapshot(state,pr,comments,api,read,packet_inventory)==inputs)
    except (OSError,ValueError,KeyError,TypeError):return False


def main():
    p=argparse.ArgumentParser();p.add_argument('command',choices=['snapshot','publish','output']);p.add_argument('--state',required=True);p.add_argument('--pr',required=True,type=int)
    p.add_argument('--head');p.add_argument('--attempt');p.add_argument('--source-id',type=int);p.add_argument('--kind');p.add_argument('--file');p.add_argument('--comment');p.add_argument('--deployment');a=p.parse_args()
    try:
        if a.command=='snapshot':print(snapshot(a.state,a.pr))
        elif a.command=='output':record_output(a.state,a.pr,a.head,a.attempt,a.kind,Path(a.file).read_text(),a.source_id)
        else:publish(a.state,a.pr,a.head,json.loads(Path(a.comment).read_text()),read_deployment_json(a.deployment))
        return 0
    except StaleInputs as error:print('review contract stale: '+str(error),file=sys.stderr);return 3
    except (OSError,ValueError,TypeError,KeyError) as error:print('review contract refused: '+str(error),file=sys.stderr);return 1

if __name__=='__main__':sys.exit(main())
