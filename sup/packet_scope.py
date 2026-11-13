"""Canonical exact packet scope parser, shared by admission and completion."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import re
from packet_fields import EXACT_PATH,HEADER,parse_expected

def section(lines, name):
    # Explicit legacy spelling only. Values still pass the exact-path parser;
    # prose alternatives/open scopes are never inferred or rewritten on disk.
    lines = [re.sub(r'^\*\*'+re.escape(name)+r':\*\*', name+':', l) for l in lines]
    idx = [i for i, l in enumerate(lines) if l.startswith(name + ':')]
    if len(idx) != 1:
        return None
    i = idx[0]
    body = [lines[i][len(name) + 1:]]
    for l in lines[i + 1:]:
        if HEADER.match(l) or re.match(r'^#{1,6}\s', l):
            break
        body.append(l)
    return '\n'.join(body)
