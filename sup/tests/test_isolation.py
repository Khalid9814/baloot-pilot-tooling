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


class PolicyTests(unittest.TestCase):
    def test_exact_hosts_only(self):
        for value in ['evil.github.com:443', 'github.com.evil.test:443',
                      'github.com:80', '127.0.0.1:443', 'github.com:443@evil.test',
                      'github.com.:443', 'GITHUB.COM:0443', '[::1]:443']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                authority(value, TASK_HOSTS)
        self.assertEqual(authority('GITHUB.COM:443', TASK_HOSTS), 'github.com')

    def test_position_cannot_reach_github(self):
        with self.assertRaises(ValueError):
            authority('api.github.com:443', POSITION_HOSTS)
        self.assertEqual(authority('pub.dev:443', POSITION_HOSTS), 'pub.dev')

    def test_private_dns_denied(self):
        for address in ('127.0.0.1', '10.0.0.1', '169.254.169.254', '::1', '192.168.1.1'):
            with patch('socket.getaddrinfo', return_value=[(2, 1, 6, '', (address, 443))]):
                with self.subTest(address=address), self.assertRaises(ValueError):
                    public_addresses('github.com')

    def test_mixed_dns_denied(self):
        with patch('socket.getaddrinfo', return_value=[(2,1,6,'',('8.8.8.8',443)),
                                                       (2,1,6,'',('127.0.0.1',443))]):
            with self.assertRaises(ValueError):
                public_addresses('github.com')

    def test_mount_and_environment_boundary(self):
        config = fixture_config(Path('/fixture'))
        cmd = sandbox(config, '/transport/socket', '/transport/result', ['-'])
        self.assertEqual(cmd[1:1+len(BWRAP_FLAGS)], list(BWRAP_FLAGS))
        self.assertIn('--unshare-user', BWRAP_FLAGS)
        self.assertIn('--disable-userns', BWRAP_FLAGS)
        self.assertIn('--clearenv', cmd)
        self.assertNotIn('--share-net', cmd)
        binds = [cmd[i+1:i+3] for i,x in enumerate(cmd) if x in ('--bind','--ro-bind')]
        self.assertNotIn(['/','/'], binds)
        self.assertNotIn(['/home/agent','/home/agent'], binds)
        for login in config['login']:
            i = cmd.index(login)
            self.assertEqual(cmd[i-1], '--ro-bind')
            self.assertEqual(cmd[i+1],config['codex_home']+'/'+Path(login).name)
        self.assertFalse(visible('/home/agent/.ssh/id_ed25519', config))
        self.assertFalse(visible('/home/agent/Downloads/candidate.md', config))
        self.assertFalse(visible('/fixture/task_neighbor/candidate.md', config))
        self.assertTrue(visible('/fixture/task/inputs.md', config))
        self.assertTrue(visible('/cache/npm/package', config))

    def test_private_mounts_and_exact_skeleton(self):
        config=fixture_config(Path('/home/agent/work/isolated'))
        self.assertIn('/home/agent/work',config['skeleton_dirs'])
        self.assertTrue(visible('/home/agent/work',config))
        self.assertTrue(visible(config['codex_home']+'/models_cache.json',config))
        self.assertFalse(visible('/home/agent/.codex/models_cache.json',config))
        self.assertFalse(visible('/home/agent/.codex/auth.json',config))
        self.assertFalse(visible('/home/agent/work/decoy.md',config))
        cmd=sandbox(config,'/socket','/result',[])
        self.assertIn(config['codex_home'],cmd)
        self.assertTrue(any(m['kind']=='tmpfs' and m['target']=='/run' for m in config['mounts']))
        config['skeleton_dirs'].append('/outside')
        with self.assertRaises(ValueError):sandbox(config,'/socket','/result',[])

    def test_marker_binds_regular_transport_file(self):
        cmd=sandbox(fixture_config(Path('/fixture')), '/transport/socket', '/transport/result', [])
        i=cmd.index('/run/iso-agent-start')
        self.assertEqual(cmd[i-2:i], ['--ro-bind','/transport/empty-start-marker'])

    def test_preflight_uses_production_namespace_flags(self):
        with tempfile.TemporaryDirectory() as tmp, patch('subprocess.run') as run:
            run.return_value.returncode = 0
            run.return_value.stderr = b''
            isolate.preflight(Path(tmp))
            flags = run.call_args_list[-1].args[0]
            self.assertEqual(flags[1:1+len(BWRAP_FLAGS)], list(BWRAP_FLAGS))

    def test_inner_sandbox_disabled_only_by_outer_launcher(self):
        for flag in ('-s', '--sandbox'):
            original=['-m','model',flag,'read-only','-']
            args, requested=outer_arguments(original)
            self.assertEqual(original,['-m','model',flag,'read-only','-'])
            self.assertEqual(requested,'read-only')
            self.assertEqual(args,['-m','model','-','-s','danger-full-access'])
            cmd=sandbox(fixture_config(Path('/fixture')),'/socket','/result',original)
            self.assertEqual(cmd[-2:],['-s','danger-full-access'])
            self.assertNotIn('read-only',cmd)
            self.assertIn('--json',cmd)

    def test_dependency_aliases_readonly(self):
        config = fixture_config(Path('/fixture'))
        config['dependency_trees'] = ['/fixture/task/node_modules']
        config.update(surface(config))
        cmd = sandbox(config, '/socket', '/result', [])
        i = cmd.index('/fixture/task/node_modules')
        self.assertEqual(cmd[i-1], '--ro-bind')

    def test_old_grants_not_forwarded(self):
        cwd, out, args = isolate.command_options(['codex','exec','--add-dir','/home/agent',
            '-c','mcp_servers.bad.command="gh"','-c','model_reasoning_effort=medium',
            '-C','/task','-o','/answer','--skip-git-repo-check','-'])
        self.assertEqual((cwd,out),('/task','/answer'))
        self.assertNotIn('/home/agent',args)
        self.assertFalse(any('mcp_servers' in v for v in args))
        self.assertIn('model_reasoning_effort=medium',args)

    def test_position_rejects_inline_prompt(self):
        with self.assertRaises(ValueError):
            isolate.command_options(['codex','exec','-C','/task','candidate contents'],position=True)

    def test_position_mount_is_readonly(self):
        config=fixture_config(Path('/fixture'));config['profile']='position';config.update(surface(config))
        cmd=sandbox(config,'/socket','/result',['-'])
        i=cmd.index(config['cwd']);self.assertEqual(cmd[i-1],'--ro-bind')

    def test_unknown_option_fails_closed(self):
        with self.assertRaises(ValueError):
            isolate.command_options(['codex','exec','--remote','unix:///host','-C','/task'])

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


class EvidenceTests(unittest.TestCase):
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

    def test_escaped_successful_path_cannot_hide_escape(self):
        self.add_trace_line(r'3.100 openat(AT_FDCWD, "x", O_RDONLY) = 3<\x2fhome\x2fagent\x2foutside>')
        self.reseal()
        with self.assertRaisesRegex(ValueError,'escaped'):verify(self.root)

    def test_relative_dirfd_failure_logged_without_host_resolution(self):
        self.add_trace_line('3.100 openat(4</outside>, "decoy.md", O_RDONLY) = -1 ENOENT (No such file)')
        events,complete=access_events(self.root,self.config,'prove')
        row=next(e for e in events if e['time']=='3.100')
        self.assertEqual(row['path'],'/outside/decoy.md');self.assertTrue(row['would_deny'])
        self.assertFalse(row['opened']);self.assertTrue(complete)

    # P2-10: verbatim shell-command reopen from Claude's round-2 raw trace.
    PIPE_REOPEN = ('1794395210.387453 openat(AT_FDCWD</home/khalid/work/iso-qual-claude-r2/task>, '
                   '"/dev/fd/63", O_RDONLY) = 3<pipe:[2087110197]>')

    def test_review_pipe_reopen_is_an_inherited_object(self):
        self.add_trace_line(self.PIPE_REOPEN)
        events, complete = access_events(self.root, self.config, 'prove')
        row = next(e for e in events if e['raw'] == self.PIPE_REOPEN)
        self.assertTrue(complete)
        self.assertTrue(row['opened'])
        self.assertEqual(row['inherited_object'], 'pipe:[2087110197]')
        self.assertIsNone(row['path'])
        self.assertFalse(row['would_deny'])
        self.reseal(); verify(self.root)

    def test_fd_reopen_accepts_only_known_inherited_objects(self):
        original = self.trace.read_text()
        for path in ('/dev/fd/63', '/proc/self/fd/63'):
            for obj in ('pipe:[2087110197]', 'socket:[2087110197]', 'anon_inode:[eventpoll]'):
                with self.subTest(path=path, obj=obj):
                    self.trace.write_text(original)
                    self.add_trace_line(self.PIPE_REOPEN.replace('/dev/fd/63', path).replace('pipe:[2087110197]', obj))
                    self.reseal(); verify(self.root)

    def test_fd_reopen_to_outside_file_still_refuses(self):
        original = self.trace.read_text()
        for path in ('/dev/fd/63', '/proc/self/fd/63'):
            with self.subTest(path=path):
                self.trace.write_text(original)
                line = self.PIPE_REOPEN.replace('/dev/fd/63', path).replace('pipe:[2087110197]', '/outside/decoy')
                self.add_trace_line(line)
                events, complete = access_events(self.root, self.config, 'prove')
                row = next(e for e in events if e['raw'] == line)
                self.assertTrue(complete)
                self.assertEqual(row['path'], '/outside/decoy')
                self.assertTrue(row['opened'] and row['would_deny'])
                self.reseal()
                with self.assertRaisesRegex(ValueError, 'escaped'): verify(self.root)

    def test_nonpath_open_annotation_never_gets_general_exemption(self):
        original = self.trace.read_text()
        for path, obj in (('/tmp/x', 'pipe:[2087110197]'),
                          ('/dev/fd/not-a-number', 'pipe:[2087110197]'),
                          ('/proc/self/fd/63/extra', 'socket:[2087110197]'),
                          ('/dev/fd/63', 'pipe:[not-an-inode]'),
                          ('/dev/fd/63', 'unknown:[2087110197]')):
            with self.subTest(path=path, obj=obj):
                self.trace.write_text(original)
                self.add_trace_line(self.PIPE_REOPEN.replace('/dev/fd/63', path).replace('pipe:[2087110197]', obj))
                self.reseal()
                with self.assertRaises(ValueError): verify(self.root)

    def test_ambiguous_success_and_unfinished_forms_never_certify(self):
        original=self.trace.read_text()
        for line in ['3.100 openat(AT_FDCWD, "x", O_RDONLY) = 3',
                     '3.100 openat(AT_FDCWD, "x", O_RDONLY <unfinished ...>',
                     '3.100 <... openat resumed> ) = 3</outside/decoy>',
                     '3.100 openat(AT_FDCWD, 0xbad, O_RDONLY) = ???']:
            self.trace.write_text(original);self.add_trace_line(line);self.reseal()
            with self.subTest(line=line),self.assertRaises(ValueError):verify(self.root)

    # P2-11: verbatim final lines of the review's trace.2638214.
    EXITING_THREAD = ('1794395148.340800 ???( <unfinished ...>\n'
                      '1794395148.340986 +++ exited with 0 +++\n')

    def test_review_terminal_unknown_syscall_at_clean_exit_verifies(self):
        child = self.root / 'trace.124'
        child.write_text(self.EXITING_THREAD)
        self.assertTrue(trace_complete(child))
        self.reseal(); verify(self.root)

    def test_terminal_unknown_syscall_exception_is_exact(self):
        child = self.root / 'trace.124'
        cases = [self.EXITING_THREAD[:-1],
                 self.EXITING_THREAD.splitlines()[0] + '\n',
                 self.EXITING_THREAD.replace('exited with 0', 'exited with 1'),
                 self.EXITING_THREAD.replace('exited with 0', 'killed by SIGKILL'),
                 self.EXITING_THREAD + '1794395148.341000 +++ exited with 0 +++\n',
                 self.EXITING_THREAD.replace('???(', '???(0,'),
                 self.EXITING_THREAD.replace('1794395148.340800 ', ''),
                 self.EXITING_THREAD.replace('1794395148.340986 ', ''),
                 self.EXITING_THREAD.replace('<unfinished ...>', '<unfinished ...> extra'),
                 self.EXITING_THREAD.replace('\n1794395148.340986', '\n\n1794395148.340986'),
                 '1794395148.340700 ???\n' + self.EXITING_THREAD,
                 '1794395148.340700 <... openat resumed> ) = 3</outside>\n' + self.EXITING_THREAD,
                 'strace: detached\n' + self.EXITING_THREAD]
        for data in cases:
            with self.subTest(data=data):
                child.write_text(data)
                self.assertFalse(trace_complete(child))
                self.reseal()
                with self.assertRaises(ValueError): verify(self.root)

    def test_unfinished_open_and_connect_remain_incomplete_attempts(self):
        child = self.root / 'trace.124'
        for line, syscall in [
                ('1794395148.340700 openat(AT_FDCWD</task>, "/outside/decoy", O_RDONLY <unfinished ...>', 'openat'),
                ('1794395148.340700 connect(3<socket:[123]>, {sa_family=AF_INET, sin_port=htons(443), sin_addr=inet_addr("8.8.8.8")}, 16 <unfinished ...>', 'connect')]:
            with self.subTest(syscall=syscall):
                child.write_text(line + '\n' + self.EXITING_THREAD)
                events, complete = access_events(self.root, self.config, 'prove')
                self.assertFalse(complete)
                row = next(e for e in events if e['raw'] == line)
                self.assertEqual(row['syscall'], syscall)
                self.assertTrue(row['would_deny'])
                self.assertFalse(row.get('opened', row.get('connected')))
                if syscall == 'openat': self.assertEqual(row['path'], '/outside/decoy')
                self.reseal()
                with self.assertRaises(ValueError): verify(self.root)

    def test_private_tmpfs_and_skeleton_opens_verify(self):
        self.add_trace_line('3.100 openat(AT_FDCWD, "'+self.config['codex_home']+'/cache", O_CREAT|O_RDWR) = 3<'+self.config['codex_home']+'/cache>')
        self.add_trace_line('3.200 openat(AT_FDCWD, "/home/agent", O_DIRECTORY) = 3</home/agent>')
        self.reseal();verify(self.root)

    def test_missing_and_malformed_command_evidence_refuses(self):
        p=self.root/'commands.json'
        for value in [dict(version=1,agent_failed=False,commands=[dict(exit_code=True,status='completed')]),
                      dict(version=1,agent_failed=True,commands=[]),{}]:
            p.write_text(json.dumps(value));self.reseal()
            with self.assertRaises((ValueError,KeyError)):verify(self.root)
        p.unlink();self.reseal()
        with self.assertRaises(OSError):verify(self.root)

    def test_cli_zero_with_every_shell_command_failed_refuses(self):
        (self.root/'commands.json').write_text(json.dumps(dict(version=1,agent_failed=False,
            commands=[dict(exit_code=1,status='failed')]*6)))
        self.reseal()
        with self.assertRaisesRegex(ValueError,'every shell command failed'):verify(self.root)

    def test_mixed_success_and_failed_probes_can_verify(self):
        (self.root/'commands.json').write_text(json.dumps(dict(version=1,agent_failed=False,
            commands=[dict(exit_code=0,status='completed'),dict(exit_code=2,status='failed')])))
        self.reseal();verify(self.root)

    def test_json_command_evidence_split_frames(self):
        collector=isolate.CommandEvidence()
        line=json.dumps(dict(type='item.completed',item=dict(type='command_execution',exit_code=1,status='failed'))).encode()+b'\n'
        for byte in line:collector.feed(bytes([byte]))
        self.assertEqual(collector.finish()['commands'],[dict(exit_code=1,status='failed')])
        collector.feed(b'{')
        with self.assertRaises(ValueError):collector.finish()
        with self.assertRaises(ValueError):isolate.CommandEvidence().feed(b'not-json\n')

    def test_complete_run_verifies(self):self.assertEqual(verify(self.root)['run_id'],'test-run')

    def test_actual_forbidden_attempt_logged(self):
        events,_=access_events(self.root,self.config,'prove')
        candidate=[r for r in events if 'candidate-packet.md' in (r.get('path') or '')]
        self.assertEqual(len(candidate),1)
        self.assertTrue(candidate[0]['would_deny'])
        self.assertFalse(candidate[0]['opened'])

    def test_textual_mention_not_access(self):
        self.trace.write_text(self.trace.read_text().replace('4.000 +++',
            '3.500 clone(child_stack=NULL, flags=SIGCHLD) = 0\n4.000 +++'))
        # Prompt/argv/echo text is never traced; only open and connect syscalls count.
        events,_=access_events(self.root,self.config,'prove')
        self.assertEqual(len(events),3)

    def test_truncated_raw_log_refused(self):
        self.trace.write_text(self.trace.read_text()[:-5])
        with self.assertRaises(ValueError):verify(self.root)

    def test_truncated_before_seal_refused(self):
        self.trace.write_text(self.trace.read_text().split('4.000')[0])
        self.reseal()
        with self.assertRaises(ValueError):verify(self.root)

    def test_later_start_marker_cannot_hide_an_open(self):
        self.trace.write_text(self.trace.read_text().replace('4.000 +++',
            '3.500 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n4.000 +++'))
        events,_=access_events(self.root,self.config,'prove')
        self.assertTrue(any('candidate-packet.md' in (e.get('path') or '') for e in events))

    def test_untraced_clone_refused(self):
        self.trace.write_text(self.trace.read_text().replace('4.000 +++',
            '3.500 clone(child_stack=NULL, flags=CLONE_UNTRACED|SIGCHLD) = 0\n4.000 +++'))
        self.reseal()
        with self.assertRaises(ValueError):verify(self.root)

    def test_successful_forbidden_open_refused(self):
        self.trace.write_text(self.trace.read_text().replace(
            '= -1 ENOENT (No such file)', '= 3</home/agent/elsewhere/candidate-packet.md>'))
        self.reseal()
        with self.assertRaises(ValueError):verify(self.root)

    def test_missing_child_exit_refused(self):
        (self.root/'trace.124').write_text('3.000 openat(AT_FDCWD, "/tmp/x", O_RDONLY) = -1 ENOENT\n')
        self.reseal()
        with self.assertRaises(ValueError):verify(self.root)

    def test_config_tamper_refused(self):
        self.config['hosts'].append('evil.test')
        (self.root/'config.json').write_text(json.dumps(self.config))
        with self.assertRaises(ValueError):verify(self.root)

    def test_proxy_missing_complete_marker_refused(self):
        p=self.root/'proxy.jsonl';p.write_text(p.read_text().splitlines()[0]+'\n')
        self.reseal()
        with self.assertRaises(ValueError):verify(self.root)

    def test_shadow_never_proves_isolation(self):
        seal(self.root,self.config,'test-run','shadow',0,True)
        with self.assertRaises(ValueError):verify(self.root)

    def test_uninventoried_evidence_refused(self):
        (self.root/'trace.999').write_text('1.000 +++ exited with 0 +++\n')
        with self.assertRaises(ValueError):verify(self.root)


class RuntimeTests(unittest.TestCase):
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

    def test_enforce_cannot_fall_back(self):
        rc,state,original,launch,_=self.invoke('enforce')
        self.assertEqual(rc,125);original.assert_not_called();launch.assert_not_called()
        self.assertEqual(len(list(state.glob('ESCALATE-isolation-*'))),1)
        receipt=json.loads(next(state.glob('isolation/*/receipt.json')).read_text())
        self.assertFalse(receipt['launcher_complete'])

    def test_ordinary_task_failure_has_no_isolation_escalation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'isolation-mode').write_text('enforce')
            cfg=fixture_config(root)
            with patch.object(isolate,'STATE',root),patch.object(sys,'argv',['isolate.py','--','codex','exec','-C',str(root/'task'),'-']), \
                 patch.object(isolate,'configuration',return_value=cfg), \
                 patch.object(isolate,'preflight',side_effect=isolate.TaskFailed('ordinary task failure',7)), \
                 patch('subprocess.call') as original, patch('subprocess.Popen') as launch, \
                 contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(isolate.main(),7)
            self.assertFalse(list(root.glob('ESCALATE-*')))
            self.assertFalse(json.loads(next(root.glob('isolation/*/receipt.json')).read_text())['launcher_complete'])
            original.assert_not_called();launch.assert_not_called()

    def test_shadow_keeps_exact_original_command(self):
        rc,state,original,launch,command=self.invoke('shadow')
        self.assertEqual(rc,0);original.assert_called_once_with(command,shadow=True);launch.assert_not_called()
        receipt=json.loads(next(state.glob('isolation/*/receipt.json')).read_text())
        self.assertFalse(receipt['launcher_complete'])
        self.assertFalse(list(state.glob('ESCALATE-*')))

    def test_shadow_option_error_still_runs_original_once(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        root=Path(temp.name);(root/'isolation-mode').write_text('shadow')
        command=['codex','exec','--new-future-option','-C','/task']
        with patch.object(isolate,'STATE',root),patch.object(sys,'argv',['isolate.py','--',*command]),\
             patch.object(isolate,'guarded_popen') as original,\
             contextlib.redirect_stderr(io.StringIO()):
            original.return_value.wait.return_value=7;original.return_value.control_fd=None
            self.assertEqual(isolate.main(),7)
        original.assert_called_once_with(command,shadow=True)
        self.assertFalse(list(root.glob('ESCALATE-*')))

    def test_off_keeps_exact_original_command(self):
        rc,state,original,launch,command=self.invoke('off')
        self.assertEqual(rc,0);original.assert_called_once_with(command,env=isolate.descendant_environment());launch.assert_not_called()
        self.assertFalse((state/'isolation').exists())

    def test_invalid_mode_denies(self):
        rc,state,original,launch,_=self.invoke('enfore')
        self.assertEqual(rc,125);original.assert_not_called();launch.assert_not_called()

    def test_missing_or_empty_mode_never_runs(self):
        for mode in (None,'','prove','SHADOW'):
            rc,state,original,launch,_=self.invoke(mode)
            self.assertEqual(rc,125);original.assert_not_called();launch.assert_not_called()

    def test_prove_cannot_override_missing_mode(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(isolate,'STATE',Path(tmp)), \
             patch.object(sys,'argv',['isolate.py','--prove','--','codex','exec','-C','/task','-']), \
             patch('subprocess.call') as original, patch('subprocess.Popen') as launch, \
             contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(isolate.main(),125)
            original.assert_not_called();launch.assert_not_called()

    def test_all_pilot_launch_sites_are_wrapped(self):
        for name in ('prep.sh','baloot.sh','autopilot.sh','sup/packet-dryrun.sh'):
            for line in (read_prep(SUP.parent/name) if name == 'prep.sh' else read_shell(SUP.parent/name)).splitlines():
                if 'codex exec' in line and not line.lstrip().startswith('#'):
                    # F050: the real dry-run launcher quotes its absolute path.
                    self.assertRegex(line,r'sup/isolate\.py[\"]? --flow ')
                    self.assertIn(' -- codex exec',line)

class PublicationFlowTests(unittest.TestCase):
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

    def test_enforce_json_command_output_stays_out_of_caller_log(self):
        rc, answer, _, receipt = self.invoke([0])
        self.assertEqual(rc, 0)
        self.assertEqual(answer, 'verified fixture answer')
        self.assertTrue(receipt['launcher_complete'])
        self.assertEqual(self.caller_stdout, b'')
        self.assertIn(b'CLI diagnostic fixture', self.caller_stderr)
        self.assertNotIn(b'private command output fixture', self.caller_stderr)

    def test_full_success_publishes_only_verified_answer(self):
        rc,answer,escalations,receipt=self.invoke([0,2,1])
        self.assertEqual(rc,0);self.assertEqual(answer,'verified fixture answer')
        self.assertEqual(escalations,0);self.assertTrue(receipt['launcher_complete'])

    def test_cli_zero_all_commands_failed_withholds_answer_without_isolation_alert(self):
        rc,answer,escalations,receipt=self.invoke([1]*6)
        self.assertEqual(rc,1);self.assertIsNone(answer);self.assertEqual(escalations,0)
        self.assertTrue(receipt['launcher_complete'])

    def test_nonzero_cli_is_task_failure_not_isolation_alert(self):
        rc,answer,escalations,receipt=self.invoke([0],7)
        self.assertEqual(rc,7);self.assertIsNone(answer);self.assertEqual(escalations,0)
        self.assertTrue(receipt['launcher_complete']);self.assertEqual(receipt['exit_code'],7)

    def test_malformed_exit_evidence_withholds_answer_and_escalates(self):
        rc,answer,escalations,receipt=self.invoke([0],malformed=True)
        self.assertEqual(rc,125);self.assertIsNone(answer);self.assertEqual(escalations,1)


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
