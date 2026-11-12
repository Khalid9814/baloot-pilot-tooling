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
        self.inputs=self.directory/'inputs.md';self.inputs.write_text('```json\n'+json.dumps(dict(base='a'*40, primary_evidence=[]))+'\n```\n')
        self.evidence=self.root/'baloot-state/isolation/run1';self.evidence.mkdir(parents=True)
        self.metadata=dict(base='a'*40,run_id='run1',author='Codex',inputs_sha256=position.sha(self.inputs),
                           instance_id='instance1',time='2026-11-12T20:41:04Z')
        self.config=dict(profile='position',run_id='run1',position_agent='Codex',instance_id='instance1',
                         position_time=self.metadata['time'],position=dict(base='a'*40,inputs_sha256=position.sha(self.inputs)))
        (self.evidence/'config.json').write_text(json.dumps(self.config))
        self.fail_publish=True
    def argv(self,*extra):
        return ['packet-position.py','--agent','Codex','--directory',str(self.directory),'--repo',str(self.repo),'--model','fixture',*extra]
    def command(self,argv,**kw):
        argv=list(map(str,argv))
        if any('isolate.py' in a for a in argv):
            answer=Path(argv[argv.index('-o')+1]);meta=self.metadata
            answer.write_text('```json\n'+json.dumps(meta)+'\n```\nPosition\n')
            (self.evidence/'answer.sha256').write_text(position.sha(answer))
            (self.evidence/'receipt.json').write_text('{}')
            (self.evidence/'config.json').write_text(json.dumps(self.config))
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

    def test_rejected_binding_keeps_raw_answer_out_of_position(self):
        original = self.command
        def bad_binding(argv, **kwargs):
            result = original(argv, **kwargs)
            if any('isolate.py' in str(a) for a in argv):
                (self.evidence/'answer.sha256').write_text('wrong hash')
            return result
        with patch.object(self, 'command', side_effect=bad_binding):
            with self.assertRaisesRegex(ValueError, 'binding differs'):
                self.invoke()
        rejected = self.directory/'codex-position.rejected.md'
        raw = rejected.read_bytes()
        self.assertIn(b'Position\n', raw)
        self.assertEqual(rejected.stat().st_mode & 0o777, 0o444)
        self.assertFalse((self.directory/'codex-position.md').exists())
        self.assertFalse((self.directory/'codex-isolation').exists())

    def test_revision_publication_checks_its_own_context_and_run(self):
        context=dict(round=2,positions=dict(Codex='my previous position',Claude='other previous position'),pilot_scope={})
        revision=self.directory/'revision.json';revision.write_text(json.dumps(context))
        self.config['position'].update(round=2,revision_sha256=position.sha(revision))
        (self.evidence/'config.json').write_text(json.dumps(self.config))
        self.fail_publish=False
        self.assertEqual(self.invoke(),0)
        output=self.directory/'codex-position.md'
        # A correctly hashed answer still cannot claim another run, instance,
        # agent, time or input digest, or consume changed previous positions.
        for field in ('run_id','instance_id','author','time','inputs_sha256'):
            with self.subTest(field=field):
                original=output.read_bytes();meta=dict(self.metadata,**{field:'forged'})
                output.write_text('```json\n'+json.dumps(meta)+'\n```\nPosition\n')
                (self.evidence/'answer.sha256').write_text(position.sha(output))
                with patch.object(position,'verify',return_value={'run_id':'run1'}), self.assertRaisesRegex(ValueError,'binding differs: '+field):
                    position.verify_position_answer(output,self.evidence,self.directory,'Codex')
                output.write_bytes(original)
        (self.evidence/'answer.sha256').write_text(position.sha(output))
        context['positions']['Claude']='changed other position';revision.write_text(json.dumps(context))
        with patch.object(position,'verify',return_value={'run_id':'run1'}), self.assertRaisesRegex(ValueError,'binding differs: position'):
            position.verify_position_answer(output,self.evidence,self.directory,'Codex')

    def test_repeated_rejections_never_overwrite_evidence(self):
        source = self.root/'answer'
        destination = self.directory/'claude-position.rejected.md'
        source.write_bytes(b'first\r\n')
        first = position.retain_rejected(source, destination)
        source.write_bytes(b'second\n')
        second = position.retain_rejected(source, destination)
        self.assertNotEqual(first, second)
        self.assertEqual(first.read_bytes(), b'first\r\n')
        self.assertEqual(second.read_bytes(), b'second\n')
        self.assertEqual(position.retain_rejected(source, destination), second)
        self.assertEqual(first.stat().st_mode & 0o777, 0o444)
        self.assertEqual(second.stat().st_mode & 0o777, 0o444)

    def test_F194_git_and_model_acquisition_both_have_an_overall_deadline(self):
        self.assertTrue(callable(getattr(position,'run_owned',None)))
        for phase in ['clone','position']:
            with self.subTest(phase=phase):
                start=time.monotonic()
                with self.assertRaises(subprocess.TimeoutExpired):
                    position.run_owned([sys.executable,'-c','import time;time.sleep(30)'],
                                       deadline=time.monotonic()+.25,phase=phase)
                self.assertLess(time.monotonic()-start,5)

    def test_real_owned_runner_captures_refusal_without_pipe_deadlock(self):
        reason = 'ISOLATION REFUSED: actual access escaped the declared sandbox surface\n'
        code = 'import sys;sys.stderr.write("x"*131072+"\\n"+'+repr(reason)+');sys.exit(125)'
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            position.run_owned([sys.executable,'-c',code],time.monotonic()+5,'position')
        self.assertEqual(caught.exception.returncode,125)
        self.assertTrue(caught.exception.stderr.endswith(reason))
        self.assertEqual(len(caught.exception.stderr),131073+len(reason))

    def test_timeout_captures_stderr_emitted_during_owned_cleanup(self):
        from unittest.mock import Mock
        process = Mock()
        process.wait.side_effect = [subprocess.TimeoutExpired('position',.25), 0]
        reason = b'ISOLATION REFUSED: cleanup refusal\n'
        def close(child):
            self.assertIs(child,process)
            launched.call_args.kwargs['stderr'].write(reason)
        with patch.object(position,'guarded_popen',return_value=process) as launched, \
                patch.object(position,'close_control',side_effect=close), \
                self.assertRaises(subprocess.TimeoutExpired) as caught:
            position.run_owned(['fixture'],time.monotonic()+.25,'position')
        self.assertEqual(caught.exception.stderr,reason.decode())

    def test_failure_record_retains_real_stderr_for_nonzero_and_timeout(self):
        reason = 'ISOLATION REFUSED: actual access escaped the declared sandbox surface\n'
        for error in (subprocess.CalledProcessError(125,['isolate'],stderr=reason),
                      subprocess.TimeoutExpired(['isolate'],1,stderr=reason.encode()),
                      KeyError('missing position metadata')):
            with self.subTest(error=error), patch.object(position,'acquire',side_effect=error), \
                    patch.object(sys,'argv',self.argv()), self.assertRaises(type(error)):
                position.main()
            record = json.loads((self.directory/'.codex-position-failure.json').read_text())
            self.assertEqual(record['status'],'POSITION_FAILED')
            self.assertEqual(record['agent'],'Codex')
            self.assertEqual(record['reason'],position.failure_reason(error))
            if not isinstance(error,KeyError): self.assertIn(reason,record['reason'])
    def test_F194_owned_cleanup_reaps_detached_grandchild_on_timeout(self):
        pidfile=self.root/'detached.pid'
        code='import subprocess,sys,time; p=subprocess.Popen([sys.executable,"-c","import time;time.sleep(30)"],start_new_session=True);open(sys.argv[1],"w").write(str(p.pid));time.sleep(30)'
        self.assertTrue(callable(getattr(position,'run_owned',None)))
        with self.assertRaises(subprocess.TimeoutExpired):
            position.run_owned([sys.executable,'-c',code,str(pidfile)],deadline=time.monotonic()+1,phase='position')
        self.assertTrue(pidfile.is_file());pid=int(pidfile.read_text())
        self.assertFalse(Path('/proc',str(pid)).exists(),'detached grandchild leaked')


if __name__=='__main__':unittest.main()
