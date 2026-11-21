"""Legacy v5 receipt verifier, retained for existing regression fixtures only."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import re
from pathlib import Path
from plan_records import sha

def sha256_file(p):return sha(Path(p).read_bytes())

def verify_receipt(path, files, cases, raw=None):
    """Problems that keep the receipt from authorizing enforcement_status VERIFIED ([] = valid)."""
    try:
        if raw is None:
            from plan_receipt import snapshot
            raw=snapshot(path)
        text = raw.decode('utf-8')
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return [f'receipt unreadable: {exc}']
    lines = text.splitlines()
    probs = []
    if 'STATUS: FINAL' not in lines:
        probs.append('receipt STATUS is not FINAL (a DRAFT never authorizes VERIFIED)')
    commit_rows = [l for l in lines if l.startswith('PILOT_COMMIT:')]
    if len(commit_rows) != 1 or not re.fullmatch(r'PILOT_COMMIT: [0-9a-f]{7,40}', commit_rows[0]):
        probs.append('exactly one canonical PILOT_COMMIT: <hex> line required')
    for f in files:
        want = [l.split()[1] for l in lines if l.startswith('PILOT_FILE_SHA256: ') and len(l.split()) == 3 and l.split()[2] == str(f)]
        try:
            have = sha256_file(f)
        except OSError:
            probs.append(f'pilot file missing: {f}')
            continue
        if want != [have]:
            probs.append(f'PILOT_FILE_SHA256 for {f} missing or not the current file')
    for c in cases:
        if not any(re.fullmatch(rf'CASE_{c}: PASS \S.*', l) for l in lines):
            probs.append(f'no CASE_{c}: PASS <evidence> line')
    rv = [l[len('INDEPENDENT_REVIEWER:'):].strip() for l in lines if l.startswith('INDEPENDENT_REVIEWER:')]
    if len(rv) != 1 or not rv[0] or re.search(r'[<>]|TBD|PLACEHOLDER|PENDING', rv[0], re.I):
        probs.append('INDEPENDENT_REVIEWER missing or a placeholder')
    return probs
