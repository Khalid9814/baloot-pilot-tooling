"""Plan chooser preflight; explicit call-time context preserves public dependency seams."""


def preflight(_module_context, /, directory, network):
    try:
        _module_context['importlib'].import_module('psutil')
    except ImportError:
        return 'required Python dependency unavailable: psutil'
    for name in ('strace', 'bwrap', 'socat', 'node'):
        if not _module_context['shutil'].which(name):
            return 'required executable unavailable: ' + name
    trace = directory / 'probe.trace'
    def probe(command):
        try:
            return _module_context['subprocess'].run(command, stdout=_module_context['subprocess'].DEVNULL, stderr=_module_context['subprocess'].PIPE, timeout=10)
        except (OSError, _module_context['subprocess'].SubprocessError) as error:
            (directory / 'probe.failure').write_text('preflight: ' + str(error))
            return None
    result = probe(_module_context['tracer_command'](trace,['/usr/bin/true'],shadow=not network))
    if result is None:return 'preflight execution incomplete; see probe.failure'
    (directory / 'probe.stderr').write_bytes(result.stderr)
    if result.returncode:
        return 'strace preflight failed (exit %s); see probe.stderr' % result.returncode
    if network:
        result = probe(['bwrap', *_module_context['BWRAP_FLAGS'],
                                 '--ro-bind', '/usr', '/usr', '--ro-bind', '/lib', '/lib',
                                 '--ro-bind', '/lib64', '/lib64', '--proc', '/proc',
                                 '--dev', '/dev', '/usr/bin/true'])
        if result is None:return 'preflight execution incomplete; see probe.failure'
        (directory / 'bwrap.stderr').write_bytes(result.stderr)
        if result.returncode:
            return 'bwrap namespace preflight failed (exit %s)' % result.returncode
    return None
