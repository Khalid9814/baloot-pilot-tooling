#!/bin/bash
# cmdlink.sh — runs ON sknana (WSL). Pull-based command channel from khalidWorks (owner order 2026-11-05:
# «نربط سكنانا بخالد بحيث لو قطع ... يعالجه»). No new ports/sudo/keys: reuses link.sh's existing ssh key to kW.
# khalidWorks drops ~/work/codex-tasks/sknana-cmd/<id>.cmd (one line); this loop takes it, runs ONLY an allowlisted
# handler, and copies <id>.out back. Every 20 s.
export BALOOT_HOST=sknana
# No worker entry or child interpreter writes derived bytecode. Historical
# generation admission separately disables its cache reads before execution.
export PYTHONDONTWRITEBYTECODE=1
d=/home/khalid/work/codex-tasks
R=khalid@192.168.100.100
K=/home/khalid/.ssh/id_ed25519_khalidworks
SSH="timeout 180 ssh -i $K -p 2222 -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=3"
SCP="timeout 180 scp -q -i $K -P 2222 -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=3"
RC=/home/khalid/work/codex-tasks/sknana-cmd
log=$d/cmdlink.log
export PATH=/home/khalid/.npm-global/bin:/home/khalid/.local/bin:/home/khalid/.nvm/versions/node/v24.21.0/bin:$PATH:/mnt/c/Windows/System32/WindowsPowerShell/v1.0:/mnt/c/Windows/System32
mkdir -p $d/cmd-out
exec 9>$d/.cmdlink.lock; flock -n 9 || exit 0   # single instance

# Claude 2026-11-06: under systemd the WSLInterop binfmt is absent (Exec format error); run Windows binaries via /init
# with the newest interop socket. Owner: «المفترض ... يصير لك وصول له عن طريق خالد».
ps1() {
  local P=/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe
  [ -n "${WSL_INTEROP:-}" ] || export WSL_INTEROP=$(ls -t /run/WSL/*_interop 2>/dev/null | head -1)
  "$P" "$@" 2>/dev/null || /init "$P" "$@"
}
valid_task() { [[ "$1" =~ ^[a-z0-9][a-z0-9.-]{0,120}$ ]]; }

# One inventory drives both the transferred archive and content/type verification.
# Runtime state is deliberately outside this code inventory.
AP3_SYNC_PY=$(cat <<'PY'
import os, sys
sys.dont_write_bytecode = True
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
import fcntl, hashlib, io, json, stat, tarfile, tempfile, subprocess, importlib.util, pwd
from pathlib import Path

REQUIRED = ('baloot-autopilot3/prep.sh', 'codex-tasks/devtools/gate.py',
            'codex-tasks/devtools/gate_dart_refs.dart', 'codex-tasks/heavy.sh',
            'baloot-autopilot3/rules/standing-lessons.md',
            'baloot-autopilot3/rules/standing-lessons.index.json',
            'baloot-autopilot3/rules/lessons-core.json',
            'baloot-autopilot3/rules/lessons-routing.json')

def host_local(path):
    # Synchronization inodes belong to this host for their entire lifetime.
    # Reviewer job state is runtime too, even when it lives outside baloot-state.
    return (any(p.endswith((".lock", ".rlock", ".mutex", ".tmp")) or ".lock." in p or p.startswith(('.gate.lock','.lesson-','.standing-lessons.')) or ".tmp." in p for p in path.parts)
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

# Normal sync has no CI provisioning environment. Bind the real
# invoking account, never a caller-selected decoy home/config. In a
# nested wrapper retain its bindings; the wrapper authenticates them
# against its read-only /run context before running any bundle code.
context=Path('/run/pilot-test-isolation.json')
if context.exists():
    home=Path(json.loads(context.read_text())['host']['path'])
else:
    home=Path(pwd.getpwuid(os.getuid()).pw_dir).resolve(strict=True)
    if home == Path('/') or Path.home().resolve(strict=True) != home:
        raise ValueError('production sync HOME must be the invoking account home')
config=home/'.config'
if config.is_symlink() or not config.is_dir():
    raise ValueError('production sync requires physical invoking home .config')
cli=Path.home()/'.npm-global/lib/node_modules/@openai/codex'
os.environ.update(PILOT_CODEX_INSTALL=str(cli.resolve(strict=True)),
                  PILOT_TEST_HOST_HOME=str(home),PILOT_TEST_HOST_CONFIG=str(config))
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
    for info in entries.values():info.update(source_commit=commit,bundle_schema=1)
    if not all(p in entries for p in REQUIRED):
        raise ValueError('incomplete manifest: missing required runtime member')
    from code_generation import validate_bundle
    validate_bundle(contents, {n:r['mode'] for n,r in entries.items()}, {n:r['type'] for n,r in entries.items()})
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
    if not isinstance(previous, dict) or not all(valid_name(p) for p in previous):
        raise ValueError('invalid previous managed inventory')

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
        if not isinstance(entries, dict) or not all(p in entries for p in REQUIRED) or set(names) != set(entries)|{'manifest.json'}:
            raise ValueError('empty or incomplete manifest')
        contents = {}
        for name, info in entries.items():
            if not valid_name(name) or info['type'] not in ('file','symlink') or type(info['mode']) is not int:
                raise ValueError('unsafe manifest member')
            if info.get('bundle_schema')!=1:raise ValueError('incompatible tooling bundle schema')
            data = archive.extractfile(name).read()
            if hashlib.sha256(data).hexdigest() != info['sha256']:
                raise ValueError('manifest hash mismatch: '+name)
            contents[name] = data
        # Validate the complete captured bundle BEFORE mutating any host code,
        # managed journal, or active pointer. A partial install retains the old bundle.
        with tempfile.TemporaryDirectory(prefix='ap3-incoming-') as check:
            check=Path(check)
            for name,data in contents.items():
                if entries[name]['type']!='file':
                    if name.startswith('codex-tasks/devtools/'):raise ValueError('symlinked tooling dependency')
                    continue
                path=check/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
            # Run the shared landing check inside the existing kernel boundary,
            # including the checker imports. Bootstrap needs no installed helper.
            command=['bash',str(check/'baloot-autopilot3/sup/test-isolated.sh'),'python3','-B',
                     str(check/'baloot-autopilot3/sup/test-network-filter.py'),'python3','-B','-c',
                     'import sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]+"/baloot-autopilot3/sup");from code_generation import check_bundle;check_bundle(Path(sys.argv[1]))',str(check)]
            env=dict(os.environ,PILOT_TREE=str(check/'baloot-autopilot3'),PILOT_TEST_TOOLS_ROOT=str(check/'codex-tasks'))
            for key in ('GIT_DIR','GIT_WORK_TREE','PYTHONPATH','PYTHONHOME','PILOT_TEST_ROOT','PILOT_TEST_LOG_DIR'):
                env.pop(key,None)
            subprocess.run(command,env=env,check=True,timeout=120)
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

# Every SSH state operation has the same attested namespace as a service.
ap3_command() { python3 -B -c 'import shlex,sys;print(shlex.join(sys.argv[1:]))' "$@"; }
ap3_remote() {
  local command=$1 wrapped
  wrapped=$(ap3_command python3 -B "${d%/codex-tasks}/baloot-autopilot3/sup/sync_dispatch.py" "$command")
  $SSH "$R" "$wrapped"
}

ap3_sync_code() (
  set -euo pipefail
  local stage remote_cmd rc
  stage=$(mktemp -d "$d/.ap3-sync.XXXXXX") || exit 1
  trap 'rm -rf "$stage"' EXIT
  remote_cmd=$(ap3_command python3 -c "$AP3_SYNC_PY" pack "${d%/codex-tasks}")
  ap3_remote "$remote_cmd" > "$stage/code.tar" || { rc=$?; echo "remote code pack/transport failed rc=$rc" >&2; exit "$rc"; }
  python3 -B -c "$AP3_SYNC_PY" install "${d%/codex-tasks}" "$stage/code.tar"
)

# Capacity is observation, never shared governor authority or a sync gate.
AP3_CAPACITY_PY=$(cat <<'PY'
import json, os, sys, tempfile, time
from pathlib import Path
mode, directory, host = sys.argv[1:]
root = Path(directory)
if host not in ('khalidWorks', 'sknana'):
    raise ValueError('unknown capacity host')
if mode == 'read':
    def read(name):
        try: return (root/name).read_text()
        except FileNotFoundError: return None
    print(json.dumps(dict(host=host, observed_ns=time.time_ns(),
                          load=read('load-level'), governor=read('watchdog/gov.json'))))
elif mode == 'write':
    value = json.load(sys.stdin)
    if (not isinstance(value, dict) or value.get('host') != host or
            type(value.get('observed_ns')) is not int or
            any(value.get(key) is not None and not isinstance(value[key], str) for key in ('load','governor'))):
        raise ValueError('invalid capacity observation')
    dest = root/'host-capacity'
    if dest.is_symlink(): raise ValueError('symlink capacity destination')
    dest.mkdir(exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix='.capacity-', dir=dest)
    try:
        with os.fdopen(fd, 'w') as output:
            json.dump(value, output); output.flush(); os.fsync(output.fileno())
        os.replace(temp, dest/(host+'.json'))
    finally:
        if os.path.lexists(temp): os.unlink(temp)
else:
    raise ValueError('unknown capacity observation mode')
PY
)
ap3_sync_capacity() (
  set -euo pipefail
  local state=${d%/codex-tasks}/baloot-autopilot3/baloot-state remote_cmd
  remote_cmd=$(ap3_command python3 -c "$AP3_CAPACITY_PY" read "$state" khalidWorks)
  ap3_remote "$remote_cmd" | python3 -B -c "$AP3_CAPACITY_PY" write "$state" khalidWorks
  remote_cmd=$(ap3_command python3 -c "$AP3_CAPACITY_PY" write "$state" sknana)
  python3 -B -c "$AP3_CAPACITY_PY" read "$state" sknana | ap3_remote "$remote_cmd"
)

ap3_state_sync() (
  set -euo pipefail
  local state=${d%/codex-tasks}/baloot-autopilot3/baloot-state helper=${d%/codex-tasks}/baloot-autopilot3/sup/state_generation.py
  local stage remote_cmd
  stage=$(mktemp -d "$d/.state-sync.XXXXXX") || exit 1
  trap 'rm -rf "$stage"' EXIT
  python3 -B "$helper" baseline "$state" "$stage/baseline.json" sknana || { echo "state baseline failed rc=$?" >&2; exit 1; }
  remote_cmd=$(ap3_command python3 "$helper" snapshot "$state" khalidWorks)
  ap3_remote "$remote_cmd" > "$stage/incoming.json" || { echo "remote state snapshot failed rc=$?" >&2; exit 1; }
  python3 -B "$helper" exchange "$state" sknana < "$stage/incoming.json" > "$stage/exchange.json" || { echo "state reconciliation failed rc=$?" >&2; exit 1; }
  python3 -B -c 'import json,sys;print(json.dumps(json.load(open(sys.argv[1]))["pull"]))' "$stage/exchange.json" | python3 -B "$helper" install "$state" "$stage/baseline.json" > "$stage/installed.json" || { echo "local state install failed rc=$?" >&2; exit 1; }
  remote_cmd=$(ap3_command python3 "$helper" receive "$state")
  python3 -B - "$stage/exchange.json" "$stage/incoming.json" <<'STATE_PUSH' | ap3_remote "$remote_cmd" > "$stage/remote-installed.json" || { echo "remote state receive failed rc=$?" >&2; exit 1; }
import json,sys
print(json.dumps(dict(incoming=json.load(open(sys.argv[1]))['push'],baseline=json.load(open(sys.argv[2])))))
STATE_PUSH
  python3 -B "${helper%/*}/sync_result.py" record-peer "$state" "$stage/remote-installed.json" || { echo 'remote state acknowledgement failed' >&2; exit 1; }
)

# Capture phase stderr across subshells so every failed attempt has a durable
# diagnostic, including a silent SSH timeout or a failure publishing the receipt.
ap3_sync_step() {
  local phase=$1 err rc detail
  shift
  err=$(mktemp "$d/.sync-error.XXXXXX") || { AP3_SYNC_REASON="$phase: cannot create diagnostic file"; return 1; }
  if "$@" 2>"$err"; then
    cat "$err" >&2; rm -f "$err"; return 0
  else rc=$?; fi
  cat "$err" >&2
  detail=$(tail -c 3000 "$err")
  rm -f "$err"
  AP3_SYNC_REASON="$phase failed (rc=$rc): ${detail:-command returned no diagnostic}"
  printf 'SYNC-ERROR: %s\n' "$AP3_SYNC_REASON" >&2
  return "$rc"
}

ap3_sync_result() {
  local requested_status=$1 status=$1 requested_pr=${2:-} state=${d%/codex-tasks}/baloot-autopilot3/baloot-state generation helper result rc reason=${AP3_SYNC_REASON:-}
  helper=${d%/codex-tasks}/baloot-autopilot3/sup/sync_result.py
  [ -f "$helper" ] || { echo "sync receipt helper missing: $helper" >&2; return 1; }
  generation=$(python3 -B -c 'import sys;from pathlib import Path;root=Path(sys.argv[1]);sys.path.insert(0,str(root/"baloot-autopilot3/sup"));from code_generation import pinned;print(pinned(root).name)' "${d%/codex-tasks}" 2>/dev/null) || {
    generation=unknown
    if [ "$status" = ok ]; then status=failed; reason='code generation integrity verification failed'; fi
  }
  if [ -n "${3:-}" ]; then result=$(python3 -B "$helper" publish "$state" "$status" "$generation" "$reason" "$requested_pr" "$3" "$4" "$5") || return 1
  elif [ -n "$requested_pr" ]; then result=$(python3 -B "$helper" publish "$state" "$status" "$generation" "$reason" "$requested_pr") || return 1
  else result=$(python3 -B "$helper" publish "$state" "$status" "$generation" "$reason") || return 1; fi
  rc=0
  printf '%s\n' "$result" | ap3_remote "python3 -c 'import json,sys;from pathlib import Path;sys.path.insert(0,\"${d%/codex-tasks}/baloot-autopilot3/sup\");from pr_lifecycle import save;save(Path(\"$state/sync-result.json\"),json.load(sys.stdin))'" || rc=$?
  # A failed transport still leaves the local failure receipt visible to the
  # supervisor in command output. Never print an undelivered success receipt.
  if [ "$rc" = 0 ] || [ "$status" != ok ]; then printf 'SYNC-RESULT: %s\n' "$result"; fi
  if [ "$rc" = 0 ] && [ "$status" = ok ]; then
    if python3 -B -c 'import json,sys;sys.exit(0 if json.load(sys.stdin)["status"]=="ok" else 1)' <<< "$result"; then
      echo 'SYNC-VERIFY OK'
    else echo 'SYNC-DEFERRED: transport complete; authority remains unresolved'; fi
  fi
  [ "$requested_status" != ok ] || [ "$status" = ok ] || return 1
  return "$rc"
}

# Exact release is central-to-worker authority, including absence. It must not
# push divergent worker evidence back to central through the periodic exchange.
ap3_exact_state() {
  local pr=$1 revision=$2 generation=$3 manifest=$4 remote_cmd
  local state=${d%/codex-tasks}/baloot-autopilot3/baloot-state helper=${d%/codex-tasks}/baloot-autopilot3/sup/sync_result.py
  remote_cmd=$(ap3_command python3 "$helper" export-exact "$state" "$pr" "$revision" "$generation")
  ap3_remote "$remote_cmd" > "$manifest" || return 1
  BALOOT_HOST=sknana python3 -B "$helper" install-exact "$state" "$manifest" "$pr" "$revision" "$generation"
}

ap3_release_sync() (
  local pr=$1 revision=$2 generation=$3 stage
  AP3_SYNC_REASON=
  stage=$(mktemp -d "$d/.release-sync.XXXXXX") || return 1
  trap 'rm -rf "$stage"' EXIT
  if ap3_sync_step 'state directory' mkdir -p "${d%/codex-tasks}/baloot-autopilot3/baloot-state" &&
     ap3_sync_step 'code transfer/install' ap3_sync_code &&
     ap3_sync_step 'exact authority install' ap3_exact_state "$pr" "$revision" "$generation" "$stage/authority.json" &&
     ap3_sync_step 'exact sync receipt publication' ap3_sync_result ok "$pr" "$revision" "$generation" "$stage/authority.json"; then
    echo 'ap3-sync done'
  else
    ap3_sync_result failed "$pr" || true
    echo "SYNC-MISMATCH: $AP3_SYNC_REASON"
    return 1
  fi
)

ap3_state_decisions() {
  ap3_sync_step 'state exchange' ap3_state_sync || return 1
  ap3_sync_step 'decision inventory' env KW_SSH="$SSH $R" BALOOT_HOST=sknana bash "${d%/codex-tasks}/baloot-autopilot3/sup/decision-sync.sh"
}

ap3_sync() {
  local A3=${d%/codex-tasks}/baloot-autopilot3 _hd
  AP3_SYNC_REASON=
  ap3_sync_step 'state directory' mkdir -p "$A3/baloot-state" || return 1
  ap3_sync_step 'code transfer/install' ap3_sync_code || return 1
  ap3_state_decisions || return 1
  _hd=$(bash "$A3/sup/host-deps.sh" 2>/dev/null) || _hd=
  if [ -n "$_hd" ]; then
    ap3_sync_step 'host dependency observation' ap3_remote "cat > $A3/baloot-state/host-deps-sknana.txt.tmp && mv $A3/baloot-state/host-deps-sknana.txt.tmp $A3/baloot-state/host-deps-sknana.txt" <<< "$_hd" || return 1
  fi
  ap3_sync_capacity || echo 'WARN: host capacity observation unavailable' >&2
  echo 'STATE-TRANSPORT complete'
  echo 'ap3-sync done'
}

worker_runtime() { # Exact environment prep.sh will construct from BALOOT_BIN_DIR.
  local worker_bin=${BALOOT_BIN_DIR:-/home/khalid/.npm-global/bin:/home/khalid/.local/bin}
  local tool resolved
  for tool in node npm codex gh; do
    resolved=$(command -v "$tool") || { echo "worker runtime missing: $tool" >&2; return 1; }
    worker_bin="$worker_bin:$(dirname "$resolved")"
  done
  WORKER_BIN=$worker_bin
  export BALOOT_BIN_DIR="$WORKER_BIN"
  # The same resolver drives prep PG18 paths and continuing host observations.
  [ ! -f "${d%/codex-tasks}/baloot-autopilot3/sup/host_prerequisites.py" ] || python3 -B "${d%/codex-tasks}/baloot-autopilot3/sup/host_prerequisites.py" --json > "$d/worker-prerequisites.json"
  env PATH="$WORKER_BIN:/usr/local/bin:/usr/bin:/bin" timeout 30 bash -c 'set -e; node --version; npm --version; codex --version; gh --version' >/dev/null
}


run_handler() {  # $1 = full command line
  set -- $1
  case "$1" in
    status)
      date -u +%FT%TZ; cat /proc/loadavg; free -g | sed -n 2p
      echo "--- codex tasks (pid etimes task)"
      ps -eo pid=,etimes=,args= | awk '$3 ~ /codex$/ && $4=="exec"' | while read -r pid et rest; do
        t=$(printf '%s' "$rest" | grep -oE "$d/[a-z0-9.-]+-last\.md" | head -1); echo "$pid $et ${t##*/}"; done
      echo "--- gates"; ps -eo pid=,etimes=,args= | grep -F 'devtools/gate.py' | grep -v grep | cut -c1-160
      echo "--- link.sh"; ps -eo pid=,etimes=,args= | grep -F 'link.sh' | grep -v grep | cut -c1-120
      echo "--- windows memory GB free"; ps1 -NoProfile -Command "[math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory/1MB,1)" 2>/dev/null
      ;;
    tail)
      valid_task "$2" || { echo "bad task name"; return; }
      tail -c 4000 "$d/$2-run.log" 2>&1; echo; ls -l --time-style=+%FT%T "$d/$2-run.log" 2>&1
      ;;
    kill-task)
      valid_task "$2" || { echo "bad task name"; return; }
      # exact match on the task's own -last.md output path; explicit PIDs only (never pkill -f)
      pids=$(ps -eo pid=,args= | awk -v p="$d/$2-last.md" 'index($0, p) && $2 ~ /codex$/ {print $1}')
      [ -n "$pids" ] || { echo "no running codex for $2"; return; }
      for p in $pids; do kids=$(ps -eo pid=,ppid= | awk -v pp=$p '$2==pp{print $1}'); echo "kill $p $kids"; kill $p $kids 2>&1; done
      ;;
    win-procs)
      ps1 -NoProfile -Command "Get-CimInstance Win32_Process | ? { \$_.CommandLine -match 'desktop-commander|DesktopCommander|desktopcommander' } | Select-Object ProcessId,Name,CommandLine | Format-List" 2>&1 | tr -d '\r' | head -60
      ;;
    ping) echo pong ;;
    push-out)
      # Claude 2026-11-07: copy a finished task's own output dir (<task>/) and <task>-libadmit.md to khalidWorks (Windows-side wsl calls time out)
      valid_task "$2" || { echo "bad task name"; return; }
      [ -d "$d/$2" ] || { echo "no output dir $2"; return; }
      ( cd "$d" && tar czf - "$2" $( [ -f "$2-libadmit.md" ] && echo "$2-libadmit.md" ) ) | $SSH $R "cd $d && tar xzf - && echo pushed-out $2" ;;
    dc-diag)
      # read-only: Desktop Commander Remote files only (never Downloads/Desktop); newest logs tailed
      for b in /mnt/c/Users/Ghala/AppData/Local/DesktopCommander /mnt/c/Users/Ghala/.desktop-commander /mnt/c/Users/Ghala/.claude-server-commander /mnt/c/Users/Ghala/AppData/Roaming/DesktopCommander; do
        [ -d "$b" ] || continue; echo "=== $b"
        find "$b" -maxdepth 4 -type f -not -path "*/node_modules/*" -printf "%TY-%Tm-%TdT%TH:%TM %s %p\n" 2>/dev/null | sort -r | head -25
        for f in $(find "$b" -maxdepth 4 -type f \( -name "*.log" -o -name "*.txt" -o -name "*.jsonl" -o -name "*.json" \) -not -path "*/node_modules/*" -mmin -60 -printf "%T@ %p\n" 2>/dev/null | sort -rn | head -4 | cut -d" " -f2-); do
          echo "--- tail $f"; tr -d "\r" < "$f" | tail -25 | cut -c1-300 | grep -viE "token|secret|password|key=|authorization"
        done
      done
      echo "=== DesktopCommander-Remote.cmd (secrets redacted)"; tr -d "\r" < /mnt/c/Users/Ghala/AppData/Local/DesktopCommander/Remote/DesktopCommander-Remote.cmd 2>&1 | sed -E "s/((token|key|secret|password|auth)[^=: ]*[=: ]+)[^ \"]+/\1<redacted>/Ig" | head -80 | cut -c1-240
      echo "=== dc-launch.log tail 60"; tr -d "\r" < /mnt/c/Users/Public/dc-launch.log 2>/dev/null | tail -60 | cut -c1-240 | sed -E "s/((token|key|secret|password|auth)[^=: ]*[=: ]+)[^ \"]+/\1<redacted>/Ig" ;;
    ap3-sync)
      if [ -n "${2:-}" ]; then
        [[ "$2" =~ ^[1-9][0-9]*$ && "${3:-}" =~ ^[0-9a-f]{64}$ && "${4:-}" =~ ^[0-9a-f]{64}$ ]] || {
          AP3_SYNC_REASON='invalid exact sync request: expected positive PR and SHA256 revision/generation'
          ap3_sync_result failed || true
          echo "SYNC-MISMATCH: $AP3_SYNC_REASON"; return 1;
        }
        ap3_release_sync "$2" "$3" "$4"; return $?
      fi
      if ap3_sync; then
        if ap3_sync_step 'sync receipt publication' ap3_sync_result ok "${2:-}"; then return 0; fi
        ap3_sync_result failed "${2:-}" || true
        echo "SYNC-MISMATCH: $AP3_SYNC_REASON"; return 1
      else
        ap3_sync_result failed "${2:-}" || true
        echo "SYNC-MISMATCH: $AP3_SYNC_REASON"
        echo 'ap3-sync done (failed)'; return 1
      fi ;;
    ap3-enable)
      # worker slots only (never main/merge/autoreview: one merge brain on khalidWorks); arg = number of prep slots (1-4)
      [[ "$2" =~ ^[1-4]$ ]] || { echo "usage: ap3-enable <1-4>"; return; }
      worker_runtime || return 1
      A3=/home/khalid/work/baloot-autopilot3; U=$HOME/.config/systemd/user; mkdir -p "$U"
      cp -f "$A3/units/baloot-autopilot-prep@.service" "$A3/units/baloot-governor.service" "$A3/units/baloot-governor.timer" "$U/"
      for i in $(seq 1 "$2"); do sed "s/prep1/prep$i/g; s/@1/@$i/g" "$A3/units/baloot-autopilot-prep1.timer" > "$U/baloot-autopilot-prep$i.timer"; done
      mkdir -p "$U/baloot-autopilot-prep@.service.d"
      printf '[Service]\nExecStart=\nExecStart=/usr/bin/python3 -B /home/khalid/work/baloot-autopilot3/sup/code_generation.py /home/khalid/work prep.sh %%i\nEnvironment=BALOOT2_SHADOW=0\nEnvironment=BALOOT_HOST=sknana\nEnvironment=BALOOT_BIN_DIR=%s\nEnvironment=PATH=%s:/usr/local/bin:/usr/bin:/bin\n' "$WORKER_BIN" "$WORKER_BIN" > "$U/baloot-autopilot-prep@.service.d/live.conf"
      mkdir -p "$U/baloot-governor.service.d"
      printf '[Service]\nExecStart=\nExecStart=/usr/bin/python3 -B /home/khalid/work/baloot-autopilot3/sup/code_generation.py /home/khalid/work governor.py\nEnvironment=BALOOT_HOST=sknana\n' > "$U/baloot-governor.service.d/landed.conf"
      systemctl --user daemon-reload
      systemctl --user enable --now baloot-governor.timer $(for i in $(seq 1 "$2"); do echo baloot-autopilot-prep$i.timer; done) 2>&1 | tail -2
      systemctl --user list-timers --no-legend 'baloot-*' | awk '{print $NF}' ;;
    ap3-disable)
      systemctl --user disable --now $(systemctl --user list-unit-files --no-legend 'baloot-*' | awk '/timer/{print $1}') 2>&1 | tail -2
      systemctl --user stop 'baloot-autopilot-prep@*.service' 2>&1 | tail -1; pkill -f '/home/khalid/work/codex-tasks/devtools/gate.py /home/khalid/work/baloot-autopilot3/baloot-runs/' ; echo disabled+stopped ;;
    ap3-stop)
      # stop ONE sknana worker slot run (systemd stops its whole cgroup; the timer stays enabled)
      [[ "$2" =~ ^[1-9]$ ]] || { echo "usage: ap3-stop <slot>"; return; }
      systemctl --user stop "baloot-autopilot-prep@$2.service" 2>&1 | tail -1; echo "stopped prep@$2" ;;
    ap3-run)
      # read-only: newest run dir of a sknana worker slot; tails its small logs (npm/pg/clone/conflict)
      [[ "$2" =~ ^[1-9]$ ]] || { echo "usage: ap3-run <slot>"; return; }
      r=$(ls -td /home/khalid/work/baloot-autopilot3/baloot-runs/prep$2.* 2>/dev/null | head -1); [ -n "$r" ] || { echo "no run dir"; return; }
      echo "RUN $r"; for f in clone.log npm-ci.log pg-init.log pg-migrate.log conflict.out.log; do [ -f "$r/$f" ] && { echo "== $f"; tail -n 15 "$r/$f" | cut -c1-240; }; done
      echo "== env"; command -v node npm gh codex git 2>&1 | head -5 ;;
    ap3-log) tail -n "${2:-40}" /home/khalid/work/baloot-autopilot3/baloot-log.txt 2>&1 | cut -c1-240 ;;
    push-ap2) bash "$d/claude-push-ap2.sh" 2>&1 | tail -3 ;;
    push-ap3) ( cd "$d/wt-port" && tar czf - --exclude=node_modules --exclude=__pycache__ --exclude=.git baloot-autopilot3 ) | $SSH $R "mkdir -p $d/review-ap2 && cat > $d/review-ap2/ap3.tgz && sha256sum $d/review-ap2/ap3.tgz" ;;   # Claude 2026-11-07: whole-Aqar-copy package
    sync-task)
      # Claude 2026-11-06 (owner «اخطائك متكرره»: 3 sknana tasks today lacked their input files): copy every
      # /home/khalid/work/codex-tasks/<relpath> named in the task file (and in the files it names, one level) from
      # khalidWorks, md5-verified; only regular paths inside codex-tasks; never '..'; reports MISSING ones.
      valid_task "$2" || { echo "bad task name"; return; }
      # Claude 2026-11-07: always refresh the task file from khalidWorks, md5-verified (an edited task was never re-copied).
      tf="$d/$2.md"; twant=$($SSH $R "md5sum $d/$2.md" | cut -d' ' -f1)
      [ -n "$twant" ] && $SCP "$R:$d/$2.md" "$tf.new" && [ "$(md5sum < "$tf.new" | cut -d' ' -f1)" = "$twant" ] && mv "$tf.new" "$tf" || { rm -f "$tf.new"; echo "task file missing or md5 mismatch: $2"; return; }
      echo "task-file $2 md5=$twant"
      refs=$(grep -oE "/home/khalid/work/codex-tasks/[A-Za-z0-9._/-]+" "$tf" | sed 's#^/home/khalid/work/codex-tasks/##; s#[.,;:)]*$##' | grep -v '\.\.' | sort -u)
      n=0; miss=0
      for r in $refs; do
        case "$r" in *-result.md|*-last.md|*-run.log|*-libadmit.md|*.patch|*/|wt-*) continue;; esac   # deliverables, not inputs
        case "$r" in "$2"/*) continue;; esac   # Claude 2026-11-07: the task's own output directory (draft-security-scans-r1/...) is a deliverable
        $SSH $R "test -d $d/$r" 2>/dev/null && continue                                              # directories
        if $SSH $R "test -f $d/$r" 2>/dev/null; then
          mkdir -p "$d/$(dirname "$r")"; want=$($SSH $R "md5sum $d/$r" | cut -d' ' -f1)
          $SCP "$R:$d/$r" "$d/$r.new" && [ "$(md5sum < "$d/$r.new" | cut -d' ' -f1)" = "$want" ] && mv "$d/$r.new" "$d/$r" && n=$((n+1)) || { echo "MISMATCH $r"; rm -f "$d/$r.new"; miss=$((miss+1)); }
        elif [ -e "$d/$r" ]; then echo "LOCAL-ONLY $r (exists on sknana)"
        else echo "MISSING $r"; miss=$((miss+1)); fi
      done
      echo "sync-task $2: synced=$n missing_or_bad=$miss"
      ;;
    sync-dcwatch)
      # copy ONLY sknana-tools/dc-watch.ps1 from khalidWorks to C:\Users\Public (backup kept)
      t=/mnt/c/Users/Public/dc-watch.ps1; cp "$t" "$t.bak-$(date -u +%H%M%S)" 2>/dev/null
      $SCP "$R:$d/sknana-tools/dc-watch.ps1" "$t.new" && mv "$t.new" "$t" && sha256sum "$t"
      ;;
    dc-out)
      echo "--- dc-launch.log"; tr -d '\r' < /mnt/c/Users/Public/dc-launch.log 2>/dev/null | tail -20
      date -u +%FT%TZ; ls -l --time-style=+%FT%T /mnt/c/Users/Public/restart-dc.* /mnt/c/Users/Public/dc-watch.ps1 2>&1
      echo "--- restart-dc.out"; tr -d '\r' < /mnt/c/Users/Public/restart-dc.out 2>&1 | head -40
      ;;
    restart-dc)
      # Claude 2026-11-06: interop from this systemd context is unreliable (vsock accept4 110), so only write a flag file;
      # the Windows scheduled task BalootDCWatch (C:\Users\Public\dc-watch.ps1, every minute) restarts Desktop Commander.
      f=/mnt/c/Users/Public/restart-dc.flag; o=/mnt/c/Users/Public/restart-dc.out
      before=$(stat -c %Y "$o" 2>/dev/null || echo 0); date -u +%FT%TZ > "$f" && echo "flag written $(date -u +%T)"
      # wait for the watcher's final 'end' (or ERROR) line, not just the first write (19:21Z run returned after 'start' only)
      for i in $(seq 1 50); do sleep 3; now=$(stat -c %Y "$o" 2>/dev/null || echo 0); [ "$now" -gt "$before" ] && grep -qE ' (end|ERROR)' "$o" 2>/dev/null && break; done
      [ "$now" -gt "$before" ] && tr -d '\r' < "$o" || echo "NO RESULT after 120s (is BalootDCWatch running? flag present: $([ -e "$f" ] && echo yes || echo no))"
      ;;
    sync-doc)
      case "$2" in BRIEF-CORE.md|claude-review-common.md|SUPERVISOR_RULES.md|SUPERVISOR_ROLE.md) ;; *) echo "REFUSED: doc not allowlisted"; return;; esac
      cp "$d/$2" "$d/$2.bak-$(date -u +%H%M%S)" 2>/dev/null
      $SCP "$R:$d/$2" "$d/$2.new" && mv "$d/$2.new" "$d/$2" && sha256sum "$d/$2"
      ;;
    heavy-log)
      [[ "$2" =~ ^job-[0-9T]+-[0-9]+-[0-9]+$ ]] || { echo "bad job id"; return; }
      tail -c 5000 "/tmp/baloot-heavy-jobs/$2/output.log" 2>&1; echo; cat "/tmp/baloot-heavy-jobs/$2/receipt.json" 2>&1 | head -c 1500
      ;;
    queue) echo "--- sknana local feeder.queue"; cat "$d/feeder.queue" 2>/dev/null ;;
    dequeue)
      valid_task "$2" || { echo "bad task name"; return; }
      q="$d/feeder.queue"; [ -f "$q" ] || { echo "no local queue"; return; }
      if grep -qx "$2" "$q"; then grep -vx "$2" "$q" > "$q.tmp"; mv "$q.tmp" "$q"; echo "dequeued $2"; else echo "$2 not queued"; fi
      cat "$q"
      ;;
    install-relay-failover)
      # owner 2026-11-05 «نعم»: route sknana task traffic via khalidWorks relay (127.0.0.1:3128 there) over an ssh -L tunnel.
      u=$HOME/.config/systemd/user; mkdir -p $u
      printf '%s\n' '[Unit]' 'Description=Baloot tunnel to khalidWorks relay (127.0.0.1:3128)' '[Service]' \
        "ExecStart=/usr/bin/ssh -N -i $K -p 2222 -o BatchMode=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -L 127.0.0.1:3128:127.0.0.1:3128 $R" \
        'Restart=always' 'RestartSec=10' '[Install]' 'WantedBy=default.target' > $u/baloot-relay-tunnel.service
      systemctl --user daemon-reload && systemctl --user enable --now baloot-relay-tunnel.service 2>&1
      sleep 4; echo "tunnel: $(systemctl --user is-active baloot-relay-tunnel.service)"
      echo "via relay: $(timeout 10 curl -sS -o /dev/null -w '%{http_code}' -x http://127.0.0.1:3128 https://api.github.com 2>&1)"
      c=/home/khalid/.local/bin/codex
      if ! grep -q 'baloot-relay-wrapper v2' "$c" 2>/dev/null; then
        grep -q 'baloot-relay-wrapper' "$c" 2>/dev/null || { [ -e "$c.real" ] || mv "$c" "$c.real"; }
        printf '%s\n' '#!/bin/bash' '# baloot-relay-wrapper v2 (exec -a keeps argv0=codex so heartbeat/seat counting still sees codex): use the khalidWorks relay when the tunnel answers (sknana direct internet is flaky)' \
          'if timeout 4 curl -s -o /dev/null -x http://127.0.0.1:3128 https://api.github.com; then' \
          '  export HTTPS_PROXY=http://127.0.0.1:3128 HTTP_PROXY=http://127.0.0.1:3128 https_proxy=http://127.0.0.1:3128 http_proxy=http://127.0.0.1:3128' \
          '  export NO_PROXY=localhost,127.0.0.1,192.168.100.100 no_proxy=localhost,127.0.0.1,192.168.100.100' \
          'fi' 'exec -a "$0" "$0.real" "$@"' > "$c" && chmod +x "$c"
      fi
      echo "wrapper: $(head -2 $c | tail -1)"; ls -l $c $c.real
      ;;
    sync-devtools)
      # Coupled gate APIs are published only as one validated generation.
      ap3_sync_code
      ;;
    *) echo "REFUSED: not in allowlist (status | tail <task> | kill-task <task> | win-procs | restart-dc | sync-task <task> | ping | sync-devtools <file> | install-relay-failover | queue | dequeue <task> | heavy-log <job-id> | sync-doc <file>)";;
  esac
}

self_update() {
  remote=$($SSH $R "sha256sum $d/sknana-tools/cmdlink.sh" 2>/dev/null | cut -d' ' -f1)
  [ -n "$remote" ] && [ "$remote" != "$(sha256sum "$0" | cut -d' ' -f1)" ] || return 0
  $SCP "$R:$d/sknana-tools/cmdlink.sh" "$0.new" && bash -n "$0.new" && mv "$0.new" "$0" && echo "$(date -u +%FT%TZ) self-updated to $remote" >> $log && exec 9>&- && exec /bin/bash "$0"
}
while :; do
  self_update
  ids=$($SSH $R "mkdir -p $RC; cd $RC && find . -maxdepth 1 -name '*.taking' -mmin +10 -exec sh -c 'mv \"\$1\" \"\${1%.taking}.cmd\"' _ {} \\; ; for f in *.cmd; do [ -e \"\$f\" ] || continue; id=\${f%.cmd}; mv \"\$f\" \"\$id.taking\" && echo \$id; done" 2>>$log)
  for id in $ids; do
    [[ "$id" =~ ^[A-Za-z0-9._-]+$ ]] || continue
    line=$($SSH $R "cat $RC/$id.taking" 2>>$log | head -1)
    echo "$(date -u +%FT%TZ) $id: $line" >> $log
    { echo "# sknana cmdlink $id: $line"; run_handler "$line"; } > "$d/cmd-out/$id.out" 2>&1
    # Consumers must never observe a partially uploaded sync result. Publish
    # the complete output with a same-directory rename before acknowledging it.
    $SCP "$d/cmd-out/$id.out" "$R:$RC/.$id.out.tmp" 2>>$log && $SSH $R "mv $RC/.$id.out.tmp $RC/$id.out && rm -f $RC/$id.taking" 2>>$log
  done
  # Claude 2026-11-07: ship the sknana worker-slot log to the one pilot on khalidWorks every ~60 s
  # Claude 2026-11-07: one pilot on two hosts — keep sknana's code (every ~5 min) and supervisor state (every ~60 s:
  # guidance/evidence/fixcount/focus, khalidWorks is authoritative) in step with khalidWorks automatically.
  n_ap3=$(( ${n_ap3:-0} + 1 ))
  if [ -d /home/khalid/work/baloot-autopilot3 ] && [ $((n_ap3 % 15)) = 0 ]; then run_handler "ap3-sync" >> $log 2>&1; fi
  # Claude 2026-11-07 (root fix): state written uses the shared atomic revision protocol.
  if [ -d /home/khalid/work/baloot-autopilot3/baloot-state ] && [ $((n_ap3 % 3)) = 1 ]; then
    AP3_SYNC_REASON=
    if ap3_state_decisions && ap3_sync_step 'sync receipt publication' ap3_sync_result ok >> "$log" 2>&1; then :
    else ap3_sync_result failed >> "$log" 2>&1 || true; fi
    ap3_sync_capacity >> "$log" 2>&1 || echo "$(date -u +%FT%TZ) capacity observation unavailable" >> "$log"
  fi
  if [ $((n_ap3 % 3)) = 0 ] && [ -f /home/khalid/work/baloot-autopilot3/baloot-log.txt ]; then
    ap3_remote "runtime-put sknana-log.txt" < /home/khalid/work/baloot-autopilot3/baloot-log.txt 2>>$log; fi
  # deep review 2026-11-08: the live-claim list is shipped EVERY iteration and replaced atomically (a lagging or half-written list let
  # khalidWorks treat a live sknana claim as stale and hand the PR to a second slot)
  if [ -d /home/khalid/work/baloot-autopilot3/baloot-state ]; then
    if python3 -B /home/khalid/work/baloot-autopilot3/sup/worker-heartbeat.py > /tmp/sknana-working.json; then
      ap3_remote "runtime-put sknana-working.json" < /tmp/sknana-working.json 2>>$log
    fi
  fi
  sleep 20
done
