"""Plan chooser shadow; explicit call-time context preserves public dependency seams."""


def shadow_task(_module_context, /, directory, command):
    directory=_module_context['Path'](directory)
    _module_context['write'](directory/'shadow.started',dict(pid=_module_context['os'].getpid()))
    try:rc=_module_context['subprocess'].call(command,env=_module_context['descendant_environment']())
    except OSError as error:
        print(str(error),file=_module_context['sys'].stderr);rc=125
    rc=rc if rc>=0 else 128-rc
    try:
        tmp=directory/'shadow.done.tmp';_module_context['write'](tmp,dict(exit_code=rc));tmp.replace(directory/'shadow.done')
    except OSError as error:print('ISOLATION SHADOW INCOMPLETE: terminal handshake: '+str(error),file=_module_context['sys'].stderr)
    return rc


def shadow_worker(_module_context, /, command, directory, limit):
    """One owned observer, with a primary-task handshake and bounded pipe drain."""
    import psutil
    directory=_module_context['Path'](directory); problems=[]; total=0
    def incomplete(reason):
        reason=reason[:200]
        if reason not in problems and len(problems)<8:problems.append(reason)
        try:(directory/'shadow-incomplete.txt').write_text('INCOMPLETE: '+'; '.join(problems)+'\n')
        except OSError:print('ISOLATION SHADOW INCOMPLETE: '+reason,file=_module_context['sys'].stderr)
    def ownership(tracer=None):
        processes=[psutil.Process(_module_context['os'].getpid()),psutil.Process(_module_context['os'].getppid())]
        if tracer is not None:processes.append(psutil.Process(tracer.pid))
        _module_context['write'](directory/'owner.json',dict(mode='shadow',processes=[dict(pid=p.pid,created=p.create_time()) for p in processes]))
    try:ownership()
    except (OSError,psutil.Error) as error:
        incomplete('owner record unavailable: '+str(error));return _module_context['subprocess'].call(command,env=_module_context['descendant_environment']())
    read_fd,write_fd=_module_context['os'].pipe()
    def capture():
        nonlocal total
        try:
            with _module_context['os'].fdopen(read_fd,'rb') as stream:
                while True:
                    line=stream.readline(65537)
                    if not line:break
                    if total+len(line)>limit or len(line)>65536:
                        if not (directory/'shadow-trace-capped.txt').exists():
                            try:(directory/'shadow-trace-capped.txt').write_text('INCOMPLETE: active shadow trace cap exceeded\n')
                            except OSError:incomplete('active shadow trace cap exceeded')
                        continue  # drain without retaining; never interrupt the task
                    match=__import__('re').match(rb'^(?:\[pid +)?([0-9]+)\]? +([0-9]+\.[0-9]+ .*)',line)
                    if not match:
                        incomplete('unsupported shadow trace record');continue
                    data=match[2]+b'\n'
                    try:
                        with (directory/('trace.'+match[1].decode())).open('ab') as out:out.write(data)
                        total+=len(data)
                    except OSError as error:incomplete('trace storage unavailable: '+str(error))
        except OSError as error:incomplete('trace drain unavailable: '+str(error))
    thread=_module_context['threading'].Thread(target=capture,daemon=True);thread.start()
    wrapped=[_module_context['sys'].executable,str(_module_context['Path'](_module_context['__file__']).resolve()),'--shadow-task',str(directory),*command]
    tracer=None
    try:
        try:
            tracer=_module_context['subprocess'].Popen(_module_context['tracer_command']('/proc/self/fd/'+str(write_fd),wrapped,shadow=True),pass_fds=(write_fd,),env=_module_context['descendant_environment']())
            ownership(tracer)
        except (OSError,psutil.Error) as error:
            incomplete('tracer setup failed: '+str(error))
        finally:_module_context['os'].close(write_fd)
        if tracer is not None:
            while tracer.poll() is None:
                if (directory/'shadow.done').exists():break
                _module_context['time'].sleep(.02)
            if (directory/'shadow.done').exists():
                rc=_module_context['json'].loads((directory/'shadow.done').read_text())['exit_code']
                try:tracer.wait(timeout=.2)
                except _module_context['subprocess'].TimeoutExpired:
                    incomplete('primary completed; retiring remaining observer descendants')
                    tracer.terminate()
                    try:tracer.wait(timeout=1)
                    except _module_context['subprocess'].TimeoutExpired:tracer.kill();tracer.wait(timeout=1)
                return rc
        if not (directory/'shadow.started').exists():
            incomplete('tracer exited before task launch; executing original once')
            return _module_context['subprocess'].call(command,env=_module_context['descendant_environment']())
        incomplete('primary task has no terminal handshake; no retry')
        return tracer.returncode or 125
    finally:
        thread.join(timeout=1)
        if thread.is_alive():incomplete('observer drain did not finish')
