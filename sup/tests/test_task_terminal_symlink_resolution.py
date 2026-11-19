import json,os,subprocess,sys,tempfile,time,fcntl,unittest
from pathlib import Path

SUP=Path(__file__).resolve().parents[1]
RAW=b'TASK_CODE: T\nEXPECTED_FILES: x.py\n'

class TerminalResolution(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.state=self.root/'state';(self.state/'task-terminal').mkdir(parents=True)
    def tearDown(self):self.tmp.cleanup()
    def record(self,**extra):
        row=dict(task_code='T',holds={},admitted=[]);row.update(extra);path=self.state/'task-terminal/T.json';path.write_text(json.dumps(row,sort_keys=True));return path
    def run_cli(self,*args,timeout=5):
        env=os.environ.copy();env.update(BALOOT_HOST='khalidWorks',BALOOT2_SHADOW='0')
        return subprocess.run([sys.executable,'-B',str(SUP/'task_terminal.py'),*map(str,args)],capture_output=True,text=True,timeout=timeout,env=env)
    def test_symlink_release_and_dangling_symlink_refuse(self):
        packet=self.root/'packet';packet.write_bytes(RAW)
        target=self.root/'outside.json';target.write_text(json.dumps(dict(task_code='T',holds={},admitted=[])))
        (self.state/'task-terminal/T.json').symlink_to(target)
        result=self.run_cli(self.state,packet);self.assertNotEqual(result.returncode,0);self.assertEqual(target.read_text(),json.dumps(dict(task_code='T',holds={},admitted=[])))
        (self.state/'task-terminal/T.json').unlink();(self.state/'task-terminal/T.json').symlink_to(self.root/'missing')
        result=self.run_cli(self.state,packet);self.assertNotEqual(result.returncode,0);self.assertIn('terminal task hold unreadable',result.stderr)
    def test_fifo_is_rejected_without_blocking(self):
        path=self.state/'task-terminal/T.json';os.mkfifo(path);reader=os.open(path,os.O_RDONLY|os.O_NONBLOCK);writer=os.open(path,os.O_WRONLY|os.O_NONBLOCK)
        os.write(writer,json.dumps(dict(task_code='T',holds={},admitted=[])).encode());os.close(writer)
        packet=self.root/'packet';packet.write_bytes(RAW)
        try:
            result=self.run_cli(self.state,packet,timeout=3)
            self.assertNotEqual(result.returncode,0);self.assertIn('terminal task hold unreadable',result.stderr)
        finally:os.close(reader)
    def test_identical_inode_replacement_under_lock_refuses_release(self):
        path=self.record();packet=self.root/'packet';packet.write_bytes(RAW)
        lockpath=self.state/'.claimlock.mutex';fd=os.open(lockpath,os.O_CREAT|os.O_RDWR,0o600);fcntl.flock(fd,fcntl.LOCK_EX)
        env=os.environ.copy();env.update(BALOOT_HOST='khalidWorks',BALOOT2_SHADOW='0')
        child=subprocess.Popen([sys.executable,'-B',str(SUP/'task_terminal.py'),str(self.state),str(packet)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=env)
        deadline=time.monotonic()+5
        try:
            while time.monotonic()<deadline:
                try:
                    if any(os.readlink(Path('/proc')/str(child.pid)/'fd'/name)==str(lockpath) for name in os.listdir(Path('/proc')/str(child.pid)/'fd')):break
                except (FileNotFoundError,PermissionError):pass
                time.sleep(.01)
            else:self.fail('release child did not open claim lock before deadline')
            old=path.stat().st_ino;replacement=path.with_suffix('.replacement');replacement.write_bytes(path.read_bytes());os.replace(replacement,path)
            self.assertNotEqual(old,path.stat().st_ino)
        finally:fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)
        _,stderr=child.communicate(timeout=5);self.assertNotEqual(child.returncode,0,stderr);self.assertEqual(json.loads(path.read_text())['admitted'],[])

if __name__=='__main__':unittest.main()
