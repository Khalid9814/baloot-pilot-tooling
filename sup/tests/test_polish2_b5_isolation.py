"""Shadow observer lifecycle, with fake tracers and real owned tasks only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import isolate


class Shadow(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.bin=self.root/'bin';self.bin.mkdir();self.evidence=self.root/'evidence';self.evidence.mkdir()
        self.env=dict(os.environ,PATH=str(self.bin)+':'+os.environ['PATH'])
        self.count=self.root/'executions'
        self.task=[sys.executable,'-c','from pathlib import Path;import sys;p=Path(sys.argv[1]);p.write_text(p.read_text()+"once\\n" if p.exists() else "once\\n");sys.exit(7)',str(self.count)]

    def tracer(self, body):
        p=self.bin/'strace';p.write_text('#!'+sys.executable+'\n'+body);p.chmod(0o755)

    def run_shadow(self, limit=4096):
        self.assertTrue(callable(getattr(isolate,'shadow_worker',None)))
        script='import sys;sys.path.insert(0,sys.argv[1]);from isolate import shadow_worker;sys.exit(shadow_worker(sys.argv[4:],sys.argv[2],int(sys.argv[3])))'
        command=[sys.executable,'-c',script,str(Path(isolate.__file__).parent),str(self.evidence),str(limit),*self.task]
        process=isolate.guarded_popen(command,shadow=True,env=self.env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        self.addCleanup(lambda:isolate.close_control(process))
        return process

    def test_g153_preflight_uses_the_production_flag_and_syscall_dialect(self):
        self.tracer('import sys\nsys.exit(2 if "--decode-pids=pidns" in sys.argv else 0)\n')
        with patch.dict(os.environ,self.env),patch.object(isolate.shutil,'which',side_effect=lambda n:str(self.bin/n)):
            self.assertIsNotNone(isolate.preflight(self.evidence,network=False))

    def test_g153_failed_real_tracer_launch_runs_original_exactly_once(self):
        self.tracer('raise SystemExit(2)\n')
        p=self.run_shadow();_,err=p.communicate(timeout=8)
        self.assertEqual(p.returncode,7,err.decode())
        self.assertEqual(self.count.read_text(),'once\n')
        self.assertIn('INCOMPLETE', (self.evidence/'shadow-incomplete.txt').read_text())

    def test_g154_primary_exit_does_not_wait_for_background_descendant(self):
        pidfile=self.root/'background'
        self.tracer('''import os,subprocess,sys,time
args=sys.argv[1:]; i=args.index('-e'); command=args[i+2:]
bg=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)'])
open('''+repr(str(pidfile))+''','w').write(str(bg.pid))
p=subprocess.Popen(command);p.wait();bg.wait()
''')
        p=self.run_shadow();_,err=p.communicate(timeout=8)
        self.assertEqual(p.returncode,7,err.decode())
        self.assertFalse(Path('/proc',pidfile.read_text()).exists(),'owned background process leaked')
        self.assertEqual(self.count.read_text(),'once\n')

    def test_g155_active_trace_capture_is_bounded_without_interrupting_task(self):
        self.tracer('''import os,subprocess,sys
args=sys.argv[1:]; target=args[args.index('-o')+1]; i=args.index('-e'); command=args[i+2:]
with open(target,'w') as out:
 for n in range(3000):out.write('123 1.000 openat(AT_FDCWD, "x", O_RDONLY) = 3\\n')
p=subprocess.run(command);sys.exit(p.returncode)
''')
        p=self.run_shadow(limit=1024);_,err=p.communicate(timeout=8)
        self.assertEqual(p.returncode,7,err.decode())
        self.assertLessEqual(sum(x.stat().st_size for x in self.evidence.glob('trace.*')),1024)
        self.assertTrue((self.evidence/'shadow-trace-capped.txt').exists())
        self.assertEqual(self.count.read_text(),'once\n')

    def test_g155_abandoned_shadow_is_reclaimed_but_live_owner_is_kept(self):
        import psutil
        for name,pid in [('dead',999999999),('live',os.getpid())]:
            d=self.root/name;d.mkdir();(d/'trace.1').write_text('raw')
            (d/'owner.json').write_text(json.dumps(dict(mode='shadow',processes=[dict(pid=pid,created=psutil.Process(pid).create_time() if pid==os.getpid() else 0)])))
        isolate.rotate_shadow(self.root)
        self.assertFalse((self.root/'dead').exists())
        self.assertTrue((self.root/'live/trace.1').exists())
