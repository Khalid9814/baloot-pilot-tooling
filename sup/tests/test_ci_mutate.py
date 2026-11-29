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
        (self.root / 'sup/ci').mkdir(parents=True)
        (self.root / 'sup/tests').mkdir(parents=True)
        (self.root / 'sup/repair_lifecycle').mkdir(parents=True)
        for directory in ('sup', 'sup/ci', 'sup/tests', 'sup/repair_lifecycle'):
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

    def assert_refusal(self, completed, message):
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(completed.stderr.decode(), message + '\n')

    def assert_killed_table(self, completed, identifier='CHANGE'):
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout.decode(),
                         f'id | result\n-- | ------\n{identifier} | killed\n')

    def test_baseline_failure_has_no_verdict(self):
        (self.root / 'sup/tests/test_probe.py').write_text('raise RuntimeError("baseline")\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        result = self.invoke()
        self.assertEqual(result.returncode, 3)
        self.assertEqual(result.stdout, b'')
        self.assertEqual(result.stderr.decode(), 'mutate: baseline failed; no mutant verdicts are valid\n')
    def test_nonunique_old_reports_apply_error(self):
        (self.root / 'sup/ci/subject.py').write_text(
            "TOKEN = 'before before'\nVALUE = 'before'\n")
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        result = self.invoke()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.decode(), 'id | result\n-- | ------\nCHANGE | apply-error\n')

    def test_survivor_exits_nonzero(self):
        result = self.invoke({'mutations': [dict(id='NOOP', path='sup/ci/subject.py',
                                                 old='before', new='before')],
                              'tests': ['sup.tests.test_probe']})
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.decode(),
                         'id | result\n-- | ------\nNOOP | SURVIVED\n')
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

    def test_original_tree_is_unchanged(self):
        original = (self.root / 'sup/ci/subject.py').read_bytes()
        self.invoke()
        self.assertEqual((self.root / 'sup/ci/subject.py').read_bytes(), original)
    def test_rows_follow_input_order(self):
        mutations = [dict(id='FIRST', path='sup/ci/subject.py', old='before', new='after'),
                     dict(id='SECOND', path='sup/ci/subject.py', old='missing', new='after')]
        result = self.invoke({'mutations': mutations, 'tests': ['sup.tests.test_probe']})
        self.assertEqual(result.stdout.decode(), 'id | result\n-- | ------\nFIRST | killed\nSECOND | apply-error\n')

    def test_exact_cap_is_accepted(self):
        raw = json.dumps(self.config()).encode() + b' ' * (INPUT_CAP - len(json.dumps(self.config()).encode()))
        result = self.invoke(raw=raw)
        self.assertEqual(result.returncode, 0)
    def test_cap_plus_one_is_refused(self):
        raw = json.dumps(self.config()).encode() + b' ' * (INPUT_CAP + 1 - len(json.dumps(self.config()).encode()))
        result = self.invoke(raw=raw)
        self.assertEqual(result.stderr.decode(), REGULAR_REFUSAL)

    def test_symlink_refused(self):
        self.input.unlink(missing_ok=True)
        self.input.symlink_to(self.base / 'valid.json')
        (self.base / 'valid.json').write_text(json.dumps(self.config()))
        result = subprocess.run([sys.executable, '-B', str(self.root / 'sup/ci/mutate.py'),
                                 str(self.input)], stderr=subprocess.PIPE)
        self.assertEqual(result.stderr.decode(), REGULAR_REFUSAL)
    def test_dangling_symlink_refused(self):
        self.input.unlink(missing_ok=True)
        self.input.symlink_to(self.base / 'missing.json')
        result = subprocess.run([sys.executable, '-B', str(self.root / 'sup/ci/mutate.py'),
                                 str(self.input)], stderr=subprocess.PIPE)
        self.assertEqual(result.stderr.decode(), REGULAR_REFUSAL)

    def test_directory_refused(self):
        result = self.invoke(raw=b'')
        self.input.unlink()
        self.input.mkdir()
        result = subprocess.run([sys.executable, '-B', str(self.root / 'sup/ci/mutate.py'),
                                 str(self.input)], stderr=subprocess.PIPE)
        self.assertEqual(result.stderr.decode(), REGULAR_REFUSAL)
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
    def test_invalid_utf8_inside_json_string_refused(self):
        raw = json.dumps(self.config()).encode().replace(b'CHANGE', b'CHA\xffGE')
        result = self.invoke(raw=raw)
        self.assertEqual(result.stderr.decode(), 'mutate: input must be UTF-8\n')

    def test_valid_utf8_twin_accepted(self):
        config = self.config()
        config['mutations'][0]['new'] = 'après'
        result = self.invoke(raw=json.dumps(config, ensure_ascii=False).encode('utf-8'))
        self.assertEqual(result.returncode, 0)
    def test_utf16_refused(self):
        result = self.invoke(raw=json.dumps(self.config()).encode('utf-16'))
        self.assertEqual(result.stderr.decode(), 'mutate: input must be UTF-8\n')

    def test_non_object_roots_refused(self):
        for raw in (b'[1]', b'null'):
            with self.subTest(raw=raw):
                result = self.invoke(raw=raw)
                self.assertEqual(result.stderr.decode(), 'mutate: invalid input: expected object root\n')
    def test_2000_deep_json_exact_root_refusal(self):
        result = self.invoke(raw=b'[' * 2000 + b'0' + b']' * 2000)
        self.assertEqual(result.stderr.decode(), 'mutate: invalid input: expected object root\n')

    def test_100000_deep_json_exact_depth_refusal(self):
        result = self.invoke(raw=b'[' * 100000 + b'0' + b']' * 100000)
        self.assertEqual(result.stderr.decode(), 'mutate: invalid input: unsupported JSON depth\n')
    def test_missing_input_refuses_with_exact_text(self):
        self.input.unlink(missing_ok=True)
        result = subprocess.run([sys.executable, '-B', str(self.root / 'sup/ci/mutate.py'),
                                 str(self.input)], stderr=subprocess.PIPE)
        self.assertEqual(result.stderr.decode(), 'mutate: cannot read input file\n')

    def test_input_cap_constant_is_literal(self):
        from sup.ci import mutate
        self.assertEqual(mutate.INPUT_MAX_BYTES, 1_048_576)
        self.assertEqual(mutate.MAX_MUTANTS, 256)
        self.assertEqual(mutate.MAX_MODULES, 64)
        self.assertEqual(mutate.MAX_TREE_BYTES, 268435456)
        self.assertEqual(mutate.MAX_TREE_FILES, 20000)
        self.assertEqual(mutate.CAPTURE_BYTES, 65536)
    def test_duplicate_json_key_refuses(self):
        result = self.invoke(raw=b'{"mutations":[],"tests":[],"tests":[]}')
        self.assertEqual(result.stderr.decode(), 'mutate: invalid input: duplicate JSON key\n')

    def test_bad_mutation_records_refuse(self):
        for record in ({'id': 'X', 'path': 'sup/ci/subject.py', 'old': ''},
                       {'id': 'X', 'path': 'sup/ci/subject.py', 'old': 'a', 'new': 'b', 'extra': 1}):
            with self.subTest(record=record):
                result = self.invoke({'mutations': [record], 'tests': ['sup.tests.test_probe']})
                self.assertEqual(result.stderr.decode(), 'mutate: invalid input: invalid mutation record\n')
    def test_bad_paths_refuse(self):
        for path in ('/tmp/x.py', '../x.py', 'sup/ci/../ci/subject.py', 'sup//x.py',
                     'sup/tests/test_probe.py',
                     'nested/x.py', 'sup/ci/no.txt', 'sup/ci/unknown.py'):
            record = dict(id='BAD', path=path, old='a', new='b')
            result = self.invoke({'mutations': [record], 'tests': ['sup.tests.test_probe']})
            self.assertEqual(result.stderr.decode(), 'mutate: invalid input: invalid mutation record\n')
        untracked = self.root / 'sup/ci/untracked.py'
        untracked.write_text('VALUE = 1\n')
        record = dict(id='UNTRACKED', path='sup/ci/untracked.py', old='1', new='2')
        result = self.invoke({'mutations': [record], 'tests': ['sup.tests.test_probe']})
        self.assertEqual(result.stderr.decode(), 'mutate: invalid input: invalid mutation record\n')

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
    def test_missing_path_refuses_before_children(self):
        record = dict(id='MISSING', path='sup/ci/missing.py', old='before', new='after')
        result = self.invoke({'mutations': [record], 'tests': ['sup.tests.test_probe']})
        self.assertEqual(result.stderr.decode(), 'mutate: invalid input: invalid mutation record\n')

    def test_json_shape_refusals(self):
        cases = ((b'{', 'mutate: invalid input: malformed JSON\n'),
                 (b'{"mutations":[],"tests":[],"extra":1}',
                  'mutate: invalid input: expected exactly mutations and tests\n'))
        for raw, expected in cases:
            result = self.invoke(raw=raw)
            self.assertEqual(result.stderr.decode(), expected)
    def test_reader_missing_and_oserror_mapping(self):
        from sup.ci import mutate
        cases = ((None, 'mutate: cannot read input file'),
                 (FileNotFoundError(), 'mutate: cannot read input file'),
                 (OSError(errno.EACCES, 'denied'), 'mutate: cannot read input file'),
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
        result = subprocess.run([sys.executable, '-B', str(self.root / 'sup/ci/mutate.py')],
                                stderr=subprocess.PIPE)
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
        for name in ('sup.tests.nope', 'sup.tests.test-missing', 'other.test_probe',
                     'sup.tests.test-bad'):
            result = self.invoke({'mutations': self.config()['mutations'], 'tests': [name]})
            self.assertEqual(result.stderr.decode(), 'mutate: invalid input: invalid test module\n')
    def test_worker_range_refuses(self):
        for value in ('0', '9'):
            result = self.invoke(args=('--workers', value))
            self.assertEqual(result.stderr.decode(), 'mutate: invalid arguments\n')

    def test_timeout_range_refuses(self):
        for value in ('0', '121'):
            result = self.invoke(args=('--timeout', value))
            self.assertEqual(result.stderr.decode(), 'mutate: invalid arguments\n')
    def test_mutant_limit_refuses(self):
        mutations = [dict(id=f'M{i}', path='sup/ci/subject.py', old='before', new='after')
                     for i in range(MUTANT_CAP + 1)]
        result = self.invoke({'mutations': mutations, 'tests': ['sup.tests.test_probe']})
        self.assertEqual(result.stderr.decode(), 'mutate: invalid input: resource limit exceeded\n')

    def test_module_limit_refuses(self):
        modules = ['sup.tests.test_probe'] * (MODULE_CAP + 1)
        result = self.invoke({'mutations': self.config()['mutations'], 'tests': modules})
        self.assertEqual(result.stderr.decode(), 'mutate: invalid input: resource limit exceeded\n')
    def test_baseline_timeout_exits_three(self):
        (self.root / 'sup/tests/test_probe.py').write_text('import time\ntime.sleep(2)\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        result = self.invoke(args=('--timeout', '1'))
        self.assertEqual(result.returncode, 3)
        self.assertEqual(result.stderr.decode(), 'mutate: baseline failed; no mutant verdicts are valid\n')

    def test_apply_error_exits_one(self):
        result = self.invoke({'mutations': [dict(id='BAD', path='sup/ci/subject.py',
                                                 old='absent', new='after')],
                              'tests': ['sup.tests.test_probe']})
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.decode(),
                         'id | result\n-- | ------\nBAD | apply-error\n')
    def test_zero_old_occurrences(self):
        result = self.invoke({'mutations': [dict(id='ZERO', path='sup/ci/subject.py',
                                                 old='absent', new='after')],
                              'tests': ['sup.tests.test_probe']})
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.decode(),
                         'id | result\n-- | ------\nZERO | apply-error\n')

    def test_two_old_occurrences(self):
        (self.root / 'sup/ci/subject.py').write_text(
            "TOKEN = 'before before'\nVALUE = 'before'\n")
        record = dict(id='CHANGE', path='sup/ci/subject.py', old='before', new='after')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        result = self.invoke({'mutations': [record], 'tests': ['sup.tests.test_probe']})
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.decode(),
                         'id | result\n-- | ------\nCHANGE | apply-error\n')
    def test_tree_byte_limit_refuses(self):
        runner = self.root / 'sup/ci/mutate.py'
        source = runner.read_text()
        runner.write_text(source.replace('MAX_TREE_BYTES = 268435456', 'MAX_TREE_BYTES = 64'))
        path = self.root / 'sup/ci/large.py'
        path.write_bytes(b'x' * 65)
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        result = self.invoke()
        self.assertEqual(result.stderr.decode(), 'mutate: invalid input: resource limit exceeded\n')

    def test_tree_file_limit_refuses(self):
        runner = self.root / 'sup/ci/mutate.py'
        source = runner.read_text()
        runner.write_text(source.replace('MAX_TREE_FILES = 20000', 'MAX_TREE_FILES = 2'))
        for index in range(3):
            (self.root / f'sup/ci/f{index}.py').touch()
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        result = self.invoke(timeout=15)
        self.assertEqual(result.stderr.decode(), 'mutate: invalid input: resource limit exceeded\n')
    def test_copy_only_tracked_files_preserves_modes_and_crlf(self):
        script = self.root / 'sup/ci/run.sh'
        script.write_bytes(b'#!/bin/sh\r\necho before\r\n')
        script.chmod(0o755)
        subprocess.run(['git', '-C', str(self.root), 'add', 'sup/ci/run.sh'], check=True)
        from sup.ci import mutate
        destination = self.base / 'copy'
        destination.mkdir()
        mutate.copy_tree(self.root, destination, mutate.tracked_index(self.root))
        (self.root / 'untracked.txt').write_text('outside')
        self.assertFalse((destination / 'untracked.txt').exists())
        self.assertEqual((destination / 'sup/ci/run.sh').read_bytes(), script.read_bytes())
        self.assertEqual((destination / 'sup/ci/run.sh').stat().st_mode & 0o777, 0o755)

    def test_copy_tree_rejects_symlink(self):
        link = self.root / 'sup/ci/link.py'
        link.symlink_to('subject.py')
        subprocess.run(['git', '-C', str(self.root), 'add', '-f', 'sup/ci/link.py'], check=True)
        result = self.invoke()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.decode(),
                         'mutate: invalid input: invalid mutation record\n')
    def test_copy_tree_rejects_dangling_symlink(self):
        link = self.root / 'sup/ci/link.py'
        link.symlink_to('missing.py')
        subprocess.run(['git', '-C', str(self.root), 'add', '-f', 'sup/ci/link.py'], check=True)
        result = self.invoke()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.decode(),
                         'mutate: invalid input: invalid mutation record\n')

    def test_git_dependent_baseline_is_unsupported(self):
        (self.root / 'sup/tests/test_probe.py').write_text(
            'import subprocess\nsubprocess.run(["git", "status"], check=True)\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        result = self.invoke()
        self.assertEqual(result.returncode, 3)
        self.assertEqual(result.stderr.decode(),
                         'mutate: baseline failed; no mutant verdicts are valid\n')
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
        source.write_text('import json, os, unittest\nprint(json.dumps(sorted(os.environ)))\n'
                          'class Probe(unittest.TestCase):\n    def test_ok(self):\n        pass\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        with tempfile.TemporaryDirectory() as run_root:
            code, output = mutate.child(self.root, ['sup.tests.test_probe'], 5, Path(run_root))
        self.assertEqual(code, 0)
        keys = set(json.loads(output[0].splitlines()[0]))
        self.assertEqual(keys, {'PATH', 'LANG', 'PYTHONDONTWRITEBYTECODE', 'HOME', 'TMPDIR'})

    def test_child_home_and_tmpdir_are_run_local(self):
        from sup.ci import mutate
        source = self.root / 'sup/tests/test_probe.py'
        source.write_text('import json, os, unittest\n'
                          'print(json.dumps([os.environ["HOME"], os.environ["TMPDIR"]]))\n'
                          'class Probe(unittest.TestCase):\n    def test_ok(self):\n        pass\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        with tempfile.TemporaryDirectory() as run_root:
            code, output = mutate.child(self.root, ['sup.tests.test_probe'], 5, Path(run_root))
        self.assertEqual(code, 0)
        home, temp = json.loads(output[0].splitlines()[0])
        self.assertTrue(Path(home).is_relative_to(Path(run_root)))
        self.assertTrue(Path(temp).is_relative_to(Path(run_root)))
    def test_sigterm_kills_child_group_and_removes_run_tree(self):
        marker = self.base / 'tmpdir-marker'
        source = self.root / 'sup/tests/test_probe.py'
        source.write_text('import os, time\n'
                          'open(' + repr(str(marker)) + ', "w").write('
                          'str(os.getpid()) + "|" + os.environ["TMPDIR"])\n'
                          'time.sleep(60)\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        data_file = self.base / 'config.json'
        data_file.write_text(json.dumps(self.config()))
        process = subprocess.Popen([sys.executable, '-B', str(self.root / 'sup/ci/mutate.py'),
                                    str(data_file)], cwd=self.root, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, start_new_session=True)
        deadline = __import__('time').monotonic() + 5
        while not marker.exists() and __import__('time').monotonic() < deadline:
            __import__('time').sleep(0.02)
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
        target = self.base / 'bad.py'
        result = self.invoke({'mutations': [dict(id='BAD', path='sup/ci/subject.py',
                                                 old="'before'", new='(')],
                              'tests': ['sup.tests.test_probe']})
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.decode(),
                         'id | result\n-- | ------\nBAD | apply-error\n')
    def test_invalid_utf8_source_is_apply_error(self):
        path = self.root / 'sup/ci/unimported.py'
        path.write_bytes(b"VALUE = '\xff'\n")
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        record = dict(id='CHANGE', path='sup/ci/unimported.py', old='VALUE', new='TOKEN')
        result = self.invoke({'mutations': [record], 'tests': ['sup.tests.test_probe']})
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.decode(),
                         'id | result\n-- | ------\nCHANGE | apply-error\n')

    def test_changed_reader_error_maps_to_regular_refusal(self):
        (self.root / 'sup/repair_lifecycle/records.py').write_text(
            'def read(path, limit):\n'
            '    raise ValueError("repair record changed during read")\n')
        result = self.invoke()
        self.assert_refusal(result,
                            'mutate: input must be a regular file no larger than 1048576 bytes')
    def test_main_callable_reports_exact_style_exit(self):
        from sup.ci import mutate
        self.assertEqual(mutate.main(['--workers', '0', str(self.input)]), 2)

if __name__ == '__main__':
    unittest.main()
