# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time, re
ts = time.strftime("%H%M")
B = "/home/khalid/work/baloot-autopilot3/"
def edit(name, pairs):
    p = B + name; s = open(p).read(); o = s
    for old, new in pairs:
        assert old in s, (name, old[:60])
        s = s.replace(old, new)
    shutil.copy(p, p + ".bak-rv" + ts); open(p, "w").write(s); print("ok", name)
RULES = "/home/khalid/work/codex-tasks/SUPERVISOR_RULES.md"
edit("baloot.sh", [
    ("docs/ops/SUPERVISOR_RULES.md", RULES),
    ('bash "$D/nm-cache.sh" "$W/repo" root > "$W/npm-ci.log" 2>&1 || log "npm ci failed (continuing)"  # shared node_modules cache\n',
     'bash "$D/nm-cache.sh" "$W/repo" root > "$W/npm-ci.log" 2>&1 || log "npm ci failed (continuing)"  # shared node_modules cache\n'
     'bash "$D/nm-cache.sh" "$W/repo/apps/api" api >> "$W/npm-ci.log" 2>&1 || log "apps/api npm ci failed (continuing)"  # Baloot: verifier/tests need apps/api deps (zod)\n'),
])
edit("prep.sh", [("docs/ops/SUPERVISOR_RULES.md", RULES)])
edit("mergegate.sh", [("docs/ops/SUPERVISOR_RULES.md", RULES)])
p = B + "route-model.sh"; s = open(p).read()
old = [l for l in s.splitlines() if l.startswith("SENS='")][0]
new = r"""SENS='^apps/api/prisma/|^apps/api/src/(auth|platform|db|game|realtime|privacy)|^packages/(rule-engine|game-protocol|shared-types)/src/|^docs/rules/|^docs/agents/|(^|/)AGENTS\.md$|^CLAUDE\.md$|^\.codex/|^\.github/|^eslint\.config|(^|/)package-lock\.json$|^\.gitattributes$|(^|/)(auth|otp|identity|session)[-_./]|privacy|hidden|secret|crypto|^scripts/verify-'"""
shutil.copy(p, p + ".bak-rv" + ts); open(p, "w").write(s.replace(old, new)); print("ok route-model.sh")
