"""Compare the importable helper with the archived inline program."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
DOMAIN = ROOT / 'sup/cloud_review'
ARCHIVE = DOMAIN / 'history/targets-collect-results.sh.before'
MODULE = DOMAIN / 'finding_targets.py'


def original_program():
    text = ARCHIVE.read_text()
    start = text.index("<<'FINDINGS'\n") + len("<<'FINDINGS'\n")
    end = text.index('\nFINDINGS\n', start)
    return text[start:end] + '\n'


class FindingTargetsParity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.fake_gh = self.bin / 'gh'
        self.fake_gh.write_text('''#!/usr/bin/env python3
import json, os, sys
data=json.loads(os.environ['GH_DATA'])
endpoint=sys.argv[-1].removeprefix('repos/org/repo/')
if endpoint not in data: sys.exit(1)
print(json.dumps(data[endpoint]))
''')
        self.fake_gh.chmod(0o755)

    def run_program(self, source, findings, endpoints, args=None, findings_text=None, receipt=None):
        path = self.root / 'findings.json'
        path.write_text(findings_text if findings_text is not None else json.dumps(findings))
        if receipt is not False:
            value = receipt or {'attempt': 'attempt', 'head': 'a' * 40,
                                'input_sha256': 'c' * 64, 'base': 'b' * 40}
            (self.root / 'receipt.json').write_text(json.dumps(value))
        old = source == 'old'
        command = [sys.executable, '-', str(path), 'org/repo', '7', 'a' * 40,
                   str(self.root / 'receipt.json'), 'attempt', 'c' * 64]
        if old:
            body = original_program()
            command += []
            stdin = body
        else:
            command = [sys.executable, str(MODULE), *command[2:]]
            stdin = None
        if args is not None:
            command = args
        env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ['PATH'],
                   GH_DATA=json.dumps(endpoints))
        return subprocess.run(command, input=stdin, capture_output=True, text=True,
                              cwd=self.root, env=env, timeout=15)

    def test_heredoc_text_is_the_recorded_original(self):
        body = original_program()
        self.assertEqual(len(body.splitlines()), 47)
        self.assertIn('base-side finding is not bound to the dispatched snapshot', body)
        self.assertIn('finding source line is outside exact-head file', body)

    def test_corpus_matches_heredoc_and_expected_values(self):
        head = 'a' * 40
        payload = base64.b64encode(b'one\ntwo\n').decode()
        file_item = {'type': 'file', 'path': 'src/a.py', 'encoding': 'base64', 'content': payload}
        cases = [
            ([{'path': 'src/a.py', 'line': 2, 'reason': 'review'}],
             {'contents/src/a.py?ref=' + head: file_item}, 0, 'src/a.py:2: review\n', ''),
            ([{'path': '../outside', 'line': 1, 'reason': 'unsafe'}],
             {}, 1, '', 'ValueError: unsafe finding path'),
            ([{'path': 'src/a.py', 'line': 3, 'reason': 'past end'}],
             {'contents/src/a.py?ref=' + head: file_item}, 1, '',
             'ValueError: finding source line is outside exact-head file'),
            ([{'target': 'pr-title', 'line': 1, 'reason': 'title'}],
             {'pulls/7': {'head': {'sha': head}, 'title': 'title'}},
             0, 'pr-title:1: title\n', ''),
        ]
        for index in range(85):
            name = f'src/generated-{index}.py'
            payload = base64.b64encode(f'line-{index}\n'.encode()).decode()
            item = {'type': 'file', 'path': name, 'encoding': 'base64', 'content': payload}
            cases.append(([{'path': name, 'line': 1, 'reason': f'generated-{index}'}],
                          {'contents/' + name + '?ref=' + head: item}, 0,
                          f'{name}:1: generated-{index}\n', ''))
        cases.append(([{'path': 'src/deleted.py', 'target': 'deleted-file',
                        'base': 'b' * 40, 'line': 1, 'reason': 'deleted'}],
                       {'compare/' + 'b' * 40 + '...' + head: {'files': [
                           {'filename': 'src/deleted.py', 'status': 'removed'}]},
                        'contents/src/deleted.py?ref=' + 'b' * 40: {
                            'type': 'file', 'path': 'src/deleted.py', 'encoding': 'base64',
                            'content': base64.b64encode(b'base\n').decode()}},
                       0, 'src/deleted.py:1 (base ' + 'b' * 40 + '): deleted\n', ''))
        self.assertEqual(len(cases), 90)
        for findings, endpoints, status, stdout, stderr_tail in cases:
            with self.subTest(findings=findings):
                old = self.run_program('old', findings, endpoints)
                new = self.run_program('new', findings, endpoints)
                old_tail = old.stderr.splitlines()[-1] if old.stderr else ''
                new_tail = new.stderr.splitlines()[-1] if new.stderr else ''
                self.assertEqual((old.returncode, old.stdout, old_tail),
                                 (new.returncode, new.stdout, new_tail))
                self.assertEqual((new.returncode, new.stdout, new_tail),
                                 (status, stdout, stderr_tail))

    def test_hostile_corpus_matches_heredoc_and_expected_values(self):
        head = 'a' * 40
        base = 'b' * 40
        compare = 'compare/' + base + '...' + head
        file_item = {'type': 'file', 'path': 'src/a.py', 'encoding': 'base64',
                     'content': base64.b64encode(b'one\r\ntwo\r').decode()}
        base_item = dict(file_item, content=base64.b64encode(b'base\n').decode())
        def check(findings, endpoints, message='', output='', raw=None, receipt=None):
            old = self.run_program('old', findings, endpoints, findings_text=raw, receipt=receipt)
            new = self.run_program('new', findings, endpoints, findings_text=raw, receipt=receipt)
            self.assertEqual((old.returncode, old.stdout, old.stderr.splitlines()[-1:]),
                             (new.returncode, new.stdout, new.stderr.splitlines()[-1:]))
            self.assertEqual((new.returncode, new.stdout), (0 if output else 1, output))
            self.assertEqual(not message or message in new.stderr, True, new.stderr)

        for path in ('', '.', '/x', 'a//b', 'a/../b', '../x', 'a\\b', 'a\x00b', 'a\x01b',
                     'a\x1fb', 'a\x7fb', 'a/./b'):
            expected = "'' is too short" if not path else 'unsafe finding path'
            check([{'path': path, 'line': 1, 'reason': 'unsafe'}], {}, expected)
        for line, error in ((0, '0 is less than the minimum of 1'),
                            (True, "True is not of type 'integer'"),
                            (1.5, "1.5 is not of type 'integer'")):
            check([{'path': 'src/a.py', 'line': line, 'reason': 'schema'}], {}, error)
        contents = 'contents/src/a.py?ref=' + head
        check([{'path': 'src/a.py', 'line': 3, 'reason': 'bounds'}], {contents: file_item},
              'finding source line is outside exact-head file')
        check([{'path': 'src/a.py', 'line': 2, 'reason': 'CRLF'}], {contents: file_item},
              output='src/a.py:2: CRLF\n')
        check([{'path': 'src/a.py', 'line': 2, 'reason': 'NUL'}],
              {contents: dict(file_item, content='b25lAHR3bw==')},
              'finding source line is outside exact-head file')
        for item, error in (({'type': 'dir'}, 'finding target is not a readable file'),
                            (dict(file_item, content='%%%'), 'binascii.Error: Only base64 data is allowed')):
            check([{'path': 'src/a.py', 'line': 1, 'reason': 'reply'}], {contents: item}, error)
        check([{'path': 'src/a.py', 'line': 1, 'reason': 'gh'}], {},
              'finding target unreadable: ' + contents)
        for finding, diff, error in (
                ({'path': 'src/a.py', 'target': 'base-file', 'base': 'd' * 40, 'line': 1,
                  'reason': 'receipt'}, {'files': []}, 'base-side finding is not bound to the dispatched snapshot'),
                ({'path': 'src/a.py', 'target': 'base-file', 'base': base, 'line': 1,
                  'reason': 'files'}, {}, 'base-side target is not in the exact diff')):
            check([finding], {compare: diff}, error)
        membership = {'files': [{'filename': 'src/a.py'}]}
        check([{'path': 'src/a.py', 'target': 'base-file', 'base': base, 'line': 2, 'reason': 'newline'}],
              {compare: membership, 'contents/src/a.py?ref=' + base: base_item},
              'finding source line is outside exact-head file')
        for item, error in (({'head': {'sha': 'b' * 40}, 'title': 'x'}, 'metadata target head moved'),
                            ({'head': None, 'title': 'x'}, "'NoneType' object has no attribute 'get'")):
            check([{'target': 'pr-title', 'line': 1, 'reason': 'metadata'}], {'pulls/7': item}, error)
        check([{'path': 'src/a.py', 'line': 1, 'reason': 'one'},
               {'path': 'src/a.py', 'line': 2, 'reason': 'two'}], {contents: file_item},
              output='src/a.py:1: one\nsrc/a.py:2: two\n')
        check(None, {}, 'Expecting value: line 1 column 1 (char 0)', raw='not json')
        check(None, {}, 'maximum recursion depth exceeded while decoding a JSON array',
              raw='[' * 100000 + '0' + ']' * 100000)
        (self.root / 'receipt.json').unlink()
        check([{'path': 'src/a.py', 'target': 'base-file', 'line': 1, 'reason': 'missing base'}], {},
              'No such file or directory', receipt=False)

    def test_argument_shapes_match_heredoc(self):
        path = self.root / 'missing.json'
        commands = ([sys.executable, '-'], [sys.executable, '-', str(path)],
                    [sys.executable, '-', str(path), 'org/repo', '7', 'a' * 40,
                     str(self.root / 'receipt.json'), 'attempt', 'c' * 64, 'extra'])
        for command in commands:
            with self.subTest(command=command):
                old = subprocess.run(command, input=original_program(), capture_output=True,
                                     text=True, cwd=self.root, timeout=10)
                new_command = [sys.executable, str(MODULE), *command[2:]]
                new = subprocess.run(new_command, capture_output=True, text=True,
                                     cwd=self.root, timeout=10)
                self.assertEqual(old.returncode, new.returncode)

    def test_import_has_no_process_effects(self):
        result = subprocess.run([sys.executable, '-c',
                                 'import cloud_review.finding_targets'],
                                capture_output=True, text=True, cwd=self.root,
                                env=dict(os.environ, PYTHONPATH=str(ROOT / 'sup')),
                                timeout=10)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr, '')


if __name__ == '__main__':
    unittest.main()
