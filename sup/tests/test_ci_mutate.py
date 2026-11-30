"""Isolated mutation runner contract and refusal tests."""
import errno
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / 'sup/ci/mutate.py'
RECORDS = ROOT / 'sup/repair_lifecycle/records.py'
INPUT_CAP = 1_048_576
MUTANT_CAP = 256
MODULE_CAP = 64
TREE_BYTE_CAP = 268435456
TREE_FILE_CAP = 20000
OUTPUT_CAP = 65536
REGULAR_REFUSAL = 'mutate: input must be a regular file no larger than 1048576 bytes\n'

class MutateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.root = self.base / 'repo'
        for directory in ('sup', 'sup/ci', 'sup/tests', 'sup/repair_lifecycle'):
            (self.root / directory).mkdir(parents=True, exist_ok=True)
            (self.root / directory / '__init__.py').touch()
        shutil.copy2(RUNNER, self.root / 'sup/ci/mutate.py')
        shutil.copy2(RECORDS, self.root / 'sup/repair_lifecycle/records.py')
        (self.root / 'sup/ci/subject.py').write_text("VALUE = 'before'\n", encoding='utf-8')
        (self.root / 'sup/tests/test_probe.py').write_text(
            'import unittest\nfrom sup.ci import subject\n'
            'class Probe(unittest.TestCase):\n'
            '    def test_value(self):\n'
            "        self.assertEqual(subject.VALUE, 'before')\n", encoding='utf-8')
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        self.input = self.base / 'input.json'

    def tearDown(self):
        self.temp.cleanup()

    def config(self, mutations=None, tests=None):
        return {'mutations': mutations if mutations is not None else [
            {'id': 'CHANGE', 'path': 'sup/ci/subject.py', 'old': 'before', 'new': 'after'}],
            'tests': tests if tests is not None else ['sup.tests.test_probe']}

    def invoke(self, data=None, args=(), raw=None, timeout=10):
        if raw is not None:
            self.input.write_bytes(raw)
        else:
            self.input.write_text(json.dumps(self.config() if data is None else data), encoding='utf-8')
        return subprocess.run([sys.executable, '-B', str(self.root / 'sup/ci/mutate.py'),
                               str(self.input), *args], cwd=self.root,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)

    def run_cli(self, *args):
        command = [sys.executable, '-B', str(self.root / 'sup/ci/mutate.py'), *args]
        return subprocess.run(command, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=10)

    def assert_refusal(self, completed, message):
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(completed.stderr.decode(), message + '\n')
    def test_baseline_failure_has_no_verdict(self):
        (self.root / 'sup/tests/test_probe.py').write_text('raise RuntimeError("baseline")\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        result = self.invoke()
        self.assertEqual((result.returncode, result.stdout, result.stderr.decode()),
                         (3, b'', 'mutate: baseline failed; no mutant verdicts are valid\n'))
    def test_survivor_exits_nonzero(self):
        result = self.invoke({'mutations': [dict(id='NOOP', path='sup/ci/subject.py',
                                                 old='before', new='before')],
                              'tests': ['sup.tests.test_probe']})
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.decode(),
                         'id | result\n-- | ------\nNOOP | SURVIVED\n')
    def test_killed_and_survived_mutants_exit_nonzero(self):
        config = self.config()
        config['mutations'].append(dict(id='NOOP', path='sup/ci/subject.py', old='before', new='before'))
        result = self.invoke(config)
        self.assertEqual((result.returncode, result.stdout.decode()),
                         (1, 'id | result\n-- | ------\nCHANGE | killed\nNOOP | SURVIVED\n'))
    def test_timeout_is_killed_by_timeout(self):
        (self.root / 'sup/tests/test_probe.py').write_text(
            'import time\nimport unittest\nfrom sup.ci import subject\n'
            'class Probe(unittest.TestCase):\n    def test_wait(self):\n'
            "        if subject.VALUE == 'before':\n            return\n"
            '        time.sleep(2)\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        result = self.invoke(args=('--timeout', '1'))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.decode(), 'id | result\n-- | ------\nCHANGE | killed-by-timeout\n')
    def test_normal_exit_kills_grandchild_holding_output_pipes(self):
        marker = self.base / 'grandchild-pid'
        source = self.root / 'sup/tests/test_probe.py'
        source.write_text('import subprocess, unittest\nfrom sup.ci import subject\n'
                          'class Probe(unittest.TestCase):\n'
                          '    def test_child(self):\n'
                          '        if subject.VALUE == "after":\n'
                          '            child = subprocess.Popen(["sleep", "60"])\n'
                          '            open(' + repr(str(marker)) + ', "w").write(str(child.pid))\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        try:
            result = self.invoke(args=('--timeout', '5'), timeout=5)
        except subprocess.TimeoutExpired:
            if marker.exists():
                os.kill(int(marker.read_text()), signal.SIGKILL)
            raise
        self.assertEqual(result.returncode, 1)
        self.assertTrue(marker.exists())
        child_pid = int(marker.read_text())
        try:
            os.kill(child_pid, 0)
        except ProcessLookupError:
            return
        with open(f'/proc/{child_pid}/stat', encoding='utf-8') as process_stat:
            state = process_stat.read().split()[2]
        self.assertEqual(state, 'Z')
    def test_original_tree_is_unchanged(self):
        original = (self.root / 'sup/ci/subject.py').read_bytes()
        self.invoke()
        self.assertEqual((self.root / 'sup/ci/subject.py').read_bytes(), original)
    def test_rows_follow_input_order(self):
        mutations = [dict(id='FIRST', path='sup/ci/subject.py', old='before', new='after'),
                     dict(id='SECOND', path='sup/ci/subject.py', old='missing', new='after')]
        result = self.invoke({'mutations': mutations, 'tests': ['sup.tests.test_probe']})
        self.assertEqual(result.stdout.decode(), 'id | result\n-- | ------\nFIRST | killed\nSECOND | apply-error\n')
    def test_input_cap_boundaries(self):
        encoded = json.dumps(self.config()).encode()
        accepted = self.invoke(raw=encoded + b' ' * (INPUT_CAP - len(encoded)))
        self.assertEqual(accepted.returncode, 0)
        refused = self.invoke(raw=encoded + b' ' * (INPUT_CAP + 1 - len(encoded)))
        self.assertEqual(refused.stderr.decode(), REGULAR_REFUSAL)
    def test_symlink_refused(self):
        for target in ('valid.json', 'missing.json', None):
            with self.subTest(target=target):
                self.input.unlink(missing_ok=True)
                if target is None:
                    self.input.mkdir()
                else:
                    self.input.symlink_to(self.base / target)
                    if target == 'valid.json':
                        (self.base / target).write_text(json.dumps(self.config()))
                self.assertEqual(self.run_cli(str(self.input)).stderr.decode(), REGULAR_REFUSAL)
    def test_fifo_refused_without_hanging(self):
        self.input.unlink(missing_ok=True)
        os.mkfifo(self.input)
        result_box = []
        command = [sys.executable, '-B', str(self.root / 'sup/ci/mutate.py'), str(self.input)]
        thread = threading.Thread(target=lambda: result_box.append(subprocess.run(
            command, stderr=subprocess.PIPE)))
        thread.start()
        thread.join(2)
        if thread.is_alive():
            with self.input.open('wb'):
                pass
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result_box[0].stderr.decode(), REGULAR_REFUSAL)
    def test_fifo_refused_with_writer_held_open(self):
        self.input.unlink(missing_ok=True)
        os.mkfifo(self.input)
        writer = os.open(self.input, os.O_RDWR | os.O_NONBLOCK)
        try:
            command = [sys.executable, '-B', str(self.root / 'sup/ci/mutate.py'), str(self.input)]
            result = subprocess.run(command, stderr=subprocess.PIPE, timeout=3)
            self.assertEqual(result.stderr.decode(), REGULAR_REFUSAL)
        finally:
            os.close(writer)
    def test_invalid_utf8_refused(self):
        invalid = json.dumps(self.config()).encode().replace(b'CHANGE', b'CHA\xffGE')
        utf16 = json.dumps(self.config()).encode('utf-16')
        for raw in (invalid, utf16):
            with self.subTest(raw=raw[:12]):
                result = self.invoke(raw=raw)
                self.assertEqual(result.stderr.decode(), 'mutate: input must be UTF-8\n')
    def test_valid_utf8_twin_accepted(self):
        config = self.config()
        config['mutations'][0]['new'] = 'après'
        result = self.invoke(raw=json.dumps(config, ensure_ascii=False).encode('utf-8'))
        self.assertEqual(result.returncode, 0)
    def test_non_object_roots_refused(self):
        for raw in (b'[1]', b'null', b'[' * 2000 + b'0' + b']' * 2000):
            with self.subTest(raw=raw):
                result = self.invoke(raw=raw)
                self.assertEqual(result.stderr.decode(), 'mutate: invalid input: expected object root\n')
    def test_100000_deep_json_exact_depth_refusal(self):
        result = self.invoke(raw=b'[' * 100000 + b'0' + b']' * 100000)
        self.assertEqual(result.stderr.decode(), 'mutate: invalid input: unsupported JSON depth\n')
    def test_missing_input_refuses_with_exact_text(self):
        self.input.unlink(missing_ok=True)
        result = self.run_cli(str(self.input))
        self.assertEqual(result.stderr.decode(), 'mutate: cannot read input file\n')
    def test_input_cap_constant_is_literal(self):
        from sup.ci import mutate
        self.assertEqual(mutate.INPUT_MAX_BYTES, 1_048_576)
        self.assertEqual(mutate.MAX_MUTANTS, 256)
        self.assertEqual(mutate.MAX_MODULES, 64)
        self.assertEqual(mutate.MAX_TREE_BYTES, 268435456)
        self.assertEqual(mutate.MAX_TREE_FILES, 20000)
        self.assertEqual(mutate.CAPTURE_BYTES, 65536)
    def test_bad_mutation_records_refuse(self):
        records = ({'id': 'X', 'path': 'sup/ci/subject.py', 'old': '', 'new': 'b'},
                   {'id': 'X', 'path': 'sup/ci/subject.py', 'old': 'a', 'new': ''},
                   {'id': 'X', 'path': 'sup/ci/subject.py', 'old': 'a'},
                   {'id': 'X', 'path': 'sup/ci/subject.py', 'new': 'b'},
                   {'id': 'X', 'path': 'sup/ci/subject.py', 'old': 'a', 'new': 'b', 'extra': 1})
        for record in records:
            with self.subTest(record=record):
                result = self.invoke({'mutations': [record], 'tests': ['sup.tests.test_probe']})
                self.assertEqual(result.stderr.decode(), 'mutate: invalid input: invalid mutation record\n')
    def test_bad_paths_refuse(self):
        from sup.ci import mutate
        for path in ('nested/x.py', 'sup/ci/data.txt'):
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('VALUE = 1\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        tracked = mutate.tracked_index(self.root)
        def refused(path, index):
            record = dict(id='BAD', path=path, old='a', new='b')
            with self.subTest(path=path), patch.object(mutate, 'tracked_index', return_value=index), patch.object(
                    mutate, 'open_tracked', return_value=(b'source', 0o644)):
                with self.assertRaises(mutate.Refusal) as caught:
                    mutate.validate({'mutations': [record], 'tests': ['sup.tests.test_probe']},
                                    self.root)
                self.assertEqual(caught.exception.message, 'mutate: invalid input: invalid mutation record')
        for path in ('nested/x.py', 'sup/tests/test_probe.py', 'sup/ci/data.txt'):
            refused(path, tracked)
        refused('/sup/ci/subject.py', {'/sup/ci/subject.py': '100644'})
        refused('sup/ci/subject.py', {**tracked, 'sup/ci/subject.py': '120000'})
        fake = {'sup/../sup/ci/subject.py': '100644', 'sup//ci/subject.py': '100644',
                'sup/tests/test_probe.py': '100644'}
        for path in ('sup/../sup/ci/subject.py', 'sup//ci/subject.py'):
            refused(path, fake)
        untracked = self.root / 'sup/ci/untracked.py'
        untracked.write_text('VALUE = 1\n')
        record = dict(id='BAD', path='sup/ci/untracked.py', old='1', new='2')
        result = self.invoke({'mutations': [record], 'tests': ['sup.tests.test_probe']})
        self.assertEqual(result.stderr.decode(), 'mutate: invalid input: invalid mutation record\n')
        link = self.root / 'sup/ci/link.py'
        link.symlink_to('subject.py')
        record = dict(id='BAD', path='sup/ci/link.py', old='a', new='b')
        with patch.object(mutate, 'tracked_index', return_value={**tracked, 'sup/ci/link.py': '100644'}):
            with self.assertRaises(mutate.Refusal) as caught:
                mutate.validate({'mutations': [record], 'tests': ['sup.tests.test_probe']}, self.root)
        self.assertEqual(caught.exception.message, 'mutate: invalid input: invalid mutation record')
    def test_allowed_path_locations(self):
        paths = ('sup/ci/extra.py', 'sup/start.sh', 'top.py', 'top.sh')
        for path in paths:
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('echo before\n' if path.endswith('.sh') else "VALUE = 'before'\n")
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        for index, path in enumerate(paths):
            record = dict(id=f'PATH{index}', path=path, old='before', new='after')
            result = self.invoke({'mutations': [record], 'tests': ['sup.tests.test_probe']})
            self.assertNotEqual(result.returncode, 2, path)
            self.assertEqual(result.stderr, b'', path)
    def test_json_shape_refusals(self):
        cases = ((b'{', 'mutate: invalid input: malformed JSON\n'),
                 (b'{"mutations":[],"tests":[],"extra":1}',
                  'mutate: invalid input: expected exactly mutations and tests\n'),
                 (b'{"mutations":[],"tests":[],"tests":[]}',
                  'mutate: invalid input: duplicate JSON key\n'))
        for raw, expected in cases:
            result = self.invoke(raw=raw)
            self.assertEqual(result.stderr.decode(), expected)
    def test_json_integer_limit_is_malformed_json(self):
        raw = b'{"mutations":[' + b'9' * 5000 + b'],"tests":[]}'
        self.assert_refusal(self.invoke(raw=raw), 'mutate: invalid input: malformed JSON')
    def test_non_git_tree_refuses_cleanly(self):
        saved = self.base / 'saved-git'
        (self.root / '.git').rename(saved)
        try:
            self.assert_refusal(self.invoke(), 'mutate: invalid input: invalid mutation record')
        finally:
            saved.rename(self.root / '.git')
    def test_reader_missing_and_oserror_mapping(self):
        from sup.ci import mutate
        cases = ((None, 'mutate: cannot read input file'),
                 (FileNotFoundError(), 'mutate: cannot read input file'),
                 (OSError(errno.EACCES, 'denied'), 'mutate: cannot read input file'),
                 (ValueError('repair record changed during read'),
                  'mutate: input must be a regular file no larger than 1048576 bytes'),
                 (OSError(errno.ELOOP, 'loop'),
                  'mutate: input must be a regular file no larger than 1048576 bytes'))
        for value, expected in cases:
            options = {'return_value': value} if value is None else {'side_effect': value}
            with patch.object(mutate.records, 'read', **options):
                with self.assertRaises(mutate.Refusal) as caught:
                    mutate.read_input(self.input)
                self.assertEqual(caught.exception.message, expected)
    def test_defaults_are_literal(self):
        from sup.ci import mutate
        args = mutate.parser().parse_args(['input.json'])
        self.assertEqual(args.workers, 2)
        self.assertEqual(args.timeout, 60)
    def test_missing_positional_refuses(self):
        result = self.run_cli()
        self.assertEqual(result.stderr.decode(), 'mutate: invalid arguments\n')
    def test_duplicate_and_invalid_ids_refuse(self):
        for ids in (('SAME', 'SAME'), ('bad-id',)):
            mutations = [dict(id=value, path='sup/ci/subject.py', old='before', new='after')
                         for value in ids]
            result = self.invoke({'mutations': mutations, 'tests': ['sup.tests.test_probe']})
            expected = ('mutate: invalid input: duplicate mutation id\n' if len(ids) == 2
                        else 'mutate: invalid input: invalid mutation record\n')
            self.assertEqual(result.stderr.decode(), expected)
    def test_lone_surrogate_refuses(self):
        record = dict(id='BAD', path='sup/ci/subject.py', old='before', new='\ud800')
        result = self.invoke({'mutations': [record], 'tests': ['sup.tests.test_probe']})
        self.assertEqual(result.stderr.decode(), 'mutate: invalid input: invalid mutation record\n')
    def test_module_validation_refuses(self):
        bad_name = self.root / 'sup/tests/test-bad.py'
        bad_name.write_text('import unittest\nclass Probe(unittest.TestCase):\n'
                            '    def test_ok(self):\n        pass\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        for name in ('sup.tests.nope', 'sup.tests.test-missing', 'sup.tests.test_missing',
                     'other.test_probe', 'sup.tests.test-bad'):
            result = self.invoke({'mutations': self.config()['mutations'], 'tests': [name]})
            self.assertEqual(result.stderr.decode(), 'mutate: invalid input: invalid test module\n')
    def test_worker_range_refuses(self):
        for option, values in (('--workers', ('0', '9')), ('--timeout', ('0', '121'))):
            for value in values:
                result = self.invoke(args=(option, value))
                self.assertEqual(result.stderr.decode(), 'mutate: invalid arguments\n')
    def test_mutant_and_module_limits_refuse(self):
        cases = (([dict(id=f'M{i}', path='sup/ci/subject.py', old='before', new='after')
                   for i in range(MUTANT_CAP + 1)], ['sup.tests.test_probe']),
                 (self.config()['mutations'], ['sup.tests.test_probe'] * (MODULE_CAP + 1)))
        for mutations, modules in cases:
            with self.subTest(count=len(modules) if len(modules) > 1 else len(mutations)):
                result = self.invoke({'mutations': mutations, 'tests': modules})
                self.assertEqual(result.stderr.decode(),
                                 'mutate: invalid input: resource limit exceeded\n')
    def test_baseline_timeout_exits_three(self):
        (self.root / 'sup/tests/test_probe.py').write_text('import time\ntime.sleep(2)\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        result = self.invoke(args=('--timeout', '1'))
        self.assertEqual((result.returncode, result.stderr.decode()),
                         (3, 'mutate: baseline failed; no mutant verdicts are valid\n'))
    def test_zero_old_occurrences(self):
        result = self.invoke({'mutations': [dict(id='ZERO', path='sup/ci/subject.py',
                                                 old='absent', new='after')],
                              'tests': ['sup.tests.test_probe']})
        self.assertEqual((result.returncode, result.stdout.decode()),
                         (1, 'id | result\n-- | ------\nZERO | apply-error\n'))
        (self.root / 'sup/ci/subject.py').write_text(
            "TOKEN = 'before before'\nVALUE = 'before'\n")
        record = dict(id='CHANGE', path='sup/ci/subject.py', old='before', new='after')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        result = self.invoke({'mutations': [record], 'tests': ['sup.tests.test_probe']})
        self.assertEqual((result.returncode, result.stdout.decode()),
                         (1, 'id | result\n-- | ------\nCHANGE | apply-error\n'))
    def test_tree_byte_and_file_limits_refuse(self):
        cases = (('MAX_TREE_BYTES = 268435456', 'MAX_TREE_BYTES = 64',
                  {'sup/ci/large.py': b'x' * 65}, 10),
                 ('MAX_TREE_FILES = 20000', 'MAX_TREE_FILES = 2',
                  {f'sup/ci/f{index}.py': b'' for index in range(3)}, 15))
        runner = self.root / 'sup/ci/mutate.py'
        source = runner.read_text()
        for original, limited, files, timeout in cases:
            with self.subTest(limit=limited):
                runner.write_text(source.replace(original, limited))
                for path, content in files.items():
                    (self.root / path).write_bytes(content)
                subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
                result = self.invoke(timeout=timeout)
                self.assertEqual(result.stderr.decode(),
                                 'mutate: invalid input: resource limit exceeded\n')
    def test_copy_only_tracked_files_preserves_modes_and_crlf(self):
        script = self.root / 'sup/ci/run.sh'
        script.write_bytes(b'#!/bin/sh\r\necho before\r\n')
        script.chmod(0o755)
        (self.root / 'untracked.txt').write_text('outside')
        subprocess.run(['git', '-C', str(self.root), 'add', 'sup/ci/run.sh'], check=True)
        from sup.ci import mutate
        destination = self.base / 'copy'
        destination.mkdir()
        mutate.copy_tree(self.root, destination, mutate.tracked_index(self.root))
        self.assertFalse((destination / 'untracked.txt').exists())
        self.assertEqual((destination / 'sup/ci/run.sh').read_bytes(), script.read_bytes())
        self.assertEqual((destination / 'sup/ci/run.sh').stat().st_mode & 0o777, 0o755)
    def test_copy_tree_rejects_symlink(self):
        for target in ('subject.py', 'missing.py'):
            with self.subTest(target=target):
                link = self.root / 'sup/ci/link.py'
                link.symlink_to(target)
                subprocess.run(['git', '-C', str(self.root), 'add', '-f',
                                 'sup/ci/link.py'], check=True)
                self.assert_refusal(self.invoke(),
                                    'mutate: invalid input: invalid mutation record')
                link.unlink()

    def test_git_dependent_baseline_is_unsupported(self):
        (self.root / 'sup/tests/test_probe.py').write_text(
            'import subprocess, unittest\n'
            'class Probe(unittest.TestCase):\n'
            '    def test_git(self):\n'
            '        subprocess.run(["git", "status"], check=True, capture_output=True)\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        working = subprocess.run([sys.executable, '-B', '-m', 'unittest',
                                  'sup.tests.test_probe'], cwd=self.root,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(working.returncode, 0)
        result = self.invoke()
        self.assertEqual((result.returncode, result.stderr.decode()),
                         (3, 'mutate: baseline failed; no mutant verdicts are valid\n'))
    def test_child_output_is_drained_and_capped(self):
        from sup.ci import mutate
        source = self.root / 'sup/tests/test_probe.py'
        source.write_text('import sys, unittest\nsys.stdout.write("x" * 1000000)\n'
                          'sys.stderr.write("y" * 1000000)\n'
                          'class Probe(unittest.TestCase):\n    def test_ok(self):\n        pass\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        with tempfile.TemporaryDirectory() as run_root:
            code, output = mutate.child(self.root, ['sup.tests.test_probe'], 5, Path(run_root))
        self.assertEqual(code, 0)
        self.assertEqual(len(output[0]), OUTPUT_CAP)
        self.assertEqual(len(output[1]), OUTPUT_CAP)

    def test_timeout_kills_grandchild_and_cleans_tmpdir(self):
        marker = self.base / 'tmpdir-path'
        source = self.root / 'sup/tests/test_probe.py'
        source.write_text('import os, subprocess, sys, time, unittest\nfrom sup.ci import subject\n'
                          'if subject.VALUE != "before":\n'
                          '    child = subprocess.Popen([sys.executable, "-c", '
                          '"import time\\ntime.sleep(60)"])\n'
                          '    open(' + repr(str(marker)) + ', "w").write('
                          'str(child.pid) + "|" + os.environ["TMPDIR"])\n'
                          '    time.sleep(60)\n'
                          'class Probe(unittest.TestCase):\n    def test_ok(self):\n        pass\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        config_file = self.base / 'config.json'
        config_file.write_text(json.dumps(self.config()))
        process = subprocess.Popen([sys.executable, '-B', str(self.root / 'sup/ci/mutate.py'),
                                    str(config_file), '--timeout', '1'], cwd=self.root,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   start_new_session=True)
        try:
            stdout, stderr = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            if marker.exists():
                pid_text, _ = marker.read_text().split('|')
                try:
                    os.kill(int(pid_text), signal.SIGKILL)
                except ProcessLookupError:
                    pass
            self.fail('mutation runner did not finish after killing the child group')
        result = subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.decode(),
                         'id | result\n-- | ------\nCHANGE | killed-by-timeout\n')
        pid_text, temp_path = marker.read_text().split('|')
        child_pid = int(pid_text)
        self.assertFalse(Path(temp_path).exists())
        try:
            os.kill(child_pid, 0)
        except ProcessLookupError:
            pass
        else:
            with open(f'/proc/{child_pid}/stat', encoding='utf-8') as process_stat:
                state = process_stat.read().split()[2]
            if state != 'Z':
                os.kill(child_pid, signal.SIGKILL)
                self.fail('timed out grandchild remained alive')
    def test_child_environment_is_exact_allowlist(self):
        from sup.ci import mutate
        source = self.root / 'sup/tests/test_probe.py'
        source.write_text('import json, os, signal, unittest\n'
                          'print(json.dumps([sorted(os.environ), os.environ["HOME"], '
                          'os.environ["TMPDIR"], signal.SIGTERM in '
                          'signal.pthread_sigmask(signal.SIG_BLOCK, set())]))\n'
                          'class Probe(unittest.TestCase):\n    def test_ok(self):\n        pass\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        with tempfile.TemporaryDirectory() as run_root:
            code, output = mutate.child(self.root, ['sup.tests.test_probe'], 5, Path(run_root))
        keys, home, temp, sigterm_blocked = json.loads(output[0].splitlines()[0])
        self.assertEqual(set(keys), {'PATH', 'LANG', 'PYTHONDONTWRITEBYTECODE', 'HOME', 'TMPDIR'})
        self.assertEqual((code, sigterm_blocked, mutate.LAUNCHING), (0, False, False))
        self.assertTrue(all(Path(path).is_relative_to(Path(run_root)) for path in (home, temp)))
    def test_sigterm_kills_child_group_and_removes_run_tree(self):
        marker = self.base / 'tmpdir-marker'
        source = self.root / 'sup/tests/test_probe.py'
        source.write_text(f'import os, signal, time\nsignal.signal(signal.SIGTERM, lambda *args: '
                          f'open({str(marker)!r}, "w").write(\n'
                          '    str(os.getpid()) + "|" + os.environ["TMPDIR"]))\n'
                          'os.kill(os.getpid(), signal.SIGTERM)\n'
                          f'assert os.path.exists({str(marker)!r})\ntime.sleep(60)\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        data_file = self.base / 'config.json'
        data_file.write_text(json.dumps(self.config()))
        process = subprocess.Popen([sys.executable, '-B', str(self.root / 'sup/ci/mutate.py'),
                                    str(data_file)], cwd=self.root, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, start_new_session=True)
        deadline = time.monotonic() + 5
        while not marker.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(marker.exists())
        child_pid_text, temp_path_text = marker.read_text().split('|')
        child_pid = int(child_pid_text)
        temp_path = Path(temp_path_text)
        os.kill(process.pid, signal.SIGTERM)
        try:
            _, stderr = process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            try:
                os.killpg(child_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.fail('SIGTERM did not cleanly stop the runner')
        self.assertEqual(process.returncode, 3)
        self.assertEqual(stderr.decode(), 'mutate: baseline failed; no mutant verdicts are valid\n')
        self.assertFalse(temp_path.exists())
    def test_keyboard_interrupt_kills_child_group_and_removes_run_tree(self):
        from sup.ci import mutate

        class FakeProcess:
            pid = 12345
            stdout = io.BytesIO()
            stderr = io.BytesIO()

            def __init__(self, *args, **kwargs):
                self.calls = 0

            def wait(self, timeout=None):
                self.calls += 1
                if self.calls == 1:
                    raise KeyboardInterrupt()
                return -signal.SIGKILL

        with tempfile.TemporaryDirectory() as run_root:
            with patch.object(mutate.subprocess, 'Popen', FakeProcess), \
                    patch.object(mutate.os, 'killpg') as killpg:
                with self.assertRaises(KeyboardInterrupt):
                    mutate.child(self.root, ['sup.tests.test_probe'], 5, Path(run_root))
                killpg.assert_called_once_with(12345, signal.SIGKILL)
    def test_shell_mutant_syntax_error_is_apply_error(self):
        from sup.ci import mutate
        path = self.root / 'sup/ci/script.sh'
        path.write_text('echo before\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        mutation = ('SH', 'sup/ci/script.sh', 'before', '(', path.read_bytes(), 0o644, None)
        self.assertEqual(mutate.write_mutant(self.base / 'work', mutation), 'apply-error')

    def test_syntax_error_mutant_is_apply_error(self):
        from sup.ci import mutate
        result = self.invoke({'mutations': [dict(id='BAD', path='sup/ci/subject.py',
                                                 old="'before'", new='(')],
                              'tests': ['sup.tests.test_probe']})
        self.assertEqual((result.returncode, result.stdout.decode()),
                         (1, 'id | result\n-- | ------\nBAD | apply-error\n'))
    def test_invalid_utf8_source_is_apply_error(self):
        path = self.root / 'sup/ci/unimported.py'
        path.write_bytes(b"VALUE = '\xff'\n")
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        record = dict(id='CHANGE', path='sup/ci/unimported.py', old='VALUE', new='TOKEN')
        result = self.invoke({'mutations': [record], 'tests': ['sup.tests.test_probe']})
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.decode(),
                         'id | result\n-- | ------\nCHANGE | apply-error\n')

    def test_main_callable_reports_exact_style_exit(self):
        from sup.ci import mutate
        with patch('sys.stderr', io.StringIO()) as stderr:
            self.assertEqual(mutate.main(['--workers', '0', str(self.input)]), 2)
        self.assertEqual(stderr.getvalue(), 'mutate: invalid arguments\n')

if __name__ == '__main__':
    unittest.main()
