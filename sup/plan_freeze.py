"""Release freeze domain policy shared by admissions and merges."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import re

DATES = {'PRELAUNCH-START-RECORD-PR','PRELAUNCH-END-AT-BETA-PR','PRELAUNCH-END-AT-STORE-PR'}


def allowed(sid, slice_=None):
    return (sid in DATES | {'LR130-EVIDENCE','LR106-GO-PACKET','OWN-LR130-LOOP-ESCALATION'} or
            bool(re.fullmatch(r'LR130-(?:REMEDIATE|REAUDIT)(?:-[1-3])?', sid)) or
            bool(slice_ and re.fullmatch(r'LR130-REMEDIATE(?:-[1-3])?', slice_.get('generated_by',''))))


def active(plan, started, done):
    # Admission records, live claims and open PR identities all count as start.
    return any(re.fullmatch(r'LR130-REAUDIT(?:-[1-3])?', s) for s in started) and not done('LR106-GO-PACKET')


def problem(plan, sid, started, done, exact_exception=False, round3_failed=False):
    if not active(plan, started, done):
        return None
    if round3_failed and sid != 'OWN-LR130-LOOP-ESCALATION':
        return 'round 3 non-clean: OWN-LR130-LOOP-ESCALATION required'
    s = next((s for s in plan['slices'] if s['slice_id'] == sid), None)
    if not allowed(sid, s) and not exact_exception:
        return 'release freeze: wait until LR106-GO-PACKET merges'
    return None
