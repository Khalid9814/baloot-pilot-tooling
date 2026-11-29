"""Declared mounts and exact HTTPS destinations for pilot isolation (no wildcards)."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import hashlib
import json
import os
import uuid
from pathlib import Path

# Task destinations requested by the owner; only chatgpt.com was observed for model traffic in Claude qualification.
TASK_HOSTS = {
    'github.com', 'api.github.com', 'codeload.github.com',
    'objects.githubusercontent.com', 'registry.npmjs.org', 'pub.dev',
    'storage.googleapis.com', 'chatgpt.com',
}
# Position generation cannot reach GitHub, even though ordinary pilot tasks can.
POSITION_HOSTS = TASK_HOSTS - {
    'github.com', 'api.github.com', 'codeload.github.com', 'objects.githubusercontent.com',
}
SYSTEM_TREES = ('/usr', '/bin', '/sbin', '/lib', '/lib64', '/etc/ssl/certs',
                '/etc/alternatives')
SYSTEM_FILES = ('/etc/ld.so.cache', '/etc/localtime')
CACHE_NAMES = ('.npm/_cacache', '.pub-cache', '.cache/baloot-npm',
               '.cache/baloot-pub', '.cache/baloot-prisma',
               'development/flutter', 'flutter', 'opt/pg18')
BWRAP_FLAGS = ('--unshare-all', '--unshare-user', '--die-with-parent', '--new-session',
               '--cap-drop', 'ALL', '--disable-userns', '--clearenv')

CLI_FLAGS = [
    '--no-daemon', 'exec', '--json', '--ignore-user-config', '--ignore-rules', '--ephemeral',
    '-c', 'analytics.enabled=false', '-c', 'feedback.enabled=false',
    '-c', 'check_for_update_on_startup=false', '-c', 'web_search="disabled"',
    '-c', 'sandbox_workspace_write.network_access=true',
]


def bounded_leaf(path, limit, kind, directory_ok=False):
    """Read one bounded regular leaf without following its final component."""
    import errno
    import stat
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return None
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ValueError(kind + ' is a symlink') from exc
        raise
    try:
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode) and directory_ok:
            return None
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(kind + ' is not regular')
        chunks = []
        remaining = limit + 1
        while remaining:
            chunk = os.read(fd, min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        value = b''.join(chunks)
        if len(value) > limit:
            raise ValueError(kind + ' too large')
        return value
    finally:
        os.close(fd)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def contained(path, root):
    return path == root or path.startswith(root.rstrip('/') + '/')


def git_config_snapshot(cwd):
    from git_worktree_guard import read_metadata
    from git_worktree_guard import REF_BYTES
    dotgit = Path(cwd) / '.git'
    marker = bounded_leaf(dotgit, REF_BYTES, 'git marker', directory_ok=True)
    if marker is not None:
        value = marker.decode().strip()
        if not value.startswith('gitdir: '):
            raise ValueError('invalid gitdir pointer')
        dotgit = (dotgit.parent / value[8:]).resolve()
    roots = [dotgit]
    common = dotgit / 'commondir'
    if common.is_file():
        roots.append((dotgit / read_metadata(common, REF_BYTES).decode().strip()).resolve())
    result = {}
    for root in roots:
        for name in ('config', 'config.worktree'):
            path = root / name
            if path.is_symlink(): raise ValueError('Git config may not be a symlink')
            result[str(path)] = hashlib.sha256(read_metadata(path)).hexdigest() if path.exists() else None
    return result


def verify_git_config(config):
    expected = config.get('git_config_snapshot')
    if expected is not None and git_config_snapshot(config['cwd']) != expected:
        raise ValueError('Git config changed during agent run')


def configuration(cwd, profile='task'):
    from git_worktree_guard import REF_BYTES
    cwd = Path(cwd).resolve(strict=True)
    home = Path.home()
    if not cwd.is_dir() or cwd in (Path('/'), home) or contained(str(home), str(cwd)):
        raise ValueError('task directory must not expose the host home')
    ro = [p for p in (*SYSTEM_TREES, *SYSTEM_FILES) if Path(p).exists()]
    ro += [str(home / p) for p in CACHE_NAMES if (home / p).is_dir()]
    cli = home / '.npm-global/lib/node_modules/@openai/codex'
    if not cli.is_dir():
        raise ValueError('declared Codex installation is absent')
    ro.append(str(cli))
    if Path('/opt/flutter').is_dir():
        ro.append('/opt/flutter')
    # These two files are only inspected for existence. Never read or hash them.
    login = [str(home / '.codex' / name) for name in ('auth.json', 'config.toml')]
    if not all(Path(p).is_file() and not Path(p).is_symlink() for p in login):
        raise ValueError('read-only CLI login/config bind sources unavailable')
    # Enforce never adds the old sibling gitdir to the task's readable surface.
    dotgit = cwd / '.git'
    metadata = dotgit
    marker = bounded_leaf(dotgit, REF_BYTES, 'git marker', directory_ok=True)
    if marker is not None:
        value = marker.decode().strip()
        if not value.startswith('gitdir: '): raise ValueError('invalid gitdir pointer')
        metadata = (dotgit.parent / value[8:]).resolve(strict=True)
    unsafe_git_metadata = (dotgit.is_symlink() or
                           (dotgit.is_file() and metadata.parent != cwd.parent) or
                           (metadata / 'commondir').exists() or
                           (metadata / 'objects/info/alternates').exists())
    # nm-cache uses hard links. Read-only mounts prevent writes through those
    # aliases from mutating the host caches or another task's dependencies.
    dependency_trees = []
    for parent, dirs, files in os.walk(cwd, followlinks=False):
        dirs[:] = [d for d in dirs if d not in ('.git', '.dart_tool')]
        if 'node_modules' in dirs:
            dependency = Path(parent) / 'node_modules'
            if dependency.is_symlink():
                raise ValueError('dependency mount may not point outside the task')
            dependency_trees.append(str(dependency))
            dirs.remove('node_modules')
    source_root = Path(__file__).parent
    members = sorted((*source_root.glob('isola*.py'),
                      *(source_root/'isolate_parts').glob('*.py')), key=lambda p: str(p))
    if len(members) > 256:
        raise ValueError('policy source member count exceeded')
    sources = {}
    aggregate = 0
    for path in members:
        value = bounded_leaf(path, 1024 * 1024, 'policy source member')
        if value is None:
            raise ValueError('policy source member is not regular')
        aggregate += len(value)
        if aggregate > 4 * 1024 * 1024:
            raise ValueError('policy source aggregate too large')
        key = path.name if path.parent == source_root else str(path.relative_to(source_root))
        sources[key] = hashlib.sha256(value).hexdigest()
    helper_sources = {}
    for name in ('executable_evidence.py', 'git_worktree_guard.py'):
        value = bounded_leaf(source_root / name, 1024 * 1024, 'policy source member')
        if value is None:
            raise ValueError('policy source member is not regular')
        helper_sources[name] = hashlib.sha256(value).hexdigest()
    controls = git_config_snapshot(cwd)
    for name in ('config', 'hooks', 'info', 'config.worktree'):
        path = metadata / name
        if path.is_symlink():
            raise ValueError('git control metadata may not be a symlink')
    codex_home = '/run/sol-codex-' + uuid.uuid4().hex
    if Path(codex_home).exists():
        raise ValueError('private CODEX_HOME must not exist on host')
    config = dict(version=2, cwd=str(cwd), home=str(home), codex_home=codex_home, profile=profile,
                hosts=sorted(POSITION_HOSTS if profile == 'position' else TASK_HOSTS),
                ro=sorted(set(ro)), login=login, dependency_trees=dependency_trees,
                unsafe_git_metadata=unsafe_git_metadata, git_config_snapshot=controls,
                cli=str(cli / 'bin/codex.js'), flags=CLI_FLAGS, sources=sources,
                helper_sources=helper_sources,
                model_hosts_status='CHATGPT_ONLY_OBSERVED_20261111_HARNESS_PRODUCT_REQUAL_PENDING')
    from executable_evidence import objects
    config['executable_objects']=objects(cwd)
    config.update(surface(config))
    return config


def surface(config,path_factory=Path):
    """One mount table drives both production argv and audit classification."""
    mounts = [dict(kind=kind, target=target) for kind, target in
              [('proc','/proc'), ('dev','/dev'), ('tmpfs','/tmp'), ('tmpfs','/run'),
               ('dir','/etc'), ('dir',config['home']), ('dir',config['codex_home'])]]
    def bind(kind, source, target=None):
        mounts.append(dict(kind=kind, source=source, target=target or source))
    for path in config['ro']:
        bind('ro-bind', path)
    for path in config['login']:
        bind('ro-bind', path, config['codex_home'] + '/' + path_factory(path).name)
    for mount in config.get('runtime_mounts', []):
        mounts.append(mount)
    # Parent run mounts precede the task; narrower writable task/phase mounts win.
    for mount in config.get('extra_mounts', []):
        if not contained(mount['target'], config['cwd']):
            mounts.append(mount)
    bind('ro-bind' if config['profile'] == 'position' or config.get('task_readonly') else 'bind', config['cwd'])
    for mount in config.get('extra_mounts', []):
        if contained(mount['target'], config['cwd']):
            mounts.append(mount)
    dotgit = path_factory(config['cwd']) / '.git'
    if dotgit.is_file() and not dotgit.is_symlink():
        bind('ro-bind', str(dotgit))
        value = dotgit.read_text().strip()
        if not value.startswith('gitdir: '): raise ValueError('invalid gitdir pointer')
        dotgit = (dotgit.parent / value[8:]).resolve(strict=True)
    if dotgit.is_dir() and not dotgit.is_symlink():
        # Pin the directory itself so its protected child mountpoints cannot
        # be bypassed by replacing the whole .git directory.
        bind('ro-bind' if config.get('task_readonly') or config['profile'] == 'position' else 'bind', str(dotgit))
        for name in ('config', 'hooks', 'info', 'config.worktree'):
            path = dotgit / name
            if path.exists():
                bind('ro-bind', str(path))
    private={m['target']:m for m in config.get('private_dependencies',[])}
    for path in config['dependency_trees']:
        if path in private:mounts.append(private[path])
        else:bind('ro-bind', path)
    for mount in config.get('database_capability',{}).get('mounts',[]):mounts.append(mount)
    for path in ('/usr/bin/gh', '/usr/bin/ssh', '/usr/bin/scp', '/usr/bin/sftp'):
        if path_factory(path).exists():
            bind('ro-bind', '/dev/null', path)
    bind('ro-bind', '{socket}', '/run/egress.sock')
    bind('ro-bind', '{marker}', '/run/iso-agent-start')
    bind('bind', '{answer}', '/run/result')
    skeleton = sorted({str(parent) for m in mounts for parent in path_factory(m['target']).parents})
    return dict(mounts=mounts, skeleton_dirs=skeleton)


def visible(path, config):
    # Parent skeletons are exact empty directories, never host subtrees. Every
    # recursive private path must be backed by the recorded tmpfs/proc/dev mount.
    if path in config['skeleton_dirs']:
        return True
    for mount in config['mounts']:
        target = mount['target']
        if path == target:
            return True
        if mount['kind'] in ('tmpfs', 'proc', 'dev') and contained(path, target):
            return True
        if mount['kind'] in ('bind', 'ro-bind') and mount['source'] not in config['login'] and contained(path, target):
            return True
    return False


def outer_arguments(args):
    """Only the caller *inside* bwrap may disable Codex's nested sandbox."""
    result, requested, i = [], None, 0
    while i < len(args):
        if args[i] in ('-s', '--sandbox'):
            requested = args[i + 1]
            if requested not in ('read-only', 'workspace-write', 'danger-full-access'):
                raise ValueError('invalid requested sandbox mode')
            i += 2
        else:
            result.append(args[i]); i += 1
    return [*result, '-s', 'danger-full-access'], requested


def sandbox(config, socket_path, answer_dir, args):
    """No host root/home/tmp/run bind; the only egress is a Unix proxy socket."""
    if config.get('unsafe_git_metadata'):
        raise ValueError('sandbox refuses unscoped external or shared git metadata')
    if surface(config) != {k: config[k] for k in ('mounts', 'skeleton_dirs')}:
        raise ValueError('recorded mount table differs from sandbox policy')
    dynamic = {'{socket}': socket_path, '{answer}': answer_dir,
               '{marker}': str(Path(answer_dir).parent / 'empty-start-marker')}
    cmd = ['bwrap', *BWRAP_FLAGS]
    for mount in config['mounts']:
        cmd.append('--' + mount['kind'])
        if 'source' in mount:
            cmd.append(dynamic.get(mount['source'], mount['source']))
        cmd.append(mount['target'])
    cmd += ['--chdir', config['cwd']]
    env = dict(HOME=config['home'], CODEX_HOME=config['codex_home'],
               PATH='/usr/bin:/bin', LANG='C.UTF-8', TMPDIR='/tmp',
               HTTP_PROXY='http://127.0.0.1:3128', HTTPS_PROXY='http://127.0.0.1:3128',
               ALL_PROXY='http://127.0.0.1:3128', NO_PROXY='',
               http_proxy='http://127.0.0.1:3128', https_proxy='http://127.0.0.1:3128',
               all_proxy='http://127.0.0.1:3128', no_proxy='',
               GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null',
               NPM_CONFIG_CACHE='/tmp/npm', PUB_CACHE=config['home'] + '/.pub-cache',
               DO_NOT_TRACK='1', PYTHONDONTWRITEBYTECODE='1')
    env.update(config.get('database_capability',{}).get('environment',{}))
    for name, value in env.items():
        cmd += ['--setenv', name, value]
    if config.get('position_agent') == 'Claude':
        for name in ('DISABLE_TELEMETRY', 'DISABLE_ERROR_REPORTING', 'DISABLE_AUTOUPDATER', 'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC'):
            cmd += ['--setenv', name, '1']
        # HOME and XDG cache both live on the declared private /run tmpfs.
        # This also covers CLI libraries which ignore XDG_CACHE_HOME.
        cmd += ['--setenv', 'CLAUDE_CONFIG_DIR', config['codex_home'],
                '--setenv', 'HOME', config['codex_home'],
                '--setenv', 'XDG_CACHE_HOME', config['codex_home'] + '/cache']
    # socat shares only the NEW loopback namespace. No network interface reaches the host.
    script = (': < /run/iso-agent-start; '
              'socat TCP4-LISTEN:3128,bind=127.0.0.1,reuseaddr,fork UNIX-CONNECT:/run/egress.sock & '
              'exec "$@"')
    if config.get('position_agent') == 'Claude':
        command = ['/usr/bin/python3', str(Path(__file__).with_name('isolation_claude.py')), config['position_model']]
        if config.get('purpose') == 'scoped-analysis': command.append('scoped-analysis')
    else:
        command = ['/usr/bin/node', config['cli'], *CLI_FLAGS, *config.get('flow_flags', []), *outer_arguments(args)[0]]
    cmd += ['/bin/sh', '-eu', '-c', script, 'isolation', *command]
    return cmd
