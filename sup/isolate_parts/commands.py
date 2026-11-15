"""Plan chooser commands; explicit call-time context preserves public dependency seams."""


def write(_module_context, /, path, data):
    path.write_text(_module_context['json'].dumps(data, indent=2) + '\n')


def escalate(_module_context, /, run_id, reason):
    path = _module_context['STATE'] / ('ESCALATE-isolation-' + run_id)
    path.write_text('Isolation failed closed; no unsandboxed retry.\n' + reason + '\n')
    print('ISOLATION ESCALATE ' + str(path), file=_module_context['sys'].stderr)


def command_options(_module_context, /, command, position):
    if len(command) < 2 or _module_context['Path'](command[0]).name != 'codex' or command[1] != 'exec':
        raise ValueError('only codex exec commands are accepted')
    cwd, output, args = None, None, []
    i = 2
    while i < len(command):
        arg = command[i]
        if arg in ('-C', '--cd', '-o', '--output-last-message', '--add-dir'):
            value = command[i+1]; i += 2
            if position and arg == '--add-dir':
                raise ValueError('position may not request extra directories')
            if arg in ('-C', '--cd'):
                cwd = value
            elif arg in ('-o', '--output-last-message'):
                output = value
            continue
        if arg in ('-c', '--config'):
            value = command[i+1]; i += 2
            key = value.split('=', 1)[0]
            if key in ('model_reasoning_effort',):
                args += [arg, value]
            continue
        if arg in ('-m', '--model', '-s', '--sandbox'):
            args += command[i:i+2]; i += 2; continue
        if arg == '--skip-git-repo-check' or arg == '-':
            args.append(arg); i += 1; continue
        if arg.startswith('-'):
            raise ValueError('unsupported pilot Codex option: ' + arg)
        if position:
            raise ValueError('position prompt comes only from verified inputs.md')
        args.append(arg); i += 1
    if cwd is None:
        raise ValueError('explicit task directory (-C) is required')
    if position and (not args or args[-1] != '-'):
        raise ValueError('position generation requires stdin prompt marker')
    return cwd, output, args


def descendant_environment(_module_context, /):
    env = dict(_module_context['os'].environ)
    env.pop('BASH_FUNC_git%%', None)
    env.pop('BASH_FUNC_gh%%', None)
    shim = str(_module_context['ROOT'] / 'sup/git-bin')
    env['PATH'] = ':'.join(p for p in env.get('PATH', '').split(':') if p.rstrip('/') != shim)
    return env


def guarded_popen(_module_context, /, command, shadow, **kwargs):
    kwargs.setdefault('env', _module_context['descendant_environment']())
    inherited = tuple(kwargs.pop('pass_fds', ()))
    if any(type(fd) is not int or fd < 3 for fd in inherited):
        raise ValueError('invalid inherited guardian lease descriptor')
    for fd in inherited:_module_context['os'].fstat(fd)
    read_fd, write_fd = _module_context['os'].pipe()
    try:
        process = _module_context['subprocess'].Popen([_module_context['sys'].executable, str(_module_context['ROOT'] / 'sup/isolation_guard.py'),
                                    *(['--shadow'] if shadow else []), str(read_fd), *command],
                                   pass_fds=tuple(dict.fromkeys((read_fd, *inherited))), start_new_session=True, **kwargs)
        process.control_fd = write_fd
        return process
    except BaseException:
        _module_context['os'].close(write_fd)
        raise
    finally:
        _module_context['os'].close(read_fd)


def close_control(_module_context, /, process):
    fd = getattr(process, 'control_fd', None)
    if fd is not None:
        _module_context['os'].close(fd)
        process.control_fd = None


def tracer_command(_module_context, /, output, command, shadow):
    return [_module_context['shutil'].which('strace') or 'strace','-f' if shadow else '-ff','-ttt','-yy',
            '--decode-pids=pidns','-s','4096','-o',str(output),'-e',_module_context['TRACE_CALLS'],*command]
