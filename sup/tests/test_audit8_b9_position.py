"""Position deadline and interrupted publication tests, no model or network."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'sup'))
spec=importlib.util.spec_from_file_location('b9_position',ROOT/'sup/packet-position.py')
position=importlib.util.module_from_spec(spec);spec.loader.exec_module(position)


class Position(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.directory=self.root/'agreement';self.directory.mkdir();self.repo=self.root/'repo';self.repo.mkdir()
        self.inputs=self.directory/'inputs.md';self.inputs.write_text('```json\n'+json.dumps(dict(base='a'*40))+'\n```\n')
        self.evidence=self.root/'baloot-state/isolation/run1';self.evidence.mkdir(parents=True)
        self.fail_publish=True
    def argv(self,*extra):
        return ['packet-position.py','--agent','Codex','--directory',str(self.directory),'--repo',str(self.repo),'--model','fixture',*extra]
    def command(self,argv,**kw):
        argv=list(map(str,argv))
        if any('isolate.py' in a for a in argv):
            answer=Path(argv[argv.index('-o')+1]);meta=dict(base='a'*40,run_id='run1',author='Codex',inputs_sha256=position.sha(self.inputs))
            answer.write_text('```json\n'+json.dumps(meta)+'\n```\nPosition\n')
            (self.evidence/'answer.sha256').write_text(position.sha(answer))
            (self.evidence/'receipt.json').write_text('{}')
        elif any('safe-edit.py' in a for a in argv):
            if self.fail_publish:raise subprocess.CalledProcessError(1,argv)
            output,source=map(Path,argv[-2:])
            with output.open('x') as f:f.write(source.read_text())
        return subprocess.CompletedProcess(argv,0)
    def invoke(self):
        # Both old subprocess.run and the bounded owned runner use this external
        # adapter; actual evidence copy, staging, cleanup and retry stay real.
        with patch.object(position,'ROOT',self.root),patch.object(position,'git_command',side_effect=lambda a:['git',*a],create=True),patch.object(position.subprocess,'run',side_effect=self.command),patch.object(position,'run_owned',side_effect=self.command,create=True),patch.object(position,'verify',return_value={'run_id':'run1'}),patch.object(sys,'argv',self.argv()):
            return position.main()
    def test_F195_failed_publication_can_retry_without_replacing_completed_position(self):
        with self.assertRaises(subprocess.CalledProcessError):self.invoke()
        self.fail_publish=False
        self.assertEqual(self.invoke(),0)
        output=self.directory/'codex-position.md';original=output.read_bytes()
        with self.assertRaisesRegex(ValueError,'immutable'):self.invoke()
        self.assertEqual(output.read_bytes(),original)
    def test_F195_existing_incomplete_evidence_is_preserved_and_recoverable(self):
        orphan=self.directory/'codex-isolation';orphan.mkdir();(orphan/'partial').write_text('partial evidence')
        self.fail_publish=False;self.assertEqual(self.invoke(),0)
        self.assertTrue(list(self.directory.glob('.codex-isolation-incomplete-*')))
        self.assertTrue((self.directory/'codex-position.md').exists())
    def test_producer_receipts_follow_configured_isolation_state(self):
        state=self.root/'producer-state'
        self.evidence=state/'isolation/run1'
        self.evidence.mkdir(parents=True)
        self.fail_publish=False
        with patch.dict(os.environ, PILOT_ISOLATION_STATE=str(state)):
            self.assertEqual(self.invoke(),0)
        self.assertTrue((self.directory/'codex-isolation/receipt.json').is_file())
        self.assertTrue((self.directory/'codex-position.md').is_file())

    def test_F194_git_and_model_acquisition_both_have_an_overall_deadline(self):
        self.assertTrue(callable(getattr(position,'run_owned',None)))
        for phase in ['clone','position']:
            with self.subTest(phase=phase):
                start=time.monotonic()
                with self.assertRaises(subprocess.TimeoutExpired):
                    position.run_owned([sys.executable,'-c','import time;time.sleep(30)'],
                                       deadline=time.monotonic()+.25,phase=phase)
                self.assertLess(time.monotonic()-start,5)
    def test_F194_owned_cleanup_reaps_detached_grandchild_on_timeout(self):
        pidfile=self.root/'detached.pid'
        code='import subprocess,sys,time; p=subprocess.Popen([sys.executable,"-c","import time;time.sleep(30)"],start_new_session=True);open(sys.argv[1],"w").write(str(p.pid));time.sleep(30)'
        self.assertTrue(callable(getattr(position,'run_owned',None)))
        with self.assertRaises(subprocess.TimeoutExpired):
            position.run_owned([sys.executable,'-c',code,str(pidfile)],deadline=time.monotonic()+1,phase='position')
        self.assertTrue(pidfile.is_file());pid=int(pidfile.read_text())
        self.assertFalse(Path('/proc',str(pid)).exists(),'detached grandchild leaked')


if __name__=='__main__':unittest.main()
