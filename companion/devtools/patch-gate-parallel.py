"""Lesson 56: run independent gate.py steps concurrently (stdlib concurrent.futures), keeping setup steps as barriers.

Measured 2026-11-08: the serial gate needs ~40 min under load (sec04 test 806-921 s, typecheck-specs-moves 766 s,
verifier-targets 263-289 s, bot-drain 230-269 s, ...), so it hit the 2400 s limit and never finished for #1659.
"""
p = '/home/khalid/work/codex-tasks/devtools/gate_par_test.py'
s = open(p).read()

# 1) run_spec prints atomically (one block per command) so parallel output never interleaves
old_head = '''def run_spec(spec: CommandSpec, repo: Path, log_dir: Path | None = None, index: int = 0) -> CommandResult:
    print(f"\\nCOMMAND [{spec.label}]: {spec.display}", flush=True)'''
assert s.count(old_head) == 1, 'run_spec head'
new_head = '''_PRINT_LOCK = threading.Lock()


def run_spec(spec: CommandSpec, repo: Path, log_dir: Path | None = None, index: int = 0) -> CommandResult:
    """Run one command; its console block is printed in one piece (lesson 56: steps may run concurrently)."""
    buf: list[str] = []

    def print(*parts, flush: bool = False, **_kw):  # noqa: A001 - local shadow collects this command's block
        buf.append(" ".join(str(p) for p in parts))

    try:
        return _run_spec_inner(spec, repo, log_dir, index, print)
    finally:
        with _PRINT_LOCK:
            builtins.print("\\n".join(buf), flush=True)


def _run_spec_inner(spec: CommandSpec, repo: Path, log_dir: Path | None, index: int, print) -> CommandResult:  # noqa: A002
    print(f"\\nCOMMAND [{spec.label}]: {spec.display}", flush=True)'''
s = s.replace(old_head, new_head)

# 2) imports
assert 'import subprocess' in s
if 'import threading' not in s:
    s = s.replace('import subprocess', 'import subprocess\nimport threading\nimport builtins\nfrom concurrent.futures import ThreadPoolExecutor', 1)

# 3) scheduler replaces the serial list comprehension
old_run = '''    results = [run_spec(spec, repo, log_dir, i) for i, spec in enumerate(specs, 1)]'''
assert s.count(old_run) == 1, 'results line'
new_run = '''    results = run_specs(specs, repo, log_dir)'''
s = s.replace(old_run, new_run)

sched = '''

_BARRIER_RE = re.compile(r"(^|[\\s/])(npm (ci|install)|npm --prefix \\S+ (ci|install)|db:generate|prisma generate|generate:|build:|build-|tsc -b|--build\\b)")


def _is_barrier(spec: CommandSpec) -> bool:
    """Setup steps later steps depend on (install, generate, build) run alone, after everything before them."""
    text = f"{spec.label} {spec.display}"
    return bool(_BARRIER_RE.search(text)) or "prerequisite" in spec.label.lower()


def run_specs(specs: list[CommandSpec], repo: Path, log_dir: Path | None) -> list[CommandResult]:
    """Lesson 56: run independent steps concurrently between barriers. GATE_PARALLEL=1 restores the serial gate.

    Order of results always equals the order of specs, so reports and summaries are unchanged."""
    try:
        workers = max(1, int(os.environ.get("GATE_PARALLEL", "3")))
    except ValueError:
        workers = 1
    indexed = list(enumerate(specs, 1))
    if workers == 1:
        return [run_spec(spec, repo, log_dir, i) for i, spec in indexed]
    results: dict[int, CommandResult] = {}
    batch: list[tuple[int, CommandSpec]] = []

    def flush_batch() -> None:
        if not batch:
            return
        with ThreadPoolExecutor(max_workers=min(workers, len(batch))) as pool:
            futures = {i: pool.submit(run_spec, spec, repo, log_dir, i) for i, spec in batch}
            for i, fut in futures.items():
                results[i] = fut.result()
        batch.clear()

    for i, spec in indexed:
        if _is_barrier(spec):
            flush_batch()
            results[i] = run_spec(spec, repo, log_dir, i)
        else:
            batch.append((i, spec))
    flush_batch()
    return [results[i] for i, _ in indexed]
'''
marker = '\ndef render_summary('
assert s.count(marker) == 1
s = s.replace(marker, sched + marker)
open(p, 'w').write(s)
print('ok')
