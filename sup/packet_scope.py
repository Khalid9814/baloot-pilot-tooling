"""Canonical exact packet scope parser, shared by admission and completion."""
import re
from packet_fields import EXACT_PATH,HEADER,parse_expected

def section(lines, name):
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
