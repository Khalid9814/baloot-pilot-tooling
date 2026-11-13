# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os, shutil, time
p = "/home/khalid/work/codex-tasks/sknana-tools/cmdlink.sh"  # the MASTER copy: sknana's cmdlink self-updates from it
s = open(p).read()
start = s.index('      $SSH $R "cd $A3/baloot-state && ls focus-only.txt')
end = s.index("\n", start)
old = s[start:end]
keep = old[old.index("| tar xzf -"):]
new = ('      # Lesson 123 (owner continue for #1665 never reached sknana: the state list was a hand-kept whitelist): sync EVERY supervisor decision\n'
       '      # file; exclude only host-local / merge-brain state. A new marker is covered without editing this list again.\n'
       '      $SSH $R "cd $A3/baloot-state && tar czf - --exclude=./claims --exclude=./priority-queue --exclude=./dedicated-queue --exclude=\'./priority-task*\' '
       '--exclude=./current --exclude=\'./*.log\' --exclude=\'./ALERTS*\' --exclude=./sknana-log.txt --exclude=./gh-status.txt --exclude=\'./working-*\' '
       '--exclude=\'./ESCALATE-*\' --exclude=\'./botreq*\' --exclude=\'./ready-at-*\' --exclude=\'./gatepass-*\' --exclude=\'./arwait-*\' --exclude=\'./mainred-*\' '
       '--exclude=\'./load-paused-*\' --exclude=\'./*.tmp\' --exclude=./split-1688 --exclude=\'./choose-*\' --exclude=./merged --exclude=\'./*.lock\' ." ' + keep)
shutil.copy(p, p + ".bak-123.%d" % int(time.time()))
s = s[:start] + new + s[end:]
tmp = p + ".tmp"; open(tmp, "w").write(s); os.chmod(tmp, os.stat(p).st_mode); os.replace(tmp, p)
t = open("/home/khalid/work/baloot-autopilot3/rules/standing-lessons.md").read()
t = t.replace("cmdlink.sh ap3-sync now copies the whole state directory", "cmdlink.sh ap3-sync (master copy: codex-tasks/sknana-tools/cmdlink.sh on khalidWorks; sknana self-updates from it, so edits on sknana are overwritten) now copies the whole state directory")
open("/home/khalid/work/baloot-autopilot3/rules/standing-lessons.md", "w").write(t)
print("ok")
