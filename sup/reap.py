#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# Owner 2026-11-11 DAILY-POLISH P3 + P4, run by clean-runs.sh (every 30 min on each host). Disk use was 79%.
#  disk    (P3): remove whole baloot-runs/<run> dirs untouched for 24 h that no process uses (cwd, cmdline or open fd under the dir;
#                the merge slot's current dir and main-baseline are never removed), and Baloot-repo worktrees under /tmp untouched for
#                24 h and not in use (locked worktrees are skipped) via git worktree remove --force + git worktree prune.
#  orphans (P4): SIGTERM test runners / Codex runs started by the Baloot pilot (node --test, vitest, codex exec) older than 6 h whose
#                working directory is gone, or whose run is no longer active: its pilot unit is inactive or was restarted after the
#                process started (a later run). Outside-unit processes need launch ownership evidence and are protected.
#                Every signal uses a pidfd after a fresh identity check; unknown unit state protects the process.
# Every removal and termination request is logged (baloot-log.txt; full removal list in clean-runs.log). --dry-run changes nothing.
import fcntl, json, os, re, signal, subprocess, sys, tempfile, time
import stat
from pathlib import Path

A = "/home/khalid/work/baloot-autopilot3"
RUNS = A + "/baloot-runs"
REPO = "/home/khalid/work/baloot-platform"
LOG = A + "/baloot-log.txt"
CLOG = A + "/clean-runs.log"
DAY = 24 * 3600
ORPHAN_AGE = 6 * 3600
PILOT_UNITS = re.compile(r"/(baloot-autopilot-prep@\d+\.service|baloot-autopilot-main\.service|baloot-main-baseline\.service|baloot-autoreview\.service)$")


def ts():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def say(msg, dry, full=None):
    line = f"{ts()} [reaper]{' DRYRUN' if dry else ''} {msg}"
    print(line)
    if not dry:
        with open(LOG, "a") as f:
            f.write(line + "\n")
        if full:
            with open(CLOG, "a") as f:
                f.write("".join(f"{ts()} {x}\n" for x in full))


def procs():
    """Process references, including unknown same-user consumers (cwd=None)."""
    out, btime = [], None
    for ln in Path('/proc/stat').read_text().splitlines():
        if ln.startswith("btime "):
            btime = int(ln.split()[1])
    hz = os.sysconf("SC_CLK_TCK")
    for p in os.listdir("/proc"):
        if not p.isdigit():
            continue
        proc = Path('/proc') / p
        owner = None
        try:
            owner = proc.stat().st_uid
            st = (proc/'stat').read_text().rsplit(")", 1)[1].split()
            if st[0] in ('Z', 'X'):  # exited processes hold no filesystem references
                continue
            argv = (proc/'cmdline').read_bytes().split(b"\0")
            argv = [a.decode(errors="replace") for a in argv if a]
            cwd = os.readlink(proc/'cwd')
            cg = (proc/'cgroup').read_text().strip().splitlines()[-1].split(":", 2)[-1]
            start = btime + int(st[19]) / hz
        except (OSError, IndexError, ValueError):
            if owner is not None and owner != os.geteuid():
                continue  # unreadable other-user processes were never observable
            # Only an absent /proc entry proves exit. Permission errors (including
            # non-dumpable same-user children) must survive into disk eligibility.
            try:
                proc.stat()
            except FileNotFoundError:
                continue
            except OSError:
                pass
            out.append((int(p), None, [], '', 0))
            continue
        out.append((int(p), cwd, argv, cg, start))
    return out


def fds(pid):
    # A closed descriptor must not erase the references already observed.
    try:
        names = os.listdir(f"/proc/{pid}/fd")
    except FileNotFoundError:
        return []                         # process exited
    refs = []
    for name in names:
        try:
            refs.append(os.readlink(f"/proc/{pid}/fd/{name}"))
        except FileNotFoundError:
            continue                      # descriptor closed during enumeration
    return refs                           # other errors remain UNKNOWN


def under(path, root):
    path = path.replace(" (deleted)", "")
    return path == root or path.startswith(root.rstrip("/") + "/")


def newest_mtime(d):
    """Recursive activity, without following symlinks; uncertainty protects work."""
    try:
        m = os.lstat(d).st_mtime
        def unreadable(error):
            raise error
        for root, dirs, files in os.walk(d, followlinks=False, onerror=unreadable):
            for name in dirs + files:
                m = max(m, os.lstat(os.path.join(root, name)).st_mtime)
        return m
    except OSError:
        return float('inf')


class PathReferences(set):
    """Known paths plus any process waived only for this RUNS root."""
    def __init__(self,runs):
        super().__init__();self.runs=str(runs);self.foreign_run_only=set()

    def blocks_foreign_target(self,path):
        return bool(self.foreign_run_only) and not under(str(path),self.runs)


def used_paths(ps,runs=RUNS):
    refs = PathReferences(runs)
    for pid, cwd, argv, _, _ in ps:
        if cwd is None:
            if proven_foreign_unreachable(pid,runs):
                refs.foreign_run_only.add(pid);continue
            raise PermissionError(f'live process {pid} reference inventory unreadable')
        refs.add(cwd.replace(" (deleted)", ""))
        refs.update(a for a in argv if a.startswith("/"))
        refs.update(f for f in fds(pid) if f.startswith("/"))
    return refs


def mount_coordinate(path,mountinfo):
    """Translate a host path to the backing filesystem root in mountinfo."""
    path=os.path.normpath(path);best=None
    for line in mountinfo.splitlines():
        fields=line.split(' - ',1)[0].split()
        if len(fields)<5:raise ValueError('host mount inventory malformed')
        root=re.sub(r'\\([0-7]{3})',lambda m:chr(int(m.group(1),8)),fields[3])
        mount=re.sub(r'\\([0-7]{3})',lambda m:chr(int(m.group(1),8)),fields[4])
        if not os.path.isabs(root) or not os.path.isabs(mount):raise ValueError('host mount path malformed')
        if under(path,mount) and (best is None or len(mount)>best[0]):
            best=(len(mount),os.path.normpath(os.path.join(root,os.path.relpath(path,mount))))
    return best[1] if best else None


def mount_exposes_runs(root,mount,runs,namespace_root,host_mountinfo):
    """Check whether a namespace mount exposes RUNS or one of its descendants."""
    root=os.path.normpath(root);mount=os.path.normpath(mount);runs=os.path.normpath(runs)
    if not os.path.isabs(root) or not os.path.isabs(mount):return True
    backing=mount_coordinate(runs,host_mountinfo)
    if backing is None:return True
    # A mount rooted inside RUNS directly exposes that subtree, even if its
    # namespace mountpoint has an unrelated path such as /work.
    if under(root,backing):return True
    if not under(backing,root):return False
    relative=os.path.relpath(backing,root)
    alias=os.path.normpath(os.path.join(mount,relative))
    candidate=os.path.join(str(namespace_root),alias.lstrip('/'))
    try:
        visible=os.stat(candidate);host=os.stat(runs)
        return (visible.st_dev,visible.st_ino)==(host.st_dev,host.st_ino)
    except FileNotFoundError:return False
    except OSError:return True  # An unreadable alias cannot justify the waiver.


def run_ancestor_identities(runs):
    """Identify every host directory through which a retained dirfd can reach RUNS."""
    path=Path(os.path.realpath(runs))
    identities=set()
    while True:
        info=os.stat(path)
        if not stat.S_ISDIR(info.st_mode):raise OSError('RUNS ancestry is not a directory')
        identities.add((info.st_dev,info.st_ino))
        parent=path.parent
        if parent==path:return identities
        path=parent


def directory_fd_exposes_runs(fd_path,target,runs,ancestors,confined_root=None):
    """Reject RUNS descendants, ancestors and unconfined directory descriptors."""
    if under(target,str(runs)):return True
    info=os.stat(fd_path)
    return directory_identity_exposes_runs(info,runs,ancestors,target,confined_root)


def directory_identity_exposes_runs(info,runs,ancestors,path=None,confined_root=None):
    """A cwd or retained descriptor can traverse RUNS from any ancestor.

    With confined_root (a chrooted process's host root), any directory outside
    that root can also reach RUNS through '..' from a sibling, so it withholds
    the waiver unless its host path is proven to lie inside the root.
    """
    if not stat.S_ISDIR(info.st_mode):return False
    if (info.st_dev,info.st_ino) in ancestors:return True
    if confined_root is None:return False
    return not (isinstance(path,str) and os.path.isabs(path) and under(path,confined_root))


def proven_foreign_unreachable(pid,runs):
    """Only waive unknown cwd when a chrooted process cannot reach host RUNS."""
    proc=Path('/proc')/str(pid)
    try:
        host_root=os.stat('/')
        process_root=os.stat(proc/'root')
        if (host_root.st_dev,host_root.st_ino)==(process_root.st_dev,process_root.st_ino):return False
        namespaces=(os.readlink(proc/'ns/mnt'),os.readlink('/proc/self/ns/mnt'))
        if namespaces[0]==namespaces[1]:return False
        host_mountinfo=Path('/proc/self/mountinfo').read_text()
        capline=next(line for line in (proc/'status').read_text().splitlines() if line.startswith('CapEff:'))
        capabilities=int(capline.split()[1],16)
        if capabilities:return False  # Any capability can alter the inspected namespace/root.
        ancestors=run_ancestor_identities(runs)
        confined_root=os.path.realpath(proc/'root')
        try:
            cwd=os.stat(proc/'cwd');host_runs=os.stat(runs)
            if directory_identity_exposes_runs(cwd,runs,ancestors,os.readlink(proc/'cwd'),confined_root):return False
            def unreadable(error):raise error
            for root,dirs,_ in os.walk(runs,followlinks=False,onerror=unreadable):
                stat=os.stat(root,follow_symlinks=False)
                if (cwd.st_dev,cwd.st_ino)==(stat.st_dev,stat.st_ino):return False
                if any(os.path.islink(os.path.join(root,name)) for name in dirs):return False
        except OSError:return False
        try:
            visible=os.stat(str(proc/'root')+str(runs))
            host_runs=os.stat(runs)
            if (visible.st_dev,visible.st_ino)==(host_runs.st_dev,host_runs.st_ino):return False
        except FileNotFoundError:pass
        except OSError:return False
        for line in (proc/'mountinfo').read_text().splitlines():
            fields=line.split(' - ',1)[0].split()
            if len(fields)<5:return False
            root=re.sub(r'\\([0-7]{3})',lambda m:chr(int(m.group(1),8)),fields[3])
            mount=re.sub(r'\\([0-7]{3})',lambda m:chr(int(m.group(1),8)),fields[4])
            if under(root,str(runs)) or under(mount,str(runs)) or mount_exposes_runs(
                    root,mount,str(runs),proc/'root',host_mountinfo):return False
        try:names=os.listdir(proc/'fd')
        except OSError:return False
        for name in names:
            fd_path=proc/'fd'/name
            try:target=os.readlink(fd_path)
            except FileNotFoundError:continue
            except OSError:return False
            try:
                if directory_fd_exposes_runs(fd_path,target,runs,ancestors,confined_root):return False
            except FileNotFoundError:continue
            except OSError:return False
        return True
    except (OSError,ValueError,StopIteration):return False


def defer_observation(state,reason=None,now=None):
    """Durably count consecutive global defers and retain a threshold alert."""
    if state is None:return None
    root=Path(state);root.mkdir(parents=True,exist_ok=True);path=root/'reaper-defer.json'
    lock_path=root/'.reaper-defer.lock'
    if path.is_symlink() or lock_path.is_symlink():raise ValueError('symlink reaper defer state')
    with lock_path.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        row=json.loads(path.read_bytes()) if path.exists() and not path.is_symlink() else dict(total=0,consecutive=0)
        if reason is None:row['consecutive']=0
        else:
            row['total']=int(row.get('total',0))+1;row['consecutive']=int(row.get('consecutive',0))+1
            row['first_deferred_at']=row.get('first_deferred_at') or (now or time.time())
            row['last_deferred_at']=now or time.time();row['last_reason']=str(reason)[:400]
            if row['consecutive']>=3 and row['consecutive']%3==0:
                row['threshold_alert']=dict(count=row['consecutive'],at=now or time.time(),reason=row['last_reason'])
        fd,tmp=tempfile.mkstemp(prefix='.reaper-defer-',dir=root)
        try:
            with os.fdopen(fd,'w') as output:
                json.dump(row,output,sort_keys=True);output.flush();os.fsync(output.fileno())
            os.replace(tmp,path)
            dfd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(dfd)
            finally:os.close(dfd)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
        return row


def disk(dry, now=None, runs=RUNS, repo=REPO, ps=None, state=None):
    now = now or time.time()
    ps = procs() if ps is None else ps
    try:
        refs = used_paths(ps,runs)
    except OSError as exc:
        # --dry-run changes nothing, including the durable defer counter.
        observation=None if dry else defer_observation(state,str(exc),now)
        count=observation.get('consecutive',0) if observation else 0
        alert='; ALERT repeated global cleanup defer threshold reached' if count>=3 and count%3==0 else ''
        say(f"disk cleanup deferred: process references unknown: {exc}; consecutive={count}{alert}", dry)
        return [], []
    if not dry:defer_observation(state,None,now)
    current_unreadable = False
    try:
        with open(A + "/baloot-state/current") as f:
            cur = f.read().split()
        cur = cur[1] if len(cur) > 1 else ""
    except FileNotFoundError:
        cur = ""
    except (OSError, UnicodeDecodeError):
        cur = ""
        current_unreadable = True
    removed, kept_inuse = [], 0
    for e in sorted(os.scandir(runs), key=lambda x: x.name) if os.path.isdir(runs) else []:
        d = e.path
        if not e.is_dir(follow_symlinks=False) or e.name == "main-baseline" or d == cur.rstrip("/"):
            continue
        from task_custody import protects
        if protects(Path(A)/'baloot-state',d):continue
        if now - newest_mtime(d) < DAY:
            continue
        if any(under(r, d) for r in refs):
            kept_inuse += 1
            continue
        if current_unreadable:
            say("disk cleanup deferred: current path unreadable", dry)
            continue
        if not dry:
            from resource_lifetime import retire
            def eligible(path):
                try:
                    current=Path(A+'/baloot-state/current').read_text().split()
                    current=current[1] if len(current)>1 else ''
                except FileNotFoundError:
                    current = ''
                except (OSError, UnicodeDecodeError):
                    say("disk cleanup deferred: current path unreadable", dry)
                    return False
                try:fresh_refs=used_paths(procs())
                except OSError:return False
                return (not fresh_refs.blocks_foreign_target(path) and not protects(Path(A)/'baloot-state',path) and str(path)!=current.rstrip('/') and now-newest_mtime(path)>=DAY and
                        not any(under(r,str(path)) for r in fresh_refs))
            if not retire(d,eligible):continue
        removed.append(d)
    wts = []
    if os.path.isdir(repo):
        cur_wt, locked = None, False
        porcelain = subprocess.run(["git", "-C", repo, "worktree", "list", "--porcelain"], capture_output=True, text=True).stdout.splitlines() + [""]
        for ln in porcelain:
            if ln.startswith("worktree "):
                cur_wt, locked = ln[9:], False
            elif ln.startswith("locked"):
                locked = True
            elif ln == "" and cur_wt:
                w, cur_wt = cur_wt, None
                if not w.startswith("/tmp/") or locked or not os.path.isdir(w):
                    continue
                if now - newest_mtime(w) < DAY or refs.blocks_foreign_target(w) or any(under(r, w) for r in refs):
                    continue
                if not dry:
                    from resource_lifetime import retire
                    def eligible(path):
                        try:fresh_refs=used_paths(procs())
                        except OSError:return False
                        return (not fresh_refs.blocks_foreign_target(path) and now-newest_mtime(path)>=DAY and
                                not any(under(r,str(path)) for r in fresh_refs))
                    if not retire(w,eligible,remove=lambda path:subprocess.run(['git','-C',repo,'worktree','remove',str(path)],capture_output=True).returncode==0):continue
                wts.append(w)
        if not dry:
            subprocess.run(["git", "-C", repo, "worktree", "prune"], capture_output=True)
    if removed or wts:
        say(f"disk cleanup: removed {len(removed)} run dir(s) idle > 24 h and {len(wts)} /tmp worktree(s) idle > 24 h "
            f"({kept_inuse} idle run dir(s) kept: in use); list in clean-runs.log", dry,
            [f"[reaper] removed run dir {x}" for x in removed] + [f"[reaper] removed worktree {x}" for x in wts])
    return removed, wts


def is_runner(argv):
    if not argv:
        return False
    b = os.path.basename(argv[0])
    rest = argv[1:]
    if b in ("node", "nodejs"):
        if "--test" in rest or any(a.startswith("--test-") for a in rest) or any("vitest" in a for a in rest[:2]):
            return True
        return bool(rest) and os.path.basename(rest[0]) == "codex" and "exec" in rest[1:3]
    if b == "vitest" or b == "codex" or "codex-linux" in argv[0]:
        return b == "vitest" or "exec" in rest[:2]
    return False


def unit_active_since(unit):
    """(active?, current run start); None means observation failed, never dead."""
    try:
        result = subprocess.run(["systemctl", "--user", "show", unit, "-p", "ActiveState", "-p", "InactiveExitTimestampMonotonic"],
                                capture_output=True, text=True, timeout=10)
        lines = result.stdout.splitlines()
        values = dict(line.split('=', 1) for line in lines)
        if (result.returncode or len(lines) != 2 or set(values) != {'ActiveState','InactiveExitTimestampMonotonic'} or
                values['ActiveState'] not in {'active', 'activating', 'reloading', 'inactive', 'failed', 'deactivating'}):
            return None, 0.0
        since = int(values['InactiveExitTimestampMonotonic']) / 1e6
        if since < 0:
            return None, 0.0
        return values['ActiveState'] in ('active', 'activating', 'reloading', 'deactivating'), since
    except (OSError, ValueError, subprocess.SubprocessError):
        return None, 0.0


def process_identity(pid):
    """Fresh tuple in the same coordinates as procs(), for pidfd validation."""
    with open('/proc/stat') as f:
        boot = next(int(line.split()[1]) for line in f if line.startswith('btime '))
    with open(f'/proc/{pid}/stat') as f:
        ticks = int(f.read().rsplit(')', 1)[1].split()[19])
    with open(f'/proc/{pid}/cmdline', 'rb') as f:
        argv = [a.decode(errors='replace') for a in f.read().split(b'\0') if a]
    with open(f'/proc/{pid}/cgroup') as f:
        cg = f.read().strip().splitlines()[-1].split(':', 2)[-1]
    return (pid, os.readlink(f'/proc/{pid}/cwd'), argv, cg, boot + ticks / os.sysconf('SC_CLK_TCK'))


def signal_owned(process, send=None):
    """Open before revalidating: pidfd remains bound even if the PID is reused."""
    fd = None
    try:
        fd = os.pidfd_open(process[0])
        if process_identity(process[0]) != process:
            return False
        (send or signal.pidfd_send_signal)(fd, signal.SIGTERM)
        return True
    except (OSError, ValueError, IndexError, StopIteration, AttributeError):
        return False                    # no unsafe numeric-PID fallback
    finally:
        if fd is not None:
            os.close(fd)


def orphans(dry, now=None, ps=None, unit_state=unit_active_since, kill=None):
    now = now or time.time()
    ps = procs() if ps is None else ps
    boot = time.time() - time.monotonic()
    killed = []
    unit_cache = {}
    for pid, cwd, argv, cg, start in ps:
        if not is_runner(argv) or now - start < ORPHAN_AGE:
            continue
        um = PILOT_UNITS.search(cg)
        in_runs = under(cwd, RUNS)
        if not um and not in_runs:
            continue                                   # not started by the Baloot pilot
        why = None
        # A unit query failure protects even a process with a deleted cwd.
        if um:
            unit = um.group(1)
            if unit not in unit_cache:
                unit_cache[unit] = unit_state(unit)
            active, since_mono = unit_cache[unit]
            if active is None:
                say(f"orphan PID {pid} retained: {unit} state unknown", dry)
                continue
            if active is False:
                why = f"{unit} is not active"
            elif boot + since_mono > start + 60:
                why = f"{unit} started a later run"
        else:
            # cwd is not a pilot launch receipt: manual reviews stay protected.
            continue
        if not why and cwd.endswith(' (deleted)'):
            why='owned pilot cwd was deleted'
        if not why:
            continue
        line = f"termination requested for PID {pid} (age {(now - start) / 3600:.1f} h; {why}): {' '.join(argv)[:160]}"
        if not dry:
            if not signal_owned((pid, cwd, argv, cg, start), send=kill):
                say(f"orphan PID {pid} retained: identity changed or signal unavailable", dry)
                continue
        killed.append(pid)
        say(line, dry)
    return killed


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    what = [a for a in sys.argv[1:] if not a.startswith("--")] or ["disk", "orphans"]
    if "orphans" in what:
        orphans(dry)
    if "disk" in what:
        disk(dry,state=Path(A)/'baloot-state')
