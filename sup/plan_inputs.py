"""Existing claim/queue readers shared by the chooser."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
def read_texts(paths):
    out = []
    for p in paths:
        try:
            out.append((p, p.read_text(encoding='utf-8', errors='replace'), p.stat().st_mtime))
        except FileNotFoundError:
            continue  # vanished between listing and reading (claim released)
    return out


def claim_files(state):
    fs = sorted((state / 'claims').glob('*')) if (state / 'claims').is_dir() else []
    return sorted((state/'task-leases').glob('*.md')) + [f for f in fs if f.is_file()] + sorted(state.glob('priority-task.inflight-*.md')) + \
        [f for f in [state / 'priority-task.md'] if f.is_file()]


def queue_files(state):
    fs = []
    for q in ('priority-queue', 'dedicated-queue'):
        if (state / q).is_dir():
            fs += sorted((state / q).glob('*.md'))
    return fs + sorted(state.glob('priority-task.inflight-*.md')) + [f for f in [state / 'priority-task.md'] if f.is_file()]


