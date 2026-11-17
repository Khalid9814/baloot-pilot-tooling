#!/usr/bin/env python3
"""Persistent REST-shaped GitHub fixture; rejects every unknown operation."""
import json
import os
from pathlib import Path
import subprocess
import sys

args=sys.argv[1:]
path=Path(os.environ['E2E_GITHUB_DB'])
data=json.loads(path.read_text())
with open(os.environ['E2E_GH_TRANSCRIPT'],'a') as log:log.write(json.dumps(args)+'\n')


def save():
    temp=path.with_suffix('.tmp');temp.write_text(json.dumps(data));os.replace(temp,path)


def emit(value):
    if '--jq' in args:
        result=subprocess.run(['jq','-r',args[args.index('--jq')+1]],input=json.dumps(value),text=True)
        sys.exit(result.returncode)
    if '--slurp' in args:value=[value]
    body=json.dumps(value)
    if '--include' in args:
        # Like real gh: status line and headers, then the body. The ETag
        # follows the content, so a changed PR body gets a new ETag.
        import hashlib
        etag='W/"'+hashlib.sha256(body.encode()).hexdigest()[:32]+'"'
        sys.stdout.write('HTTP/2.0 200 OK\r\nContent-Type: application/json; charset=utf-8\r\nEtag: '+etag+'\r\n\r\n')
    print(body);sys.exit(0)


def option(name,default=None):return args[args.index(name)+1] if name in args else default


if args[:2]==['pr','create']:
    if data.get('created'):sys.exit('duplicate PR creation')
    data['created']=True
    body=Path(option('--body-file')).read_text() if '--body-file' in args else option('--body')
    data['pr'].update(title=option('--title'),body=body,draft='--draft' in args,
                      html_url='https://github.com/Khalid9814/baloot-platform/pull/7',
                      labels=[args[i+1] for i,x in enumerate(args) if x=='--label'])
    data['pr']['head']['ref']=subprocess.check_output(['git','branch','--show-current'],text=True).strip()
    data['pr']['head']['sha']=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    data['pr']['base']['ref']=option('--base')
    subprocess.run(['git','push','-q','origin','HEAD:refs/pull/7/head'],check=True)
    save()
    print('https://github.com/Khalid9814/baloot-platform/pull/7');sys.exit(0)
if args[:2]==['pr','list']:
    rows=[data['pr']] if data.get('created') else []
    state=option('--state','open')
    rows=[p for p in rows if state=='all' or ('merged' if p.get('merged') else p['state'])==state]
    for p in rows:p.update(url='https://github.com/Khalid9814/baloot-platform/pull/7',headRefOid=p['head']['sha'],headRefName=p['head']['ref'],baseRefName=p['base']['ref'],isDraft=p.get('draft',True))
    emit(rows)
if args[:2]==['pr','view']:
    p=data['pr'];p.update(headRefOid=p['head']['sha'],headRefName=p['head']['ref'],baseRefName=p['base']['ref'],isDraft=p.get('draft',True),state='MERGED' if p.get('merged') else p['state'].upper());emit(p)
if args[:2]==['pr','ready']:
    data['pr']['draft']=False;save();emit(data['pr'])
if args[:2]==['pr','edit']:
    if '--body-file' in args:data['pr']['body']=Path(option('--body-file')).read_text()
    if '--body' in args:data['pr']['body']=option('--body')
    if '--add-label' in args:data['pr'].setdefault('labels',[]).append(option('--add-label'))
    save();sys.exit(0)
if not args or args[0]!='api':sys.exit('unsupported fixture gh '+repr(args))
if 'graphql' in args:emit(dict(data=dict(repository=dict(pullRequest=dict(reviewThreads=dict(pageInfo=dict(hasNextPage=False),nodes=[]))))))
endpoint=next((x for x in args if x.startswith('repos/')),None)
if endpoint is None:sys.exit('missing fixture REST endpoint')
if os.environ.get('E2E_FAIL_ENDPOINT') and os.environ['E2E_FAIL_ENDPOINT'] in endpoint:sys.exit('injected fixture transport failure')
endpoint=endpoint.split('baloot-platform/',1)[-1]
method=option('--method',option('-X','GET'))
value=json.load(sys.stdin) if option('--input')=='-' else {}
for i,arg in enumerate(args[:-1]):
    if arg in ('-f','-F'):
        key,sep,item=args[i+1].partition('=')
        if sep:value[key]=item
if endpoint=='pulls/7/merge' and method=='PUT':
    if value.get('sha')!=data['pr']['head']['sha']:sys.exit('merge SHA differs')
    if data['pr'].get('merged'):sys.exit('duplicate merge')
    data['pr'].update(merged=True,state='closed',merged_at='2026-11-13T00:01:00Z',merge_commit_sha=data['merge_sha']);data['merges']+=1;save();emit(dict(merged=True,sha=data['merge_sha']))
if endpoint=='issues/7/comments' and method=='POST':
    cid=max([c['id'] for c in data['comments'].values()]+[100])+1
    url='https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-'+str(cid)
    c=dict(id=cid,html_url=url,issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/7',body=value['body'],created_at='2026-11-11T00:00:00Z',updated_at='2026-11-11T00:00:00Z',user=dict(login='fixture'))
    data['comments'][url]=c;save();emit(c)
if endpoint=='pulls/7' and method=='PATCH':data['pr'].update(value);save();emit(data['pr'])
if method!='GET':sys.exit('unsupported fixture mutation '+repr(args))
if endpoint=='pulls/7':emit(data['pr'])
if endpoint.startswith('pulls?state=open'):emit([data['pr']] if data.get('created') and data['pr']['state']=='open' else [])
if endpoint.startswith('pulls/7/files'):emit(data['files'])
if endpoint.startswith('pulls/7/comments'):emit([])
if endpoint.startswith('issues/7/comments'):emit(list(data['comments'].values()))
if endpoint.startswith('issues/comments/'):
    cid=int(endpoint.split('/')[2].split('?')[0]);emit(next(c for c in data['comments'].values() if c['id']==cid))
if endpoint=='rules/branches/main':emit([dict(type='required_status_checks',parameters=dict(required_status_checks=data['required']))])
if '/check-runs?' in endpoint:emit(dict(check_runs=data['checks']))
if '/actions/runs?' in '/'+endpoint or endpoint.startswith('actions/runs?'):emit(dict(workflow_runs=data['runs']))
if endpoint.startswith('actions/runs/1/attempts/1/jobs?'):emit(dict(jobs=data['jobs']))
if '/statuses?' in endpoint:emit([])
sys.exit('unsupported fixture REST endpoint '+repr(args))
