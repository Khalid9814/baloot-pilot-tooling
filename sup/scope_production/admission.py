"""Scope effects share the authoritative host, remedy reservation and fresh capacity."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import stat
from .phases import Deferred


def authoritative():
    if os.environ.get('BALOOT_HOST','khalidWorks')!='khalidWorks':
        raise ValueError('scope effects require the authoritative remedy host')


def capacity(root,state,sid,load_allowed=None):
    authoritative()
    from plan_remedy import load_allowed as policy, atomic_json
    from agreement_producer_parts.remedy_pressure import recovery_capacity
    if not (load_allowed or policy)(Path(state),'AGREEMENT',sid):
        raise Deferred('scope measurement waits for governor admission',cause='capacity-wait')
    if not recovery_capacity(Path(root),Path(state),sid,'AGREEMENT',atomic_json):
        raise Deferred('scope measurement waits for fresh governor capacity',cause='capacity-wait')


@contextmanager
def lease(state,sid,descriptor=None):
    """Never unlock an inherited open description still owned by its parent."""
    authoritative();state=Path(state)
    if descriptor is None:
        from plan_remedy import reservation
        with reservation(state,sid) as owned:
            if owned is None:raise Deferred('scope remedy reservation busy',cause='reservation-wait')
            with lease(state,sid,owned):yield owned
        return
    if type(descriptor) is not int or descriptor<3:raise ValueError('invalid scope reservation descriptor')
    path=state/'plan-remedy.lock'
    actual=os.fstat(descriptor);expected=path.lstat()
    if (not stat.S_ISREG(actual.st_mode) or not stat.S_ISREG(expected.st_mode) or
            (actual.st_dev,actual.st_ino)!=(expected.st_dev,expected.st_ino)):
        raise ValueError('scope reservation descriptor differs from current regular lock')
    # Same inode alone is not a reservation. Under the same claim mutex,
    # acquire/reassert LOCK_EX on the inherited open description nonblockingly.
    with (state/'.claimlock.mutex').open('a') as claim:
        try:
            fcntl.flock(claim,fcntl.LOCK_EX|fcntl.LOCK_NB)
            current=path.lstat()
            if (current.st_dev,current.st_ino)!=(actual.st_dev,actual.st_ino) or not stat.S_ISREG(current.st_mode):
                raise ValueError('scope reservation lock changed before admission')
            fcntl.flock(descriptor,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise Deferred('scope remedy reservation held by another owner',cause='reservation-wait') from None
    yield descriptor
