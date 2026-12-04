"""Exact-head target check for cloud review findings.

Extracted unchanged in behavior from the FINDINGS heredoc of collect-results.sh.
Run as a script by collect-results.sh; importable for callers that supply their own reader.
"""
import base64
import json
import subprocess
import sys
from pathlib import Path, PurePosixPath
from urllib.parse import quote

SCHEMA = {
    "type": "array",
    "minItems": 1,
    "maxItems": 100,
    "items": {
        "type": "object",
        "required": ["line", "reason"],
        "properties": {
            "path": {"type": "string", "minLength": 1},
            "target": {"enum": ["file", "base-file", "deleted-file", "pr-body", "pr-title"]},
            "base": {"type": "string", "pattern": "^[0-9a-f]{40}$"},
            "line": {"type": "integer", "minimum": 1},
            "reason": {"type": "string", "pattern": r"\S"},
        },
        "additionalProperties": False,
    },
}


def load_findings(path):
    from jsonschema import Draft7Validator

    findings = json.loads(Path(path).read_text())
    Draft7Validator(SCHEMA).validate(findings)
    return findings


def gh_reader(repo):
    def get(endpoint):
        argv = ['bash', '-c', 'gh api "$1"', '_', f'repos/{repo}/' + endpoint]
        done = subprocess.run(argv, capture_output=True, text=True, timeout=125)
        if done.returncode:
            raise ValueError('finding target unreadable: ' + endpoint)
        return json.loads(done.stdout)

    return get


def safe_path(raw):
    path = PurePosixPath(raw)
    if (not path.parts or path.is_absolute() or raw != str(path) or '..' in path.parts
            or any(ord(c) < 32 or ord(c) == 127 for c in raw) or '\\' in raw):
        raise ValueError('unsafe finding path')


def base_ref(finding, head, load_receipt, attempt, input_id):
    receipt = load_receipt()
    ref = finding.get('base')
    if (not ref or receipt.get('attempt') != attempt or receipt.get('head') != head
            or receipt.get('input_sha256') != input_id or receipt.get('base') != ref):
        raise ValueError('base-side finding is not bound to the dispatched snapshot')
    return ref


def check_diff(get, ref, head, raw, target):
    diff = get('compare/' + ref + '...' + head)
    changes = [item for item in diff.get('files', [])
               if raw in (item.get('filename'), item.get('previous_filename'))]
    if len(changes) != 1 or (target == 'deleted-file' and changes[0].get('status') != 'removed'):
        raise ValueError('base-side target is not in the exact diff')


def file_location(finding, target, get, head, load_receipt, attempt, input_id):
    line = finding['line']
    raw = finding.get('path', '')
    safe_path(raw)
    ref = head
    if target in ('base-file', 'deleted-file'):
        ref = base_ref(finding, head, load_receipt, attempt, input_id)
        check_diff(get, ref, head, raw, target)
    item = get('contents/' + quote(raw, safe='/') + '?ref=' + ref)
    if item.get('type') != 'file' or item.get('path') != raw or item.get('encoding') != 'base64':
        raise ValueError('finding target is not a readable file')
    data = base64.b64decode(''.join(item['content'].split()), validate=True)
    # Binary asset findings use line 1; text targets require a real source line.
    limit = 1 if b'\x00' in data else max(1, len(data.splitlines()))
    if not 1 <= line <= limit:
        raise ValueError('finding source line is outside exact-head file')
    return raw + ':' + str(line) + ((' (base ' + ref + ')') if ref != head else '')


def metadata_location(finding, target, get, pr, head):
    line = finding['line']
    item = get('pulls/' + pr)
    if item.get('head', {}).get('sha') != head:
        raise ValueError('metadata target head moved')
    data = item.get('body' if target == 'pr-body' else 'title')
    if not isinstance(data, str) or line > len(data.splitlines()):
        raise ValueError('invalid PR metadata line')
    return target + ':' + str(line)


def validate_targets(findings, pr, head, load_receipt, attempt, input_id, get):
    validated = []
    for finding in findings:
        target = finding.get('target', 'file')
        if target in ('file', 'base-file', 'deleted-file'):
            location = file_location(finding, target, get, head, load_receipt, attempt, input_id)
        else:
            location = metadata_location(finding, target, get, pr, head)
        validated.append(location + ': ' + finding['reason'])
    return validated


def main(argv):
    findings = load_findings(argv[0])
    repo, pr, head, deployment, attempt, input_id = argv[1:]

    def load_receipt():
        return json.loads(Path(deployment).read_text())

    print('\n'.join(validate_targets(findings, pr, head, load_receipt, attempt, input_id, gh_reader(repo))))


if __name__ == '__main__':
    main(sys.argv[1:])
