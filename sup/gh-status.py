# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    print("UNKNOWN"); sys.exit()
want = {"Actions", "API Requests", "Pull Requests", "Git Operations", "Webhooks"}
bad = ["%s=%s" % (c["name"], c["status"]) for c in d.get("components", []) if c.get("name") in want and c.get("status") != "operational"]
inc = "; ".join(i.get("name", "") for i in d.get("incidents", []))[:200]
print(("OUTAGE " + " ".join(bad) + (" | " + inc if inc else "")) if bad else "OK")
