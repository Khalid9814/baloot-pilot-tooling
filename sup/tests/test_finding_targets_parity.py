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

    def run_program(self, source, findings, endpoints, args=None):
        path = self.root / 'findings.json'
        path.write_text(json.dumps(findings))
        receipt = {'attempt': 'attempt', 'head': 'a' * 40,
                   'input_sha256': 'c' * 64, 'base': 'b' * 40}
        (self.root / 'receipt.json').write_text(json.dumps(receipt))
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
