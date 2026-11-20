"""Packet field schema, section/path parser and independent-position contract.

The chooser, agreement admission and launcher share these definitions. Legacy
packets keep their parser; newly generated positions must use the strict block.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json
import re

COMPLETE = ('ISSUE_NUMBER', 'TASK_CODE', 'TASK_TITLE', 'OBJECTIVE', 'BASE_BRANCH',
            'WORK_BRANCH', 'EXPECTED_FILES', 'SAFETY_CHECK', 'VERIFICATION',
            'COMMIT_MESSAGE', 'PR_TITLE', 'PR_BODY', 'MERGE_POLICY', 'NEXT_TASK',
            'README_IMPACT', 'README_IMPACT_REASON', 'LIBRARY_ADMISSION', 'MEASURED_SIZE')
PILOT_KEYS = ('ISSUE_NUMBER', 'TASK_CODE', 'TASK_TITLE', 'OBJECTIVE', 'BASE_BRANCH', 'WORK_BRANCH')
POSITION_KEYS = tuple(key for key in COMPLETE if key not in PILOT_KEYS) + ('APPROACH', 'RISKS', 'UNRESOLVED_QUESTIONS')
PROSE_KEYS = ('APPROACH', 'RISKS', 'UNRESOLVED_QUESTIONS')
HEADER = re.compile(r'^[A-Z][A-Z0-9_ -]*:')
EXACT_PATH = re.compile(r'[A-Za-z0-9_.@\[\]-]+(?:/[A-Za-z0-9_.@\[\]-]+)*')
MAX_EXPECTED_FILES = 128
MAX_EXPECTED_FILES_BYTES = 16384


def pilot_branches(task_code):
    """Owner #1527 c6769881753 administrative defaults, never agent choices."""
    return dict(BASE_BRANCH='main', WORK_BRANCH='codex/'+task_code.lower())


BRANCH_RULE = 'BASE {BASE_BRANCH}, WORK_BRANCH {WORK_BRANCH}'.format(
    **pilot_branches('<task-code lowercase>'))


def section(lines, name):
    idx = [i for i, l in enumerate(lines) if l.startswith(name + ':')]
    if len(idx) != 1:
        return None
    i = idx[0]
    body = [lines[i][len(name) + 1:]]
    for l in lines[i + 1:]:
        if HEADER.match(l):
            break
        body.append(l)
    return '\n'.join(body)

def parse_expected(lines):
    """Exact path list of a packet; any token that is not an exact path makes it unparseable."""
    from packet_scope import section as scope_section
    sec = scope_section(lines, 'EXPECTED_FILES')
    if sec is None:return None, ['EXPECTED_FILES missing or repeated']
    if len(sec.encode('utf-8', errors='surrogateescape')) > MAX_EXPECTED_FILES_BYTES:
        return None, ['EXPECTED_FILES exceeds encoded byte limit']
    if sec.lstrip().startswith(('[', '{')):
        try:
            paths = json.loads(sec)
        except ValueError:
            return None, ['EXPECTED_FILES invalid JSON']
        if (not isinstance(paths, list) or not paths or
                any(not isinstance(path, str) or path.startswith('-') or not EXACT_PATH.fullmatch(path) or
                    any(part in ('.', '..') for part in path.split('/')) for path in paths)):
            return None, ['EXPECTED_FILES JSON must be a nonempty exact-path array']
        if len(set(paths)) != len(paths):return None, ['EXPECTED_FILES duplicate paths']
        if len(paths) > MAX_EXPECTED_FILES:return None, ['EXPECTED_FILES exceeds file count limit']
        return paths, []
    from nochange_preflight import packet_paths
    # Plain legacy scopes are comma-separated paths or one path per list line.
    # Whitespace prose must not turn words like "or another file" into paths.
    for item in re.split(r'[,\n]+', sec):
        item = re.sub(r'^[-*]\s+', '', item.strip()).strip('`"\'').rstrip('.;')
        if item and not EXACT_PATH.fullmatch(item):
            return None, ['EXPECTED_FILES needs exact paths separated by commas or list lines']
    paths = packet_paths('EXPECTED_FILES: ' + sec)
    tokens = [t.strip('`\"\'').rstrip('.;') for t in re.split(r'[,\s]+',sec) if t not in ('','-','*')]
    bad = [t for t in tokens if t not in paths] + [p for p in paths if p.startswith('-') or not EXACT_PATH.fullmatch(p) or any(x in ('.','..') for x in p.split('/'))]
    if paths and not bad and len(paths) > MAX_EXPECTED_FILES:
        return None, ['EXPECTED_FILES exceeds file count limit']
    return (paths, bad) if paths else (None, ['EXPECTED_FILES empty'])

def position_template():
    return ''.join(key+': '+('["path/to/file.ext"]' if key == 'EXPECTED_FILES' else '<value>')+'\n'
                   for key in POSITION_KEYS)


def position_contract():
    return ('POSITION ANSWER CONTRACT (identical for both agents):\n'
            'After the required fenced JSON metadata record, an optional blank line (or whitespace-only '
            'lines) may precede the header block. The answer body MUST start '
            'with the following literal header template. Replace every value; keep every key in exactly '
            'this order; all keys are required and duplicates are refused, including after the block. '
            'All administrative and scope keys (every key except APPROACH, RISKS and '
            'UNRESOLVED_QUESTIONS) must each be one nonempty single-line KEY: value, with no '
            'continuation or intervening blank lines. APPROACH, RISKS and UNRESOLVED_QUESTIONS '
            'are nonempty prose sections read by section(); their value may start on the header line '
            'or the next line and may include numbered lists or bullets. APPROACH and RISKS continue '
            'up to the next header matching ^[A-Z][A-Z0-9_ -]*: (including any intervening blank lines). '
            'UNRESOLVED_QUESTIONS ends at the first blank or whitespace-only line, or end of answer; '
            'until that boundary every continuation line belongs to its value. Do not put blank '
            'lines within that final section. Header-like lines are reserved for '
            'the ordered keys inside the block. No preamble or Markdown headings may precede the block. '
            'The block must contain no code fences and MUST NOT itself be fenced; only the JSON '
            'metadata record is fenced. EXPECTED_FILES must be a '
            'single-line nonempty JSON list of exact repository-relative file paths, accepted by '
            'parse_expected; no globs, dot/dot-dot segments, absolute paths or prose. '
            'Use none for UNRESOLVED_QUESTIONS only when there are no questions. '
            'The pilot supplies '+', '.join(PILOT_KEYS)+' from the approved plan and its '
            'administrative issue constraint; agents must omit these headers. Any agent-supplied '
            'single-line copies are ignored and can never override the plan. '
            'Branch defaults: '+BRANCH_RULE+'. '
            'Free prose may come only after the entire header block, separated by a blank line. '
            'Do not repeat header keys in prose. Malformed answers are execution failures and a fresh '
            'round will be required; the pilot never repairs answers or infers files from prose.\n'
            +position_template())


def position_content(body):
    """Exclude pilot-owned header lines without changing the saved position."""
    return '\n'.join(line for line in body.splitlines() if line.partition(':')[0] not in PILOT_KEYS)+'\n'


def validate_position(body):
    """Validate agent output, never rewrite it or infer paths from Markdown prose."""
    lines = position_content(body).splitlines()
    start = 0
    while start < len(lines) and not lines[start].strip():
        start += 1
    lines = lines[start:]
    expected = [line for line in lines if line.startswith('EXPECTED_FILES:')]
    if len(expected) != 1:
        raise ValueError('EXPECTED_FILES header missing or not an exact list: missing or repeated header')
    value = expected[0].partition(':')[2].strip()
    paths, bad = parse_expected(expected)
    if not value.startswith('[') or paths is None or bad or not paths:
        raise ValueError('EXPECTED_FILES header missing or not an exact list: '+
                         '; '.join(bad or ['single-line nonempty JSON list required']))
    cursor = 0
    for key in POSITION_KEYS:
        line = lines[cursor] if cursor < len(lines) else ''
        if (not line.startswith(key+': ') and not (key in PROSE_KEYS and line == key+':')):
            raise ValueError(key+' header missing, empty or out of order at header line '+str(cursor+1))
        if section(lines, key) is None:
            raise ValueError('duplicate position header '+key)
        start = cursor
        cursor += 1
        if key in PROSE_KEYS:
            while cursor < len(lines) and not HEADER.match(lines[cursor]):
                # The last section has no following header: its first blank
                # line unambiguously separates it from optional free prose.
                if key == 'UNRESOLVED_QUESTIONS' and not lines[cursor].strip():
                    break
                cursor += 1
        if not section(lines[start:cursor], key).strip():
            raise ValueError(key+' header empty')
    rest = lines[cursor:]
    if rest and rest[0].strip():
        raise ValueError('position prose must follow the header block after a blank line')
    # Limit sections to the header block so prose cannot become a header value.
    block = lines[:cursor]
    if any(re.match(r'^\s*(?:`{3,}|~{3,})', line) for line in block):
        raise ValueError('position header block must not contain code fences')
    return {key: section(block, key).strip() for key in POSITION_KEYS}
