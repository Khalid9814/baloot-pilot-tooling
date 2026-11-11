import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    print("UNKNOWN"); sys.exit()
want = {"Actions", "API Requests", "Pull Requests", "Git Operations", "Webhooks"}
bad = ["%s=%s" % (c["name"], c["status"]) for c in d.get("components", []) if c.get("name") in want and c.get("status") != "operational"]
inc = "; ".join(i.get("name", "") for i in d.get("incidents", []))[:200]
print(("OUTAGE " + " ".join(bad) + (" | " + inc if inc else "")) if bad else "OK")
