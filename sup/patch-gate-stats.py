# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
g = "/home/khalid/work/codex-tasks/devtools/gate.py"
s = open(g).read(); shutil.copy(g, g + f".bak-86.{int(time.time())}")
old = '    gate_speed.write_baseline_out(results, head_sha)\n'
new = ('    gate_speed.write_baseline_out(results, head_sha)\n'
       '    gate_speed.record_stats(head_sha, results, _skipped)\n')
assert s.count(old) == 1
s = s.replace(old, new)
open(g, "w").write(s)
p = "/home/khalid/work/codex-tasks/devtools/gate_speed.py"
s = open(p).read(); shutil.copy(p, p + f".bak-86.{int(time.time())}")
s += '''

# ---- Lesson 86 (owner: keep the exact-tree cache and develop it with measurement) ------------------------------------------
import codecs
import errno
import stat
import tempfile

STATS_FILE = Path(os.environ.get("BALOOT_GATE_STATS", "/home/khalid/work/baloot-autopilot3/baloot-state/gate-speed-stats.tsv"))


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
        line = "\\t".join([time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), os.environ.get("BALOOT_HOST", "khalidWorks"),
                          head_sha[:12], str(len(results)), str(len(cached)), f"{saved:.0f}", str(area_skipped), str(len(pre)), f"{ran:.0f}"])
        with STATS_FILE.open("a") as f:
            f.write(line + "\\n")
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
'''
open(p, "w").write(s)
print("ok")
