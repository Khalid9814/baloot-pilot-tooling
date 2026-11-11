"""Existing read-only API/cache helpers extracted from the chooser."""
import json,os,subprocess,time
from pathlib import Path
from plan_errors import Fatal

def gh_log(state, args):
    try:
        with open(Path(state) / 'gh-calls.log', 'a') as fh:
            fh.write(f'{int(time.time())} {os.environ.get("BALOOT_HOST", "khalidWorks")} '
                     f'{os.environ.get("GH_ROLE", "?")}/plan-next {args[0]} {args[1] if len(args) > 1 else ""}\n')
    except OSError:
        pass


def gh(state, args, cache=None, ttl=60):
    d = Path(f'/tmp/ghcache-{os.getuid()}')
    f = d / f'plan-next-{cache}' if cache else None
    if f and f.is_file() and time.time() - f.stat().st_mtime < ttl:
        return f.read_text()
    gh_log(state, args)
    try:
        r = subprocess.run(['gh', *args], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Fatal(f'gh {" ".join(args[:2])} failed: {exc}')
    if r.returncode != 0:
        raise Fatal(f'gh {" ".join(args[:2])} failed: {r.stderr.strip()[:200]}')
    if f:
        d.mkdir(exist_ok=True)
        tmp = f.with_suffix(f'.{os.getpid()}')
        tmp.write_text(r.stdout)
        tmp.replace(f)
    return r.stdout


def snapshot(path, max_age=120):
    p = Path(path)
    if time.time() - p.stat().st_mtime > max_age:
        raise Fatal(f'{p} is older than {max_age}s (stale snapshot)')
    return json.loads(p.read_text())


