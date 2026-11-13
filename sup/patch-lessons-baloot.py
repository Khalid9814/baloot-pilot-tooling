# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
p = "/home/khalid/work/baloot-autopilot3/rules/standing-lessons.md"; s = open(p).read()
lines = s.split("\n")
def repl(prefix, text):
    idx = [i for i, l in enumerate(lines) if l.startswith(prefix)]
    assert len(idx) == 1, prefix
    lines[idx[0]] = text
repl("6. ", "6. Real PostgreSQL specs (*.real-postgres.spec.ts) must actually RUN (0 skipped) in the CI lane that provides the database; prove it with that lane's output. Use the variable the lane exports (stab-001a: STAB001A_REAL_DATABASE_URL, disposable loopback DB) and keep the fail-closed safety guard. A spec that skips inside its own lane is a vacuous pass (P1).")
repl("11. ", "11. Conditional skips (Baloot convention, checked on main 2026-11-07: 74 uses): `describe.skipIf(!databaseUrl)` in real-postgres specs is the repo's way to keep them out of non-database lanes; do not strip it from other specs. Never ADD a skip/skipIf/runIf/.todo/.only that lets a test pass without running in a lane that is required to run it (see lesson 6).")
repl("12. ", "12. Shared CI database: specs in the same lane may share one disposable PostgreSQL database. Never assume an empty table or a global count; scope every query/assertion to rows the test created (unique ids/markers, a cursor taken at test start). Jobs that process every row (sweepers, claim-all): assert only on test-created ids.")
shutil.copy(p, p + ".bak-bl" + time.strftime("%H%M")); open(p, "w").write("\n".join(lines)); print("ok")
