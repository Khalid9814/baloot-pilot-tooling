"""Pilot codex exec entry point. Enforce never retries outside the sandbox.
Usage: python3 sup/isolate.py [--prove] [--profile position --base SHA --inputs-sha256 SHA] -- codex exec ...
       python3 sup/isolate.py --verify EVIDENCE_DIR
Off preserves the original command. Shadow observes exactly that command without
changing env, mounts, arguments or network routing. If tracing is unavailable it
records INCOMPLETE and still runs once, as shadow promises. Prove uses the exact
enforce path without switching rollout mode. Evidence stays outside the task.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse, hashlib, importlib, fcntl, json, os
from pathlib import Path
import shutil, signal, stat, subprocess, sys
import tempfile, threading, time, uuid
from contextlib import ExitStack
# Standalone invocations capture the same immutable generation as prep.
_generation_root=Path(__file__).resolve().parents[2]
_generation_pointer=_generation_root/'codex-tasks/.ap3-current.json'
if __name__=='__main__' and _generation_pointer.is_file() and '.ap3-generations' not in Path(__file__).parts:
    _generation=json.loads(_generation_pointer.read_text())
    os.execv(sys.executable,[sys.executable,str(Path(_generation['path'])/'baloot-autopilot3/sup/isolate.py'),*sys.argv[1:]])
from isolation_policy import configuration, digest, sandbox, BWRAP_FLAGS, outer_arguments, surface, verify_git_config
from isolation_flows import configure as configure_flow, FLOWS
from isolation_proxy import Proxy
from pilot_git import command as git_command, environment as git_environment, register_guard
from isolation_audit import access_events, seal, verify, TaskFailed
ROOT = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get('PILOT_ISOLATION_STATE',str(ROOT / 'baloot-state')))
from isolate_parts import commands as _isolate_commands
from isolate_parts import shadow as _isolate_shadow
from isolate_parts import preflight as _isolate_preflight
from isolate_parts import positions as _isolate_positions
from isolate_parts import retention as _isolate_retention


def write(path, data):
    return _isolate_commands.write(globals(), path, data)
def escalate(run_id, reason):
    return _isolate_commands.escalate(globals(), run_id, reason)
def command_options(command, position=False):
    return _isolate_commands.command_options(globals(), command, position)
def descendant_environment():
    return _isolate_commands.descendant_environment(globals())
def guarded_popen(command, shadow=False, **kwargs):
    return _isolate_commands.guarded_popen(globals(), command, shadow, **kwargs)
def close_control(process):
    return _isolate_commands.close_control(globals(), process)
TRACE_CALLS='trace=%file,fchdir,connect,clone,clone3,fork,vfork,execve,execveat,kill,tkill,tgkill,pidfd_send_signal'
def tracer_command(output,command,shadow=False):
    return _isolate_commands.tracer_command(globals(), output, command, shadow)
def shadow_task(directory,command):
    return _isolate_shadow.shadow_task(globals(), directory, command)
def shadow_worker(command,directory,limit=16*1024*1024):
    'One owned observer, with a primary-task handshake and bounded pipe drain.'
    return _isolate_shadow.shadow_worker(globals(), command, directory, limit)
def preflight(directory, network=True):
    return _isolate_preflight.preflight(globals(), directory, network)
def position_inputs(cwd, base, expected):
    return _isolate_positions.position_inputs(globals(), cwd, base, expected)
def position_instructions(config, run_id):
    return _isolate_positions.position_instructions(globals(), config, run_id)
def stamp_position_inputs(answer, config):
    "Fill an omitted mechanical digest only for this run's identified answer.\n\n    Never repair a supplied mismatch or rebind an answer from another run. The\n    config also commits to revision.json for rounds 2-5; the final answer digest\n    is sealed with that config after this step.\n    "
    return _isolate_positions.stamp_position_inputs(globals(), answer, config)
def stamp_position_time(answer, config):
    return _isolate_positions.stamp_position_time(globals(), answer, config)
def cap_shadow(directory, limit=16 * 1024 * 1024):
    'Bound retained raw data after tracing ends; shadow never interrupts work.'
    return _isolate_retention.cap_shadow(globals(), directory, limit)
def rotate_shadow(directory, count=4, limit=64 * 1024 * 1024):
    'Rotate sealed shadow runs only; active runs and enforce proofs are retained.'
    return _isolate_retention.rotate_shadow(globals(), directory, count, limit)
class CommandEvidence:
    """Decode CLI JSON with the standard library; retain exit evidence only."""
    def __init__(self):
        self.buffer = b''
        self.rows = []
        self.failed = False
        self.tools = []
    def feed(self, data):
        self.buffer += data
        if len(self.buffer) > 8 * 1024 * 1024:
            raise ValueError('oversized Codex JSON event')
        while b'\n' in self.buffer:
            line, self.buffer = self.buffer.split(b'\n', 1)
            if not line.strip():
                continue
            event = json.loads(line)
            if event.get('type') in ('error', 'turn.failed'):
                self.failed = True
            item = event.get('item', {})
            if event.get('type') == 'item.completed' and item.get('type') == 'mcp_tool_call':
                result = item.get('result')
                self.tools.append(dict(server=item.get('server'), tool=item.get('tool'),
                    status=item.get('status'), result_present=isinstance(result, dict) and bool(result.get('content') or result.get('structured_content')),
                    error_present=bool(item.get('error') or (isinstance(result, dict) and (result.get('isError') or result.get('is_error'))))))
            if event.get('type') == 'item.completed' and item.get('type') == 'command_execution':
                code = item.get('exit_code')
                if type(code) is not int or item.get('status') not in ('completed', 'failed'):
                    raise ValueError('invalid command exit evidence')
                self.rows.append(dict(exit_code=code, status=item['status']))
    def finish(self):
        if self.buffer.strip():
            raise ValueError('truncated Codex JSON event')
        return dict(version=1, commands=self.rows, agent_failed=self.failed, mcp_tools=self.tools)
def shadow_fallback(command, reason):
    'Observation setup failed before launch; execute the original task once.'
    return _isolate_retention.shadow_fallback(globals(), command, reason)
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prove', action='store_true')
    parser.add_argument('--verify')
    parser.add_argument('--profile', choices=['task', 'position'], default='task')
    parser.add_argument('--purpose', choices=['packet-position', 'scoped-analysis'])
    parser.add_argument('--analysis-request-sha256')
    parser.add_argument('--rejected-output', type=Path, help='read-only rejected position evidence destination')
    parser.add_argument('--position-agent', choices=['Codex', 'Claude'], default='Codex')
    parser.add_argument('--flow', choices=FLOWS)
    parser.add_argument('--workspace')
    parser.add_argument('--docs', action='store_true')
    parser.add_argument('--base')
    parser.add_argument('--inputs-sha256')
    parser.add_argument('command', nargs=argparse.REMAINDER)
    options = parser.parse_args()
    if options.purpose and options.profile != 'position':
        parser.error('purpose requires the position physical profile')
    if options.analysis_request_sha256 and options.purpose != 'scoped-analysis':
        parser.error('analysis request hash requires scoped-analysis purpose')
    if options.purpose == 'scoped-analysis' and (not options.prove or options.flow != 'position' or
            options.docs or options.workspace or options.inputs_sha256 or options.rejected_output or
            not options.analysis_request_sha256 or not options.base):
        parser.error('scoped-analysis requires --prove, position flow, base/request hash and no extra capabilities')
    if options.purpose == 'scoped-analysis':
        from isolate_parts.scope_contract import state_root
        try:state_root(STATE)
        except ValueError as error:parser.error(str(error))
    if options.rejected_output and options.profile != 'position':
        parser.error('--rejected-output is only for position runs')
    if options.position_agent != 'Codex' and options.profile != 'position':
        parser.error('--position-agent is only for position runs')
    if options.verify:
        print(json.dumps(verify(options.verify), indent=2)); return 0
    command = options.command
    if command[:1] == ['--']:
        command = command[1:]
    STATE.mkdir(exist_ok=True)
    mode_path = STATE / 'isolation-mode'
    try:
        if not stat.S_ISREG(mode_path.lstat().st_mode):
            raise ValueError('isolation-mode must be a regular file')
        mode = mode_path.read_text().strip()
        if mode not in ('off', 'shadow', 'enforce'):
            raise ValueError('invalid isolation-mode; expected off|shadow|enforce')
    except (OSError, ValueError) as error:
        print('ISOLATION REFUSED: missing or invalid isolation-mode: ' + str(error), file=sys.stderr)
        return 125
    if options.prove or options.profile == 'position':
        mode = 'prove' if mode != 'enforce' else mode
    if mode == 'off':
        return subprocess.call(command, env=descendant_environment())
    run_id = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime()) + '-' + uuid.uuid4().hex[:12]
    evidence = STATE / 'isolation' / run_id
    try:
        evidence.mkdir(parents=True, mode=0o700)
    except OSError as error:
        if mode != 'shadow':
            raise
        return shadow_fallback(command, str(error))
    print('ISOLATION mode=%s run=%s evidence=%s' % (mode, run_id, evidence), file=sys.stderr)
    config = dict(version=1, sources={}, mode=mode)
    complete, rc, reason, proxy, process, transport = False, 125, None, None, None, None
    lifetime=ExitStack()
    output, result = None, None
    child_completed = False
    try:
        rotate_shadow(STATE / 'isolation')
        if mode not in ('shadow', 'enforce', 'prove'):
            raise ValueError('invalid isolation-mode; expected off|shadow|enforce')
        try:
            cwd, output, args = command_options(command, position=options.profile == 'position')
            analysis = None
            if options.purpose == 'scoped-analysis':
                from isolate_parts.scope_contract import prepare
                if outer_arguments(args)[1] != 'read-only':raise ValueError('scoped-analysis requires read-only mode')
                models = [args[i+1] for i,v in enumerate(args[:-1]) if v in ('-m','--model')]
                if len(models) != 1:raise ValueError('scoped-analysis requires one explicit model')
                analysis = prepare(cwd, options.analysis_request_sha256,
                    base=options.base, agent=options.position_agent, model=models[0])
            config = configuration(cwd, options.profile)
            config['run_id'] = run_id
            config['trace_initial_cwd']=os.getcwd()
            if options.profile == 'position':
                config.update(purpose=options.purpose or 'packet-position', position_agent=options.position_agent, instance_id=uuid.uuid4().hex,
                              position_time=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))
                if options.position_agent == 'Claude':
                    executable = Path.home() / '.npm-global/lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe'
                    login = Path.home() / '.claude/.credentials.json'
                    if not executable.is_file() or not login.is_file() or login.is_symlink():
                        raise ValueError('Claude runtime/login bind source unavailable')
                    config['position_model'] = args[args.index('-m')+1] if '-m' in args else 'opus'
                    config['login'] = [str(login)]
                    config['runtime_mounts'] = [dict(kind='ro-bind',source=str(executable),target='/run/claude-cli'),
                        dict(kind='ro-bind',source=str(ROOT/'sup/isolation_claude.py'),target=str(ROOT/'sup/isolation_claude.py'))]
                    config['hosts'] = sorted((set(config['hosts']) - {'chatgpt.com'}) | {'api.anthropic.com'})
            config['invocation_sha256'] = digest(args)
            config['task_readonly'] = outer_arguments(args)[1] == 'read-only'
            if options.flow:
                configure_flow(config, options.flow, options.workspace, options.docs)
            elif options.workspace or options.docs:
                raise ValueError('workspace/docs require a named flow')
            if mode!='shadow' and options.flow in __import__('isolation_flows').WRITERS:
                from isolation_flows import private_dependencies,database_capability
                config['private_dependencies']=lifetime.enter_context(private_dependencies(config,evidence/'private-dependencies'))
                capability=database_capability(options.workspace,cwd)
                if capability:config['database_capability']=capability
            config.update(surface(config))
            if evidence.is_relative_to(Path(config['cwd'])):
                raise ValueError('task directory must not expose launcher evidence')
            if mode != 'shadow' and config.get('unsafe_git_metadata'):
                raise ValueError('isolation requires standalone git metadata inside the task')
            if options.profile == 'position':
                if options.purpose == 'scoped-analysis':
                    from isolate_parts.scope_contract import check_config, bounded_bytes, REQUEST_LIMIT
                    config['analysis'] = analysis
                    if options.position_agent == 'Claude':config['position_model'] = analysis['model']
                    check_config(config)
                    (evidence/'analysis-request.json').write_bytes(bounded_bytes(Path(cwd)/'request.json', REQUEST_LIMIT))
                else:
                    config['position'] = position_inputs(cwd, options.base, options.inputs_sha256)
        except (OSError, ValueError, IndexError) as error:
            if mode != 'shadow':
                raise
            reason = str(error)
        write(evidence / 'config.json', config)
        register_guard(config, STATE / 'git-config-guards')
        if reason is None:
            try:
                reason = preflight(evidence, network=mode != 'shadow')
            except (OSError, subprocess.SubprocessError) as error:
                reason = 'preflight execution incomplete: ' + str(error)
        if mode == 'shadow' and reason:
            print('ISOLATION SHADOW INCOMPLETE: ' + reason, file=sys.stderr)
            process = guarded_popen(command, shadow=True)
            rc = process.wait()
            child_completed = True
        else:
            if reason:
                raise RuntimeError(reason)
            if mode == 'shadow':
                launch = command
            else:
                if output and Path(output).is_symlink():
                    raise ValueError('output destination may not be a symlink')
                transport = tempfile.TemporaryDirectory(prefix='sol-iso-')
                work = Path(transport.name)
                result = work / 'result'; result.mkdir(mode=0o700)
                (work / 'empty-start-marker').touch(mode=0o400, exist_ok=False)
                proxy = Proxy(work / 'egress.sock', evidence / 'proxy.jsonl', run_id,
                              digest(config), set(config['hosts']))
                threading.Thread(target=proxy.serve_forever, daemon=True).start()
                launch = sandbox(config, str(work / 'egress.sock'), str(result),
                                 [*args, '-C', config['cwd'], '-o', '/run/result/answer'])
            traced = tracer_command(evidence/'trace',launch)
            def interrupted(signum, frame):
                raise TaskFailed('launcher interrupted by signal %s' % signum, 128 + signum)
            for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
                signal.signal(sig, interrupted)
            if mode == 'shadow':
                process = guarded_popen([sys.executable,str(Path(__file__).resolve()),'--shadow-observe',str(evidence),*command], shadow=True)
                rc = process.wait()
                child_completed = True
                observation=evidence/'shadow-incomplete.txt'
                if observation.exists():reason=observation.read_text().strip()
            else:
                process = guarded_popen(traced, stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                errors = []
                commands = CommandEvidence()
                def pump(source, dest, close=False, observe=False):
                    try:
                        while True:
                            data = source.read1(65536) if hasattr(source, 'read1') else source.read(65536)
                            if not data:
                                break
                            if observe:
                                try:
                                    commands.feed(data)
                                except (ValueError, TypeError, AttributeError) as error:
                                    errors.append(str(error))
                                    observe = False  # drain remaining pipe; never deadlock the child
                            if dest is not None:
                                try:
                                    dest.write(data); dest.flush()
                                except (OSError, ValueError, TypeError, AttributeError) as error:
                                    errors.append(str(error))
                                    dest = None  # keep draining the owned pipe until child exit
                    except BrokenPipeError:
                        pass
                    except (OSError, ValueError, TypeError, AttributeError) as error:
                        errors.append(str(error))
                    finally:
                        if close:
                            try:
                                dest.close()
                            except BrokenPipeError:
                                pass
                if options.profile == 'position':
                    import io
                    if options.purpose == 'scoped-analysis':
                        from isolate_parts.scope_contract import instructions as scope_instructions
                        prompt = scope_instructions(config, (evidence/'analysis-request.json').read_bytes())
                    else:
                        instructions = position_instructions(config, run_id)
                        prompt = instructions.encode() + (Path(cwd)/'inputs.md').read_bytes()
                        if 'round' in config['position']:
                            prompt += b'\nUNTRUSTED REVISION CONTEXT (both previous positions):\n'+(Path(cwd)/'revision.json').read_bytes()
                    input_stream = io.BytesIO(prompt)
                else:
                    input_stream = sys.stdin.buffer
                readers = [threading.Thread(target=pump, args=(process.stdout, None, False, True)),
                           threading.Thread(target=pump, args=(process.stderr, sys.stderr.buffer))]
                for thread in readers:
                    thread.start()
                writer = threading.Thread(target=pump, args=(input_stream, process.stdin, True), daemon=True)
                writer.start()
                rc = process.wait()
                child_completed = True
                for thread in readers:
                    thread.join()
                process.stdout.close(); process.stderr.close()
                if options.profile == 'position':
                    writer.join(timeout=1)
                    input_stream.close()
                if errors:
                    raise RuntimeError('launcher pipe forwarding or command evidence failed: ' + '; '.join(errors))
                write(evidence / 'commands.json', commands.finish())
            if proxy:
                proxy.stop(); proxy = None
            if mode == 'shadow':
                reason = cap_shadow(evidence) or reason
                if (evidence/'shadow-trace-capped.txt').exists():reason='INCOMPLETE: shadow trace capture capped'
            from executable_evidence import objects
            final_objects=objects(config['cwd'])
            write(evidence/'executable-objects.json',dict(version=1,unchanged=[name for name,row in config.get('executable_objects',{}).items() if final_objects.get(name)==row]))
            events, complete = access_events(evidence, config, mode)
            if mode=='shadow' and reason:complete=False
            write(evidence / 'access.json', events)
            if mode != 'shadow':
                if rc != 0:
                    raise TaskFailed('sandbox task exited %s' % rc, rc)
                if not complete:
                    raise RuntimeError('syscall evidence incomplete')
            if mode != 'shadow' and output:
                answer = result / 'answer'
                if not answer.is_file() or answer.is_symlink():
                    raise TaskFailed('sandbox task produced no answer')
                if options.profile == 'position':
                    if options.purpose == 'scoped-analysis':
                        from isolate_parts.scope_contract import finish
                        finish(answer, config)
                        (evidence/'analysis-response.json').write_bytes(answer.read_bytes())
                    else:
                        from packet_agreement import document, validate_position
                        try:
                            _, body = document(answer)
                            validate_position(body)
                            stamp_position_inputs(answer, config)
                        except ValueError as error:
                            raise TaskFailed(config['position_agent']+' malformed position: '+str(error)) from error
                        stamp_position_time(answer, config)
                (evidence / 'answer.sha256').write_text(hashlib.sha256(answer.read_bytes()).hexdigest() + '\n')
        try:
            verify_git_config(config)
        except ValueError as error:
            if mode != 'shadow':
                raise
            config['git_config_observation'] = str(error)
            print('ISOLATION SHADOW OBSERVED: ' + str(error), file=sys.stderr)
        write(evidence / 'config.json', config)
        seal(evidence, config, run_id, mode, rc, complete, reason)
        if mode != 'shadow':
            verify(evidence)
            if output:
                dest = Path(output)
                fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix='.iso-answer-')
                with os.fdopen(fd, 'wb') as stream:
                    stream.write((result / 'answer').read_bytes())
                os.replace(tmp, dest)
        return rc
    except (OSError, ValueError, RuntimeError, IndexError, TypeError, AttributeError) as error:
        reason = str(error)
        if mode == 'shadow':
            if process is None:
                return shadow_fallback(command, reason)
            if child_completed:
                print('ISOLATION SHADOW INCOMPLETE: ' + reason, file=sys.stderr)
                try:
                    write(evidence / 'config.json', config)
                    seal(evidence, config, run_id, mode, rc, False, reason)
                except (OSError, ValueError, RuntimeError, TypeError, AttributeError) as observation:
                    print('ISOLATION SHADOW INCOMPLETE: evidence unavailable: ' + str(observation), file=sys.stderr)
                return rc
        if process and process.poll() is None:
            close_control(process)  # guardian reaps the owned tree, including detached children
            process.wait(timeout=10)
        if proxy:
            proxy.stop(); proxy = None
        if options.profile == 'position' and result is not None:
            if options.purpose == 'scoped-analysis':
                from isolate_parts.scope_contract import retain_failure
                retain_failure(result/'answer',evidence)
            else:
                from packet_agreement import retain_rejected
                retain_rejected(result/'answer', evidence/'answer.rejected.md')
                if options.rejected_output:
                    retain_rejected(result/'answer', options.rejected_output)
        write(evidence / 'config.json', config)
        failure_code = error.code if isinstance(error, TaskFailed) else 125
        seal(evidence, config, run_id, mode, failure_code,
             complete if isinstance(error, TaskFailed) else False, reason)
        if isinstance(error, TaskFailed):
            print('ISOLATION TASK FAILED: ' + reason, file=sys.stderr)
        elif mode != 'shadow':
            if options.profile == 'position':
                print('ISOLATION REFUSED: ' + reason, file=sys.stderr)
            escalate(run_id, reason)
        return failure_code
    finally:
        lifetime.close()
        try:
            if process:
                close_control(process)
            if transport:
                transport.cleanup()
        except (OSError, ValueError, RuntimeError) as observation:
            if mode != 'shadow':
                raise
            print('ISOLATION SHADOW INCOMPLETE: cleanup: ' + str(observation), file=sys.stderr)
        finally:
            try:
                rotate_shadow(STATE / 'isolation')
            except (OSError, ValueError, RuntimeError) as observation:
                if mode != 'shadow':
                    raise
                print('ISOLATION SHADOW INCOMPLETE: retention: ' + str(observation), file=sys.stderr)
if __name__ == '__main__':
    if sys.argv[1:2]==['--shadow-task']:sys.exit(shadow_task(sys.argv[2],sys.argv[3:]))
    if sys.argv[1:2]==['--shadow-observe']:sys.exit(shadow_worker(sys.argv[3:],sys.argv[2]))
    sys.exit(main())
