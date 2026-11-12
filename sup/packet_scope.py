"""Canonical exact packet scope parser, shared by admission and completion."""
import json
import re
EXACT_PATH = re.compile(r'[A-Za-z0-9_.@\[\]-]+(?:/[A-Za-z0-9_.@\[\]-]+)*')
HEADER = re.compile(r'^[A-Z][A-Z0-9_ -]*:')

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

def parse_expected(lines):
    """Exact path list of a packet; any token that is not an exact path makes it unparseable."""
    sec = section(lines, 'EXPECTED_FILES')
    if sec is None:return None, ['EXPECTED_FILES missing or repeated']
    if sec.lstrip().startswith(('[', '{')):
        try:
            paths = json.loads(sec)
        except ValueError:
            return None, ['EXPECTED_FILES invalid JSON']
        if (not isinstance(paths, list) or not paths or
                any(not isinstance(path, str) or not EXACT_PATH.fullmatch(path) or
                    any(part in ('.', '..') for part in path.split('/')) for path in paths)):
            return None, ['EXPECTED_FILES JSON must be a nonempty exact-path array']
        if len(set(paths)) != len(paths):return None, ['EXPECTED_FILES duplicate paths']
        return paths, []
    from nochange_preflight import packet_paths
    paths = packet_paths('EXPECTED_FILES: ' + sec)
    tokens = [t.strip('`\"\'').rstrip('.;') for t in re.split(r'[,\s]+',sec) if t not in ('','-','*')]
    bad = [t for t in tokens if t not in paths] + [p for p in paths if not EXACT_PATH.fullmatch(p) or any(x in ('.','..') for x in p.split('/'))]
    return (paths, bad) if paths else (None, ['EXPECTED_FILES empty'])
