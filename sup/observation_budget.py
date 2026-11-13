"""Independent observation deadlines; results publish before the next source."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import signal,time
from contextlib import contextmanager
class ObservationTimeout(Exception):pass
@contextmanager
def deadline(seconds):
    handler=signal.getsignal(signal.SIGALRM);prior=signal.setitimer(signal.ITIMER_REAL,0);started=time.monotonic()
    def expired(*_):raise ObservationTimeout('individual observation deadline exceeded')
    signal.signal(signal.SIGALRM,expired);signal.setitimer(signal.ITIMER_REAL,min(seconds,prior[0]) if prior[0] else seconds)
    try:yield
    finally:
        signal.setitimer(signal.ITIMER_REAL,0);signal.signal(signal.SIGALRM,handler)
        if prior[0]:signal.setitimer(signal.ITIMER_REAL,max(.001,prior[0]-(time.monotonic()-started)),prior[1])
def collect(readers,budget=.6,publish=None):
    result={}
    for key,reader in readers:
        try:
            with deadline(budget):result.update(reader())
        except Exception as exc:result[key]=('CRIT',f'health observation failed: {type(exc).__name__}: {exc}')
        if publish:publish(dict(result))
    return result
