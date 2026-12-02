"""Local gate speed-ups (owner 2026-11-09 «اعتمد ال5 كلها ونقيس الاثر», pilot lesson 75, items 1 and 2).

Item 2 - result cache (exact, always safe): a step that PASSED on the identical repository tree (HEAD^{tree}) with the identical
command line is not run again. This turns the "gate timed out at 2400 s, re-run without change" loop into a resume: the re-run
only executes steps that never finished. Key = sha256(tree SHA + display command), unchanged by owner order. Context is validated inside each record, not added to the key. Only declared pure exit-0 results are stored. Entries expire
after 3 days. GitHub CI on the exact head stays the merge authority either way.

Item 1 - area skip (narrow, fail-closed): when EVERY changed path is in a client/doc area (apps/mobile/**, docs/** except
docs/rules/** and docs/agents/**, root *.md except AGENTS.md/CLAUDE.md), the server-side verifier test lanes listed in
SERVER_LANES cannot be affected (they test scripts/ verifiers and apps/api sources) and are recorded NOT_APPLICABLE with the
reason. Any other path, an empty change list, or a discovery error runs everything.
"""
from __future__ import annotations

import hashlib
import json
import math
import platform
import shutil
import sys
import os
import re
import subprocess
import time
from pathlib import Path

CACHE_DIR = Path(os.environ.get("BALOOT_GATE_CACHE", str(Path.home() / ".cache" / "baloot-gate")))
CACHE_TTL = 3 * 86400
SERVER_LANES = (
    re.compile(r"verify-sec04-private-delivery-boundary\.test\.mjs"),
    re.compile(r"verify-authoritative-[a-z-]+\.test\.mjs"),
    re.compile(r"npm --prefix apps/api run typecheck:specs"),
)
_CLIENT_DOC = re.compile(r"^(apps/mobile/|docs/(?!rules/|agents/)|[^/]+\.md$)")
_NEVER_SAFE = {"AGENTS.md", "CLAUDE.md"}


def client_or_docs_only(changed: list) -> bool:
    paths = [str(p) for p in changed]
    return bool(paths) and all(_CLIENT_DOC.match(p) and p not in _NEVER_SAFE for p in paths)


def _server_only(spec) -> bool:
    # The entire executable input set must be known. A matching filename in a shell
    # block or display label says nothing about the other commands/tests it executes.
    from workflow_classification import verified
    classified=verified(spec)
    if getattr(spec,'executable_classification',None) is not None and classified is None:return False
    argv = list(classified or getattr(spec,"executable_inputs",()) or getattr(spec,"argv",()) or ())
    if (getattr(spec, "shell_command", None) and not classified) or not argv:
        return False
    if argv == ["npm", "--prefix", "apps/api", "run", "typecheck:specs"]:
        return True
    if len(argv) < 3 or argv[:2] != ["node", "--test"]:
        return False
    return all(any(rx.fullmatch(Path(path).name) for rx in SERVER_LANES[:2])
               and path.startswith("scripts/") and ".." not in Path(path).parts
               for path in argv[2:])


def area_skip(specs: list, changed: list, selection_error) -> int:
    if selection_error or not client_or_docs_only(changed):
        return 0
    n = 0
    for spec in specs:
        if spec.not_applicable or spec.unavailable:
            continue
        if _server_only(spec):
            spec.not_applicable = "area skip (lesson 75): every changed path is mobile/docs; this server-side verifier lane cannot be affected"
            n += 1
    return n


def tree_sha(repo: Path) -> str:
    # Checks execute checkout bytes. A dirty checkout is not an execution of HEAD's tree.
    state = subprocess.run(["git", "status", "--porcelain", "--untracked-files=normal"], cwd=repo,
                           text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False)
    if state.returncode or state.stdout.strip():
        return ""
    r = subprocess.run(["git", "rev-parse", "HEAD^{tree}"], cwd=repo, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False)
    return r.stdout.strip() if r.returncode == 0 else ""


def _same_checkout(tree, spec) -> bool:
    try:
        cwd = getattr(spec, "cwd", None)
        return bool(cwd) and tree_sha(Path(cwd)) == tree
    except OSError:
        return False


def _key(tree: str, display: str) -> str:
    return hashlib.sha256(f"{tree}\n{display}".encode()).hexdigest()


def _produces_artifacts(spec) -> bool:
    # Only explicit side-effect-free checks may be reused. npm/package scripts,
    # shell blocks and unknown runners can install/build/generate independently of
    # their display label. Discovery may opt a proved pure check in explicitly.
    if "prerequisite" in (getattr(spec, "label", "") or "").lower():
        return True
    if getattr(spec, "produces_artifacts", None) is True:
        return True
    if getattr(spec, "cache_safe", False) is not True:
        return True
    argv = getattr(spec, 'argv', None) or []
    pinned_diff = (len(argv)==4 and argv[:3]==['git','diff','--check'] and
                   re.fullmatch(r'[0-9a-f]{40}\.\.\.[0-9a-f]{40}',argv[3]))
    return any(word in (spec.display or '').lower() for word in ('git ', 'trailer', 'worktree', 'staged')) and not pinned_diff


def _git_context(spec):
    argv=getattr(spec,'argv',None) or []
    if len(argv)!=4 or argv[:3]!=['git','diff','--check']:return None
    repo=Path(getattr(spec,'repository',None) or spec.cwd);digest=hashlib.sha256()
    # These opaque settings affect whitespace checks but are not dependency/runtime
    # identity: branch-specific Git config must not invalidate every main baseline.
    config=subprocess.run(['git','config','--null','--list'],cwd=repo,capture_output=True)
    if config.returncode:raise ValueError('Git cache settings unreadable')
    digest.update(config.stdout)
    attrs=subprocess.run(['git','rev-parse','--git-path','info/attributes'],cwd=repo,capture_output=True,text=True)
    attr=subprocess.run(['git','config','--path','--get','core.attributesfile'],cwd=repo,capture_output=True,text=True)
    if attrs.returncode or attr.returncode not in (0,1):raise ValueError('Git cache attributes unreadable')
    global_attrs=Path(attr.stdout.strip()).expanduser() if attr.returncode==0 else Path(os.environ.get('XDG_CONFIG_HOME',str(Path.home()/'.config')))/'git/attributes'
    for label,path in [('git/info/attributes',repo/attrs.stdout.strip()),('global:'+str(global_attrs),global_attrs),('/etc/gitattributes',Path('/etc/gitattributes'))]:
        digest.update(label.encode());digest.update(path.read_bytes() if path.is_file() else b'MISSING')
    base,head=argv[3].split('...')
    merge=subprocess.run(['git','merge-base',base,head],cwd=repo,capture_output=True,text=True)
    trees=subprocess.run(['git','rev-parse',merge.stdout.strip()+'^{tree}',head+'^{tree}'],cwd=repo,capture_output=True)
    if merge.returncode or trees.returncode:raise ValueError('Git comparison inputs unreadable')
    digest.update(trees.stdout)
    return digest.hexdigest()


def _effective_command(spec) -> str:
    return json.dumps(dict(display=spec.display, argv=getattr(spec, "argv", None),
                           shell=getattr(spec, "shell_command", None),
                           cwd=str(getattr(spec, "cwd", "")), env=getattr(spec, "env", {}),
                           context=environment_identity(getattr(spec,'repository',None) or Path(spec.cwd)),
                           git_context=_git_context(spec)), sort_keys=True)


def cached_pass(tree: str, spec) -> bool:
    if not tree or spec.not_applicable or spec.unavailable or getattr(spec, "not_run", None) or os.environ.get("BALOOT_GATE_NO_CACHE") == "1" or _produces_artifacts(spec) or not _same_checkout(tree, spec):
        return False
    try:
        f = CACHE_DIR / _key(tree, spec.display or "")
        return (0 <= time.time() - f.stat().st_mtime < CACHE_TTL
                and json.loads(f.read_text()) == {"tree": tree, "command": _effective_command(spec), "exit_code": 0})
    except (OSError, ValueError):
        return False


def record_pass(tree: str, spec, exit_code) -> None:
    if not tree or exit_code != 0 or spec.not_applicable or spec.unavailable or getattr(spec, "not_run", None) or _produces_artifacts(spec) or not _same_checkout(tree, spec):
        return
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        (CACHE_DIR / _key(tree, spec.display or "")).write_text(json.dumps({"tree": tree, "command": _effective_command(spec), "exit_code": 0}))
    except (OSError,ValueError):
        pass


# ---- Lesson 85 (Aqar transfer item 2): repository-wide checks against a main baseline -------------------------------------
# sup/main-baseline.sh runs this same gate on a clean origin/main checkout every 3 h (same nm-cache, PostgreSQL, env) and stores
# {display: exit_code} in BASELINE_FILE. A step that FAILS on the PR but also FAILED on main with the identical command is
# pre-existing: it is reported as "PRE-EXISTING on main <sha8>" and does not fail the PR. A step that passes on main and fails
# on the PR still fails. Missing/old (> 12 h) baseline -> no relief (fail closed).
import json as _json
import codecs
import errno
import stat
import tempfile
# Standalone gate invocations also run outside run-landed. Their observations
# use physical runtime custody after bootstrap; service calls inherit BALOOT_STATE.
_PILOT_STATE = Path(os.environ.get("BALOOT_STATE", "/home/khalid/work/ap3-landed/runtime/baloot-state" if Path("/home/khalid/work/baloot-autopilot3").is_symlink() else "/home/khalid/work/baloot-autopilot3/baloot-state"))
BASELINE_FILE = Path(os.environ.get("BALOOT_MAIN_BASELINE", str(_PILOT_STATE / "main-baseline.json")))


def environment_identity(repo: Path | None = None) -> str:
    """Host-local runtime, tool and dependency setup identity; never share relief across hosts."""
    digest = hashlib.sha256()
    digest.update(json.dumps([platform.node(), os.environ.get("BALOOT_HOST", ""),
                              sys.version, sorted((k,v) for k,v in os.environ.items()
                                  if k in ("PATH", "NODE_OPTIONS", "NODE_ENV", "FLUTTER_ROOT", "TZ", "LANG")
                                  or k.startswith(("LC_", "VITEST_", "NPM_CONFIG_", "GIT_")))]).encode())
    # Include the tools actually resolved on PATH and the external gate implementation.
    paths = [p for p in Path(__file__).resolve().parent.iterdir()
             if p.is_file() and p.suffix in (".py", ".json", ".cjs", ".mjs", ".sh", ".dart")]
    for name in ("node", "npm", "git", "python3", "dart", "flutter"):
        executable = shutil.which(name)
        if executable:
            target = Path(executable).resolve()
            st = target.stat()
            digest.update(f"{name}:{target}:{st.st_size}:{st.st_mtime_ns}".encode())
    repo = Path(repo).resolve() if repo is not None else Path.cwd()
    for root in (repo, repo/"apps/api"):
        for rel in ("package-lock.json", "node_modules/.package-lock.json", "node_modules/.baloot-lock-key"):
            path = root/rel
            digest.update(f"{root.name if root.name == 'api' else 'root'}/{rel}".encode())
            digest.update(path.read_bytes() if path.is_file() else b"MISSING")
    for path in sorted(paths):
        digest.update(str(path).encode())
        digest.update(path.read_bytes() if path.is_file() else b"MISSING")
    return digest.hexdigest()


def _valid_baseline(d, repo=None) -> bool:
    if not isinstance(d, dict) or d.get("schema") != 2:
        return False
    created = d.get("created")
    now = time.time()
    if type(created) not in (int, float) or not now - 12*3600 <= created <= now or not math.isfinite(created):
        return False
    if not isinstance(d.get("main_sha"), str) or not re.fullmatch(r"[0-9a-f]{40}", d["main_sha"]):
        return False
    steps = d.get("steps")
    if not isinstance(steps, dict) or not all(isinstance(k, str) and k and type(v) is int and -127 <= v <= 255 for k,v in steps.items()):
        return False
    try:
        return d.get("environment") == environment_identity(repo)
    except OSError:
        return False


def load_baseline(repo=None) -> dict:
    try:
        d = _json.loads(BASELINE_FILE.read_text())
        if _valid_baseline(d, repo):
            return d
        print("SPEED: main baseline unavailable: invalid schema, age or local environment; no exemption", file=sys.stderr)
    except (OSError, ValueError, TypeError):
        pass
    return {}


def preexisting_on_main(baseline: dict, spec, exit_code, base_sha=None, failures=None) -> str:
    if not _valid_baseline(baseline, getattr(spec,'repository',None) or getattr(spec, 'cwd', None)) or exit_code in (0, None):
        return ""
    if base_sha is None or baseline.get('main_sha') != base_sha:
        return ""
    # Lesson 95: steps that judge the PR's OWN commits or diff (commit trailers, diff/whitespace checks) can never be
    # "pre-existing on main": main failing them says nothing about the PR. They always count.
    d = (spec.display or "").lower()
    if any(k in d for k in ("commit-trailers", "trailer", "diff --check", "git diff", "merge-base")):
        return ""
    code = baseline.get("steps", {}).get(spec.display or "")
    from collections import Counter
    before=baseline.get('failures',{}).get(spec.display or '')
    if (code==exit_code==1 and isinstance(before,dict) and before and failures and
        all(isinstance(k,str) and type(v) is int and v>0 for k,v in before.items()) and
        Counter(failures)<=Counter(before)):
        return f"PRE-EXISTING on main {str(baseline.get('main_sha', ''))[:8]} (failed there with exit {code}; lesson 85)"
    return ""


def write_baseline_out(results, head_sha: str, repo=None) -> None:
    out = os.environ.get("BALOOT_GATE_BASELINE_OUT")
    if not out:
        return
    steps = {};failures={}
    for r in results:
        if r.spec.not_applicable or r.spec.unavailable or type(r.exit_code) is not int:
            continue
        steps[r.spec.display or ""] = r.exit_code
        if getattr(r,"failures",None):failures[r.spec.display or ""]=dict(r.failures)
    Path(out).write_text(_json.dumps({"schema": 2, "main_sha": head_sha, "created": time.time(), "environment": environment_identity(repo), "steps": steps, "failures": failures}, indent=1))


# ---- Lesson 86 (owner: keep the exact-tree cache and develop it with measurement) ------------------------------------------
STATS_FILE = Path(os.environ.get("BALOOT_GATE_STATS", str(_PILOT_STATE / "gate-speed-stats.tsv")))


def record_stats(head_sha: str, results, area_skipped: int) -> None:
    """One TSV line per gate run: utc, host, head, steps, cached, cached_seconds_saved(est), area_skipped, preexisting, ran_seconds."""
    try:
        cached = [r for r in results if (r.output or "").startswith("CACHED PASS")]
        pre = [r for r in results if (r.output or "").startswith("PRE-EXISTING")]
        ran = sum(r.duration for r in results if r not in cached)
        saved = 0.0
        hist, state = _read_durations_state()
        for r in cached:
            saved += hist.get(r.spec.display or "", 0.0)
        for r in results:
            if r not in cached and not r.spec.not_applicable and r.exit_code == 0 and r.duration > 0:
                hist[r.spec.display or ""] = r.duration
        if state != "unsafe":
            _save_durations(hist)
        line = "\t".join([time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), os.environ.get("BALOOT_HOST", "khalidWorks"),
                          head_sha[:12], str(len(results)), str(len(cached)), f"{saved:.0f}", str(area_skipped), str(len(pre)), f"{ran:.0f}"])
        with STATS_FILE.open("a") as f:
            f.write(line + "\n")
    except Exception:
        pass


_DUR = CACHE_DIR / "durations.json"


MAX_DURATION_BYTES = 65536


class _DurationPathRefused(Exception):
    pass


def _read_durations_bytes():
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    try:
        fd = os.open(os.fspath(_DUR), flags)
    except FileNotFoundError:
        raise
    except OSError as error:
        message = ("durations.json symlink refused" if error.errno == errno.ELOOP
                   else "durations.json could not be read safely")
        raise _DurationPathRefused(message) from error
    try:
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise _DurationPathRefused("durations.json is not a regular file")
            raw = os.read(fd, MAX_DURATION_BYTES + 1)
        except _DurationPathRefused:
            raise
        except OSError as error:
            raise _DurationPathRefused("durations.json could not be read safely") from error
    finally:
        os.close(fd)
    if len(raw) > MAX_DURATION_BYTES:
        raise _DurationPathRefused("durations.json exceeds 65536 bytes")
    return raw


def _parse_durations(raw):
    try:
        decoded = codecs.decode(raw, "utf-8", "strict")
    except (UnicodeDecodeError, ValueError):
        return {}
    try:
        value = _json.loads(decoded)
    except ValueError:
        return {}
    except RecursionError:
        return {}
    return value if isinstance(value, dict) else {}


def _read_durations_state():
    try:
        raw = _read_durations_bytes()
    except FileNotFoundError:
        return {}, "missing"
    except _DurationPathRefused as error:
        if str(error) == "durations.json exceeds 65536 bytes":
            return {}, "oversize"
        return {}, "unsafe"
    return _parse_durations(raw), "ok"


def _load_durations() -> dict:
    return _read_durations_state()[0]


def _save_durations(d: dict) -> None:
    temp_path = None
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        encoded = _json.dumps(d).encode("utf-8")
        while len(encoded) > MAX_DURATION_BYTES and d:
            d.pop(next(iter(d)))
            encoded = _json.dumps(d).encode("utf-8")
        if len(encoded) > MAX_DURATION_BYTES:
            encoded = b"{}"
        fd, temp_path = tempfile.mkstemp(prefix=".durations-", dir=CACHE_DIR)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
        os.replace(temp_path, _DUR)
        temp_path = None
    except Exception:
        pass
    finally:
        if temp_path:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
