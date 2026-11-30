"""Launcher evidence seals actual syscalls, not prompt text or command mentions."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import hashlib
import codecs
import os
import warnings
import json
from pathlib import Path
import re
from pr_lifecycle import save
from isolation_policy import digest, visible
from isolation_strace import open_result
from isolation_audit_parts.shapes import load_json, loads_json, config as validate_config, receipt_shape, proxy_row


RECEIPT_BYTES = 512 * 1024
CONFIG_BYTES = 1024 * 1024
ACCESS_BYTES = 64 * 1024 * 1024
TRACE_BYTES = 16 * 1024 * 1024
EXECUTABLE_OBJECTS_BYTES = 256 * 1024
PROXY_BYTES = 256 * 1024
COMMANDS_BYTES = 8 * 1024
PRIVATE_DEPENDENCIES_DIRECTORY = 'private-dependencies'
from isolate_parts.scope_contract import ANSWER_LIMIT
ANSWER_REJECTED_BYTES = ANSWER_LIMIT  # packet_agreement.retain_rejected copies the answer unbounded; larger files become refusal entries.
ANSWER_SHA256_BYTES = 4 * 1024
BWRAP_STDERR_BYTES = 4 * 1024
OWNER_BYTES = 4 * 1024
PROBE_STDERR_BYTES = 4 * 1024
SHADOW_DONE_BYTES = 4 * 1024
SHADOW_STARTED_BYTES = 4 * 1024
# Rejected answers reuse the existing related cap. packet_agreement.retain_rejected
# copies the answer unbounded, so a larger answer becomes a refusal entry instead
# of an exception.
# Probe diagnostics reuse the existing 4 KiB stderr cap.
# Shadow incomplete messages are at most 8 * (200 chars) plus a short prefix;
# the fixed capped-trace message also fits the existing 4 KiB shadow cap.
ARTIFACT_LIMITS = {
    'receipt.json': RECEIPT_BYTES, 'config.json': CONFIG_BYTES,
    'access.json': ACCESS_BYTES, 'executable-objects.json': EXECUTABLE_OBJECTS_BYTES,
    'proxy.jsonl': PROXY_BYTES, 'commands.json': COMMANDS_BYTES,
    'answer.rejected': ANSWER_REJECTED_BYTES,
    'answer.rejected.md': ANSWER_REJECTED_BYTES,
    'answer.sha256': ANSWER_SHA256_BYTES,
    'bwrap.stderr': BWRAP_STDERR_BYTES, 'owner.json': OWNER_BYTES,
    'owner': OWNER_BYTES, 'probe.stderr': PROBE_STDERR_BYTES,
    'shadow.done': SHADOW_DONE_BYTES, 'shadow.started': SHADOW_STARTED_BYTES,
    'shadow.done.tmp': SHADOW_DONE_BYTES,
    'probe.failure': PROBE_STDERR_BYTES,
    'shadow-incomplete.txt': SHADOW_DONE_BYTES,
    'shadow-trace-capped.txt': SHADOW_DONE_BYTES,
    'analysis-request.json': 12 * 1024 * 1024,
    'analysis-response.json': 2 * 1024 * 1024,
    'analysis-answer.json': 2 * 1024 * 1024,
    'analysis-rejected.bin': 2 * 1024 * 1024,
    'analysis-rejection.json': 2 * 1024 * 1024,
    'isolation_audit.py': 256 * 1024,
    'launcher-extra.log': 64 * 1024 * 1024,
}


def artifact_limit(name):
    if name.startswith(('trace.', 'probe.trace')):
        return TRACE_BYTES
    try:
        return ARTIFACT_LIMITS[name]
    except KeyError:
        raise ValueError('unknown isolation artifact: ' + name)


def read_artifact(directory_fd, name, limit):
    if not isinstance(name, str) or not name or os.path.basename(name) != name or name in ('.', '..'):
        raise ValueError('invalid isolation artifact name')
    if type(limit) is not int or limit < 0:
        raise ValueError('invalid isolation artifact limit')
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(name, flags, dir_fd=directory_fd)
    try:
        info = os.fstat(fd)
        import stat
        if not stat.S_ISREG(info.st_mode):
            raise ValueError('isolation artifact is not a regular file')
        if info.st_size > limit:
            raise ValueError('isolation artifact exceeds byte limit')
        chunks = []
        remaining = limit + 1
        while remaining:
            chunk = os.read(fd, min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b''.join(chunks)
        if len(data) > limit:
            raise ValueError('isolation artifact exceeds byte limit')
        return data
    finally:
        os.close(fd)


def _read_path(path):
    path = Path(path)
    directory_fd = os.open(path.parent, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    try:
        return read_artifact(directory_fd, path.name, artifact_limit(path.name))
    finally:
        os.close(directory_fd)


class TaskFailed(ValueError):
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code if code > 0 else 128 - code


def sha(path):
    return hashlib.sha256(_read_path(path)).hexdigest()


def record_fields(line):
    # strace C strings are data, never syscall names, flags or diagnostics.
    return re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)


def process_coverage(paths):
    traced={p.suffix[1:] for p in paths}
    for path in paths:
        for raw in _read_path(path).decode().splitlines():
            line=record_fields(raw)
            call=re.match(r'^\d+\.\d+ (clone3?|fork|vfork)\(',line)
            if not call:continue
            if re.search(r'\bflags=[^)]*\bCLONE_UNTRACED\b',line):return False
            # Linux copy_process returns ERESTARTNOINTR before creating a child.
            # Admit only strace 6.8's exact result; check the restarted call normally.
            restart=re.search(r'\)\s+= (.*)$',line)
            if restart is not None and restart[1]=='? ERESTARTNOINTR (To be restarted)':continue
            result=re.search(r'\)\s+= (-?\d+)(.*)$',line)
            if result is None:return False
            if int(result[1])<=0:continue
            # --decode-pids=pidns prints the host PID explicitly when the
            # syscall returned an ID in a different namespace (strace 6.8).
            translated=re.search(r"(?:/\*\s*|<)([0-9]+) in strace's PID NS(?:\s*\*/|>)",result[2])
            child=translated[1] if translated else result[1]
            if child not in traced:return False
    return True


def trace_complete(path):
    data = _read_path(path).decode()
    lines = data.splitlines()
    checked = data
    # strace 6.8 can lose a thread's syscall identity during process exit.
    # Exempt only this exact final pair; earlier unfinished calls still refuse.
    if (len(lines) >= 2 and
            re.fullmatch(r'[0-9]+\.[0-9]+ \?\?\?\( <unfinished \.\.\.>', lines[-2]) and
            re.fullmatch(r'[0-9]+\.[0-9]+ \+\+\+ exited with 0 \+\+\+', lines[-1])):
        checked = '\n'.join(lines[:-2])
    fields=[record_fields(line) for line in checked.splitlines()]
    bad=any(re.match(r'^\s*strace:',line) or
            re.match(r'^\d+\.\d+ (?:\?\?\?|<\.\.\. \w+ resumed>)',line) or
            re.search(r'= \?\?\?(?: |$)|= \? <unavailable>$|<unfinished \.\.\.>$',line)
            for line in fields)
    return bool(data.endswith('\n') and lines and
                re.search(r'\+\+\+ (exited with \d+|killed by SIG[A-Z0-9]+.*?) \+\+\+$', lines[-1]) and not bad)


def bwrap_setup_records(paths):
    """Recognize only the initial bwrap's direct namespace child, before handoff.

    Some traces omit pivot_root. With mount tracing enabled, bwrap first
    pivots into its /tmp staging filesystem, builds /newroot, then pivots
    into the finished root and clones the command. Never propagate status to that
    command, or grant it to a later exec of bwrap inside the sandbox.
    """
    logs = {p.suffix[1:]: _read_path(p).decode().splitlines() for p in paths}
    if not logs or any(not lines or not re.match(r'^\d+\.\d+ ', lines[0]) for lines in logs.values()):
        return set()
    launcher = min(logs, key=lambda pid: float(logs[pid][0].split()[0]))
    if not re.fullmatch(r'\d+\.\d+ execve\("/(?:usr/)?bin/bwrap", .*\) = 0', logs[launcher][0]):
        return set()
    boundary = r'^\d+\.\d+ (clone3?|fork|vfork|execve|execveat|pivot_root|chroot)\('
    for raw in logs[launcher][1:]:
        line = record_fields(raw)
        if not re.match(boundary, line):
            continue
        # Fail closed on any other launcher topology or ambiguous PID format.
        child = re.fullmatch(r'\d+\.\d+ clone\(.*\) = ([1-9][0-9]*)', line)
        if not child or not all(re.search(r'\b' + flag + r'\b', line)
                                for flag in ('CLONE_NEWNS', 'CLONE_NEWUSER', 'CLONE_NEWPID')):
            return set()
        pid = child[1]
        records = set()
        entries = logs.get(pid, [])
        staging = False
        for index, entry in enumerate(entries):
            if re.match(boundary, record_fields(entry)):
                # Bubblewrap's staging pivot is not the command handoff. Admit
                # only its exact successful setup sequence, once, in this
                # namespace child. A final/failed/other pivot remains a boundary.
                sequence = [re.sub(r'\s+= 0$', ' = 0', re.sub(r'^\d+\.\d+ ', '', row))
                            for row in entries[max(0, index-4):index+2]]
                if not staging and sequence == [
                        'chdir("/tmp") = 0',
                        'mkdir("newroot", 0755) = 0',
                        'mount("newroot", "newroot", NULL, MS_MGC_VAL|MS_BIND|MS_REC|MS_SILENT, NULL) = 0',
                        'mkdir("oldroot", 0755) = 0',
                        'pivot_root("/tmp", "oldroot") = 0',
                        'chdir("/") = 0']:
                    staging = True
                else:
                    break
            records.add((pid, entry))
        return records
    return set()


def setup_target(path, line, config):
    """Only O_PATH mount handles at exact declared binds or bwrap's dev nodes."""
    if not path or not path.startswith('/newroot/'):
        return None
    # Strings cannot impersonate flags, and data opens get no setup exception.
    if not re.match(r'^\d+\.\d+ openat\(AT_FDCWD(?:<[^>\r\n]*>)?, "", '
                    r'O_RDONLY\|O_CLOEXEC\|O_PATH\) = [0-9]+<', record_fields(line)):
        return None
    target = path[len('/newroot'):]
    for mount in config['mounts']:
        if mount['kind'] in ('bind', 'ro-bind') and target == mount['target']:
            return target
        if mount['kind'] == 'dev' and target in {
                mount['target'] + '/' + name for name in ('null', 'zero', 'full', 'random', 'urandom', 'tty')}:
            return target
    return None


def _visible_path(path, config):
    policy_fields = {'skeleton_dirs', 'mounts', 'login'}
    if not policy_fields <= config.keys():
        # Partial synthetic audit inputs have no complete grant surface. Treat
        # them as invisible; production evidence carries all three fields.
        return False
    return visible(path, config)


def access_events(directory, config, mode):
    config=dict(config)
    policy_fields = {'skeleton_dirs', 'mounts', 'login'}
    validate_config(config, require_cwd=False,
                    require_policy=len(policy_fields & config.keys()) > 1)
    proof_path=Path(directory)/'executable-objects.json'
    if proof_path.exists():
        proof=load_json(proof_path, dict, 'invalid executable object evidence', _read_path)
        if proof.get('version')!=1 or not isinstance(proof.get('unchanged'),list):raise ValueError('invalid executable object evidence')
        if any(not isinstance(path, str) for path in proof['unchanged']):raise ValueError('invalid executable object unchanged paths')
        config['executable_objects_unchanged_paths']=set(proof['unchanged'])
    paths = sorted(Path(directory).glob('trace.*'))
    traced = {p.suffix[1:] for p in paths}
    complete = bool(paths) and all(trace_complete(p) for p in paths)
    # Every successful process/thread creation must have a complete child log.
    complete = complete and process_coverage(paths)
    start = 0.0 if mode == 'shadow' else None
    if start is None:
        for p in paths:
            for line in _read_path(p).decode().splitlines():
                # argv, failed attempts and paths merely containing the marker
                # are not the successful open of the mounted handoff object.
                if (re.match(r'^\d+\.\d+ (?:open|openat|openat2)\(',line) and
                        re.search(r'"/run/iso-agent-start"(?:,|\))',line) and
                        re.search(r' = [0-9]+</run/iso-agent-start>$',line)):
                    timestamp = float(line.split()[0])
                    start=timestamp if start is None else min(start,timestamp)
    if start is None:
        return [], False
    setup_records = bwrap_setup_records(paths) if mode in ('enforce', 'prove') else set()
    from executable_evidence import cwd_evidence
    needs_cwd = any(re.search(r'\bexecve\("(?!/)', line)
                    for path in paths for line in _read_path(path).decode().splitlines())
    if needs_cwd:
        validate_config(config, require_cwd=True, require_policy=False)
        cwd_at=cwd_evidence(paths,config.get('trace_initial_cwd',config.get('cwd')),config)
    else:
        cwd_at={}
    # Any successful filesystem mutation or write-open makes pre/post pathname
    # snapshots insufficient to prove relative executable identity in this run.
    mutations = _trace_mutations(paths)
    events = []
    for p in paths:
        for line in _read_path(p).decode().splitlines():
            if not re.match(r'^\d+\.\d+ ', line):
                continue
            call = re.match(r'^\d+\.\d+ (open|openat|openat2|connect|execve|execveat|kill|tkill|tgkill|pidfd_send_signal)\(', line)
            if not call:
                continue
            event = dict(pid=p.suffix[1:], time=line.split()[0], syscall=call[1], raw=line)
            if call[1] in ('execve','execveat'):
                result=re.search(r'\)\s+= (-?\d+)(?: .*)?$',line)
                executed=result is not None and int(result[1])==0
                attempted=re.search(r'"((?:[^"\\]|\\.)*)"',line)
                parent=re.match(r'^\d+\.\d+ execveat\((?:AT_FDCWD|\d+)<([^>]+)>,',line)
                path=None
                try:
                    with warnings.catch_warnings():
                        warnings.simplefilter('error')
                        if attempted:
                            path=os.fsdecode(codecs.escape_decode(attempted[1].encode())[0])
                        if call[1]=='execveat' and (not path or not path.startswith('/')):
                            base=os.fsdecode(codecs.escape_decode(parent[1].encode())[0]) if parent else None
                            path=str(Path(base)/path) if base and base.startswith('/') and path else base if base and 'AT_EMPTY_PATH' in record_fields(line) else None
                        if path and path.startswith('/'):
                            import posixpath
                            path=posixpath.normpath(path)
                            if path.startswith(config.get('cwd','!')+'/'):
                                proof=config.get('executable_objects',{}).get(path)
                                path=proof['path'] if proof and (config.get('executable_objects_unchanged') or path in config.get('executable_objects_unchanged_paths',set())) and not mutations else None
                        elif path and call[1]=='execve':
                            cwd=cwd_at.get((p.suffix[1:],line))
                            candidate=__import__('posixpath').normpath(cwd+'/'+path) if cwd else None
                            proof=config.get('executable_objects',{}).get(candidate)
                            path=proof['path'] if (proof and (config.get('executable_objects_unchanged') or candidate in config.get('executable_objects_unchanged_paths',set())) and not mutations) else None
                        else:path=None
                except (ValueError,UnicodeError,Warning):path=None
                if result is None or (executed and path is None):complete=False
                is_visible = _visible_path(path, config) if path is not None else False
                event.update(path=path,executed=executed,would_deny=path is None or not is_visible)
            elif call[1] in ('kill','tkill','tgkill','pidfd_send_signal'):
                result=re.search(r'\)\s+= (-?\d+)(?: .*)?$',line)
                signalled=result is not None and int(result[1])==0
                targets = re.match(r'^\d+\.\d+ ' + call[1] + r'\(([^,]+), ' +
                                   (r'([^,]+), ' if call[1] == 'tgkill' else ''), record_fields(line))
                args = targets.groups() if targets else ()
                translated = [re.fullmatch(r"[1-9][0-9]* /\* ([1-9][0-9]*) in strace's PID NS \*/", arg)
                              for arg in args]
                # Numeric IDs alone are ambiguous across PID namespaces. Only
                # positive PID/TID arguments annotated by strace prove recipients.
                # A group's leader does not prove every member; current traces
                # supply neither full group membership nor pidfd provenance.
                internal = (call[1] != 'pidfd_send_signal' and bool(translated) and
                            all(t is not None and t[1] in traced for t in translated))
                denied = result is None or (signalled and not internal)
                if denied:complete=False
                event.update(signalled=signalled, would_deny=denied,
                             target=', '.join(args) if args else None,
                             target_pids=[t[1] for t in translated if t is not None]
                             if call[1] != 'pidfd_send_signal' else [])
            elif call[1] == 'connect':
                # In enforce, external connections can only be proxy tunnels. In shadow,
                # every direct inet/host Unix connection would be denied by the new namespace.
                local = bool(re.search(r'sa_family=AF_INET, sin_port=htons\(3128\), sin_addr=inet_addr\("127\.0\.0\.1"\)', line))
                relay = 'sa_family=AF_UNIX, sun_path="/run/egress.sock"' in line
                declared={mount['target'] for mount in config.get('database_capability',{}).get('mounts',[])}
                database=any('sa_family=AF_UNIX, sun_path='+json.dumps(path) in line for path in declared)
                event['would_deny'] = not (local or relay or database)
                event['connected'] = bool(re.search(r'\)\s+= (?:0|-1 EINPROGRESS)(?: |$)', line))
            else:
                result = open_result(line)
                opened = result is not None and result[0] >= 0
                attempted = re.search(r'"((?:[^"\\]|\\.)*)"', line)
                # Only exact FD aliases with known anonymous result objects are
                # inherited IPC. A real-file annotation still uses visible().
                if (opened and attempted and
                        re.fullmatch(r'/(?:dev/fd|proc/self/fd)/[0-9]+', attempted[1]) and
                        result[1] is not None and
                        re.fullmatch(r'(?:pipe|socket):\[[0-9]+\]|anon_inode:\[[^\]\r\n]+\]', result[1])):
                    event.update(path=None, inherited_object=result[1], would_deny=False, opened=True)
                    events.append(event)
                    continue
                encoded = result[1] if opened and result[1] is not None else attempted[1] if attempted else None
                path = None
                try:
                    if encoded is not None:
                        # strace's C string escapes are decoded by the stdlib,
                        # never by eval or by resolving against the host tree.
                        with warnings.catch_warnings():
                            warnings.simplefilter('error')
                            path = os.fsdecode(codecs.escape_decode(encoded.encode('utf-8'))[0])
                    if opened and (result[1] is None or not path or not path.startswith('/')):
                        complete = False
                        path = None
                    if path and not path.startswith('/'):
                        parent = re.search(r'(?:AT_FDCWD|\d+)<([^>]+)>', line)
                        if not parent:
                            # No assumption about cwd after a possible chdir.
                            path = None
                        else:
                            path = str(Path(os.fsdecode(codecs.escape_decode(parent[1].encode())[0])) / path)
                    if path:
                        import posixpath
                        path = posixpath.normpath(path)
                except (ValueError, UnicodeError, Warning):
                    complete = False
                    path = None
                if result is None:
                    complete = False
                is_visible = _visible_path(path, config) if path is not None else False
                event.update(path=path, would_deny=path is None or not is_visible, opened=opened)
                if opened and (event['pid'], line) in setup_records:
                    target = setup_target(path, line, config)
                    if target is not None:
                        event.update(phase='bwrap-setup', setup_path=target, would_deny=False)
            events.append(event)
    return sorted(events, key=lambda x: (float(x['time']), x['pid'])), complete


def _trace_mutations(paths):
    return any(re.search(r' (?:rename\w*|link\w*|symlink\w*|unlink\w*|mkdir\w*|rmdir|mknod\w*|truncate\w*)\(.*\) = 0$', record_fields(line)) or
               (re.search(r' (?:open|openat|openat2)\(', line) and re.search(r'\bO_(?:WRONLY|RDWR|TRUNC|CREAT)\b', record_fields(line)) and re.search(r' = [0-9]+<', line))
               for path in paths for line in _read_path(path).decode().splitlines())


def _private_dependencies_directory(directory_fd):
    """Return true only for a real private-dependencies directory entry."""
    import stat
    try:
        fd = os.open(PRIVATE_DEPENDENCIES_DIRECTORY,
                     os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0),
                     dir_fd=directory_fd)
    except OSError:
        return False
    try:
        return stat.S_ISDIR(os.fstat(fd).st_mode)
    finally:
        os.close(fd)


def _evidence_file_names(directory_fd):
    import stat
    names = set()
    for name in os.listdir(directory_fd):
        try:
            info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        except OSError as error:
            raise ValueError('evidence inventory could not inspect: ' + name) from error
        if name == PRIVATE_DEPENDENCIES_DIRECTORY:
            if stat.S_ISDIR(info.st_mode) and _private_dependencies_directory(directory_fd):
                continue
            raise ValueError('private-dependencies is not a real directory')
        if stat.S_ISREG(info.st_mode):
            names.add(name)
        elif stat.S_ISLNK(info.st_mode):
            try:
                target = os.stat(name, dir_fd=directory_fd, follow_symlinks=True)
            except OSError:
                continue
            if stat.S_ISREG(target.st_mode):
                names.add(name)
    return names


def seal(directory, config, run_id, mode, rc, complete, reason=None):
    directory = Path(directory)
    directory_fd = os.open(directory, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    files = {}
    refusals = []
    try:
        import stat
        for name in sorted(os.listdir(directory_fd)):
            if name == 'receipt.json':
                continue
            try:
                info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            except OSError:
                refusals.append(dict(name=name, reason='read_error'))
                continue
            if name == PRIVATE_DEPENDENCIES_DIRECTORY:
                if stat.S_ISDIR(info.st_mode) and _private_dependencies_directory(directory_fd):
                    continue
                if stat.S_ISLNK(info.st_mode):
                    refusals.append(dict(name=name, reason='symlink'))
                    continue
                if not stat.S_ISREG(info.st_mode):
                    refusals.append(dict(name=name, reason='non_regular'))
                    continue
            if stat.S_ISDIR(info.st_mode):
                continue
            try:
                limit = artifact_limit(name)
            except ValueError:
                refusals.append(dict(name=name, reason='unknown_name'))
                continue
            if stat.S_ISLNK(info.st_mode):
                refusals.append(dict(name=name, reason='symlink'))
                continue
            if not stat.S_ISREG(info.st_mode):
                refusals.append(dict(name=name, reason='non_regular'))
                continue
            if info.st_size > limit:
                refusals.append(dict(name=name, reason='over_cap', observed_st_size=info.st_size))
                continue
            try:
                data = read_artifact(directory_fd, name, limit)
            except (OSError, ValueError) as error:
                if isinstance(error, ValueError) and 'exceeds byte limit' in str(error):
                    try:
                        size = os.stat(name, dir_fd=directory_fd, follow_symlinks=False).st_size
                    except OSError:
                        size = info.st_size
                    refusals.append(dict(name=name, reason='over_cap', observed_st_size=size))
                else:
                    refusals.append(dict(name=name, reason='read_error'))
                continue
            files[name] = hashlib.sha256(data).hexdigest()
    finally:
        os.close(directory_fd)
    receipt = dict(version=1, run_id=run_id, mode=mode, config_hash=digest(config),
                   launcher_complete=bool(complete), exit_code=rc, reason=reason,
                   files=files, refusals=refusals)
    save(directory / 'receipt.json', json.dumps(receipt, indent=2) + '\n', text=True, durable=True)
    return receipt


def verify_commands(path):
    data = load_json(path, dict, 'invalid command evidence', _read_path)
    if 'commands' not in data:
        raise ValueError('command evidence missing commands')
    rows = data['commands']
    if data.get('version') != 1 or type(data.get('agent_failed')) is not bool or not isinstance(rows, list):
        raise ValueError('invalid command evidence')
    if any(not isinstance(r, dict) or type(r.get('exit_code')) is not int or
           r.get('status') not in ('completed', 'failed') for r in rows):
        raise ValueError('invalid command exit evidence')
    tools = data.get('mcp_tools', [])
    if not isinstance(tools, list):
        raise ValueError('invalid MCP result evidence')
    for row in tools:
        if (not isinstance(row, dict) or not isinstance(row.get('server'), str) or
                not isinstance(row.get('tool'), str) or row.get('status') not in ('completed','failed') or
                type(row.get('result_present')) is not bool or type(row.get('error_present')) is not bool):
            raise ValueError('invalid MCP result evidence')
    if data['agent_failed'] or (rows and not any(r['exit_code'] == 0 and r['status'] == 'completed' for r in rows)):
        raise TaskFailed('FAILED: Codex error or every shell command failed despite CLI exit 0')
    return data


def verify(directory, require_enforce=True, *, snapshots=None):
    directory = Path(directory)
    receipt = load_json(directory / 'receipt.json', dict, 'invalid receipt evidence', _read_path)
    receipt_shape(receipt)
    if receipt.get('refusals'):
        raise ValueError('evidence receipt contains refused members')
    config = load_json(directory / 'config.json', dict, 'invalid sandbox configuration', _read_path)
    if not receipt['launcher_complete'] or receipt['exit_code'] != 0:
        raise ValueError('launcher did not certify a complete successful run')
    if require_enforce and receipt['mode'] not in ('enforce', 'prove'):
        raise ValueError('shadow evidence cannot prove isolation')
    if digest(config) != receipt['config_hash']:
        raise ValueError('sandbox configuration hash differs')
    if snapshots is not None:
        snapshots['config.json'] = config
    validate_config(config, require_cwd=False, require_policy=False)
    if config.get('purpose') == 'scoped-analysis':
        from isolate_parts.scope_contract import verify_files
        verify_files(directory, config)  # bound scoped members before generic file hashing
    directory_fd = os.open(directory, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    try:
        actual = _evidence_file_names(directory_fd) - {'receipt.json'}
    finally:
        os.close(directory_fd)
    if actual != set(receipt['files']):
        raise ValueError('evidence inventory differs')
    for name, expected in receipt['files'].items():
        if Path(name).name != name:
            raise ValueError('access log missing, truncated or modified: ' + name)
        member = _read_path(directory / name)
        if snapshots is not None and name == 'answer.sha256':
            snapshots[name] = member
        if hashlib.sha256(member).hexdigest() != expected:
            raise ValueError('access log missing, truncated or modified: ' + name)
    events, complete = access_events(directory, config, receipt['mode'])
    if not complete:
        raise ValueError('syscall log is incomplete')
    if events != load_json(directory / 'access.json', None, '', _read_path):
        raise ValueError('derived access log differs from raw syscalls')
    if receipt['mode'] != 'shadow':
        verify_commands(directory / 'commands.json')
        if any(e['would_deny'] and (e.get('opened') or e.get('connected') or e.get('executed')) for e in events):
            raise ValueError('actual access escaped the declared sandbox surface')
        proxy = [loads_json(s, dict, 'invalid proxy evidence') for s in _read_path(directory / 'proxy.jsonl').decode().splitlines()]
        for row in proxy:
            proxy_row(row)
        if not proxy:
            raise ValueError('proxy log is incomplete')
        if type(proxy[-1].get('ok')) is not bool:
            raise ValueError('proxy log is incomplete')
        if proxy[0]['event'] != 'start' or proxy[-1]['event'] != 'complete' or proxy[-1]['ok'] is not True:
            raise ValueError('proxy log is incomplete')
        for number, row in enumerate(proxy, 1):
            if row['seq'] != number or row['run_id'] != receipt['run_id'] or row['config_hash'] != receipt['config_hash']:
                raise ValueError('proxy log binding/sequence differs')
            if (row['event'] in ('internal_error', 'shutdown_incomplete') or
                    (row['event'] == 'start' and number != 1) or
                    (row['event'] == 'complete' and number != len(proxy)) or
                    (row['event'] == 'connect' and row.get('decision') != 'allow')):
                raise ValueError('proxy log has an evidence gap')
    return receipt
