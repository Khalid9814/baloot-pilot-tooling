"""S12 all-text and byte ratchet; immutable evidence exceptions are exact bytes."""
import hashlib
import json
import re
from pathlib import Path

TEXT_DEBT='sup/checks/other-text-debt.json'
BYTE_LIMIT=256*1024  # New S12 implementation policy; not an inherited repair12 limit.


# Actual first-party text formats plus common source languages covered by S12.
# Case-insensitive suffixes and shebangs prevent NUL from hiding script lines.
TEXT_SUFFIXES=frozenset(('.py','.pyi','.sh','.bash','.zsh','.ksh','.fish',
    '.js','.mjs','.cjs','.jsx','.ts','.tsx','.dart','.pl','.pm','.rb','.php',
    '.lua','.ps1','.go','.rs','.java','.c','.h','.cc','.cpp','.hpp','.cs',
    '.swift','.kt','.kts','.scala','.sql','.r','.vue','.svelte',
    '.md','.rst','.txt','.json','.jsonl','.yaml','.yml','.toml','.ini','.cfg',
    '.xml','.html','.css','.scss','.csv','.tsv','.diff','.patch','.before',
    '.in','.log','.service','.timer'))
TEXT_NAMES=frozenset(('.gitignore','.gitattributes','makefile','dockerfile'))


def text_member(name,raw):
    """Declared text/shebangs are text even with NUL; other NUL data is opaque."""
    path=Path(name)
    return (path.suffix.lower() in TEXT_SUFFIXES or path.name.lower() in TEXT_NAMES
            or raw.startswith(b'#!') or b'\0' not in raw)


def oversized(record):
    return record['bytes']>BYTE_LIMIT or (record['text'] and record['count']>600
                                          and Path(record['path']).suffix not in ('.py','.sh'))


def policy(raw):
    if raw is None:raise ValueError('missing required S12 text/byte policy')
    data=json.loads(raw)
    if (not isinstance(data,dict) or data.get('version')!=2 or data.get('byte_limit')!=BYTE_LIMIT
            or set(data)!={'version','byte_limit','exceptions'} or not isinstance(data['exceptions'],list)):
        raise ValueError('S12 requires the version-2 text/byte policy')
    return data


def validate_text_debt(candidate,prior,old_raw,*,migration_inventory=None):
    permitted=None
    if old_raw is not None:
        old=json.loads(old_raw)
        if isinstance(old,dict):permitted={r['path']:r for r in policy(old_raw)['exceptions']}
        elif not isinstance(old,list):raise ValueError('malformed trusted text policy')
    rows=candidate['exceptions'];seen=set()
    for item in rows:
        if not isinstance(item,dict) or set(item)!={'path','base_blob','count','bytes','sha256'}:
            raise ValueError('invalid text debt row')
        name=item['path']
        if not isinstance(name,str):raise ValueError('invalid text debt path')
        path=Path(name)
        if (not path.parts or name!=path.as_posix() or path.is_absolute() or '..' in path.parts
                or name.startswith('companion/')
                or not isinstance(item['base_blob'],str) or not re.fullmatch('[0-9a-f]{40}',item['base_blob'])
                or not isinstance(item['sha256'],str) or not re.fullmatch('[0-9a-f]{64}',item['sha256'])
                or type(item['count']) is not int or item['count']<0
                or type(item['bytes']) is not int or item['bytes']<0):
            raise ValueError('invalid text debt row')
        if name in seen:raise ValueError('duplicate text debt path')
        seen.add(name)
        previous=prior.get(name)
        if permitted is not None:
            if permitted.get(name)!=item:raise ValueError('candidate cannot add/alter text debt: '+name)
        elif (migration_inventory is None or migration_inventory.get(name)!=previous
                or previous is None or not oversized(dict(previous,path=name))
                or any(item[key]!=previous[other] for key,other in
                       (('base_blob','blob'),('count','count'),('bytes','bytes'),('sha256','sha256')))):
            raise ValueError('text debt not frozen against trusted base: '+name)
    return {r['path']:r for r in rows}


def text_bounds(name,raw,prior,exceptions,count):
    n=count(raw);size=len(raw);row=exceptions.get(name)
    large=size>BYTE_LIMIT or (text_member(name,raw) and n>600 and Path(name).suffix not in ('.py','.sh'))
    if row is not None:
        if not large:return [name+': remove retired text debt']
        if (hashlib.sha256(raw).hexdigest()!=row['sha256'] or n>row['count'] or size>row['bytes']
                or name not in prior or prior[name].get('sha256')!=row['sha256']):
            return [name+': frozen text debt bytes differ']
        return []
    errors=[]
    if size>BYTE_LIMIT:errors.append(f'{name}: {size} bytes > {BYTE_LIMIT}')
    if text_member(name,raw) and n>600 and Path(name).suffix not in ('.py','.sh'):
        errors.append(f'{name}: {n} > 600')
    return errors
