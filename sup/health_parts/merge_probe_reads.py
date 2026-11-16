"""Closed adapters for the installed-plan reader's three observational calls.

These are exact query translations to REST GET, not a general gh/GraphQL/Git
proxy. All returned facts come from the supplied private GET broker. The
ordinary verifier still decides completeness and authority.
"""
import json
import re
from health_parts.merge_probe_get import REPOSITORY

FIELDS='number,title,headRefName,headRefOid,files'
LIST=['pr','list','-R',REPOSITORY,'--state','open','--limit','200','--json',FIELDS]
PREFIX='query{repository(owner:"Khalid9814",name:"baloot-platform"){'
HEX=re.compile('[0-9a-f]{40}')


def classify(argv):
    if argv==LIST:return ('open',None)
    if (len(argv)==4 and argv[:3]==['api','graphql','-f'] and
            argv[3].startswith('query='+PREFIX) and argv[3].endswith('}}')):
        text=argv[3][len('query='+PREFIX):-2]
        parts=text.split(' ')
        if not 1<=len(parts)<=128:raise ValueError('merged-reference query bound exceeded')
        numbers=[]
        for part in parts:
            match=re.fullmatch(r'p([1-9][0-9]*):pullRequest\(number:([1-9][0-9]*)\)\{merged\}',part)
            if not match or match[1]!=match[2]:raise ValueError('unsupported merged-reference query')
            numbers.append(int(match[1]))
        if len(set(numbers))!=len(numbers):raise ValueError('duplicate merged-reference query')
        return ('merged',numbers)
    return None


def object_row(value,number=None):
    if (not isinstance(value,dict) or type(value.get('number')) is not int or value['number']<=0 or
            (number is not None and value['number']!=number)):
        raise ValueError('REST PR identity differs')
    for name in ('head','base'):
        part=value.get(name)
        if (not isinstance(part,dict) or not HEX.fullmatch(str(part.get('sha',''))) or
                not isinstance(part.get('ref'),str) or
                not isinstance(part.get('repo'),dict) or
                part['repo'].get('full_name')!=REPOSITORY):
            raise ValueError('REST PR repository/head/base shape differs')
    if not isinstance(value.get('title'),str) or value.get('state') not in ('open','closed'):
        raise ValueError('REST PR state/title missing')
    return value


def request(argv,get):
    """get accepts a fixed same-repository REST suffix and returns decoded JSON."""
    selection=classify(argv)
    if selection is None:raise ValueError('unsupported installed-plan read')
    kind,numbers=selection
    if kind=='merged':
        rows={}
        for number in numbers:
            row=object_row(get('pulls/'+str(number)),number)
            if type(row.get('merged')) is not bool:raise ValueError('REST merged fact missing')
            rows['p'+str(number)]={'merged':row['merged']}
        return json.dumps({'data':{'repository':rows}}).encode()
    listed=[];seen=set()
    # A 200-result limit is not permission to omit an unknown open conflict.
    for page in range(1,4):
        batch=get(f'pulls?state=open&per_page=100&page={page}')
        if not isinstance(batch,list) or len(batch)>100:raise ValueError('malformed open inventory page')
        for value in batch:
            row=object_row(value)
            if row['state']!='open' or row['number'] in seen:raise ValueError('open inventory changed/duplicated')
            listed.append(row);seen.add(row['number'])
        if len(listed)>200:raise ValueError('open inventory exceeds complete reader bound')
        if len(batch)<100:break
    else:raise ValueError('open inventory pagination incomplete')
    result=[]
    for item in listed:
        number=item['number'];before=object_row(get('pulls/'+str(number)),number)
        if before['state']!='open' or before['head']!=item['head'] or before['base']!=item['base']:
            raise ValueError('open PR changed during capture')
        count=before.get('changed_files')
        if type(count) is not int or not 0<=count<3000:raise ValueError('file inventory is not provably complete')
        files=[]
        for page in range(1,31):
            batch=get(f'pulls/{number}/files?per_page=100&page={page}')
            if not isinstance(batch,list) or len(batch)>100:raise ValueError('malformed file inventory page')
            for row in batch:
                if not isinstance(row,dict) or not isinstance(row.get('filename'),str):
                    raise ValueError('file inventory path missing')
                path=row['filename']
                if not path or path.startswith('/') or any(p in ('','.','..') for p in path.split('/')):
                    raise ValueError('file inventory path not canonical')
                files.append({'path':path})
            if len(batch)<100:break
        else:raise ValueError('file inventory pagination incomplete')
        if len(files)!=count or len({r['path'] for r in files})!=count:
            raise ValueError('file inventory count/uniqueness differs')
        after=object_row(get('pulls/'+str(number)),number)
        if any(after.get(key)!=before.get(key) for key in ('state','head','base','changed_files','title')):
            raise ValueError('PR changed across file inventory')
        result.append(dict(number=number,title=after['title'],headRefName=after['head']['ref'],
                           headRefOid=after['head']['sha'],files=files))
    return json.dumps(result).encode()
