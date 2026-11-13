# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
p = "/home/khalid/work/codex-tasks/devtools/gate_slot_run.py"
s = open(p).read(); shutil.copy(p, p + f".bak-81.{int(time.time())}")
old = '    tmp = tempfile.mkdtemp(prefix="gate-tmp-", dir="/tmp")\n'
new = ('    # Lesson 81 (owner 2026-11-09 «مهب قلت تستخدم الذاكرة اسرع؟»): test temp files go to RAM (/dev/shm) when >= 6 GB is free there;\n'
       '    # tests create thousands of temp dirs (authoritative-boundary-*). Disk /tmp otherwise.\n'
       '    base = "/tmp"\n'
       '    try:\n'
       '        st = os.statvfs("/dev/shm")\n'
       '        if st.f_bavail * st.f_frsize >= 6 * 1024 ** 3:\n'
       '            base = "/dev/shm"\n'
       '    except OSError:\n'
       '        pass\n'
       '    tmp = tempfile.mkdtemp(prefix="gate-tmp-", dir=base)\n')
assert s.count(old) == 1
s = s.replace(old, new)
open(p, "w").write(s)
print("ok")
