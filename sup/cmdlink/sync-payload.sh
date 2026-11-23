AP3_SYNC_PY=$(cat <<'PY'
import ast, fcntl, hashlib, io, json, os, stat, sys, tarfile, tempfile, subprocess
from pathlib import Path

ASSEMBLY = 'baloot-autopilot3/sup/landing_parts/assembly.py'

def preflight(contents, entries):
    with tempfile.TemporaryDirectory(prefix='ap3-tooling-candidate-') as directory:
        candidate = Path(directory)
        for name, data in contents.items():
            if (
                name == ASSEMBLY
                or name.startswith('codex-tasks/')
                or name
                in (
                    'baloot-autopilot3/sup/test-isolated.sh',
                    'baloot-autopilot3/sup/test-network-filter.py',
                )
            ):
                path = candidate / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        path = candidate / ASSEMBLY
        if not path.is_file():
            raise ValueError('tooling dependency closure missing: ' + ASSEMBLY)
        if entries.get(ASSEMBLY, {}).get('type') != 'file':
            raise ValueError('tooling dependency closure invalid type: ' + ASSEMBLY)
        try:
            tree = ast.parse(contents[ASSEMBLY], filename=ASSEMBLY)
        except (SyntaxError, RecursionError) as error:
            raise ValueError('tooling dependency closure syntax invalid') from error
        declarations = [
            statement
            for statement in tree.body
            if isinstance(statement, (ast.Assign, ast.AnnAssign))
            and any(
                isinstance(target, ast.Name) and target.id == 'TOOLING_CLOSURE'
                for target in (
                    statement.targets
                    if isinstance(statement, ast.Assign)
                    else [statement.target]
                )
            )
        ]
        if not declarations:
            raise ValueError('tooling dependency closure declaration missing')
        if len(declarations) != 1:
            raise ValueError('tooling dependency closure declaration duplicated')
        value = declarations[0].value
        if not isinstance(value, ast.Tuple) or not all(
                isinstance(item, ast.Constant) and type(item.value) is str for item in value.elts):
            raise ValueError('tooling dependency closure declaration invalid')
        try:
            closure = ast.literal_eval(value)
        except (SyntaxError, ValueError, RecursionError) as error:
            raise ValueError('tooling dependency closure declaration invalid') from error
        if not closure:
            raise ValueError('tooling dependency closure declaration empty')
        if len(closure) != len(set(closure)):
            raise ValueError('tooling dependency closure declaration duplicated')
        for name in closure:
            if name not in contents:
                raise ValueError('tooling dependency closure missing: ' + name)
            if entries[name]['type'] != 'file':
                raise ValueError('tooling dependency closure invalid type: ' + name)
        launcher = Path(os.environ.get('AP3_TRUSTED_LAUNCHER', ''))
        network_filter = launcher.parent / 'test-network-filter.py'
        if not launcher.is_file() or launcher.is_symlink():
            raise ValueError(
                'tooling trusted isolated launcher unavailable: ' + str(launcher)
            )
        if network_filter.is_symlink() or not network_filter.is_file():
            raise ValueError('tooling isolated launcher inputs unavailable')
        # The nested launcher masks /tmp, where run-landed may pin this active
        # generation. Stage only the trusted sibling filter under its bound tree.
        isolated_filter = candidate / 'baloot-autopilot3/sup/test-network-filter.py'
        isolated_filter.write_bytes(network_filter.read_bytes())
        isolated_filter.chmod(stat.S_IMODE(network_filter.stat().st_mode))
        try:
            import pwd
            home = Path(
                os.environ.get(
                    'PILOT_TEST_HOST_HOME', pwd.getpwuid(os.getuid()).pw_dir
                )
            ).resolve(strict=True)
            config = Path(
                os.environ.get('PILOT_TEST_HOST_CONFIG', home / '.config')
            ).resolve(strict=True)
            cli = Path(
                os.environ.get(
                    'PILOT_CODEX_INSTALL',
                    Path.home() / '.npm-global/lib/node_modules/@openai/codex',
                )
            ).resolve(strict=True)
            if config != home / '.config' or not config.is_dir() or not cli.is_dir():
                raise ValueError('tooling isolated launcher inputs unavailable')
        except (OSError, KeyError) as error:
            raise ValueError('tooling isolated launcher inputs unavailable') from error
        env = dict(
            os.environ,
            PILOT_TREE=str(candidate / 'baloot-autopilot3'),
            PILOT_TEST_TOOLS_ROOT=str(candidate / 'codex-tasks'),
            PILOT_CODEX_INSTALL=str(cli),
            PILOT_TEST_HOST_HOME=str(home),
            PILOT_TEST_HOST_CONFIG=str(home / '.config'),
        )
        for key in (
            'GIT_DIR',
            'GIT_WORK_TREE',
            'PYTHONPATH',
            'PYTHONHOME',
            'PILOT_TEST_ROOT',
            'PILOT_TEST_LOG_DIR',
        ):
            env.pop(key, None)
        script = (
            'import sys\n'
            "sys.path.insert(0, sys.argv[1] + '/baloot-autopilot3/sup')\n"
            'from landing_parts.assembly import check_companion_bundle\n'
            'check_companion_bundle(sys.argv[1], already_isolated=True)'
        )
        result = subprocess.run(
            [
                'bash',
                str(launcher),
                'python3',
                str(isolated_filter),
                'python3',
                '-B',
                '-c',
                script,
                str(candidate),
            ],
            cwd=candidate,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode:
            raise ValueError(
                'isolated tooling import/API preflight failed: '
                + result.stderr[-1000:]
            )

REQUIRED = ('baloot-autopilot3/prep.sh', 'codex-tasks/devtools/gate.py',
            'codex-tasks/devtools/gate_dart_refs.dart', 'codex-tasks/heavy.sh',
            'baloot-autopilot3/rules/standing-lessons.md',
            'baloot-autopilot3/rules/standing-lessons.index.json',
            'baloot-autopilot3/rules/lessons-core.json',
            'baloot-autopilot3/rules/lessons-routing.json')

RETIRED_RUNTIME = {"baloot-autopilot3/"+n for n in ("sup/.ci-feedback-seen","tracker.log","sup/p2defer.log","autoreview/autoreview.log")}
def host_local(path):
    # Reviewer job state is runtime too, even when it lives outside baloot-state.
    return (path.as_posix() in RETIRED_RUNTIME or any(p.endswith((".lock", ".rlock", ".mutex", ".tmp")) or ".lock." in p or p.startswith(('.gate.lock','.lesson-','.standing-lessons.')) or ".tmp." in p for p in path.parts)
            or (len(path.parts) > 2 and path.parts[:2] == ("baloot-autopilot3", "autoreview")
                and (path.parts[2] in {"done", "logs", "fullcheck", "attempts", "failed"}
                     or (len(path.parts) > 3 and path.parts[2] == "cloud"
                         and path.parts[3] not in {"system.md", "pool"}))))

def inventory(root):
    paths = []
    pilot = root/'baloot-autopilot3'
    excluded = {'baloot-state', 'baloot-runs', '.git', 'node_modules', '__pycache__'}
    for parent, dirs, files in os.walk(pilot, followlinks=False):
        rel = Path(parent).relative_to(pilot)
        dirs[:] = [d for d in dirs if d not in excluded and not host_local(Path(parent, d).relative_to(root))]
        for name in files:
            if name in excluded or name == 'baloot-log.txt' or host_local(Path(parent, name).relative_to(root)):
                continue
            paths.append(Path(parent)/name)
        for name in list(dirs):
            child = Path(parent)/name
            if child.is_symlink():
                paths.append(child); dirs.remove(name)
    for directory, extensions in (('devtools', {'.py','.json','.cjs','.mjs','.sh','.dart'}),
                                   ('conductor', {'.py'}), ('localci', {'.py'})):
        paths.extend(p for p in (root/'codex-tasks'/directory).iterdir() if p.suffix in extensions and (p.is_file() or p.is_symlink()))
    paths.append(root/'codex-tasks/heavy.sh')
    return sorted(paths)

def valid_name(name):
    p = Path(name)
    return bool(p.parts) and not p.is_absolute() and '..' not in p.parts and p.parts[0] in ('baloot-autopilot3','codex-tasks') and not host_local(p)

mode, root = sys.argv[1], Path(sys.argv[2])
if mode == 'pack':
    entries, contents = {}, {}
    sys.path.insert(0, str(root/'baloot-autopilot3/sup'))
    from lesson_index import archive_snapshot, validate_generation, unique_object, FILES
    # The writer may replace archive and index separately while holding LOCK_EX.
    # Capture and validate their bytes under its stable LOCK_SH; pending recovery
    # or contention aborts before emitting any archive, never a mixed generation.
    from contextlib import nullcontext
    landed=(root/'baloot-autopilot3').is_symlink() or os.environ.get('AP3_LANDED_GENERATION')
    with nullcontext() if landed else archive_snapshot(root/'baloot-autopilot3/rules'):
        if landed:
            from code_generation import source_payload
            contents,commit,modes,types=source_payload(root)
            entries={n:dict(type=types[n],mode=modes[n],sha256=hashlib.sha256(raw).hexdigest()) for n,raw in contents.items()}
        for path in ([] if landed else inventory(root)):
            name = path.relative_to(root).as_posix()
            st = path.lstat()
            if stat.S_ISLNK(st.st_mode):
                data = os.readlink(path).encode(); kind = 'symlink'
            elif stat.S_ISREG(st.st_mode):
                data = path.read_bytes(); kind = 'file'
            else:
                raise ValueError('unsupported manifest member: '+name)
            entries[name] = dict(type=kind, mode=stat.S_IMODE(st.st_mode), sha256=hashlib.sha256(data).hexdigest())
            contents[name] = data
        lesson_names = ['baloot-autopilot3/rules/'+n for n in ('standing-lessons.md', *FILES)]
        if any(n not in entries or entries[n]['type'] != 'file' for n in lesson_names):
            raise ValueError('incomplete manifest: missing regular lesson member')
        text, *metadata = [contents[n].decode('utf-8') for n in lesson_names]
        validate_generation(text, *(json.loads(raw, object_pairs_hook=unique_object) for raw in metadata))
    if not landed:
        commit=None
        for args in (['git','-C',str(root/'baloot-autopilot3'),'rev-parse','HEAD'],['git','--git-dir='+str(root/'ap3-tooling.git'),'rev-parse','HEAD']):
            result=subprocess.run(args,capture_output=True,text=True)
            if result.returncode==0 and __import__('re').fullmatch('[0-9a-f]{40}',result.stdout.strip()):commit=result.stdout.strip();break
        if commit is None:raise ValueError('source tooling commit unavailable')
    for info in entries.values():info['source_commit']=commit
    preflight(contents, entries)
    if not all(p in entries for p in REQUIRED):
        raise ValueError('incomplete manifest: missing required runtime member')
    with tarfile.open(fileobj=sys.stdout.buffer, mode='w|') as archive:
        manifest = json.dumps(entries, sort_keys=True).encode()
        item = tarfile.TarInfo('manifest.json'); item.size = len(manifest)
        archive.addfile(item, io.BytesIO(manifest))
        for name, data in contents.items():
            # Store symlink payloads as bytes too; never follow or extract links from the wire.
            item = tarfile.TarInfo(name); item.size = len(data)
            archive.addfile(item, io.BytesIO(data))
elif mode == 'install':
    managed = root/'codex-tasks/.ap3-managed.json'
    lock = open(root/'codex-tasks/.ap3-install.lock', 'a')
    fcntl.flock(lock, fcntl.LOCK_EX)
    previous = json.loads(managed.read_text()) if managed.exists() else {}
    if not isinstance(previous, dict) or not all(valid_name(p) or p in RETIRED_RUNTIME for p in previous):
        raise ValueError('invalid previous managed inventory')
    previous = {p:r for p,r in previous.items() if p not in RETIRED_RUNTIME}
    def save_managed(value, destination=managed):
        fd, temp = tempfile.mkstemp(prefix='.lesson-' if destination != managed else '.ap3-managed-', dir=destination.parent)
        try:
            with os.fdopen(fd, 'w') as f:
                json.dump(value, f, sort_keys=True); f.flush(); os.fsync(f.fileno())
            os.replace(temp, destination)
            fd = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
            try: os.fsync(fd)
            finally: os.close(fd)
        finally:
            if os.path.lexists(temp): os.unlink(temp)

    with tarfile.open(sys.argv[3]) as archive:
        members = archive.getmembers()
        names = [m.name for m in members]
        if len(names) != len(set(names)) or not all(m.isfile() for m in members):
            raise ValueError('invalid manifest archive members')
        entries = json.loads(archive.extractfile('manifest.json').read())
        if not isinstance(entries, dict):
            raise ValueError('empty or incomplete manifest')
        if set(names) != set(entries)|{'manifest.json'}:
            raise ValueError('empty or incomplete manifest')
        contents = {}
        for name, info in entries.items():
            if (
                not valid_name(name)
                or info['type'] not in ('file', 'symlink')
                or type(info['mode']) is not int
            ):
                raise ValueError('unsafe manifest member')
            data = archive.extractfile(name).read()
            if hashlib.sha256(data).hexdigest() != info['sha256']:
                raise ValueError('manifest hash mismatch: '+name)
            contents[name] = data
        preflight(contents, entries)
        if not all(p in entries for p in REQUIRED):
            raise ValueError('empty or incomplete manifest')
        retired = set(previous) - set(entries)
        for name in set(entries) | retired:
            path = root/name
            if any(p.is_symlink() for p in path.parents if p != root):
                raise ValueError('symlink installation parent: '+name)
            if path.exists() and not (path.is_file() or path.is_symlink()):
                raise ValueError('unsupported managed destination: '+name)
        # Source pack validated the schema under its lesson lock. Also bind the
        # incoming archive/index bytes here before the first installation.
        lesson_prefix = 'baloot-autopilot3/rules/'
        lesson_text = contents[lesson_prefix+'standing-lessons.md']
        lesson_index = json.loads(contents[lesson_prefix+'standing-lessons.index.json'])
        if (any(entries[n]['type'] != 'file' for n in REQUIRED if n.startswith(lesson_prefix)) or
            lesson_index['source_sha256'] != hashlib.sha256(lesson_text).hexdigest() or
            (lesson_index['preamble'] + ''.join(row['source_text'] for row in lesson_index['lessons'])).encode('utf-8') != lesson_text):
            raise ValueError('incoming lesson generation mismatch')
        rules = root/lesson_prefix
        rules.mkdir(parents=True, exist_ok=True)
        lesson_lock = (rules/'standing-lessons.md.lock').open('a')
        fcntl.flock(lesson_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pending = rules/'.standing-lessons.pending'
        if pending.is_symlink(): raise ValueError('symlinked lesson transaction')
        if pending.exists():
            interrupted = json.loads(pending.read_text())
            if (not isinstance(interrupted, dict) or set(interrupted) != {'operation', 'manifest_sha256'} or
                interrupted['operation'] != 'ap3-sync' or
                not isinstance(interrupted['manifest_sha256'], str) or
                len(interrupted['manifest_sha256']) != 64 or
                any(c not in '0123456789abcdef' for c in interrupted['manifest_sha256'])):
                raise ValueError('local lesson publication pending recovery')
        # Reuse the writer's pending journal: locked readers fail closed even
        # after a killed installer releases its lock. A sync retry installs a
        # complete validated generation before clearing this recovery barrier.
        save_managed(dict(operation='ap3-sync', manifest_sha256=hashlib.sha256(
            json.dumps(entries, sort_keys=True).encode()).hexdigest()), pending)
        # Journal the union before mutation, so an interrupted install cannot leave
        # untracked executable members behind on its next retry or rollback.
        save_managed(previous | entries)
        # Verify EVERY member before the first installation. Per-file rename avoids partial bytes;
        # run-wide generation pinning remains a launcher responsibility (F198).
        for name, data in contents.items():
            path = root/name
            if any(p.is_symlink() for p in path.parents if p != root):
                raise ValueError('symlink installation parent: '+name)
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, temp = tempfile.mkstemp(prefix='.ap3-install-', dir=path.parent)
            try:
                with os.fdopen(fd, 'wb') as f:
                    f.write(data)
                    if name.startswith(lesson_prefix):
                        f.flush(); os.fsync(f.fileno())
                if entries[name]['type'] == 'symlink':
                    os.unlink(temp); os.symlink(os.fsdecode(data), temp)
                else:
                    os.chmod(temp, entries[name]['mode'])
                os.replace(temp, path)
            finally:
                if os.path.lexists(temp): os.unlink(temp)
        for name in retired:
            (root/name).unlink(missing_ok=True)
        if any(os.path.lexists(root/name) for name in retired):
            raise ValueError('retired managed member survived')
        for name, info in entries.items():
            path = root/name
            actual = path.lstat()
            if not (stat.S_ISLNK(actual.st_mode) if info['type'] == 'symlink' else stat.S_ISREG(actual.st_mode)):
                raise ValueError('installed manifest type mismatch: '+name)
            data = os.readlink(path).encode() if info['type'] == 'symlink' else path.read_bytes()
            if hashlib.sha256(data).hexdigest() != info['sha256'] or stat.S_IMODE(path.lstat().st_mode) != info['mode']:
                raise ValueError('installed manifest mismatch: '+name)
        save_managed(entries)
        helper=root/'baloot-autopilot3/sup/code_generation.py'
        if helper.is_file():
            sys.path.insert(0,str(helper.parent))
            from code_generation import materialize
            commits={info['source_commit'] for info in entries.values()}
            if len(commits)!=1:raise ValueError('mixed source commits')
            materialize(root,contents,commits.pop(),{n:info['mode'] for n,info in entries.items()},{n:info['type'] for n,info in entries.items()})
        fd = os.open(rules, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)  # Make the generation durable before clearing intent.
            pending.unlink()
            os.fsync(fd)
        finally: os.close(fd)
else:
    raise ValueError('unknown manifest operation')
PY
)
