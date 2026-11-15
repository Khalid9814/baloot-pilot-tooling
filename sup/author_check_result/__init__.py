"""Structured observations of author checks, never repair or publication authority."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat

LIMIT=512*1024
REQUIRED={'file-size.discovery','library-admission','expected-files'}


def encoded(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
def sha(raw):return hashlib.sha256(raw).hexdigest()


def admission_result(body,frozen,legacy):
    entries=re.findall(r'^(?:LIBRARY_ADMISSION:|NONE:).+',frozen,re.M)
    source='frozen'
    if not entries:
        entries=re.findall(r'^(?:LIBRARY_ADMISSION:|NONE:).+',legacy,re.M);source='legacy-current-body'
    missing=[entry for entry in entries if entry not in body]
    heading='LIBRARY_ADMISSION' in body
    code='ADMISSION_OK' if entries and heading and not missing else 'ADMISSION_BODY_INCOMPLETE'
    if not entries:source='missing';code='ADMISSION_AUTHORITY_MISSING'
    return dict(status='pass' if code=='ADMISSION_OK' else 'fail',code=code,
                details=dict(source=source,required_entries=entries,missing_entries=missing,heading_present=heading))


class Report:
    def __init__(self):self.inputs={};self.checks=[];self.context={}

    def observe(self,name,path):
        """Hash the exact bytes used; decode like the checker's legacy read_text."""
        path=Path(path);raw=path.read_bytes() if path.is_file() else None
        self.inputs[name]=dict(path=os.path.abspath(path),present=raw is not None,
                               sha256=sha(raw) if raw is not None else None,length=len(raw) if raw is not None else None)
        return '' if raw is None else raw.decode('utf-8',errors='replace').replace('\r\n','\n').replace('\r','\n')

    def add(self,name,status,code,**details):
        if any(row['name']==name for row in self.checks):raise ValueError('duplicate author check result')
        row=dict(name=name,status=status,code=code,details=details);self.checks.append(row)
        return status=='pass'

    def result(self):
        payload=dict(version=1,kind='author-check-observation',context=self.context,inputs=self.inputs,
                     checks=self.checks,ok=all(row['status']=='pass' for row in self.checks))
        validate(payload)
        return dict(payload,payload_sha256=sha(encoded(payload)))


def validate(value):
    if (not isinstance(value,dict) or set(value)!={'version','kind','context','inputs','checks','ok'} or
            type(value['version']) is not int or value['version']!=1 or value['kind']!='author-check-observation' or
            not isinstance(value['context'],dict) or not isinstance(value['inputs'],dict) or
            not isinstance(value['checks'],list) or type(value['ok']) is not bool):raise ValueError('author result schema differs')
    names=set()
    for row in value['checks']:
        if (not isinstance(row,dict) or set(row)!={'name','status','code','details'} or
                not isinstance(row['name'],str) or not row['name'] or row['name'] in names or
                row['status'] not in ('pass','fail','infrastructure') or
                not isinstance(row['code'],str) or not row['code'] or not isinstance(row['details'],dict)):
            raise ValueError('author check result malformed')
        names.add(row['name'])
    if not REQUIRED.issubset(names) or value['ok']!=all(row['status']=='pass' for row in value['checks']):
        raise ValueError('author result missing required check or inconsistent outcome')
    for row in value['inputs'].values():
        if (not isinstance(row,dict) or set(row)!={'path','present','sha256','length'} or not isinstance(row['path'],str) or
                type(row['present']) is not bool or (row['present'] and
                (not isinstance(row['sha256'],str) or not re.fullmatch('[0-9a-f]{64}',row['sha256']) or
                 type(row['length']) is not int or row['length']<0)) or
                (not row['present'] and (row['sha256'] is not None or row['length'] is not None))):
            raise ValueError('author input digest malformed')


def write(path,value,protected,roots=()):
    """Persist optional diagnostics without following output ancestry or inputs."""
    payload={key:item for key,item in value.items() if key!='payload_sha256'};validate(payload)
    if value.get('payload_sha256')!=sha(encoded(payload)):raise ValueError('author result digest differs')
    raw=encoded(value)+b'\n'
    if len(raw)>LIMIT:raise ValueError('author result exceeds byte budget')
    path=Path(path)
    if '..' in path.parts or path.name in ('','.','..'):raise ValueError('ambiguous author diagnostics path')
    path=Path(os.path.abspath(path))
    if any(path==Path(item).resolve() for item in protected):raise ValueError('author diagnostics cannot replace a check input')
    if any(path.is_relative_to(Path(item).resolve()) for item in roots):raise ValueError('author diagnostics must be outside source and tools roots')
    fd=os.open(path.anchor,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    temporary=None
    try:
        for part in path.parent.parts[1:]:
            child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            os.close(fd);fd=child
        try:info=os.stat(path.name,dir_fd=fd,follow_symlinks=False)
        except FileNotFoundError:info=None
        if info is not None and not stat.S_ISREG(info.st_mode):raise ValueError('author diagnostics destination is nonregular')
        temporary='.author-check-'+secrets.token_hex(16)
        leaf=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
        with os.fdopen(leaf,'wb') as stream:
            if stream.write(raw)!=len(raw):raise OSError('short author diagnostics write')
            stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,path.name,src_dir_fd=fd,dst_dir_fd=fd);os.fsync(fd)
    finally:
        if temporary is not None:
            try:os.unlink(temporary,dir_fd=fd)
            except FileNotFoundError:pass
        os.close(fd)
