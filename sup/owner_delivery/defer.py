"""Defer delivery while a reservation callback runs under the merge lock."""
from contextvars import ContextVar
from contextlib import contextmanager

_deferred = ContextVar('owner_delivery_deferred', default=False)


def delivery_deferred():
    return _deferred.get()


@contextmanager
def defer_delivery():
    token = _deferred.set(True)
    try:
        yield
    finally:
        _deferred.reset(token)
