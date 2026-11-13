"""Shared worker resolution/version inventory. Detection never gates preparation."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import concurrent.futures,json,os,re,shutil,subprocess,sys
from pathlib import Path
TOOLS=('python3','python3-psutil','strace','socat','bwrap','node','npm','git','codex','gh','flutter','initdb','pg_ctl','createdb','psql')

def resolve(name):
    if name=='python3-psutil':return shutil.which('python3')
    if name=='flutter':
        for root in (os.environ.get('FLUTTER_ROOT',''),str(Path.home()/'development/flutter'),str(Path.home()/'flutter'),'/opt/flutter'):
            p=Path(root)/'bin/flutter'
            if p.is_file() and os.access(p,os.X_OK):return str(p)
    if name in ('initdb','pg_ctl','createdb','psql'):
        for root in (os.environ.get('PGBIN',''),'/usr/lib/postgresql/18/bin',str(Path.home()/'opt/pg18/usr/lib/postgresql/18/bin')):
            p=Path(root)/name
            if p.is_file() and os.access(p,os.X_OK):return str(p)
        return None
    return shutil.which(name)

def compatible(name,version):
    if name not in ('python3','node','npm','git','initdb','pg_ctl','createdb','psql','flutter'):return bool(version and version.strip())
    match=re.search(r'(?<![0-9])([0-9]+)(?:\.([0-9]+))?',version or '')
    if not match:return False
    major=int(match[1]);minor=int(match[2] or 0)
    if name=='node':return major==24
    if name=='npm':return major>=10
    if name in ('initdb','pg_ctl','createdb','psql'):return major==18
    if name=='git':return (major,minor)>=(2,43)
    if name=='python3':return (major,minor)>=(3,10)
    return True

def probe(name):
    executable=resolve(name);version='';error=''
    if executable:
        try:
            if name=='flutter':version='Flutter '+json.loads((Path(executable).resolve().parents[1]/'bin/cache/flutter.version.json').read_text())['frameworkVersion']
            else:
                args=[executable,'-c','import psutil;print(psutil.__version__)'] if name=='python3-psutil' else [executable,'-V' if name in ('strace','socat') else '--version']
                r=subprocess.run(args,capture_output=True,text=True,timeout=4);version=(r.stdout+r.stderr).strip().splitlines()[0] if r.stdout or r.stderr else ''
                if r.returncode:error='version probe failed'
        except (OSError,ValueError,KeyError,IndexError,subprocess.SubprocessError) as exc:error=str(exc)
    ok=bool(executable and not error and compatible(name,version))
    return dict(name=name,path=executable,version=version,compatible=ok,status='present' if ok else 'missing',error=error)

def inventory():
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(TOOLS)) as pool:rows=list(pool.map(probe,TOOLS))
    return dict(version=1,tools={r['name']:r for r in rows})

if __name__=='__main__':
    if sys.argv[1:]==['--pgbin']:
        value=resolve('initdb');print(str(Path(value).parent) if value else '/usr/lib/postgresql/18/bin')
    else:
        record=inventory()
        if '--json' in sys.argv:print(json.dumps(record))
        else:
            for name,row in record['tools'].items():print(name,row['status']);print('# '+name+' path='+str(row['path'])+' version='+row['version'])
            print('# HOST-DEPS: '+json.dumps(record,sort_keys=True))
