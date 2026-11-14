#!/usr/bin/env python3
"""Check exact paths against open PR files and #1527/#929 implementation claims.

Exit 0 = CLEAR, 3 = CONFLICT, 2 = observation/tool error. Recent implementation
packets (<=3 h) block; older packets warn. Analysis inventories and claims with
observed completion/deleted branches print INFO. Packet STATUS controls admission;
only structured EXPECTED_FILES/exact-path declarations own files. Ambiguous
ownership fails closed. Open PR files are checked independently.
Only exact IDs in the validated retirement ledger can be skipped, with a notice;
edited comments and still-active same-path/open-task claims cannot be retired.
Path releases remove only the exact recorded paths of the exact comment ID.
Audited claim_paths replace unknown scope with exact, still-active ownership.
Self packets use exact task declarations or first-line NEEDS-CLAUDE links in
local task results. Serial/registry exceptions and --self-pr are unchanged.
"""
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from overlap_retirements import check_claim_time, load_releases, load_retirements, retirement_notice
from overlap_claim_paths import load_claim_paths

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'conductor'))
from common import ClosedError
from tracker import tracker_comments

REPO = 'Khalid9814/baloot-platform'
TASK_RESULTS_DIR = Path(__file__).resolve().parents[1]
RETIREMENTS_PATH = Path(__file__).with_name('overlap-retired-claims.json')
RELEASES_PATH = Path(__file__).with_name('overlap-released-paths.json')
CLAIM_PATHS_PATH = Path(__file__).with_name('overlap-claim-paths.json')
LIVE_H = 3
WARN_ONLY = re.compile(r'(^|/)(module\.json|AGENTS\.md|CLAUDE\.md)$')
FILE_PATH = re.compile(r'`([A-Za-z0-9_./\-\[\]@]+\.[A-Za-z0-9]+)`')
TASK = r'[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*'
TASK_HEADING = r'(?:[A-Z][A-Z0-9]*(?:[-_][A-Z0-9]+)+|[A-Z]+[0-9][A-Z0-9]*)'
EXPECTED_DECLARATION = re.compile(
    r'(?:^|[.;][^\S\n]+)(?:(?:Proposed future implementation|Analysis repository)\s+)?'
    r'EXPECTED_FILES\b(?:[^:=\n]*:[^\S\n]*(?P<value>[^\n]*)|'
    r'[^\S\n]*=[^\S\n]*(?P<equals>[^\n]*)|[^\S\n]*$)', re.I | re.M,
)
EXPECTED_HEADING = re.compile(r'^(?:Proposed future implementation\s+)?EXPECTED_FILES\b', re.I)


def gh(path, paginate=True, allow_missing=False):
    cmd = ['gh', 'api'] + (['--paginate'] if paginate else []) + [path]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        if allow_missing and re.search(r'\bHTTP 404\b', r.stderr):
            return 'null'
        print(f'ERROR gh api {path}: {r.stderr.strip()[:200]}', file=sys.stderr)
        sys.exit(2)
    return r.stdout


def jlist(text):
    # gh --paginate prints concatenated JSON arrays.
    dec, i, out = json.JSONDecoder(), 0, []
    text = text.strip()
    if not text:
        raise ClosedError('empty GitHub response')
    while i < len(text):
        obj, j = dec.raw_decode(text, i)
        out += obj if isinstance(obj, list) else [obj]
        i = j
        while i < len(text) and text[i].isspace():
            i += 1
    return out


def timestamp(value):
    return datetime.strptime(value, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc).timestamp()


def policy_text(body):
    if not isinstance(body, str):
        raise ClosedError('malformed claim text')
    return body.translate(str.maketrans({'`': '', '*': '', '–': '-', '—': '-', '‐': '-', '‑': '-'}))


class ClaimParseError(ValueError):
    """A packet's declared ownership cannot be determined safely."""


@lru_cache(maxsize=256)
def declaration_blocks(body):
    # The installed Markdown parser owns syntax, nesting and code/quote exclusion.
    # No regex Markdown tokenizer, package installation or repository dependency.
    try:
        from markdown_it import MarkdownIt
        from markdown_it.tree import SyntaxTreeNode
    except ImportError as exc:
        raise ClosedError('installed markdown-it-py unavailable') from exc
    policy_text(body)  # Validate the observation before passing it to the parser.
    nodes = list(SyntaxTreeNode(MarkdownIt('commonmark').enable('table').parse(body)).walk(include_self=False))
    excluded = [n.map for n in nodes if n.type in ('blockquote', 'fence', 'code_block', 'html_block') and n.map]
    return [n for n in nodes if n.type in ('paragraph', 'heading', 'table') and n.map
            and not any(start <= n.map[0] < end for start, end in excluded)]


def block_text(node):
    return '\n'.join(n.content for n in node.walk() if n.type == 'inline')


def header_text(body):
    lines, header = body.splitlines(), []
    for node in declaration_blocks(body):
        if node.type == 'heading' and node.tag != 'h1' and header:
            break
        if node.type != 'table':
            header.extend(lines[node.map[0]:node.map[1]])
    return policy_text('\n'.join(header))


def packet_evidence(body):
    if re.search(r'(?im)^\s*STATUS\s*:|^OPENER packet\b', header_text(body)):
        return True
    for node in declaration_blocks(body):
        raw = block_text(node).replace('**', '').strip()
        if EXPECTED_DECLARATION.search(raw):
            return True
        if node.type == 'heading' and EXPECTED_HEADING.search(raw):
            return True
        if node.type == 'table' and re.match(r'Exact (?:repository )?path\b', raw, re.I):
            return True
    return False


def claim_kind(body):
    """Only this packet's status/admission declares implementation ownership."""
    text = header_text(body)
    statuses = re.findall(r'(?im)^\s*STATUS\s*:\s*([^\n]+)', text)
    unknown_status = None
    if len(statuses) > 1:
        return 'UNCLASSIFIED', 'multiple packet STATUS headers'
    if statuses:
        status = statuses[0].strip()
        if re.match(r'(?:NOT[ _-]+READY|PACKET[ _-]+(?:READY|ONLY)|READ[ _-]+ONLY|'
                    r'DESIGN[ _-]+ONLY|ANALYSIS(?:[ _-]+ONLY)?|SCOPE_REQUEST|'
                    r'WAITING_FOR_CLAUDE_AGREEMENT|CONDITIONAL\s*/\s*HELD)\b', status, re.I):
            return 'ANALYSIS-ONLY', 'packet STATUS: ' + status
        if re.match(r'(?:READY[- ]NOW|ADMITTED|AGREED|APPROVED)\b', status, re.I):
            if re.search(r'\bIN PRINCIPLE\b', status, re.I):
                return 'ANALYSIS-ONLY', 'approval in principle only'
            return 'IMPLEMENTATION', 'packet STATUS: ' + status
        if re.search(r'\b(?:NOT (?:IMPLEMENTATION[- ])?READY|READ[- ]ONLY|ANALYSIS[- ]ONLY)\b', status, re.I):
            return 'ANALYSIS-ONLY', 'packet STATUS: ' + status
        unknown_status = status
    affirmative = re.sub(
        r'\b(?:NO|NOT|WITHOUT)\s+(?:AN?\s+)?(?:READY[- ]NOW|ADMITTED\s+(?:PACKET|IMPLEMENTATION))\b',
        '', text, flags=re.I,
    )
    if not unknown_status and re.search(
        r'(?:^|[|;]\s*)(?:#{1,6}\s*)?'
        r'(?:(?:KIND|TASK_KIND|TASK_CODE|ADMISSION|IMPLEMENTATION|PACKET)\s*:[^\n]*?)?READY[- ]NOW\b'
        r'|^#{1,6}\s+[^\n]*\bREADY[- ]NOW\b'
        r'|(?:^|[.!?]\s+)(?:this (?:packet|task)|packet) (?:is )?READY[- ]NOW\b'
        r'|^OPENER packet\b[^\n]*\bREADY[- ]NOW\b', affirmative, re.I | re.M,
    ):
        return 'IMPLEMENTATION', 'READY-NOW'
    if not unknown_status and re.search(
        r'(?:^|[|;]\s*)(?:(?:KIND)\s*:\s*)?'
        r'(?:admitted\s+(?:implementation|packet)|(?:implementation|packet)\s+(?:is\s+)?admitted)\b'
        r'|(?:^|[|;]\s*)(?:IMPLEMENTATION[_ ]ADMISSION|PACKET[_ ]ADMISSION|ADMISSION|PACKET|IMPLEMENTATION|SCOPE)'
        r'\s*:\s*(?:APPROVED|ADMITTED|YES)\b(?![ ,]*IN PRINCIPLE)',
        affirmative, re.I | re.M,
    ):
        return 'IMPLEMENTATION', 'admitted implementation'
    if not unknown_status and re.search(
        r'^\s*(?:#{1,6}\s*)?(?:\d+[.)]\s+)?(?:' + TASK + r'\s+)?'
        r'scope\s+(?:request|approval)\b[^\n:]*:\s*(?:APPROVED|ADMITTED)\b(?![ ,]*IN PRINCIPLE)'
        r'|^\s*scope\s+(?:APPROVED|ADMITTED)\b(?![ ,]*IN PRINCIPLE)', text, re.I | re.M,
    ):
        return 'IMPLEMENTATION', 'scope approval'
    current = '\n'.join(policy_text(block_text(n)) for n in declaration_blocks(body) if n.type != 'table')
    if re.search(r'(?im)^(?:(?:Analysis repository|repository)\s+)?(?:ANALYSIS_)?EXPECTED_FILES(?:\s+NOW)?\s*:\s*\[\s*\]', current):
        return 'ANALYSIS-ONLY', 'empty current EXPECTED_FILES'
    for declaration in EXPECTED_DECLARATION.finditer(current):
        value = declaration['value'] if declaration['value'] is not None else declaration['equals']
        if value and re.fullmatch(r'none\.?', value.strip(), re.I):
            return 'ANALYSIS-ONLY', 'empty current EXPECTED_FILES'
    if re.search(r'(?im)^STATE\s*:\s*ANALYSIS_DONE\b|^#{1,6}\s+[^\n]*[-:]\s*'
                 r'(?:read[- ]only|analysis[- ]only|analysis complete)\b|'
                 r'^(?:This (?:task|comment) is|This is) (?:an? )?analysis[- ]only\b', text):
        return 'ANALYSIS-ONLY', 'declared analysis result'
    if re.search(
        r'(?:^|[.!?;]\s+)(?:this (?:packet|task|design|analysis) (?:grants|has|provides) )?'
        r'(?:NO|NOT AN?)\s+IMPLEMENTATION\s+ADMISSION\b', text, re.I | re.M,
    ):
        return 'ANALYSIS-ONLY', 'no implementation admission'
    if re.search(
        r'(?:^|[|;]\s*)(?:#{1,6}\s*)?'
        r'(?:(?:KIND|TASK_KIND|MODE|MODEL|MACHINE)\s*:[^\n]*?)?'
        r'(?:READ[- ]ONLY|PACKET[- ]ONLY|DESIGN[- ]ONLY|NOT (?:IMPLEMENTATION[- ])?READY)\b'
        r'|(?:^|[.!?]\s+)(?:this (?:task|packet|design)|it) is not (?:implementation[- ])?ready\b',
        text, re.I | re.M,
    ):
        return 'ANALYSIS-ONLY', 'declared analysis scope'
    if re.search(r'(?im)^(?:Requested prerequisite:|Please (?:authorize|select/agree) (?:a |that )?SEPARATE\b)', current):
        return 'REFERENCE-ONLY', 'separate prerequisite request'
    return 'UNCLASSIFIED', ('unsupported packet STATUS: ' + unknown_status if unknown_status
                            else 'no packet STATUS/admission declaration')


def claim_sections(body):
    # A packet header governs its own numbered test/instruction lists. Supervisor
    # multi-task dispositions have no such header and must remain separate.
    header = header_text(body)
    if re.search(r'(?im)^\s*(?:TASK_CODE|STATUS)\s*:', header):
        return [body]
    if claim_kind(body)[0] == 'IMPLEMENTATION' and not re.search(r'(?m)^\d+[.)]\s+' + TASK_HEADING, body):
        return [body]
    return re.split(r'(?m)^(?=\d+[.)]\s+' + TASK_HEADING + r'\b)', body)


def exact_path(value):
    if (not isinstance(value, str) or not value
            or any(char in value for char in ('\\', '*', '?'))
            or any(ord(char) < 0x20 or ord(char) == 0x7f for char in value)):
        raise ClaimParseError('unsupported exact repository path')
    path = PurePosixPath(value)
    raw_parts = value.split('/')
    if (path.is_absolute() or not path.parts or path.as_posix() != value
            or any(part in ('', '.', '..') for part in raw_parts)):
        raise ClaimParseError('unsupported exact repository path')
    return value


def marker_claim(body):
    """PROPOSAL: only top-level HTML markers affect claims; JSON owns packet paths."""
    try:
        from markdown_it import MarkdownIt
        from markdown_it.tree import SyntaxTreeNode
    except ImportError as exc:
        raise ClosedError(f'markdown-it-py is required to parse claim markers: {exc}') from exc
    try:
        root = SyntaxTreeNode(MarkdownIt('commonmark').parse(body))
    except (TypeError, ValueError, RecursionError) as exc:
        raise ClaimParseError(f'cannot parse marker context: {exc}') from exc
    blocks = [node.content.strip() for node in root.children if node.type == 'html_block']
    decision = '<!-- baloot-decision:v1 -->'
    packet_blocks = [block for block in blocks if '<!-- baloot-packet:v1' in block]
    if decision in blocks and packet_blocks:
        raise ClaimParseError('comment cannot carry decision and packet markers together')
    if decision in blocks:
        outside_fences = re.sub(r'(?ms)^(```+|~~~+).*?^\1\s*$', '', body)
        if re.search(r'(?im)^\s*EXPECTED_FILES\s*:', outside_fences):
            raise ClaimParseError('decision marker cannot suppress an ownership declaration')
        return 'decision', None
    if not packet_blocks:
        return None
    if len(packet_blocks) != 1:
        raise ClaimParseError('multiple packet markers')
    match = re.fullmatch(r'<!-- baloot-packet:v1 (\{[^\n]*\}) -->', packet_blocks[0])
    if match is None:
        raise ClaimParseError('invalid packet marker envelope')
    try:
        payload = json.loads(match[1])
    except (TypeError, ValueError, RecursionError) as exc:
        raise ClaimParseError('invalid packet marker JSON') from exc
    if (not isinstance(payload, dict) or set(payload) != {'task', 'expected_files'}
            or not isinstance(payload['task'], str) or not re.fullmatch(TASK, payload['task'])
            or not isinstance(payload['expected_files'], list)):
        raise ClaimParseError('unsupported packet marker shape')
    try:
        paths = {exact_path(path) for path in payload['expected_files']}
    except (ClaimParseError, TypeError) as exc:
        raise ClaimParseError(f'invalid packet marker path: {exc}') from exc
    if not paths:
        raise ClaimParseError('packet marker has no exact paths')
    return 'packet', {'task': payload['task'], 'expected_files': paths}


def declared_values(value):
    """Read the declaration's value, excluding the following reason or commands."""
    value = value.strip().replace('**', '')
    if re.fullmatch(r'none\.?', value, re.I):
        return set()
    entries = re.split(r';[^\S\n]*(?=`)', value)
    if len(entries) > 1:
        return set().union(*(declared_values(entry) for entry in entries))
    if value.startswith('['):
        try:
            values, end = json.JSONDecoder().raw_decode(value)
        except ValueError as exc:
            raise ClaimParseError('invalid EXPECTED_FILES JSON') from exc
        if not isinstance(values, list):
            raise ClaimParseError('EXPECTED_FILES must be a list')
        tail = value[end:].strip()
        if tail and not re.match(r'(?:[—–;(]|-\s|\.\s|in (?:the )?repositor)', tail):
            raise ClaimParseError('unparsed EXPECTED_FILES suffix')
        return {exact_path(v) for v in values}
    if not value.startswith('`'):
        match = re.fullmatch(r'([^\s]+)(?:\s+(?:\([^\n]*|ONLY\b[^\n]*|[—–-]\s+[^\n]*))?', value)
        if not match:
            raise ClaimParseError('invalid EXPECTED_FILES value')
        return {exact_path(match[1])}
    paths = set()
    while True:
        match = re.match(r'`([^`]+)`', value)
        if not match:
            raise ClaimParseError('invalid EXPECTED_FILES value')
        paths.add(exact_path(match[1]))
        tail = value[match.end():].strip()
        separator = re.match(r'(?:,\s*(?:and\s+)?|and\s+|\+\s*)', tail)
        if separator:
            value = tail[separator.end():]
            continue
        if tail and not re.match(r'(?:[—–;(:]|-\s|\.\s)', tail):
            raise ClaimParseError('unparsed EXPECTED_FILES suffix')
        return paths


def expected_files(body):
    """Return only structured ownership; unsupported declarations fail closed."""
    marked = marker_claim(body)
    if marked is not None:
        if marked[0] == 'decision':
            raise ClaimParseError('decision record is not a claim')
        return marked[1]['expected_files']
    paths, seen, pending, filled, excluded, scope_heading = set(), False, False, False, False, False
    marker = EXPECTED_DECLARATION
    for node in declaration_blocks(body):
        raw = block_text(node).replace('**', '').strip()
        text = policy_text(raw)
        if re.match(r'^ADDITIONAL AUDIT PREREQUISITE\b', text, re.I):
            excluded = True
        if node.type == 'heading':
            if pending and not filled:
                raise ClaimParseError('EXPECTED_FILES has no supported declaration')
            scope_heading = bool(EXPECTED_HEADING.search(raw))
            excluded = not scope_heading and bool(re.match(
                r'^(?:(?:ADDITIONAL|REQUIRED|INDEPENDENT|RED[- ]FIRST|TARGETED)\s+)?(?:AUDIT\s+)?'
                r'(?:PREREQUISITES?|DEPENDENC(?:Y|IES)|AUDIT|VERIFICATION|TESTS?|IMPACT SCAN)\b', text, re.I))
            pending, filled = False, False
        if excluded:
            continue
        if node.type == 'heading' and scope_heading:
            seen, pending = True, True
            continue
        if node.type == 'table':
            rows = [n for n in node.walk() if n.type == 'tr']
            headers = [policy_text(block_text(n)).strip().casefold() for n in rows[0].children]
            columns = [i for i, h in enumerate(headers) if re.fullmatch(
                r'(?:(?:exact |repository.relative |repository |file )?path|exact repository path|file)', h)]
            if not (pending or scope_heading) and not any(re.fullmatch(r'exact (?:repository )?path', h) for h in headers):
                continue
            if len(columns) != 1 or len(rows) < 2:
                raise ClaimParseError('unsupported or empty EXPECTED_FILES table')
            for row in rows[1:]:
                cell = block_text(row.children[columns[0]]).strip()
                paths.add(exact_path(cell.strip('`')))
            seen, pending, filled = True, False, True
            continue
        matches = list(marker.finditer(raw))
        if matches:
            for match in matches:
                if pending and not filled and not scope_heading:
                    raise ClaimParseError('EXPECTED_FILES has no supported declaration')
                seen, pending, filled = True, True, False
                value = match['value'] if match['value'] is not None else match['equals']
                if value:
                    paths.update(declared_values(value))
                    pending, filled = False, True
            continue
        if pending and node.type == 'paragraph':
            if node.parent.type == 'list_item' or raw.startswith(('`', '[')):
                paths.update(declared_values(raw.splitlines()[0]))
                filled = True
            elif filled:
                pending = False
        # An explicit bounded scope approval is also an ownership declaration.
        approval = re.search(r'\bAdd exactly\s+(.+?)(?:\s+\(no directory/wildcard\)|\s+solely\b)', raw, re.I | re.S)
        if approval and claim_kind(body)[1] == 'scope approval':
            paths.update(declared_values(approval[1]))
            seen, filled = True, True
    if not seen or (pending and not filled):
        raise ClaimParseError('missing or unsupported EXPECTED_FILES declaration')
    return paths


def task_ids(body):
    try:
        marked = marker_claim(body)
    except ClaimParseError:
        marked = None
    if marked is not None:
        return {marked[1]['task'].casefold()} if marked[0] == 'packet' else set()
    text = policy_text(body)
    ids = set(re.findall(r'(?im)^\s*TASK_CODE\s*:\s*(' + TASK + r')\b', text))
    ids.update(re.findall(r'(?m)^\d+[.)]\s+(' + TASK_HEADING + r')\b', text))
    return {task.casefold() for task in ids}


def self_named_tasks(body):
    try:
        marked = marker_claim(body)
    except ClaimParseError:
        marked = None
    if marked is not None:
        return {marked[1]['task'].casefold()} if marked[0] == 'packet' else set()
    # Preserve structured task codes/headings and recognize analysis identity.
    # References and quoted/fenced examples do not declare the analysis owner.
    nodes = [n for n in declaration_blocks(body) if n.type != 'table']
    text = '\n'.join(policy_text(block_text(n)) for n in nodes)
    ids = re.findall(
        r'(?im)^[^\S\n]*(?:TASK_CODE|(?:Analysis[^\S\n]+)?Task)[^\S\n]*:[^\S\n]*('
        + TASK + r')(?![A-Za-z0-9_-])', text,
    )
    lines = body.splitlines()
    for node in nodes:
        raw = policy_text('\n'.join(lines[node.map[0]:node.map[1]]))
        ids.extend(re.findall(r'(?m)^\d+[.)]\s+(' + TASK_HEADING + r')(?![A-Za-z0-9_-])', raw))
    return {task.casefold() for task in ids}


def task_family(task):
    """Retry suffixes (-rN) name continuations of one task; compare by family."""
    return re.sub(r'-r[0-9]+$', '', task.casefold())


def self_packet_ids(self_tasks):
    """Only a supplied task's first result line can identify its own packet."""
    packets = {}
    for task in self_tasks:
        if not re.fullmatch(TASK, task):
            continue  # A task name cannot select a result outside the local root.
        try:
            with (TASK_RESULTS_DIR / (task + '-result.md')).open(encoding='utf-8') as result:
                first_line = result.readline().strip()
        except FileNotFoundError:
            continue
        match = re.fullmatch(
            r'NEEDS-CLAUDE:\s+https://github\.com/' + re.escape(REPO)
            + r'/issues/(?:1527|929)#issuecomment-([1-9][0-9]*)', first_line,
        )
        if match:
            packets[int(match[1])] = task
    return packets


def pr_task_ids(pr):
    # Only ownership declarations: never a dependency/history mention elsewhere
    # in a PR's body. This also covers packets whose PR title is descriptive.
    ids = {task.casefold() for task in re.findall(
        r'(?im)^\s*TASK_CODE\s*:\s*(' + TASK + r')\b', policy_text(pr.get('body') or ''),
    )}
    for text in (pr['title'], pr.get('body') or ''):
        ids.update(task.casefold() for task in re.findall(
            r'(?im)^(?:Refs #(?:1527|929)\s*[-:]\s*)?(' + TASK + r')\s*(?:[:/]|$)',
            policy_text(text),
        ))
    branch_task = pr['head']['ref'].rsplit('/', 1)[-1].casefold()
    ids.add(branch_task)
    for prefix in ('impl-', 'fix-', 'repair-'):
        if branch_task.startswith(prefix):
            ids.add(branch_task[len(prefix):])
    return ids


class ClaimState:
    """Read-only, cached lifecycle observations for overlapping implementations."""

    def __init__(self, open_prs, since):
        self.open_prs = open_prs
        self.since = timestamp(since)
        self.closed = None
        self.prs = {pr['number']: pr for pr in open_prs}
        self.branches = {}

    def recent_closed(self):
        if self.closed is None:
            self.closed = []
            page = 1
            while True:
                rows = jlist(gh(
                    f'repos/{REPO}/pulls?state=closed&sort=updated&direction=desc&per_page=100&page={page}',
                    paginate=False,
                ))
                self.closed.extend(rows)
                self.prs.update((pr['number'], pr) for pr in rows)
                if len(rows) < 100 or any(timestamp(pr['updated_at']) < self.since for pr in rows):
                    break
                page += 1
        return self.closed

    def expiry(self, body, comment):
        text = policy_text(body)
        tasks = task_ids(body)
        numbers = {int(n) for n in re.findall(
            r'(?im)^\s*(?:PR|PULL_REQUEST|IMPLEMENTATION_PR)\s*:\s*'
            r'(?:https://github\.com/' + re.escape(REPO) + r'/pull/|#)?(\d+)\b', text,
        )}
        branches = set()
        for line in text.splitlines():
            match = re.match(r'\s*(?:WORK_BRANCH|BRANCH)\s*:\s*([^\s(;]+)', line, re.I)
            if match and not re.search(r'proposed|future|not created|candidate', line, re.I):
                branches.add(match[1])

        # A planned branch's 404 is not evidence of abandonment. A recorded
        # implementation HEAD or an associated closed PR establishes prior use.
        established = set(branches) if re.search(
            r'(?im)^\s*(?:HEAD|HEAD_SHA|IMPLEMENTATION_HEAD)\s*:\s*[0-9a-f]{40}\b', text,
        ) else set()

        def related(pr):
            if pr['number'] in numbers:
                return True
            if branches:
                return pr['head']['ref'] in branches
            return bool(tasks & pr_task_ids(pr))

        if any(related(pr) for pr in self.open_prs):
            return None  # An open successor prevents retirement by an older merge.
        candidates = []
        if tasks or branches:
            candidates.extend(pr for pr in self.recent_closed() if related(pr))
        for number in numbers:
            if number not in self.prs:
                self.prs[number] = json.loads(gh(f'repos/{REPO}/pulls/{number}', paginate=False))
            if self.prs[number]['number'] != number:
                raise ClosedError('mismatched PR observation')
            candidates.append(self.prs[number])
        claimed_at = timestamp(comment.get('updated_at', comment['created_at']))
        for pr in candidates:
            if pr['state'] == 'open':
                return None
            if pr.get('merged_at') and timestamp(pr['merged_at']) >= claimed_at:
                return f"merged PR #{pr['number']}"
            closed_at = pr.get('closed_at') or pr.get('merged_at') or pr['updated_at']
            head_repo = pr['head'].get('repo') or {}
            if (pr['state'] == 'closed' and timestamp(closed_at) >= claimed_at
                    and head_repo.get('full_name') == REPO):
                established.add(pr['head']['ref'])
        for branch in sorted(established):
            if branch not in self.branches:
                value = json.loads(gh(
                    f'repos/{REPO}/branches/{quote(branch, safe="")}', paginate=False, allow_missing=True,
                ))
                if value is not None and (not isinstance(value, dict) or value.get('name') != branch):
                    raise ClosedError('malformed branch observation')
                self.branches[branch] = value
            if self.branches[branch] is not None:
                return None
        return 'branch gone: ' + ', '.join(sorted(established)) if established else None


def main():
    args = sys.argv[1:]
    self_prs = set()
    self_tasks = []
    while args and args[0].startswith('--'):
        flag = args.pop(0)
        if flag == '--self-pr':
            self_prs.add(int(args.pop(0)))
        elif flag == '--self-branch':
            args.pop(0)
        elif flag == '--self-task':
            self_tasks.append(args.pop(0))
    # Claude 2026-11-07: registered split stacks (overlap-stacks.json, #1527 decisions) make siblings self here,
    # for every caller; a malformed registry raises (fail closed, non-zero exit).
    from post_packet import stack_siblings
    # supervisor 2026-11-08 (deep review P1): expand stack siblings exactly ONE level from the caller's own PR/task. The old 3-round
    # closure chained unrelated stacks (1558 -> 1682 -> 1647/1665/1672/1684) and hid real overlaps as "self".
    orig_prs, orig_tasks = set(self_prs), list(self_tasks)
    for pr_no in sorted(orig_prs):
        sib_prs, sib_tasks = stack_siblings(pr_no)
        self_prs.update(sib_prs); self_tasks.extend(t for t in sib_tasks if t not in self_tasks)
    for task in orig_tasks:
        sib_prs, sib_tasks = stack_siblings(None, task=task)
        self_prs.update(sib_prs); self_tasks.extend(t for t in sib_tasks if t not in self_tasks)
    # normalized repository paths (./x, a//b, trailing newline never silently match nothing)
    paths = {exact_path(str(PurePosixPath(p.strip()))) for p in args if p.strip()}
    if not paths:
        print('usage: overlapcheck.py [--self-pr N ...] [--self-task TASK_CODE ...] PATH ...', file=sys.stderr)
        sys.exit(2)
    conflicts, warns, infos = [], [], []
    retired = load_retirements(RETIREMENTS_PATH)
    released = load_releases(RELEASES_PATH, exact_path)
    if retired.keys() & released.keys():
        raise ValueError('claim cannot be both retired and path-released')
    claimed = load_claim_paths(CLAIM_PATHS_PATH, exact_path, retired, released)
    self_packets = self_packet_ids(self_tasks)
    # Supervisor 2026-11-06: a retry <task>-rN is the same task as <task>/<task>-rM (continuations
    # republish packets under the retry code; s-gw-spec r5/r7, #1669 r2/r3 blocked themselves).
    self_names = {task_family(task) for task in self_tasks}
    prs = jlist(gh(f'repos/{REPO}/pulls?state=open&per_page=100'))
    for pr in prs:
        if pr['number'] in self_prs:
            continue
        files = {f['filename'] for f in jlist(gh(f"repos/{REPO}/pulls/{pr['number']}/files?per_page=100"))}
        for p in sorted(paths & files):
            (warns if WARN_ONLY.search(p) else conflicts).append(f"{p}  <-  open PR #{pr['number']} ({pr['title'][:50]})")

    now = time.time()
    since = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now - 36 * 3600))
    state = ClaimState(prs, since)

    class PacketReader:
        prefix = f'repos/{REPO}'

        def items(self, endpoint):
            return jlist(gh(endpoint))

    comments = tracker_comments(PacketReader(), since=since)
    for c in comments:
        body = c.get('body', '')
        try:
            marked = marker_claim(body)
            marker_error = None
        except ClaimParseError as exc:
            marked = None
            marker_error = str(exc)
        entry = retired.get(str(c['id']))
        scoped = claimed.get(str(c['id']))
        release = released.get(str(c['id']))
        self_packet = self_packets.get(c['id'])
        owners = self_names & {task_family(t) for t in self_named_tasks(body)} if self_names and self_packet is None else set()
        if self_packet is not None or owners:
            reason = (f'NEEDS-CLAUDE: {self_packet}-result.md' if self_packet is not None
                      else 'task: ' + ', '.join(sorted(owners)))
            print(f"SELF packet comment {c['id']} [{reason}]")
            # Identity excludes ownership conflicts, not stale audit observations.
            if entry is not None:
                check_claim_time(c, entry)
            if scoped is not None:
                check_claim_time(c, scoped, audit_field='adjudicated_at')
            if release is not None and paths & set(release['paths']):
                check_claim_time(c, release)
            continue
        if entry is not None:
            notice = retirement_notice(c, entry)
            owners = task_ids(body) | {entry['task'].casefold()}
            live = any(owners & pr_task_ids(pr) for pr in prs)
            retired_sections = ([body] if marked is not None and marked[0] == 'packet'
                                else [] if marked is not None and marked[0] == 'decision'
                                else claim_sections(body))
            for section in retired_sections:
                if claim_kind(section)[0] != 'IMPLEMENTATION' and not (marked and marked[0] == 'packet'):
                    continue
                try:
                    owned = expected_files(section)
                except ClaimParseError:
                    continue  # Only this exact, audited ID can retire ambiguity.
                if paths & owned and not state.expiry(section, c):
                    live = True
            if live:
                conflicts.append(f"packet comment {c['id']} [RETIREMENT REFUSED: open task or active same-path claim]")
                continue
            print(notice)
            continue
        if scoped is not None:
            check_claim_time(c, scoped, audit_field='adjudicated_at')
            print(f"CLAIM_PATHS {c['id']} {' '.join(sorted(scoped['paths']))}")
        claim_paths = paths
        if release is not None:
            freed = paths & set(release['paths'])
            if freed:
                check_claim_time(c, release)
                print(f"RELEASED {c['id']} {' '.join(sorted(freed))}")
                claim_paths = paths - freed
                if not claim_paths:
                    continue
        if marked is not None and marked[0] == 'decision':
            continue
        if marker_error is not None:
            conflicts.append(f"packet comment {c['id']} [UNPARSEABLE: {marker_error}]")
            continue
        if marked is None and claim_kind(body)[0] == 'UNCLASSIFIED' and not packet_evidence(body):
            continue
        sections = [body] if marked is not None and marked[0] == 'packet' else claim_sections(body)
        for section in sections:
            kind, reason = ('IMPLEMENTATION', 'packet marker') if marked is not None else claim_kind(section)
            if kind == 'UNCLASSIFIED' and not packet_evidence(section):
                continue
            if kind in ('ANALYSIS-ONLY', 'REFERENCE-ONLY'):
                for p in sorted(claim_paths & set(FILE_PATH.findall(section))):
                    infos.append(f"{p}  <-  packet comment {c['id']} ({c['created_at'][:16]}Z) [{kind}: {reason}]")
                continue
            try:
                files = expected_files(section)
                if kind == 'IMPLEMENTATION' and not files:
                    raise ClaimParseError('admitted implementation has empty EXPECTED_FILES')
            except ClaimParseError as exc:
                # No path match can prove disjointness when ownership is unknown.
                if scoped is None:
                    conflicts.append(f"packet comment {c['id']} [UNPARSEABLE: {exc}]")
                else:
                    for p in sorted(claim_paths & set(scoped['paths'])):
                        conflicts.append(f"{p}  <-  packet comment {c['id']} [CLAIM_PATHS]")
                continue
            if scoped is not None and not files <= (set(scoped['paths']) | set(release['paths'] if release else ())):
                raise ValueError('incomplete claim_paths adjudication; parsed ownership omitted')
            overlap = sorted(claim_paths & files)
            if not overlap:
                continue
            expiry = state.expiry(section, c) if kind == 'IMPLEMENTATION' else None
            age_h = (now - timestamp(c['created_at'])) / 3600
            for p in overlap:
                tag = f"{p}  <-  packet comment {c['id']} ({c['created_at'][:16]}Z)"
                if expiry:
                    infos.append(f'{tag} [EXPIRED: {expiry}]')
                else:
                    if kind == 'UNCLASSIFIED':
                        tag += f' [UNCLASSIFIED: {reason}]'
                    (warns if WARN_ONLY.search(p) or age_h > LIVE_H else conflicts).append(tag)

    for info in infos:
        print('INFO', info)
    for w in warns:
        print('WARN  (serial/registry file or older packet)', w)
    if conflicts:
        for x in conflicts:
            print('CONFLICT', x)
        print('RESULT: CONFLICT — do NOT open this PR; choose another item or wait for the other PR to merge.')
        sys.exit(3)
    print('RESULT: CLEAR (open PRs + recent packets checked)')


if __name__ == '__main__':
    try:
        main()
    except (ClosedError, ValueError, TypeError, KeyError, IndexError, OSError, subprocess.TimeoutExpired) as exc:
        print(f'ERROR overlap observation unavailable ({type(exc).__name__}); not CLEAR', file=sys.stderr)
        sys.exit(2)
