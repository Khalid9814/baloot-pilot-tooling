import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / 'sup/queue_readiness.py'


class ClaimCustody(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.packet = self.state / 'packet.md'
        self.packet.write_text('TASK_CODE: TASK-1\nEXPECTED_FILES: src/a.py\n')
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.executable(self.bin / 'gh', '#!/bin/sh\nprintf \'[]\\n\'\n')
        self.devtools = self.root / 'devtools'
        self.devtools.mkdir()
        (self.devtools / 'overlapcheck.py').write_text(
            "print('RESULT: CLEAR fixture')\n")
        self.python = self.root / 'python'
        self.python.mkdir()
        (self.python / 'sitecustomize.py').write_text('''
import errno, os
_open = os.open
_fdopen = os.fdopen
def guarded(path, flags, mode=0o777, *, dir_fd=None):
    inject = os.environ.get('INJECT_OPEN_ERROR')
    if inject and dir_fd is not None and path == os.environ.get('INJECT_NAME'):
        number = getattr(errno, inject)
        raise OSError(number, os.strerror(number), path)
    return _open(path, flags, mode, dir_fd=dir_fd) if dir_fd is not None else _open(path, flags, mode)
os.open = guarded
class ReadFailure:
    def __init__(self, source): self.source = source
    def __enter__(self): return self
    def __exit__(self, *args): self.source.close()
    def read(self, *args, **kwargs): raise OSError(errno.EIO, 'injected read failure')
class ReadAudit:
    def __init__(self, source, marker):
        self.source = source
        self.marker = marker
    def __enter__(self): return self
    def __exit__(self, *args): self.source.close()
    def read(self, *args, **kwargs):
        with open(self.marker, 'w') as target:
            target.write(str(args[0] if args else None))
        return self.source.read(*args, **kwargs)
def guarded_fdopen(fd, *args, **kwargs):
    source = _fdopen(fd, *args, **kwargs)
    grow = os.environ.get('INJECT_GROW')
    if grow:
        with open(grow, 'ab') as target:
            target.write(b' ' * (2 * 1024 * 1024))
    marker = os.environ.get('INJECT_READ_MARKER')
    if marker:
        marker_fd = _open(marker, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.close(marker_fd)
        return ReadFailure(source)
    audit = os.environ.get('INJECT_READ_AUDIT')
    if audit:
        return ReadAudit(source, audit)
    return source
os.fdopen = guarded_fdopen
''')

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def executable(path, content):
        path.write_text(content)
        path.chmod(0o755)

    def run_cli(self, *, cap='4', slot='9', inject=None, name=None, read_marker=None,
                grow=None, read_audit=None):
        env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ['PATH'],
                   PYTHONPATH=str(self.python), CODEX_TASKS_DEVTOOLS=str(self.devtools),
                   PILOT_REPO=str(self.root), BALOOT_HOST=os.environ.get('BALOOT_HOST','khalidWorks'),
                   BALOOT2_SHADOW=os.environ.get('BALOOT2_SHADOW','0'), SLOT=slot, A1_CAP=cap)
        if inject:
            env['INJECT_OPEN_ERROR'] = inject
            env['INJECT_NAME'] = name or ''
        if read_marker:
            env['INJECT_READ_MARKER'] = str(read_marker)
        if grow:
            env['INJECT_GROW'] = str(grow)
        if read_audit:
            env['INJECT_READ_AUDIT'] = str(read_audit)
        result = subprocess.run([sys.executable, '-B', str(CLI), str(self.packet),
                                 str(self.state)], env=env, capture_output=True,
                                text=True, timeout=10)
        return result, json.loads(result.stdout)

    def assert_unavailable(self, **kwargs):
        result, row = self.run_cli(**kwargs)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertFalse(row['ready'])
        self.assertIn('claim census unavailable', ' '.join(row['reasons']))

    def test_symlinked_claims_directory_is_unavailable(self):
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'slot1').write_text('A1-999 active')
        self.packet.write_text('A1-123\nTASK_CODE: TASK-1\nEXPECTED_FILES: src/a.py\nFOLLOWUP-42\n')
        (self.state / 'claims').symlink_to(outside, target_is_directory=True)
        self.assert_unavailable()

    def test_missing_claims_directory_is_empty_census(self):
        self.packet.write_text('A1-123\nTASK_CODE: TASK-1\nEXPECTED_FILES: src/a.py\n')
        result, row = self.run_cli()
        self.assertNotEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn('A1 capacity', row['reasons'])
        self.assertNotIn('claim census unavailable', ' '.join(row['reasons']))

    def test_symlink_claim_target_is_ignored_without_blocking(self):
        claims = self.state / 'claims'
        claims.mkdir()
        outside = self.root / 'outside-claim'
        outside.write_text('A1-888 FOLLOWUP-42')
        (claims / 'slot1').symlink_to(outside)
        (claims / 'slot2').write_text('regular claim')
        self.packet.write_text('A1-123\nTASK_CODE: TASK-1\nEXPECTED_FILES: src/a.py\nFOLLOWUP-42\n')
        result, row = self.run_cli(cap='1')
        self.assertNotEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn('A1 capacity', row['reasons'])
        self.assertNotIn('followup already active', row['reasons'])
        (claims / 'slot2').write_text('A1-777 regular')
        result, row = self.run_cli(cap='1')
        self.assertIn('A1 capacity', row['reasons'])

    def test_nonregular_claim_is_ignored_without_blocking(self):
        claims = self.state / 'claims'
        claims.mkdir()
        os.mkfifo(claims / 'fifo')
        (claims / 'directory').mkdir()
        result, row = self.run_cli(cap='1')
        self.assertNotEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn('A1 capacity', row['reasons'])

    def test_symlinked_dedicated_slot_is_ignored_without_reserved_family(self):
        outside = self.root / 'dedicated'
        outside.write_text('TASK-')
        (self.state / 'dedicated-slot-1').symlink_to(outside)
        result, row = self.run_cli()
        self.assertNotEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn('reserved dedicated family', row['reasons'])

    def test_regular_dedicated_slot_reserves_matching_task_family(self):
        (self.state / 'dedicated-slot-1').write_text('TASK-\n')
        result, row = self.run_cli()
        self.assertIn('reserved dedicated family', row['reasons'])
        self.assertNotEqual(result.returncode, 2, result.stdout + result.stderr)

    def test_dedicated_slot_read_error_after_open_is_unavailable(self):
        (self.state / 'dedicated-slot-1').write_text('TASK-\n')
        marker = self.root / 'fdopen-entered'
        result, row = self.run_cli(read_marker=marker)
        self.assertTrue(marker.exists(), 'read injection did not follow a successful open')
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertFalse(row['ready'])
        self.assertIn('claim census unavailable', ' '.join(row['reasons']))

    def test_regular_claims_still_drive_capacity_and_followup_checks(self):
        claims = self.state / 'claims'
        claims.mkdir()
        self.packet.write_text('A1-123\nTASK_CODE: TASK-1\nEXPECTED_FILES: src/a.py\n')
        (claims / 'slot1').write_text('A1-123 regular')
        result, row = self.run_cli(cap='1')
        self.assertIn('A1 capacity', row['reasons'])
        self.assertNotEqual(result.returncode, 2, result.stdout + result.stderr)
        self.packet.write_text('TASK_CODE: TASK-1\nEXPECTED_FILES: src/a.py\nFOLLOWUP-42\n')
        (claims / 'slot1').write_text('FOLLOWUP-42 active')
        result, row = self.run_cli()
        self.assertIn('followup already active', row['reasons'])
        self.packet.write_text('A1-123\nTASK_CODE: TASK-1\nEXPECTED_FILES: src/a.py\nFOLLOWUP-42\n')
        (claims / 'slot1').write_text('ordinary regular claim')
        (claims / 'slot9').write_text('A1-999 FOLLOWUP-42')
        result, row = self.run_cli(cap='1', slot='9')
        self.assertNotIn('A1 capacity', row['reasons'])
        self.assertNotIn('followup already active', row['reasons'])

    def test_oversized_claim_entry_makes_census_unavailable(self):
        claims = self.state / 'claims'
        claims.mkdir()
        valid = b'ordinary claim'
        (claims / 'slot1').write_bytes(valid + b' ' * (1024 * 1024 + 1 - len(valid)))
        audit = self.root / 'read-size'
        self.assert_unavailable(read_audit=audit)
        self.assertEqual(audit.read_text(), str(1024 * 1024 + 1))

    def test_oversized_dedicated_entry_makes_census_unavailable(self):
        valid = b'TASK-\n'
        (self.state / 'dedicated-slot-1').write_bytes(
            valid + b' ' * (1024 * 1024 + 1 - len(valid)))
        audit = self.root / 'read-size'
        self.assert_unavailable(read_audit=audit)
        self.assertEqual(audit.read_text(), str(1024 * 1024 + 1))

    def test_file_that_grows_after_type_check_is_bounded(self):
        claims = self.state / 'claims'
        claims.mkdir()
        entry = claims / 'slot1'
        entry.write_text('ordinary claim')
        audit = self.root / 'read-size'
        self.assert_unavailable(grow=entry, read_audit=audit)
        self.assertEqual(audit.read_text(), str(1024 * 1024 + 1))

    def test_exact_limit_claim_and_dedicated_entries_are_read(self):
        claims = self.state / 'claims'
        claims.mkdir()
        valid = b'ordinary claim'
        (claims / 'slot1').write_bytes(valid + b' ' * (1024 * 1024 - len(valid)))
        result, row = self.run_cli()
        self.assertNotEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn('claim census unavailable', ' '.join(row['reasons']))
        (claims / 'slot1').unlink()
        valid = b'TASK-\n'
        (self.state / 'dedicated-slot-1').write_bytes(
            valid + b' ' * (1024 * 1024 - len(valid)))
        result, row = self.run_cli()
        self.assertNotEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn('claim census unavailable', ' '.join(row['reasons']))

    def test_utf16_claim_entry_is_unavailable(self):
        claims = self.state / 'claims'
        claims.mkdir()
        (claims / 'slot1').write_bytes('ordinary claim'.encode('utf-16'))
        self.assert_unavailable()

    def test_unexpected_regular_file_and_directory_open_errors_are_unavailable(self):
        claims = self.state / 'claims'
        claims.mkdir()
        (claims / 'slot1').write_text('claim')
        self.assert_unavailable(inject='EACCES', name='slot1')
        self.assert_unavailable(inject='EIO', name='claims')


if __name__ == '__main__':
    unittest.main()
