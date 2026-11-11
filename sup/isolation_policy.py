"""Declared mounts and exact HTTPS destinations for pilot isolation (no wildcards)."""
import hashlib
import json
import os
from pathlib import Path

# Requested by the owner. Model hosts are provisional until observed in a real run.
TASK_HOSTS = {
    'github.com', 'api.github.com', 'codeload.github.com',
    'objects.githubusercontent.com', 'registry.npmjs.org', 'pub.dev',
    'storage.googleapis.com', 'api.openai.com', 'chatgpt.com', 'auth.openai.com',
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


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def contained(path, root):
    return path == root or path.startswith(root.rstrip('/') + '/')


def configuration(cwd, profile='task'):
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
    unsafe_git_metadata = (dotgit.is_file() or dotgit.is_symlink() or
                           (dotgit / 'commondir').exists() or
                           (dotgit / 'objects/info/alternates').exists())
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
    sources = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
               for p in Path(__file__).parent.glob('isola*.py')}
    return dict(version=1, cwd=str(cwd), home=str(home), profile=profile,
                hosts=sorted(POSITION_HOSTS if profile == 'position' else TASK_HOSTS),
                ro=sorted(set(ro)), login=login, dependency_trees=dependency_trees,
                unsafe_git_metadata=unsafe_git_metadata,
                cli=str(cli / 'bin/codex.js'), flags=CLI_FLAGS, sources=sources,
                model_hosts_status='PROVISIONAL_UNTIL_REAL_TRAFFIC_VALIDATION')


def visible(path, config):
    # strace -yy supplies kernel-resolved paths on successful open results.
    roots = [config['cwd'], '/tmp', '/run', '/proc', '/dev', *config['ro']]
    return any(contained(path, p) for p in roots) or path in config['login']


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
        raise ValueError('sandbox refuses external or shared git metadata')
    cmd = ['bwrap', *BWRAP_FLAGS,
           '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp',
           '--dir', '/run', '--dir', '/etc', '--dir', config['home'],
           '--dir', config['home'] + '/.codex']
    for p in config['ro'] + config['login']:
        cmd += ['--ro-bind', p, p]
    cmd += ['--ro-bind' if config['profile'] == 'position' or config.get('task_readonly') else '--bind', config['cwd'], config['cwd']]
    for path in config['dependency_trees']:
        cmd += ['--ro-bind', path, path]
    for p in ('/usr/bin/gh', '/usr/bin/ssh', '/usr/bin/scp', '/usr/bin/sftp'):
        if Path(p).exists():
            cmd += ['--ro-bind', '/dev/null', p]
    cmd += ['--ro-bind', socket_path, '/run/egress.sock',
            '--ro-bind', str(Path(answer_dir).parent / 'empty-start-marker'), '/run/iso-agent-start',
            '--bind', answer_dir, '/run/result', '--chdir', config['cwd']]
    env = dict(HOME=config['home'], CODEX_HOME=config['home'] + '/.codex',
               PATH='/usr/bin:/bin', LANG='C.UTF-8', TMPDIR='/tmp',
               HTTP_PROXY='http://127.0.0.1:3128', HTTPS_PROXY='http://127.0.0.1:3128',
               ALL_PROXY='http://127.0.0.1:3128', NO_PROXY='',
               http_proxy='http://127.0.0.1:3128', https_proxy='http://127.0.0.1:3128',
               all_proxy='http://127.0.0.1:3128', no_proxy='',
               GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null',
               NPM_CONFIG_CACHE='/tmp/npm', PUB_CACHE=config['home'] + '/.pub-cache',
               DO_NOT_TRACK='1', PYTHONDONTWRITEBYTECODE='1')
    for name, value in env.items():
        cmd += ['--setenv', name, value]
    # socat shares only the NEW loopback namespace. No network interface reaches the host.
    script = (': < /run/iso-agent-start; '
              'socat TCP4-LISTEN:3128,bind=127.0.0.1,reuseaddr,fork UNIX-CONNECT:/run/egress.sock & '
              'exec "$@"')
    cmd += ['/bin/sh', '-eu', '-c', script, 'isolation', '/usr/bin/node', config['cli'],
            *CLI_FLAGS, *outer_arguments(args)[0]]
    return cmd
