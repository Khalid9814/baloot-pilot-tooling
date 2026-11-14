"""Plan chooser deadlines; explicit call-time context preserves public dependency seams."""


def deadline_signal(_module_context, /, signum, frame):
    raise _module_context['DetectorDeadline']('watchdog individual observation deadline exceeded')


def detector_failed(_module_context, /, key, error):
    _module_context['outcomes'][key] = 'unknown'
    _module_context['signal'].setitimer(_module_context['signal'].ITIMER_REAL, 0)
    if _module_context['detector_started'] is not None and isinstance(error, (_module_context['DetectorDeadline'], _module_context['subprocess'].TimeoutExpired, TimeoutError)):
        elapsed = _module_context['time'].monotonic()-_module_context['detector_started']
        _module_context['alerts'][key] = _module_context['deadline_alert'](_module_context['history'], key, error, elapsed, _module_context['detector_guard'])
    else:
        _module_context['history'].finish(key, False)
        _module_context['alerts'][key] = ('CRIT', 'watchdog detector unavailable: ' + type(error).__name__ + ': ' + str(error)[:160])


def detector_completed(_module_context, /, key):
    _module_context['outcomes'][key] = 'healthy'
    _module_context['signal'].setitimer(_module_context['signal'].ITIMER_REAL, 0)
    _module_context['history'].finish(key, False)
