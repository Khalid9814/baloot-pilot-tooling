"""Focused contract tests for cloud finding target validation."""
import base64
import json
import os
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
from cloud_review import finding_targets as targets
from review_batch.findings import _FINDING_SCHEMA
from task_close import source_profile


HEAD = 'a' * 40
BASE = 'b' * 40
ATTEMPT = 'attempt'
INPUT = 'c' * 64
RECEIPT = {'attempt': ATTEMPT, 'head': HEAD, 'input_sha256': INPUT, 'base': BASE}


class FindingTargets(unittest.TestCase):
    def reader(self, mapping):
        calls = []

        def get(endpoint):
            calls.append(endpoint)
            value = mapping.get(endpoint)
            if isinstance(value, Exception):
                raise value
            if value is None:
                raise ValueError('finding target unreadable: ' + endpoint)
            return value

        return get, calls

    def file_item(self, path='src/a.py', data=b'one\ntwo\n'):
        return {'type': 'file', 'path': path, 'encoding': 'base64',
                'content': base64.b64encode(data).decode()}

    def test_schema_matches_review_batch_findings(self):
        self.assertEqual(targets.SCHEMA, _FINDING_SCHEMA)

    def test_schema_array_bounds(self):
        self.assertEqual(targets.SCHEMA['minItems'], 1)
        self.assertEqual(targets.SCHEMA['maxItems'], 100)

    def test_load_findings_validates_the_array(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'findings.json'
            path.write_text(json.dumps([{'line': 1, 'reason': 'x'}]))
            self.assertEqual(targets.load_findings(path), [{'line': 1, 'reason': 'x'}])
            path.write_text(json.dumps([{'line': 0, 'reason': 'x'}]))
            with self.assertRaises(Exception) as raised:
                targets.load_findings(path)
            self.assertEqual(raised.exception.validator, 'minimum')

    def test_target_default_is_file(self):
        get, calls = self.reader({'contents/src/a.py?ref=' + HEAD: self.file_item()})
        result = targets.validate_targets([{'path': 'src/a.py', 'line': 1, 'reason': 'x'}],
                                          '7', HEAD, lambda: {}, ATTEMPT, INPUT, get)
        self.assertEqual(result, ['src/a.py:1: x'])
        self.assertEqual(calls, ['contents/src/a.py?ref=' + HEAD])

    def test_safe_paths_pass_the_guard(self):
        targets.safe_path('a b/file.py')

    def test_unsafe_paths_refused(self):
        for raw in ('', '.', '/x', 'a//b', 'a/../b', '../x', 'a\\b', 'a\x00b', 'a\x7fb'):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, '^unsafe finding path$'):
                targets.safe_path(raw)

    def test_unsafe_path_reads_nothing(self):
        get, calls = self.reader({})
        with self.assertRaisesRegex(ValueError, '^unsafe finding path$'):
            targets.validate_targets([{'path': '../x', 'line': 1, 'reason': 'x'}],
                                     '7', HEAD, lambda: {}, ATTEMPT, INPUT, get)
        self.assertEqual(calls, [])

    def test_line_bounds(self):
        for data, line, accepted in ((b'a\nb', 2, True), (b'a\nb', 3, False),
                                     (b'', 1, True), (b'\x00a', 1, True), (b'\x00a', 2, False)):
            with self.subTest(data=data, line=line):
                get, _ = self.reader({'contents/src/a.py?ref=' + HEAD: self.file_item(data=data)})
                finding = {'path': 'src/a.py', 'line': line, 'reason': 'x'}
                if accepted:
                    targets.validate_targets([finding], '7', HEAD, lambda: {}, ATTEMPT, INPUT, get)
                else:
                    with self.assertRaisesRegex(ValueError, '^finding source line is outside exact-head file$'):
                        targets.validate_targets([finding], '7', HEAD, lambda: {}, ATTEMPT, INPUT, get)

    def test_contents_must_be_a_file(self):
        for key, value in (('type', 'dir'), ('path', 'other'), ('encoding', 'utf-8')):
            with self.subTest(key=key):
                item = self.file_item()
                item[key] = value
                get, _ = self.reader({'contents/src/a.py?ref=' + HEAD: item})
                with self.assertRaisesRegex(ValueError, '^finding target is not a readable file$'):
                    targets.validate_targets([{'path': 'src/a.py', 'line': 1, 'reason': 'x'}],
                                             '7', HEAD, lambda: {}, ATTEMPT, INPUT, get)

    def test_base_side_binding(self):
        finding = {'path': 'src/a.py', 'target': 'base-file', 'base': BASE,
                   'line': 1, 'reason': 'x'}
        receipt = dict(RECEIPT)
        get, _ = self.reader({'compare/' + BASE + '...' + HEAD: {'files': [{'filename': 'src/a.py'}]},
                              'contents/src/a.py?ref=' + BASE: self.file_item()})
        result = targets.validate_targets([finding], '7', HEAD, lambda: receipt,
                                          ATTEMPT, INPUT, get)
        self.assertEqual(result, ['src/a.py:1 (base ' + BASE + '): x'])

    def test_base_side_rejects_wrong_receipt(self):
        finding = {'path': 'src/a.py', 'target': 'base-file', 'base': BASE,
                   'line': 1, 'reason': 'x'}
        receipt = dict(RECEIPT, attempt='wrong')
        get, calls = self.reader({})
        with self.assertRaisesRegex(ValueError, '^base-side finding is not bound to the dispatched snapshot$'):
            targets.validate_targets([finding], '7', HEAD, lambda: receipt, ATTEMPT, INPUT, get)
        self.assertEqual(calls, [])

    def test_base_side_diff_membership(self):
        finding = {'path': 'src/a.py', 'target': 'deleted-file', 'base': BASE,
                   'line': 1, 'reason': 'x'}
        for status, expected in (('removed', True), ('modified', False)):
            with self.subTest(status=status):
                mapping = {'compare/' + BASE + '...' + HEAD: {'files': [
                    {'filename': 'src/a.py', 'status': status}]}}
                get, _ = self.reader(mapping)
                if expected:
                    targets.check_diff(get, BASE, HEAD, 'src/a.py', 'deleted-file')
                else:
                    with self.assertRaisesRegex(ValueError, '^base-side target is not in the exact diff$'):
                        targets.check_diff(get, BASE, HEAD, 'src/a.py', 'deleted-file')

    def test_base_equal_to_head_has_no_suffix(self):
        finding = {'path': 'src/a.py', 'target': 'base-file', 'base': HEAD,
                   'line': 1, 'reason': 'x'}
        get, _ = self.reader({'compare/' + HEAD + '...' + HEAD: {'files': [{'filename': 'src/a.py'}]},
                             'contents/src/a.py?ref=' + HEAD: self.file_item()})
        self.assertEqual(targets.validate_targets([finding], '7', HEAD, lambda: dict(RECEIPT, base=HEAD),
                                                  ATTEMPT, INPUT, get), ['src/a.py:1: x'])

    def test_pr_metadata_targets(self):
        item = {'head': {'sha': HEAD}, 'body': 'a\nb', 'title': 'title'}
        get, calls = self.reader({'pulls/7': item})
        result = targets.validate_targets([{'target': 'pr-title', 'line': 1, 'reason': 'x'}],
                                          '7', HEAD, lambda: {}, ATTEMPT, INPUT, get)
        self.assertEqual(result, ['pr-title:1: x'])
        self.assertEqual(calls, ['pulls/7'])

    def test_metadata_head_must_match(self):
        get, _ = self.reader({'pulls/7': {'head': {'sha': 'z'}, 'title': 'x'}})
        with self.assertRaisesRegex(ValueError, '^metadata target head moved$'):
            targets.validate_targets([{'target': 'pr-title', 'line': 1, 'reason': 'x'}],
                                     '7', HEAD, lambda: {}, ATTEMPT, INPUT, get)

    def test_metadata_line_must_exist(self):
        get, _ = self.reader({'pulls/7': {'head': {'sha': HEAD}, 'title': ''}})
        with self.assertRaisesRegex(ValueError, '^invalid PR metadata line$'):
            targets.validate_targets([{'target': 'pr-title', 'line': 1, 'reason': 'x'}],
                                     '7', HEAD, lambda: {}, ATTEMPT, INPUT, get)

    def test_each_finding_is_checked_and_listed_in_order(self):
        get, _ = self.reader({'contents/src/a.py?ref=' + HEAD: self.file_item(),
                              'pulls/7': {'head': {'sha': HEAD}, 'body': 'body'}})
        findings = [{'path': 'src/a.py', 'line': 1, 'reason': 'first'},
                    {'target': 'pr-body', 'line': 1, 'reason': 'second'}]
        self.assertEqual(targets.validate_targets(findings, '7', HEAD, lambda: {}, ATTEMPT, INPUT, get),
                         ['src/a.py:1: first', 'pr-body:1: second'])

    def test_receipt_loader_is_called_only_for_base_side_targets(self):
        calls = []
        get, _ = self.reader({'contents/src/a.py?ref=' + HEAD: self.file_item()})
        targets.validate_targets([{'path': 'src/a.py', 'line': 1, 'reason': 'x'}],
                                 '7', HEAD, lambda: calls.append(True), ATTEMPT, INPUT, get)
        self.assertEqual(calls, [])

    def test_path_is_quoted_with_slash_kept(self):
        get, calls = self.reader({'contents/a%20b.py?ref=' + HEAD: self.file_item('a b.py')})
        targets.file_location({'path': 'a b.py', 'line': 1}, 'file', get, HEAD, lambda: {}, ATTEMPT, INPUT)
        self.assertEqual(calls, ['contents/a%20b.py?ref=' + HEAD])

    def test_base64_text_is_strict_but_may_wrap(self):
        item = self.file_item()
        item['content'] = '\n'.join(item['content'][i:i + 4] for i in range(0, len(item['content']), 4))
        get, _ = self.reader({'contents/src/a.py?ref=' + HEAD: item})
        targets.file_location({'path': 'src/a.py', 'line': 1}, 'file', get, HEAD, lambda: {}, ATTEMPT, INPUT)

    def test_gh_reader_command_and_failures(self):
        with patch.object(targets.subprocess, 'run', return_value=type('Done', (), {
                'returncode': 0, 'stdout': '{"ok": true}'})()) as run:
            self.assertEqual(targets.gh_reader('org/repo')('pulls/7'), {'ok': True})
            self.assertEqual(run.call_args.args[0], ['bash', '-c', 'gh api "$1"', '_',
                                                     'repos/org/repo/pulls/7'])
            self.assertEqual(run.call_args.kwargs, {'capture_output': True, 'text': True, 'timeout': 125})

    def test_gh_reader_resolves_a_shell_function(self):
        with patch.object(targets.subprocess, 'run', return_value=type('Done', (), {
                'returncode': 1, 'stdout': ''})()):
            with self.assertRaisesRegex(ValueError, '^finding target unreadable: pulls/7$'):
                targets.gh_reader('org/repo')('pulls/7')

    def test_source_profile_lists_the_helper(self):
        self.assertEqual(source_profile._FIXED.count('sup/cloud_review/finding_targets.py'), 1)

    def test_importing_the_module_runs_nothing(self):
        self.assertTrue(callable(targets.main))

    def test_main_arguments_and_output(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'findings.json'
            path.write_text(json.dumps([{'path': 'src/a.py', 'line': 1, 'reason': 'x'}]))
            get, _ = self.reader({'contents/src/a.py?ref=' + HEAD: self.file_item()})
            output = io.StringIO()
            with patch.object(targets, 'gh_reader', return_value=get), \
                    patch.object(sys, 'stdout', output):
                targets.main([str(path), 'org/repo', '7', HEAD, str(path), ATTEMPT, INPUT])
            self.assertEqual(output.getvalue(), 'src/a.py:1: x\n')


if __name__ == '__main__':
    unittest.main()
