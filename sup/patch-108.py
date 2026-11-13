# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
B = "/home/khalid/work/baloot-autopilot3/"
ts = int(time.time())
shutil.copy("/home/khalid/work/aqar-autopilot/resolve_json3.py", B + "resolve_json3.py")  # read-only copy from Aqar
p = B + "premerge.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-108.{ts}")
anchor = "resolve_count_conflicts() {"
assert s.count(anchor) == 1
s = s.replace(anchor, '''# Lesson 108 (Aqar transfer item 8): hand-maintained JSON files (module.json registries, file-size/typecheck baselines, CI execution
# plan, task lifecycle) conflict whenever two PRs add entries. They are merged by structure with resolve_json3.py (key by key, list
# rows by id); only a key both sides changed differently stays a real conflict for Codex. package.json / lockfiles / generated
# files are never auto-merged (dependency changes are governed; generated files are regenerated).
resolve_structured_conflicts() {
  local f d; d="$(dirname "${BASH_SOURCE[0]}")"
  for f in $(git diff --name-only --diff-filter=U); do
    printf '%s\\n' "$f" | grep -qE "$GENERATED_RE" && continue
    case "$f" in
      package.json|*/package.json|package-lock.json|*/package-lock.json|*.lock|*/generated/*) continue ;;
      *.json)
        python3 -B -S "$d/resolve_json3.py" "$f" 2>/dev/null | grep -q '^RESOLVED' && git add "$f" && STRUCT_RESOLVED="$STRUCT_RESOLVED $f" ;;
    esac
  done
  return 0
}
STRUCT_RESOLVED=""
''' + anchor)
n = s.count("    resolve_count_conflicts\n")
s = s.replace("    resolve_count_conflicts\n", "    resolve_count_conflicts\n    resolve_structured_conflicts\n")
n2 = s.count("  resolve_count_conflicts\n  ")
s = s.replace("\n  resolve_count_conflicts\n", "\n  resolve_count_conflicts\n  resolve_structured_conflicts\n")
open(p, "w").write(s)
p = B + "rules/standing-lessons.md"; t = open(p).read()
t += '''
108. **(2026-11-09, Aqar transfer item 8) Structured files are merged by structure.** premerge.sh runs resolve_json3.py (copied from Aqar) on every conflicted hand-maintained JSON file: objects key by key, object lists by an id key, scalar lists as additions/removals, output only when the serialisation is unchanged. Only a key both sides changed differently stays a real conflict. package.json, lockfiles and generated files are excluded. The most frequent Baloot conflicts were apps/api/src/*/module.json and scripts/file-size-budget.baseline.json.
'''
open(p, "w").write(t)
print("ok", n, n2)
