#!/usr/bin/env python3
"""Small evidence operations; executable baseline mapping stays limited to gate formats."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
import hashlib
import json
import re
import shlex
from pathlib import Path


def read(path):
    return Path(path).read_text(encoding='utf-8', errors='replace') if Path(path).is_file() else ''


def findings(text):
    text = re.sub(r'\x1b\[[0-9;]*m', '', text)
    text = re.sub(r'\d{4}-\d\d-\d\d[T ][\d:.]+Z?', '<time>', text)
    # Pilot annotations are bookkeeping, not fresh findings.
    text = re.sub(r'(?m)^(Full log \(read only the section you need\):|Full report:) .+$', r'\1 <run-log>', text)
    text = re.split(r'^## AUTOPILOT NOTE', text, flags=re.M)[0]
    return '\n'.join(' '.join(line.split()) for line in text.splitlines() if line.strip())


def signature(text, head):
    return hashlib.sha256((findings(text) + '\n' + head).encode()).hexdigest()


def evidence_heads(text):
    return re.findall(r'(?im)(?:\b(?:evidence[ -]?head|reviewed(?: head)?|head(?: sha)?|gate summary)\s*[:= ]\s*`?|\bHEAD:\s*`?)([0-9a-f]{7,40})\b', text)


def packet_paths(text):
    lines = text.splitlines()
    out, active = [], False
    for line in lines:
        if re.match(r'^\s*(?:#+\s*)?EXPECTED_FILES\b', line):
            active = True
            tail = line.split(':', 1)[1] if ':' in line else ''
            if tail.strip().startswith('['):
                try:
                    paths = json.loads(tail)
                except (ValueError, TypeError):
                    return []
                if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
                    return []
                out += paths
                continue
            out += re.findall(r'`([^`]+)`', tail)
            if tail.strip() and not any(c in tail for c in '`[('):
                out += tail.replace(',', ' ').split()
            continue
        if active:
            if re.match(r'^\s*(?:[A-Z][A-Z_]+\s*:|#+\s)', line):
                break
            value = re.sub(r'^\s*[-*]\s*', '', line).strip().strip('`,')
            if value and not value.startswith('('):
                out.extend(re.findall(r'[^\s,`]+', value))
    if len(out) != len(set(out)):
        return []
    return sorted(set(out))


# Lesson 340: '.' and '-' in the lookbehind stop mid-token matches ("ci-parity-report-gates.lifecycle.test.mjs" also
# yielded "lifecycle.test.mjs"; ".../baloot-autopilot3/baloot-runs/..." yielded "autopilot3/baloot-runs/...").
PATH = re.compile(r'(?<![\w/.-])(?:\./)?(?:[\w.@+-]+/)*[\w.@+-]+\.(?:[cm]?[jt]sx?|json|ya?ml|py|sh|dart|md|sql|toml)(?=[:\s\)`\'"\],]|$)')


def cited_paths(text, repo):
    out = set()
    text = text.replace(str(repo.resolve()) + '/', '')
    # Lesson 340 (#1726): evidence written in an earlier round cites absolute paths inside THAT round's run checkout
    # (/home/khalid/work/baloot-autopilot3/baloot-runs/prep2.1JF0/repo/scripts/ci-parity.sh); make every run-checkout
    # path repository-relative, whichever slot or host wrote it.
    text = re.sub(r'(?:/[\w.@+-]+)*/baloot-runs/[^/\s]+/repo/', '', text)
    # Lesson 340: a Markdown link's TEXT is a display label (reviewers shorten it: "[lifecycle.test.mjs:102](...)");
    # only its TARGET names a file. Replace every link by its target before citing.
    text = re.sub(r'\[[^\]\n]*\]\(([^)\s]+)\)', r' \1 ', text)
    in_thread = False
    in_scope_block = False
    for line in text.splitlines():
        # Lesson 336 (#1728): prep.sh prepends "# SCOPE_UPDATE_REQUIRED PR #n" + the cited paths to the evidence,
        # and the next round read that header back as a new citation, re-escalating forever. Skip those blocks.
        if re.match(r'#\s*SCOPE_UPDATE_REQUIRED PR #\d+', line.strip()):
            in_scope_block = True
            continue
        if in_scope_block:
            if line.strip().startswith('#'):
                in_scope_block = False
            else:
                continue
        # Lesson 333 (#1728, 22:11Z): a review thread's body cites policy references ("AGENTS.md reference:
        # [AGENTS.md:L57-L63](...)") and neighbouring files as prose; only the thread's anchored path is a file
        # the finding asks to change. Inside a "## THREAD <id> (<path>:<line>)" section, cite only that anchor.
        _t = re.match(r'#{1,6} THREAD \S+ \(([^():\s]+)(?::\d+)?\)', line.strip())
        if _t:
            in_thread = True
            out.add(_t[1].removeprefix('./'))
            continue
        if re.match(r'#{1,6} ', line.strip()):
            in_thread = False
        if in_thread:
            continue
        # Lesson 331 (#1726, 21:20Z): the gate summary lists every pinned test that RAN ("pinned contract tests (17): a b c",
        # "PASS ..."/"FAIL ...: <list>", "ok N - ...", "# Subtest"); those are not failures and must not trigger a scope
        # escalation. Only failure lines (not ok, ✖, Error, stack frames, file:line findings) can cite an out-of-scope path.
        _s = line.strip()
        if (re.search(r'pinned (?:contract )?tests \(\d+\):', _s) or re.match(r'(?:PASS|FAIL|INFRA)\s', _s)
                or re.match(r'(?:ok \d+|# Subtest|TAP version|\.\.\.|---|duration_ms|type:)', _s)
                or 'also failing on base' in _s):
            continue
        # Plain review prose cites policy and neighbouring files. Only typed
        # finding targets, numbered file:line findings or explicit edit targets
        # ask for a modification. Thread anchors remain authoritative above.
        target=re.match(r'^\s*(?:(?:[-*]|\d+[.)])\s+)?(?:\[?P[0-3]\]?\s*[:| -]?\s*)?(?:`?)([\w./@+-]+\.[\w]+):\d+(?::\d+)?(?:`?)(?:\s*[:|—-]|\s*$)',line)
        explicit=re.match(r'^\s*(?:TARGET_PATH|MODIFY_PATH|FILE_TO_EDIT):\s*(\S+)',line)
        diagnostic=(re.match(r'^\s*(?:not ok \d+|at \S|Error(?: in|:)|\*\*(?:STILL OPEN|NEW)\*\*)',line) is not None)
        if target:
            value=target[1].removeprefix('./')
            if not value.startswith(('/', '.autopilot/','http')):out.add(value)
            continue
        if not diagnostic and not explicit:
            continue
        if explicit:
            out.add(explicit[1].strip('`'));continue
        for match in PATH.finditer(line):
            value = match[0].removeprefix('./')
            # Match only repository-relative paths, never /tmp/logs or installed tooling paths.
            if match.start() and line[match.start() - 1] == '/':
                continue
            if value.startswith(('http', '.autopilot/')):
                continue
            if '/' in value or (repo / value).exists() or re.match(r':\d+', line[match.end():]):
                out.add(value)
    return out


def outside(paths, expected, guidance):
    """Actual Git paths require exact admitted scope; prose grants no authority."""
    from pathlib import PurePosixPath
    def canonical(p):
        return (isinstance(p, str) and bool(p) and not PurePosixPath(p).is_absolute()
                and str(PurePosixPath(p)) == p and '..' not in PurePosixPath(p).parts
                and not any(c in p for c in '*?[]\\'))
    admitted = {p for p in expected if canonical(p)}
    return sorted(p for p in paths if not canonical(p) or p not in admitted)


def outside_citations(paths, expected, guidance):
    # Lesson 340: Markdown link text and log frames cite bare file names ("[ci-parity.sh:388](...)"). A bare name that is
    # the basename of an expected path names that path, not a new file at the repository root.
    def inside(p):
        if p in expected:
            return True
        return '/' not in p and any(e.rsplit('/', 1)[-1] == p for e in expected)
    return sorted(p for p in paths if not inside(p))


def baseline_plan(evidence):
    # GitHub jobs and review findings have no local mapper. Never let a known assertion absorb them.
    if re.search(r'(?im)^.*(?:\bjob \d+|\bP[0-3]\s*[|:]|VERDICT:|review finding|#+ .*review|\d+[.)] .*:\d+)', evidence):
        return []
    if re.search(r'(?m)^(?:[-*] +)?[\w./-]+:\d+(?::\d+)?:', evidence):
        return []
    full = re.search(r'^Full log \(read only the section you need\): (\S+)', evidence, re.M)
    text = read(full[1]) if full else evidence
    if full and not text:
        return []
    failed = re.findall(r'^### FAILED: (.+)', text, re.M)
    # The light gate's explicit pinned-base report is itself a recognised evidence form.
    if not failed:
        pins = re.findall(r'pinned tests also failing on base: (.+)', text)
        if len(pins) == 1 and not re.search(r'AssertionError|\bFAIL(?:ED)?\b|\bP[0-3]\b', text):
            files = pins[0].split()
            if all(re.fullmatch(r'scripts/[\w./-]+\.test\.mjs', f) for f in files):
                return ['pin ' + f for f in files]
        return []
    plan = []
    for command in failed:
        command = re.sub(r' \(pass on base .+\)$', '', command)
        try:
            argv = shlex.split(command)
        except ValueError:
            return []
        if argv[:2] == ['node', '--test']:
            files = [a for a in argv[2:] if not a.startswith('--test-reporter=')]
            if not files or not all(re.fullmatch(r'scripts/[\w./-]+\.test\.mjs', f) for f in files):
                return []
            plan += ['pin ' + f for f in files]
        elif re.fullmatch(r'(?:/usr/bin/)?python3 /home/khalid/work/codex-tasks/devtools/gate\.py [^\n]+ --base origin/main', command):
            if not full:
                return []
            plan.append('known')
        else:
            return []
    return sorted(set(plan))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('mode', choices=['signature', 'stale', 'scope', 'plan'])
    p.add_argument('evidence', type=Path)
    p.add_argument('--head', default='')
    p.add_argument('--packet', type=Path)
    p.add_argument('--guidance', type=Path)
    args = p.parse_args()
    text = read(args.evidence)
    if args.mode == 'signature':
        print(signature(text, args.head))
    elif args.mode == 'stale':
        return int(not any(not args.head.startswith(h) for h in evidence_heads(text)))
    elif args.mode == 'scope':
        expected = packet_paths(read(args.packet)) if args.packet else []
        if not expected:
            print('EXPECTED_FILES unavailable')
        else:
            print('\n'.join(outside_citations(cited_paths(text, Path.cwd()), expected, read(args.guidance) if args.guidance else '')))
    else:
        print('\n'.join(baseline_plan(text)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
