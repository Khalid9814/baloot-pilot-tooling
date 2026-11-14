"""Security regression probes; fixtures never read login contents or call a model."""
import contextlib
import io
import json
import os
from pathlib import Path
import socket
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from sup.tests.support.prep_source import read_prep; from sup.checks.baloot_source import read_shell
SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import isolate
from isolation_policy import digest, sandbox, visible, TASK_HOSTS, POSITION_HOSTS, BWRAP_FLAGS, outer_arguments, surface
from isolation_proxy import Proxy, authority, client_hello, public_addresses
from isolation_audit import access_events, seal, trace_complete, verify, verify_commands


def fixture_config(root):
    config = dict(version=2, codex_home='/run/sol-codex-fixture', cwd=str(root / 'task'), home='/home/agent',
                profile='task', hosts=sorted(TASK_HOSTS), ro=['/usr', '/lib', '/cache/npm'],
                login=['/home/agent/.codex/auth.json', '/home/agent/.codex/config.toml'],
                dependency_trees=[], cli='/tools/codex.js', flags=[], sources={})
    config.update(surface(config))
    return config


def hello(host):
    host = host.encode()
    names = b'\x00' + len(host).to_bytes(2, 'big') + host
    sni = len(names).to_bytes(2, 'big') + names
    extensions = b'\x00\x00' + len(sni).to_bytes(2, 'big') + sni
    body = b'\x03\x03' + b'\0'*32 + b'\0' + b'\0\x02\x13\x01' + b'\x01\0'
    body += len(extensions).to_bytes(2, 'big') + extensions
    handshake = b'\x01' + len(body).to_bytes(3, 'big') + body
    return b'\x16\x03\x01' + len(handshake).to_bytes(2, 'big') + handshake


from sup.tests.support.isolation.policy import PolicyMethods


class PolicyTests(PolicyMethods, unittest.TestCase):
    _test_api = sys.modules[__name__]
    def test_tls_sni_decoded_without_payload_logging(self):
        class Input:
            def __init__(self): self.stream = io.BytesIO(hello('registry.npmjs.org'))
            def recv(self, size): return self.stream.read(size)
        raw, host = client_hello(Input())
        self.assertEqual(host,'registry.npmjs.org')
        self.assertEqual(raw,hello(host))

    def test_plaintext_not_tunneled(self):
        class Input:
            def __init__(self): self.stream = io.BytesIO(b'GET / HTTP/1.1\r\n')
            def recv(self, size): return self.stream.read(size)
        with self.assertRaises(ValueError):client_hello(Input())


class TLSParserEdgeTests(unittest.TestCase):
    def parse(self, data, short=False):
        class Input:
            def __init__(self):self.stream=io.BytesIO(data)
            def recv(self,n):return self.stream.read(min(n,1) if short else n)
        return client_hello(Input())

    def extensions(self, extensions):
        body=hello('github.com')[9:50]+len(extensions).to_bytes(2,'big')+extensions
        handshake=b'\x01'+len(body).to_bytes(3,'big')+body
        return b'\x16\x03\x01'+len(handshake).to_bytes(2,'big')+handshake

    def test_tcp_fragmentation_is_supported(self):
        self.assertEqual(self.parse(hello('GITHUB.COM'),True)[1],'github.com')

    def test_every_truncation_refuses(self):
        data=hello('github.com')
        for end in range(len(data)):
            with self.subTest(end=end),self.assertRaises(ValueError):self.parse(data[:end])

    def test_duplicate_absent_malformed_or_encrypted_sni_refuses(self):
        ext=hello('github.com')[52:]
        malformed=bytearray(ext);malformed[5]^=1  # server-name list length
        multiple=ext[:4]+(len(ext)-2).to_bytes(2,'big')+ext[6:]+b'\0\0'
        for extensions in (b'',ext+ext,bytes(malformed),multiple,
                           ext+b'\xfe\x0d\0\0',ext+b'\0',ext+b'\0\x01\0\x05x'):
            with self.subTest(extensions=extensions),self.assertRaises(ValueError):
                self.parse(self.extensions(extensions))

    def test_invalid_vectors_versions_record_and_names_refuse(self):
        data=hello('github.com')
        for offset in (0,1,9,43,44,48,50):
            changed=bytearray(data);changed[offset]=255
            with self.subTest(offset=offset),self.assertRaises(ValueError):self.parse(bytes(changed))
        for host in ('','github.com.','-github.com','github..com','x'*64+'.com','github.com'+'\0evil'):
            with self.subTest(host=host),self.assertRaises(ValueError):self.parse(hello(host))
        with self.assertRaises(ValueError):self.parse(b'\x16\x03\x01\xff\xff')

    def test_sni_mismatch_denies_before_any_remote_socket_without_network(self):
        from isolation_proxy import Handler
        from types import SimpleNamespace
        from unittest.mock import Mock
        class Client:
            def __init__(self):
                self.stream=io.BytesIO(b'CONNECT github.com:443 HTTP/1.1\r\n\r\n'+hello('example.com'))
                self.sent=[]
            def recv(self,n):return self.stream.read(n)
            def sendall(self,data):self.sent.append(data)
            def settimeout(self,n):pass
        client=Client()
        server=SimpleNamespace(lock=threading.Lock(),active=set(),hosts=TASK_HOSTS,event=Mock())
        with patch('isolation_proxy.public_addresses',return_value=[(2,1,6,'',('8.8.8.8',443))]), \
             patch('isolation_proxy.socket.socket') as remote:
            Handler(client,None,server)
            remote.assert_not_called()
        self.assertIn(b'403',client.sent[-1])
        self.assertEqual(server.event.call_args.args[0],'deny')

    def test_aborted_connect_and_tls_parse_errors_are_not_host_denies(self):
        from isolation_proxy import Handler
        from types import SimpleNamespace
        from unittest.mock import Mock
        for data in (b'CONNECT chatgpt.com:443 HTTP/1.1\r\n\r\n',
                     b'CONNECT chatgpt.com:443 HTTP/1.1\r\n',
                     b'GET chatgpt.com:443 HTTP/1.1\r\n\r\n'):
            client=Mock();stream=io.BytesIO(data);client.recv.side_effect=stream.read
            server=SimpleNamespace(lock=threading.Lock(),active=set(),hosts=TASK_HOSTS,event=Mock())
            with patch('isolation_proxy.public_addresses',return_value=[(2,1,6,'',('8.8.8.8',443))]),patch('isolation_proxy.socket.socket') as remote:
                Handler(client,None,server);remote.assert_not_called()
            self.assertEqual(server.event.call_args.args[0],'parse_error')
            self.assertEqual(server.event.call_args.kwargs['decision'],'error')

    def test_tls_record_fragmentation_refuses(self):
        data=hello('github.com');part=data[5:25]
        with self.assertRaises(ValueError):
            self.parse(data[:3]+len(part).to_bytes(2,'big')+part+data[:3]+data[3:])

    def test_unknown_extension_consumed_and_duplicate_denied(self):
        ext=hello('github.com')[52:];unknown=b'\0\x17\0\x01x'
        self.assertEqual(self.parse(self.extensions(unknown+ext))[1],'github.com')
        with self.assertRaises(ValueError):self.parse(self.extensions(unknown+ext+unknown))


from sup.tests.support.isolation.evidence_paths import EvidencePathsMethods
from sup.tests.support.isolation.evidence_integrity import EvidenceIntegrityMethods


class EvidenceTests(EvidencePathsMethods, EvidenceIntegrityMethods, unittest.TestCase):
    _test_api = sys.modules[__name__]
    PIPE_REOPEN = ('1794395210.387453 openat(AT_FDCWD</home/khalid/work/iso-qual-claude-r2/task>, '
                   '"/dev/fd/63", O_RDONLY) = 3<pipe:[2087110197]>')
    EXITING_THREAD = ('1794395148.340800 ???( <unfinished ...>\n'
                      '1794395148.340986 +++ exited with 0 +++\n')
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.config=fixture_config(self.root)
        (self.root/'config.json').write_text(json.dumps(self.config))
        self.trace=self.root/'trace.123'
        self.trace.write_text('1.000 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n'
            '2.000 openat(AT_FDCWD, "/home/agent/elsewhere/candidate-packet.md", O_RDONLY) = -1 ENOENT (No such file)\n'
            '3.000 openat(AT_FDCWD, "'+self.config['cwd']+'/inputs.md", O_RDONLY) = 3<'+self.config['cwd']+'/inputs.md>\n'
            '4.000 +++ exited with 0 +++\n')
        rows=[dict(seq=1,run_id='test-run',config_hash=digest(self.config),event='start'),
              dict(seq=2,run_id='test-run',config_hash=digest(self.config),event='complete',ok=True)]
        (self.root/'proxy.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows))
        (self.root/'commands.json').write_text(json.dumps(dict(version=1,agent_failed=False,commands=[dict(exit_code=0,status='completed')])))
        self.reseal()

    def tearDown(self):self.tmp.cleanup()

    def reseal(self):
        events, complete=access_events(self.root,self.config,'prove')
        (self.root/'access.json').write_text(json.dumps(events))
        seal(self.root,self.config,'test-run','prove',0,complete)

    def add_trace_line(self, line):
        self.trace.write_text(self.trace.read_text().replace('4.000 +++',line+'\n4.000 +++'))


from sup.tests.support.isolation.runtime import RuntimeMethods


class RuntimeTests(RuntimeMethods, unittest.TestCase):
    _test_api = sys.modules[__name__]
    def invoke(self,mode,preflight='blocked by host'):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        root=Path(temp.name);state=root/'state';state.mkdir()
        if mode is not None:(state/'isolation-mode').write_text(mode)
        command=['codex','exec','-C',str(root/'task'),'-']
        cfg=fixture_config(root)
        with patch.object(isolate,'STATE',state),patch.object(sys,'argv',['isolate.py','--',*command]),\
             patch.object(isolate,'configuration',return_value=cfg),\
             patch.object(isolate,'preflight',return_value=preflight),\
             patch('subprocess.call',return_value=0) as original,\
             patch.object(isolate,'guarded_popen') as guard,\
             patch('subprocess.Popen') as launch,contextlib.redirect_stderr(io.StringIO()):
            guard.return_value.wait.return_value=0;guard.return_value.control_fd=None
            rc=isolate.main()
        return rc,state,original if mode=='off' else guard,launch,command

from sup.tests.support.isolation.publication import PublicationMethods


class PublicationFlowTests(PublicationMethods, unittest.TestCase):
    _test_api = sys.modules[__name__]
    def invoke(self, command_codes, cli_code=0, malformed=False):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);state=root/'state';state.mkdir();task=root/'task';task.mkdir()
            (state/'isolation-mode').write_text('shadow')
            output=root/'answer';config=fixture_config(root)
            class FakeProxy:
                def __init__(self,path,logfile,run_id,config_hash,hosts):
                    self.log=Path(logfile);self.rows=[dict(seq=1,event='start',run_id=run_id,config_hash=config_hash)]
                    self.log.write_text(json.dumps(self.rows[0])+'\n')
                def serve_forever(self):pass
                def stop(self):
                    row=dict(self.rows[0]);row.update(seq=2,event='complete',ok=True)
                    with self.log.open('a') as f:f.write(json.dumps(row)+'\n')
            def fake_sandbox(cfg,socket_path,result,args):
                events=[dict(type='item.completed',item=dict(type='command_execution',exit_code=code,
                    status='completed' if code==0 else 'failed',
                    aggregated_output='private command output fixture')) for code in command_codes]
                data='not-json\n' if malformed else ''.join(json.dumps(e)+'\n' for e in events)
                script=('from pathlib import Path; import sys; Path('+repr(str(Path(result)/'answer'))+
                    ').write_text("verified fixture answer"); sys.stdout.write('+repr(data)+'); sys.stderr.write('+repr('CLI diagnostic fixture\n')+'); sys.exit('+str(cli_code)+')')
                return [sys.executable,'-c',script]
            original_guard=isolate.guarded_popen
            def fake_trace(command,**kwargs):
                trace=Path(command[command.index('-o')+1]+'.123')
                trace.write_text('1.000 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n2.000 +++ exited with 0 +++\n')
                start=next(i for i,arg in enumerate(command) if arg==isolate.TRACE_CALLS)+1
                return original_guard(command[start:],**kwargs)
            class Sink(io.StringIO):
                def __init__(self):super().__init__();self.buffer=io.BytesIO()
            caller_stdout, caller_stderr = Sink(), Sink()
            with patch.object(isolate,'STATE',state),patch.object(sys,'argv',['isolate.py','--prove','--','codex','exec','-s','read-only','-C',str(task),'-o',str(output),'-']), \
                 patch.object(isolate,'configuration',return_value=config),patch.object(isolate,'preflight',return_value=None), \
                 patch.object(isolate,'Proxy',FakeProxy),patch.object(isolate,'sandbox',side_effect=fake_sandbox), \
                 patch.object(isolate,'guarded_popen',side_effect=fake_trace), \
                 patch.object(sys,'stdin',Sink()),patch.object(sys,'stdout',caller_stdout),patch.object(sys,'stderr',caller_stderr):
                rc=isolate.main()
            self.caller_stdout = caller_stdout.buffer.getvalue()
            self.caller_stderr = caller_stderr.buffer.getvalue()
            evidence=next(state.glob('isolation/*'))
            receipt=json.loads((evidence/'receipt.json').read_text())
            if rc==0:verify(evidence)
            return rc,output.read_text() if output.exists() else None,len(list(state.glob('ESCALATE-*'))),receipt


class GuardianTests(unittest.TestCase):
    def alive(self,pid):
        import psutil
        try:return psutil.Process(pid).status()!=psutil.STATUS_ZOMBIE
        except psutil.NoSuchProcess:return False

    def test_hard_killed_launcher_reaps_detached_grandchild(self):
        import subprocess, time, signal, psutil
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            detached="import time; time.sleep(60)"
            child=("import subprocess,sys,time,os; from pathlib import Path; "
                   "p=subprocess.Popen([sys.executable,'-c',"+repr(detached)+"],start_new_session=True); "
                   "Path("+repr(str(root/'pids'))+").write_text(str(os.getpid())+' '+str(p.pid)); time.sleep(60)")
            parent=("import sys,time; from pathlib import Path; sys.path.insert(0,"+repr(str(SUP))+"); "
                    "import isolate; p=isolate.guarded_popen([sys.executable,'-c',"+repr(child)+"]); "
                    "Path("+repr(str(root/'guardian'))+").write_text(str(p.pid)); time.sleep(60)")
            launcher=subprocess.Popen([sys.executable,'-c',parent])
            owned=[]
            try:
                deadline=time.monotonic()+10
                while not (root/'pids').exists() and time.monotonic()<deadline:time.sleep(0.02)
                self.assertTrue((root/'pids').exists(),'guardian did not start child')
                owned=[psutil.Process(int(p)) for p in (root/'pids').read_text().split()]
                guardian=int((root/'guardian').read_text())
                launcher.kill();launcher.wait(timeout=5)
                deadline=time.monotonic()+10
                while any(self.alive(p.pid) for p in owned) and time.monotonic()<deadline:time.sleep(0.02)
                self.assertFalse(any(self.alive(p.pid) for p in owned),'orphaned task process survived SIGKILL')
                deadline=time.monotonic()+5
                while self.alive(guardian) and time.monotonic()<deadline:time.sleep(0.02)
                self.assertFalse(self.alive(guardian))
            finally:
                if launcher.poll() is None:launcher.kill();launcher.wait()
                for process in owned:
                    try:process.kill()
                    except psutil.NoSuchProcess:pass

    def test_success_reaps_detached_tail_and_preserves_exit(self):
        import subprocess, psutil
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/'pid'
            child=("import subprocess,sys; from pathlib import Path; "
                   "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'],start_new_session=True); "
                   "Path("+repr(str(target))+").write_text(str(p.pid)); sys.exit(7)")
            process=isolate.guarded_popen([sys.executable,'-c',child])
            try:
                self.assertEqual(process.wait(timeout=10),7)
                self.assertFalse(self.alive(int(target.read_text())))
            finally:isolate.close_control(process)


class RetentionTests(unittest.TestCase):
    def test_rotation_preserves_active_and_prove_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name,mode in [('01','shadow'),('02','shadow'),('03','shadow'),('04','prove'),('05',None)]:
                path=root/name;path.mkdir();(path/'trace.1').write_bytes(b'x'*20)
                if mode:(path/'receipt.json').write_text(json.dumps(dict(mode=mode)))
            isolate.rotate_shadow(root,count=1,limit=1000)
            self.assertEqual(sorted(p.name for p in root.iterdir()),['03','04','05'])
            isolate.rotate_shadow(root,count=1,limit=1)
            self.assertEqual(sorted(p.name for p in root.iterdir()),['04','05'])

    def test_oversized_finished_trace_is_explicitly_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/'trace.123';p.write_bytes(b'x'*30)
            self.assertIsNone(isolate.cap_shadow(root,limit=31))
            self.assertIn('INCOMPLETE',isolate.cap_shadow(root,limit=20))
            self.assertFalse(p.exists());self.assertTrue((root/'shadow-trace-capped.txt').exists())


class PositionTests(unittest.TestCase):
    def setUp(self):
        import hashlib
        import subprocess
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.repo=self.root/'repo';self.repo.mkdir()
        (self.root/'inputs.md').write_text('```json\n'+json.dumps(dict(primary_evidence=[], objective_intent='fixture'))+'\n```\n')
        self.inputs=hashlib.sha256((self.root/'inputs.md').read_bytes()).hexdigest()
        (self.repo/'.gitignore').write_text('ignored-candidate.md\n')
        env=dict(PATH='/usr/bin:/bin',HOME='/nonexistent',GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL='/dev/null')
        def git(*args):
            return subprocess.check_output(['git','-C',str(self.repo),*args],env=env,stderr=subprocess.DEVNULL,text=True).strip()
        git('init','-q');git('add','.gitignore')
        git('-c','user.name=fixture','-c','user.email=fixture@local','-c','commit.gpgsign=false','commit','-qm','fixture')
        self.base=git('rev-parse','HEAD')

    def test_clean_position_inputs_accepted(self):
        self.assertEqual(isolate.position_inputs(self.root,self.base,self.inputs)['inputs_sha256'],self.inputs)

    def test_revision_inputs_are_explicit_bounded_and_hash_bound(self):
        from packet_fields import POSITION_KEYS
        from packet_agreement import sha
        body = ''.join(key+': '+('["docs/x.md"]' if key == 'EXPECTED_FILES' else 'fixture')+'\n' for key in POSITION_KEYS)
        context = dict(round=2, positions=dict(Codex=body, Claude=body),
                       pilot_scope=dict(expected_files=['docs/x.md'], evidence_url=None, error=None))
        path = self.root/'revision.json'; path.write_text(json.dumps(context))
        binding = isolate.position_inputs(self.root, self.base, self.inputs)
        self.assertEqual(binding, dict(base=self.base, inputs_sha256=self.inputs, round=2, revision_sha256=sha(path)))
        prompt = isolate.position_instructions(dict(position=binding, position_agent='Claude', instance_id='fresh'), 'run')
        self.assertIn('BOTH agents latest positions including your own', prompt)
        self.assertIn('role:revised-position', prompt)
        self.assertNotIn('Never read other positions', prompt)
        context['round'] = 6; path.write_text(json.dumps(context))
        with self.assertRaises(ValueError): isolate.position_inputs(self.root, self.base, self.inputs)
        path.unlink(); path.symlink_to(self.root/'inputs.md')
        with self.assertRaises((OSError, ValueError)): isolate.position_inputs(self.root, self.base, self.inputs)

    def test_wrong_inputs_hash_rejected(self):
        with self.assertRaises(ValueError):isolate.position_inputs(self.root,self.base,'0'*64)

    def test_ignored_candidate_rejected(self):
        (self.repo/'ignored-candidate.md').write_text('fixture')
        with self.assertRaises(ValueError):isolate.position_inputs(self.root,self.base,self.inputs)


class SafeCreateTests(unittest.TestCase):
    def test_invalid_and_existing_destinations_never_replace_live_file(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);target=root/'new.py';source=root/'source'
            source.write_text('def broken(:')
            run=subprocess.run([sys.executable,str(SUP/'safe-edit.py'),'--create',str(target),str(source)],capture_output=True)
            self.assertNotEqual(run.returncode,0);self.assertFalse(target.exists())
            target.write_text('original = True\n');source.write_text('replacement = True\n')
            run=subprocess.run([sys.executable,str(SUP/'safe-edit.py'),'--create',str(target),str(source)],capture_output=True)
            self.assertNotEqual(run.returncode,0);self.assertEqual(target.read_text(),'original = True\n')


class FilesystemIntegrationTests(unittest.TestCase):
    def test_filesystem_only_mount_boundary(self):
        import subprocess
        import shutil
        from isolation_policy import configuration
        if not shutil.which('bwrap'):
            self.skipTest('bwrap unavailable')
        with tempfile.TemporaryDirectory(prefix='sol-iso-fs-') as tmp:
            root=Path(tmp);task=root/'task';task.mkdir()
            (task/'inputs.md').write_text('fixture')
            candidate=root/'candidate-packet.md';candidate.write_text('outside fixture')
            cached=root/'cached-module';cached.write_text('cache fixture')
            modules=task/'node_modules';modules.mkdir()
            os.link(cached,modules/'fixture.js')
            result=root/'result';result.mkdir();transport=root/'socket';transport.touch()
            try:
                config=configuration(task)
            except ValueError as error:
                self.skipTest(str(error))
            marker=root/'empty-start-marker';marker.touch(mode=0o400)
            cmd=sandbox(config,str(transport),str(result),[])
            # A filesystem probe only: it never certifies network isolation or access logs.
            probe="""import os, stat
assert stat.S_ISREG(os.stat('/run/iso-agent-start').st_mode)
assert open('/run/iso-agent-start','rb').read() == b''
f=open(%r); f.close()
try:
    open(%r)
    raise AssertionError('outside candidate became readable')
except FileNotFoundError:
    pass
assert not os.path.exists('/home/khalid/.ssh')
assert not os.path.exists('/home/khalid/work')
assert all(os.statvfs(p).f_flag & os.ST_RDONLY for p in %r)
try:
    open(%r,'w')
    raise AssertionError('shared dependency became writable')
except OSError as error:
    assert error.errno == 30
print('FS_PROBE_OK')
""" % (str(task/'inputs.md'),str(candidate),[config['codex_home']+'/'+Path(p).name for p in config['login']],str(modules/'fixture.js'))
            cmd=cmd[:cmd.index('/bin/sh')]+['/usr/bin/python3','-c',probe]
            run=subprocess.run(cmd,capture_output=True,text=True)
            if run.returncode and 'Operation not permitted' in run.stderr:
                self.skipTest('host denies filesystem namespaces: '+run.stderr.strip())
            self.assertEqual(run.returncode,0,run.stderr)
            self.assertEqual(run.stdout.strip(),'FS_PROBE_OK')
            self.assertEqual(cached.read_text(),'cache fixture')


class ProxyIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        try:
            self.proxy=Proxy(self.root/'socket',self.root/'proxy.jsonl','run','hash',TASK_HOSTS)
        except PermissionError as error:
            self.tmp.cleanup()
            self.skipTest('host policy denies proxy socket bind: ' + str(error))
        threading.Thread(target=self.proxy.serve_forever,daemon=True).start()

    def tearDown(self):self.proxy.stop();self.tmp.cleanup()

    def connect(self,host):
        client=socket.socket(socket.AF_UNIX);client.settimeout(5)
        client.connect(str(self.root/'socket'))
        client.sendall(('CONNECT '+host+':443 HTTP/1.1\r\nHost: '+host+':443\r\n\r\n').encode())
        return client

    def test_unknown_host_denied_and_logged(self):
        with self.connect('example.com') as client:
            self.assertIn(b'403',client.recv(4096))
        rows=[json.loads(x) for x in (self.root/'proxy.jsonl').read_text().splitlines()]
        self.assertTrue(any(x.get('decision')=='deny' and x.get('host')=='example.com' for x in rows))

    def test_allowlisted_registry_reaches_validated_socket(self):
        listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen(1)
        port=listener.getsockname()[1]
        observed=[]
        def remote():
            conn,_=listener.accept()
            with conn:
                data=conn.recv(4096);observed.append(data);conn.sendall(b'registry-response')
            listener.close()
        worker=threading.Thread(target=remote);worker.start()
        with patch('isolation_proxy.public_addresses',return_value=[(socket.AF_INET,socket.SOCK_STREAM,6,'',('127.0.0.1',port))]):
            with self.connect('registry.npmjs.org') as client:
                self.assertIn(b'200',client.recv(4096))
                client.sendall(hello('registry.npmjs.org'))
                self.assertEqual(client.recv(4096),b'registry-response')
        worker.join(5);self.assertFalse(worker.is_alive())
        self.assertEqual(observed,[hello('registry.npmjs.org')])

    def test_sni_domain_fronting_denied(self):
        with patch('isolation_proxy.public_addresses',return_value=[(2,1,6,'',('8.8.8.8',443))]):
            with self.connect('github.com') as client:
                self.assertIn(b'200',client.recv(4096))
                client.sendall(hello('example.com'))
                self.assertIn(b'403',client.recv(4096))


if __name__=='__main__':unittest.main()
