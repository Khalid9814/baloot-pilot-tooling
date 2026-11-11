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
