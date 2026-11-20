"""Plan chooser retention; explicit call-time context preserves public dependency seams."""


def cap_shadow(_module_context, /, directory, limit):
    """Bound retained raw data after tracing ends; shadow never interrupts work."""
    traces = list(directory.glob('trace.*'))
    if sum(p.stat().st_size for p in traces) <= limit:
        return None
    for path in traces:
        path.unlink()
    reason = 'shadow trace retention cap exceeded; raw traces discarded (INCOMPLETE)'
    (directory / 'shadow-trace-capped.txt').write_text(reason + '\n')
    return reason


def rotate_shadow(_module_context, /, directory, count, limit):
    """Rotate sealed shadow runs only; active runs and enforce proofs are retained."""
    if not directory.exists():
        return
    os_module = _module_context['os']
    stat_module = _module_context['stat']

    def read_metadata(path):
        fd = None
        try:
            fd = os_module.open(path, os_module.O_RDONLY | os_module.O_NOFOLLOW | os_module.O_NONBLOCK)
            info = os_module.fstat(fd)
            if not stat_module.S_ISREG(info.st_mode) or info.st_size > 1024 * 1024:
                return None
            raw = os_module.read(fd, 1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                return None
            value = _module_context['json'].loads(raw.decode('utf-8'))
            return value if isinstance(value, dict) else None
        except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
            return None
        finally:
            if fd is not None:
                os_module.close(fd)

    fd = _module_context['os'].open(directory, _module_context['os'].O_RDONLY | _module_context['os'].O_DIRECTORY)
    try:
        _module_context['fcntl'].flock(fd, _module_context['fcntl'].LOCK_EX)
        sealed = []
        for path in directory.iterdir():
            if not path.is_dir() or path.is_symlink():
                continue
            receipt = read_metadata(path / 'receipt.json')
            if receipt is None:
                try:import psutil
                except ImportError:continue
                owner = read_metadata(path / 'owner.json')
                processes = owner.get('processes') if owner else None
                if (not owner or owner.get('mode') != 'shadow' or not isinstance(processes, list) or
                        not processes or any(not isinstance(row, dict) or type(row.get('pid')) is not int or
                        not isinstance(row.get('created'), (int, float)) or type(row.get('created')) is bool
                        for row in processes)):
                    continue
                try:
                    active=False
                    for row in processes:
                        try:active |= psutil.Process(row['pid']).create_time()==row['created']
                        except psutil.NoSuchProcess:pass
                    if not active:_module_context['shutil'].rmtree(path)
                except (OSError, ValueError, KeyError, TypeError, psutil.Error):pass
                continue
            if receipt.get('mode') == 'shadow':
                size = sum(p.stat().st_size for p in path.iterdir() if p.is_file())
                sealed.append((path, size))
        total = 0
        for index, (path, size) in enumerate(sorted(sealed, reverse=True)):
            if index >= count or total + size > limit:
                _module_context['shutil'].rmtree(path)
            else:
                total += size
    finally:
        _module_context['os'].close(fd)


def shadow_fallback(_module_context, /, command, reason):
    """Observation setup failed before launch; execute the original task once."""
    print('ISOLATION SHADOW INCOMPLETE: ' + reason, file=_module_context['sys'].stderr)
    child = _module_context['guarded_popen'](command, shadow=True)
    try:
        return child.wait()
    finally:
        try:
            _module_context['close_control'](child)
        except OSError as observation:
            print('ISOLATION SHADOW INCOMPLETE: cleanup: ' + str(observation), file=_module_context['sys'].stderr)
