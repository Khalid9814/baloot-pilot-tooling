# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os, shutil, time
B = "/home/khalid/work/baloot-autopilot3/"
p = B + "prep.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-128.{int(time.time())}")
old = '''    codex_run "$W/repo" "$W/fix.md" "$W/fix.out"
'''
new = '''    codex_run "$W/repo" "$W/fix.md" "$W/fix.out"
    # Lesson 128 (#1665: the owner-approved sysctl line was in guidance r10 but two rounds fixed only the newest review finding):
    # supervisor requirements are VERIFIED, not hoped for. baloot-state/required-<pr>.txt holds "path<TAB>exact text" lines; after the
    # round each must be present in the working tree. Missing -> one more agent run with the unmet items at the top; still missing ->
    # escalate (never push a round that ignores a supervisor/owner requirement).
    if [ -s "$S/required-$fixpr.txt" ]; then
      _unmet() { while IFS=$'\\t' read -r _rp _rt; do [ -n "$_rp" ] || continue; grep -qF -- "$_rt" "$_rp" 2>/dev/null || printf '%s\\t%s\\n' "$_rp" "$_rt"; done < "$S/required-$fixpr.txt"; }
      _um=$(_unmet)
      if [ -n "$_um" ]; then
        { echo "UNMET SUPERVISOR/OWNER REQUIREMENTS (lesson 128) - apply these EXACTLY now, before anything else, then commit:"; printf '%s\\n' "$_um" | sed 's/\\t/ must contain: /'; echo; cat "$W/fix.md"; } > "$W/fix-req.md"
        log "PR #$fixpr: round left supervisor requirements unmet; re-running the agent on them (lesson 128)"
        codex_run "$W/repo" "$W/fix-req.md" "$W/fix-req.out"
        _um=$(_unmet)
        if [ -n "$_um" ]; then
          gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
          { echo "# PR #$fixpr: supervisor requirements still unmet after a dedicated run (lesson 128)"; printf '%s\\n' "$_um"; } > "$S/evidence-$fixpr.md"
          echo "$fixpr required-unmet $S/evidence-$fixpr.md" > "$S/ESCALATE-$fixpr"; mirror_esc "$fixpr"
          log "PR #$fixpr: requirements still unmet; escalated"; exit 0
        fi
      fi
    fi
'''
assert s.count(old) == 1, s.count(old)
s = s.replace(old, new)
tmp = p + ".tmp"; open(tmp, "w").write(s); os.chmod(tmp, os.stat(p).st_mode); os.replace(tmp, p)
open(B + "baloot-state/required-1665.txt", "w").write(".github/workflows/stab-001a-qualification-ci.yml\tsudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0\n")
t = open(B + "rules/standing-lessons.md").read()
t += '''
128. **(2026-11-09, #1665: an owner-approved line stayed unapplied for two rounds because each round fixed only the newest review finding) Supervisor and owner requirements are checked by the pilot, not left to the agent's attention.** baloot-state/required-<pr>.txt ("path<TAB>exact text") is verified after every fix round; an unmet line triggers one dedicated agent run with the unmet items first, and still-unmet escalates instead of pushing. Every guidance that demands an exact change also writes its required-<pr>.txt line.
'''
open(B + "rules/standing-lessons.md", "w").write(t)
print("ok")
