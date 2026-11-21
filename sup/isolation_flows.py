"""Named pilot capabilities. No caller-supplied MCP/config or arbitrary bind grants."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
from pathlib import Path
import json
from isolation_policy import contained, surface

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT.parent / 'baloot-docs-mcp'
FLOWS = ('prep-fix', 'prep-implementation', 'prep-roadmap', 'prep-library',
         'prep-review', 'merge-slot', 'autopilot', 'autopilot-review',
         'packet-dryrun', 'luna-review', 'position')
WRITERS = {'prep-fix', 'prep-implementation', 'prep-roadmap', 'merge-slot', 'autopilot'}
CONTEXT7_URL = 'https://mcp.context7.com/mcp'
CONTEXT7_HOST = 'mcp.context7.com'
MAX_DB_CAPABILITY_BYTES = 16 * 1024


def configure(config, flow, workspace=None, docs=False):
    if flow not in FLOWS or (config['profile'] == 'position') != (flow == 'position'):
        raise ValueError('flow/profile mismatch')
    extra = []
    def mount(path, write=False):
        p = Path(path)
        if not p.exists():
            raise ValueError('declared flow path unavailable: ' + str(p))
        if p.is_symlink():
            raise ValueError('declared flow root may not be a symlink: ' + str(p))
        extra.append(dict(kind='bind' if write else 'ro-bind', source=str(p), target=str(p)))
    if flow in ('position', 'packet-dryrun'):
        if workspace is not None:
            raise ValueError('flow may not expose a workspace')
    else:
        w = Path(workspace or '').resolve(strict=True)
        if str(w / 'repo') != config['cwd'] or w == ROOT or w == Path(config['home']):
            raise ValueError('workspace must be the isolated run parent of repo')
        # The parent contains prompt/diff/admission snapshots; only repo is writable.
        mount(w)
    if flow != 'position':
        # These exact files are named by the pilot prompts; never expose the
        # surrounding supervisor/task archive or the whole pilot directory.
        for name in ('reuse-before-invent.md','library-docs.md','before-push.md',
                     'heavy-check-lock.md','standing-lessons.md'):
            path = ROOT/'rules'/name
            if path.is_file():
                mount(path)
        supervisor_rules = ROOT.parent/'codex-tasks/SUPERVISOR_RULES.md'
        if supervisor_rules.is_file():
            mount(supervisor_rules)
    config['task_readonly'] = config.get('task_readonly', False) or flow not in WRITERS
    if flow in WRITERS:
        mount(ROOT / 'heavy.sh')
        mount(ROOT / 'hooks')
        for name in ('.gate.lock', '.gate.lock.2'):
            mount(ROOT / name)  # flock opens these existing files read-only
        mount(Path(config['home']) / '.cache/baloot-gate-slots', write=True)
    if flow == 'prep-library':
        # Phase A can append its artifact, never write source or move HEAD.
        mount(Path(config['cwd']) / '.autopilot', write=True)
    config.update(flow=flow, workspace=str(workspace) if workspace else None,
                  extra_mounts=extra, docs=bool(docs))
    flags = []
    if docs:
        # Fixed unauthenticated HTTPS MCP, never arbitrary executable/env overrides.
        config['hosts'] = sorted(set(config['hosts']) | {CONTEXT7_HOST})
        flags += ['-c', 'mcp_servers.context7.url=' + json.dumps(CONTEXT7_URL),
                  '-c', 'mcp_servers.context7.enabled_tools=["resolve-library-id","query-docs"]',
                  '-c', 'mcp_servers.context7.startup_timeout_sec=60']
        if flow != 'position' and (DOCS / 'store/documents.db').is_file() and not (ROOT/'baloot-state/docs-mcp-off').exists():
            mount(DOCS)
            flags += ['-c', 'mcp_servers.docs.command=' + json.dumps(str(DOCS / 'node_modules/.bin/docs-mcp-server')),
                      '-c', 'mcp_servers.docs.args=' + json.dumps(['mcp','--protocol','stdio','--quiet',
                          '--telemetry','false','--store-path',str(DOCS / 'store')]),
                      '-c', 'mcp_servers.docs.env={DOCS_MCP_READ_ONLY="true",DOCS_MCP_TELEMETRY="false"}',
                      '-c', 'mcp_servers.docs.enabled_tools=["search_docs","read_page","list_pages","list_libraries","find_version"]',
                      '-c', 'mcp_servers.docs.startup_timeout_sec=60']
    config['flow_flags'] = flags
    config.update(surface(config))
    return config

from contextlib import contextmanager
@contextmanager
def private_dependencies(config,directory):
    """Independent inodes, retained only for the worker lifetime (no copy hardlinks)."""
    import shutil
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=False)
    mounts=[]
    try:
        for i,name in enumerate(config['dependency_trees']):
            target=directory/str(i)
            shutil.copytree(name,target,symlinks=True,copy_function=shutil.copy2)
            mounts.append(dict(kind='bind',source=str(target),target=name))
        yield mounts
    finally:shutil.rmtree(directory)


def database_capability(workspace,repo):
    """The supervisor alone writes this record in the read-only run parent."""
    import errno, os, stat
    from urllib.parse import quote
    w=Path(workspace).resolve();repo=Path(repo).resolve();path=w/'disposable-db.json'
    flags=os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0)
    try: fd=os.open(path,flags)
    except FileNotFoundError:return None
    except OSError as exc:
        if exc.errno==errno.ELOOP:raise ValueError('database capability is a symlink (ELOOP)') from exc
        raise ValueError('database capability malformed') from exc
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):raise ValueError('database capability is not regular')
        if info.st_uid!=os.getuid():raise ValueError('database capability not owned')
        chunks=[];remaining=MAX_DB_CAPABILITY_BYTES+1
        while remaining:
            chunk=os.read(fd,min(remaining,4096))
            if not chunk:break
            chunks.append(chunk);remaining-=len(chunk)
        raw=b''.join(chunks)
        if len(raw)>MAX_DB_CAPABILITY_BYTES:raise ValueError('database capability too large')
    finally:os.close(fd)
    if repo!=w/'repo':raise ValueError('database capability workspace mismatch')
    try:row=json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError,ValueError,RecursionError):raise ValueError('database capability malformed') from None
    try:directory=Path(row['directory']);port=row['port'];database=row['database']
    except (KeyError,TypeError):raise ValueError('database capability malformed') from None
    if not isinstance(row,dict):raise ValueError('database capability malformed')
    if row.get('owner_uid')!=os.getuid():raise ValueError('database capability not owned')
    if row.get('workspace')!=str(w):raise ValueError('database capability workspace mismatch')
    if (directory.is_symlink() or directory.parent!=w or directory.name not in ('pgsocket','pg')):raise ValueError('database capability directory outside workspace')
    if (row.get('version')!=1 or row.get('workspace')!=str(w) or row.get('owner_uid')!=os.getuid() or
        type(port) is not int or not 1024<port<65536 or not isinstance(database,str) or not __import__('re').fullmatch('baloot_tmp_prep[0-9]+',database)):
        raise ValueError('database capability malformed')
    database_url=os.environ.get('DATABASE_URL')
    environment_port=os.environ.get('BALOOT_LOCAL_PG_PORT')
    if database_url is None and environment_port is None:return None
    if database_url is None or environment_port is None:
        raise ValueError('database capability selected environment unavailable')
    try:
        from urllib.parse import urlsplit
        selected=urlsplit(database_url)
        selected_port=selected.port
        selected_database=selected.path[1:] if selected.path.startswith('/') else ''
        if (selected.scheme!='postgresql' or selected.hostname not in ('127.0.0.1','localhost') or
            not selected_database or '/' in selected_database or selected_port is None or
            not environment_port.isascii() or not environment_port.isdigit()):
            raise ValueError
        selected_environment_port=int(environment_port)
    except (AttributeError,TypeError,ValueError):
        raise ValueError('database capability selected environment unavailable') from None
    if selected_database!=database or selected_port!=port or selected_environment_port!=port:
        raise ValueError('database capability identity differs from selected environment')
    if directory.resolve()!= (w/'pgsocket').resolve():
        raise ValueError('database capability directory is not the selected run socket')
    if not directory.is_dir():raise ValueError('database capability directory outside workspace')
    sock=directory/('.s.PGSQL.'+str(port))
    try:st=sock.stat()
    except OSError:raise ValueError('database capability socket unavailable') from None
    if not stat.S_ISSOCK(st.st_mode) or st.st_uid!=os.getuid():raise ValueError('database capability socket unavailable')
    return dict(mounts=[dict(kind='ro-bind',source=str(sock),target=str(sock))],environment={
        'DATABASE_URL':f'postgresql://baloot_ci:baloot_ci@localhost:{port}/{database}?host='+quote(str(directory),safe='')+'&schema=public',
        'PGHOST':str(directory),'PGPORT':str(port),'PGDATABASE':database,'PGUSER':'baloot_ci','BALOOT_REAL_DB_TESTS':'1','BALOOT_DISPOSABLE_DATABASE':'1'})
