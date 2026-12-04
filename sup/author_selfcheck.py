#!/usr/bin/env python3
"""Deterministic author checks. Gate discovery remains the source for package budgets."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
import errno
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from nochange_preflight import outside, packet_paths
from author_check_result import Report, admission_result, write as write_diagnostics
from repair_lifecycle.records import read as read_record


def assemble_body(body, admission, receipt, fallback):
    """Repeat pilot-owned frozen bytes in the writer's complete narrative.

    This changes publication metadata only. It never admits a new API or changes
    the archive, and the ordinary read-only author check still checks the result.
    """
    body, admission, receipt, fallback = map(Path, (body, admission, receipt, fallback))
    record = read_record(admission, 65536, missing=None) or b''
    if not re.search(rb'^(?:LIBRARY_ADMISSION:|NONE:).+', record, re.M):
        # The checker uses only admission entries from the legacy current body.
        # Keep unrelated old narrative out of a complete replacement body.
        fallback_bytes = read_record(fallback, 65536, missing=None)
        if fallback_bytes is None:
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(fallback))
        record = b'\n'.join(re.findall(rb'^(?:LIBRARY_ADMISSION:|NONE:).+', fallback_bytes, re.M))
    if not re.search(rb'^(?:LIBRARY_ADMISSION:|NONE:).+', record, re.M):
        raise ValueError('no authoritative admission entries for body assembly')
    narrative = body.read_bytes()
    assembled = narrative
    if record not in narrative or b'LIBRARY_ADMISSION' not in narrative:
        assembled += b'\n\n## LIBRARY_ADMISSION (pilot frozen record)\n\n' + record
        if not assembled.endswith(b'\n'):
            assembled += b'\n'
    row = dict(version=1, body=str(body), admission_sha256=hashlib.sha256(record).hexdigest(),
               body_sha256=hashlib.sha256(assembled).hexdigest())
    # Keep the receipt stable on repeated assembly, including its original input
    # digest. The output digest, not a writer assertion, binds the checked body.
    RECEIPT_MAX_BYTES = 64 * 1024

    def read_receipt_leaf():
        try:
            fd = os.open(receipt, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        try:
            before = os.fstat(fd)
            if before.st_mode & 0o170000 != 0o100000 or before.st_size > RECEIPT_MAX_BYTES:
                return None
            raw = os.read(fd, RECEIPT_MAX_BYTES + 1)
            after = os.fstat(fd)
            identity = lambda st: (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
            if len(raw) > RECEIPT_MAX_BYTES or identity(before) != identity(after):
                return None
            return raw
        finally:
            os.close(fd)

    try:
        raw_receipt = read_receipt_leaf()
        old = json.loads(raw_receipt.decode('utf-8')) if raw_receipt is not None else None
        if isinstance(old, dict) and narrative == assembled and all(old.get(k) == v for k, v in row.items()):
            return
    except (OSError, ValueError, UnicodeError, json.JSONDecodeError, RecursionError):
        pass
    row['proposed_body_sha256'] = hashlib.sha256(narrative).hexdigest()
    for path, raw in ((body, assembled), (receipt, (json.dumps(row, sort_keys=True)+'\n').encode())):
        fd, temporary = tempfile.mkstemp(prefix='.body-assembly-', dir=path.parent)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)


def run(argv, cwd, report, name):
    print('+ ' + ' '.join(map(str, argv)), flush=True)
    try:
        code = subprocess.run(argv, cwd=cwd, timeout=600).returncode
        return report.add(name, 'pass' if code == 0 else 'fail', 'FILE_SIZE_OK' if code == 0 else 'FILE_SIZE_FAILED',
                          argv=list(map(str, argv)), cwd=str(cwd), returncode=code, timeout_seconds=600)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(str(e), flush=True)
        return report.add(name, 'infrastructure', 'FILE_SIZE_EXECUTION_ERROR', argv=list(map(str, argv)),
                          cwd=str(cwd), returncode=None, timeout_seconds=600, error=str(e))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--diagnostics-file', type=Path)
    parser.add_argument('inputs', nargs=5, type=Path, metavar='INPUT')
    args = parser.parse_args()
    repo, packet, body, admission, guidance = args.inputs
    report = Report()
    report.context.update(repository=os.path.abspath(repo),invocation_cwd=str(Path.cwd()))
    for name, path in (('checker', Path(__file__)), ('result-schema', Path(__file__).with_name('author_check_result') / '__init__.py'),
                       ('scope-parser', Path(__file__).with_name('nochange_preflight.py'))):
        report.observe(name, path)
    # Import the gate's own package-manifest and script discovery, not another implementation.
    devtools = Path(os.environ.get('CODEX_TASKS_DEVTOOLS', '/home/khalid/work/codex-tasks/devtools'))
    sys.path.insert(0, str(devtools))
    discovery = dict(status='pass', code='FILE_SIZE_DISCOVERED', scripts=[])
    try:
        report.observe('gate-discovery', devtools / 'gate.py')
        spec = importlib.util.spec_from_file_location('author_gate_discovery', devtools / 'gate.py')
        gate = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = gate
        spec.loader.exec_module(gate)
        scripts = gate.scripts_named(gate.package_manifests(repo), lambda name: name.startswith('verify:') and 'file-size' in name)
        if not scripts:
            print('file-size: no verify:*file-size* script found')
            discovery.update(status='fail', code='FILE_SIZE_SCRIPT_MISSING')
        for number, (manifest, name) in enumerate(scripts):
            report.observe('budget-manifest.' + str(number), manifest.path)
            discovery['scripts'].append(dict(manifest=str(manifest.path), script=name))
            command = gate.script_spec(repo, manifest, name)
            run(command.argv, repo, report, 'file-size.command.' + str(number))
    except Exception as e:
        print(f'file-size discovery failed: {e}')
        discovery.update(status='infrastructure', code='FILE_SIZE_DISCOVERY_ERROR', error=str(e))
    report.add('file-size.discovery', discovery.pop('status'), discovery.pop('code'), **discovery)
    observed = {name: report.observe(name, path) for name, path in (('body', body), ('admission', admission))}
    observed['legacy-current-body'] = ''
    if not re.findall(r'^(?:LIBRARY_ADMISSION:|NONE:).+', observed['admission'], re.M):
        observed['legacy-current-body'] = report.observe('legacy-current-body', repo / '.autopilot/pr-body-current.md')
    admission_check = admission_result(observed['body'], observed['admission'], observed['legacy-current-body'])
    if admission_check['status'] != 'pass':
        print('LIBRARY_ADMISSION missing or not repeated in PR body')
        for entry in admission_check['details']['missing_entries']:print('missing LIBRARY_ADMISSION entry: ' + entry)
    report.add('library-admission', admission_check['status'], admission_check['code'], **admission_check['details'])
    expected = packet_paths(report.observe('packet', packet))
    try:
        base = subprocess.check_output(['git', 'merge-base', 'origin/main', 'HEAD'], cwd=repo, text=True).strip()
        report.context['merge_base'] = base
        report.context['head'] = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=repo, text=True).strip()
        changed = subprocess.check_output(['git', 'diff', '--name-only', base], cwd=repo, text=True).splitlines()
        changed += subprocess.check_output(['git', 'ls-files', '--others', '--exclude-standard'], cwd=repo, text=True).splitlines()
        changed = [p for p in changed if not p.startswith('.autopilot/')]
        bad = outside(changed, expected, report.observe('guidance', guidance)) if expected else ['EXPECTED_FILES unavailable']
        if bad:print('outside EXPECTED_FILES: ' + ', '.join(bad))
        report.add('expected-files', 'fail' if bad else 'pass', 'EXPECTED_FILES_FAILED' if bad else 'EXPECTED_FILES_OK',
                   expected=expected, changed=changed, outside=bad)
    except (OSError, subprocess.SubprocessError) as error:
        print('EXPECTED_FILES collection failed: ' + str(error))
        report.add('expected-files', 'infrastructure', 'EXPECTED_FILES_COLLECTION_ERROR', error=str(error))
    try:
        result = report.result()
        if args.diagnostics_file:
            protected = [*args.inputs, repo / '.autopilot/pr-body-current.md', *[row['path'] for row in report.inputs.values()]]
            write_diagnostics(args.diagnostics_file, result, protected,
                              roots=(repo, Path(__file__).resolve().parent, devtools))
    except (OSError, ValueError) as error:
        print('author diagnostics refused: ' + str(error), file=sys.stderr)
        return 1
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    if sys.argv[1:2] == ['--assemble']:
        try:
            assemble_body(*sys.argv[2:])
        except (OSError, ValueError) as exc:
            print('body assembly refused: '+str(exc), file=sys.stderr)
            raise SystemExit(1)
        raise SystemExit(0)
    raise SystemExit(main())
