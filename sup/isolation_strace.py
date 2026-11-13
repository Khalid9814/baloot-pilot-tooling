"""Strace 6.8 open grammar v1; authorization stays in the auditor."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import string

from pyparsing import (Combine, Literal, Optional, ParseBaseException, Suppress,
                       Word, nested_expr, original_text_for, quoted_string)


# Parse the balanced syscall arguments, including quoted strings containing
# parentheses or result-like text. A successful FD annotation is a separate
# object from strace's external deletion marker, not a regex-stripped suffix.
_integer = Combine(Optional(Literal('-')) + Word(string.digits))
_fd = original_text_for(nested_expr('<', '>', ignore_expr=quoted_string))
_fd.add_parse_action(lambda tokens: tokens[0][1:-1])
_fd = _fd('path')
_deleted = Literal('(deleted)').leave_whitespace()('deleted')
_errno = Word(string.ascii_uppercase, string.ascii_uppercase + string.digits + '_')
_result = (_integer('number') + Optional(_fd + Optional(_deleted)) +
           Optional(_errno('errno') + Optional(nested_expr())))
_open = (Suppress(Word(string.digits + '.')) +
         Suppress(Literal('openat2') | Literal('openat') | Literal('open')) +
         Suppress(nested_expr(ignore_expr=quoted_string | nested_expr('<', '>'))) + Suppress('=') + _result)


def open_result(line):
    """Return (fd/errno result, decoded-annotation text), or an evidence gap.

    Only the exact deleted marker on a successful absolute file annotation is
    supported. Anonymous objects and unannotated success keep their existing
    policy checks; unknown trailing bytes never become a successful open.
    """
    try:
        row = _open.parse_string(line, parse_all=True)
        number, path = int(row.number), row.get('path')
        if row.get('deleted') and (number < 0 or not path.startswith('/')):
            return None
        if row.get('errno') and (number != -1 or path is not None):
            return None
        if number < 0 and path is not None:
            return None
        return number, path
    except ParseBaseException:
        return None
