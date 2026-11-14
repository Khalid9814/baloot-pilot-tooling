"""Plan chooser deadlines; explicit call-time context preserves public dependency seams."""


def observation_deadline(_module_context, /, seconds):
    handler = _module_context['signal'].getsignal(_module_context['signal'].SIGALRM)
    prior = _module_context['signal'].setitimer(_module_context['signal'].ITIMER_REAL, 0)
    started = _module_context['time'].monotonic()
    def expired(*_):
        raise _module_context['ObservationDeadline']('individual observation deadline exceeded')
    _module_context['signal'].signal(_module_context['signal'].SIGALRM, expired)
    _module_context['signal'].setitimer(_module_context['signal'].ITIMER_REAL, min(seconds, prior[0]) if prior[0] else seconds)
    try:
        yield
    finally:
        _module_context['signal'].setitimer(_module_context['signal'].ITIMER_REAL, 0)
        _module_context['signal'].signal(_module_context['signal'].SIGALRM, handler)
        if prior[0]:
            _module_context['signal'].setitimer(_module_context['signal'].ITIMER_REAL, max(.001, prior[0]-(_module_context['time'].monotonic()-started)), prior[1])


def deadline_alert(_module_context, /, history, key, error, elapsed, guard):
    count = history.finish(key, True)
    return ('CRIT' if count >= _module_context['BREACH_CRIT_COUNT'] else 'WARN',
            f'infrastructure observation deadline breach: {key}; duration={elapsed:.3f}s; '
            f'guard={guard:g}s; consecutive={count}/{_module_context['BREACH_CRIT_COUNT']}; '
            f'{type(error).__name__}: {str(error)[:160]}')
