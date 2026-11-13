# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
p = '/home/khalid/work/baloot-autopilot3/clean-runs.sh'
s = open(p).read()
old = '''  find "$nm" -maxdepth 1 -name '*.lock' -mtime +3 -delete'''
assert s.count(old) == 1
new = old + '''
  # Supervisor 2026-11-08 (lesson 47, sknana: /tmp had 140k entries and ~/.cache/baloot-npm grew without limit): per-PR npm
  # caches (npm_config_cache=/tmp/npm-cache-<pr>) and the shared Baloot npm cache were never cleaned. Remove per-PR caches
  # untouched for a day (none in use: a live run touches its cache) and shared-cache content files older than 7 days.
  find /tmp -mindepth 1 -maxdepth 1 -type d -name 'npm-cache-*' -mtime +0 -exec rm -rf {} + 2>/dev/null
  [ -d /home/khalid/.cache/baloot-npm ] && find /home/khalid/.cache/baloot-npm -type f -mtime +7 -delete 2>/dev/null'''
s = s.replace(old, new)
open(p, 'w').write(s)
open('/home/khalid/work/baloot-autopilot3/rules/standing-lessons.md', 'a').write('47. (2026-11-08, sknana disk) Every cache a task creates needs an owner that cleans it. Per-PR npm caches in /tmp and the shared ~/.cache/baloot-npm grew without limit (140k /tmp entries). clean-runs.sh now removes per-PR caches idle for a day and shared-cache files older than 7 days. Use $PWD/.autopilot/npm-cache (inside the run dir) for one-off caches so they go with the run.\n')
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T16:40Z sknana disk: big = ~/.cache/baloot-npm (removed), /tmp 140751 entries (stale >2d removed), ~/.cache/aqar-stage4-r3c (AQAR, untouched, owner asked). ROOT FIX lesson 47: clean-runs.sh deep clean also removes /tmp/npm-cache-* idle 1d and baloot-npm files >7d. sknana netwatch patch still hung (python on busy HDD).\n')
print('ok')
