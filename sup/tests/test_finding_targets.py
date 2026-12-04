"""Focused contract tests for cloud finding target validation."""
import base64
import json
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

    def refused(self, call, message):
        try:
            call()
        except ValueError as error:
            self.assertEqual(str(error), message)
        else:
            self.fail('expected ValueError: ' + message)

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
        for raw in ('', '.', '/x', 'a//b', 'a/../b', '../x', 'a\\b', 'a\x00b', 'a\x1fb', 'a\x7fb'):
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

    def test_nul_after_first_byte_marks_the_target_binary(self):
        get, _ = self.reader({'contents/src/a.py?ref=' + HEAD:
                              self.file_item(data=b'first\nsecond\x00line')})
        self.refused(lambda: targets.validate_targets(
            [{'path': 'src/a.py', 'line': 2, 'reason': 'x'}], '7', HEAD,
            lambda: {}, ATTEMPT, INPUT, get),
            'finding source line is outside exact-head file')

    def test_line_zero_is_rejected_by_target_validation(self):
        get, calls = self.reader({'contents/src/a.py?ref=' + HEAD: self.file_item()})
        self.refused(lambda: targets.validate_targets(
            [{'path': 'src/a.py', 'line': 0, 'reason': 'x'}], '7', HEAD,
            lambda: {}, ATTEMPT, INPUT, get),
            'finding source line is outside exact-head file')
        self.assertEqual(calls, ['contents/src/a.py?ref=' + HEAD])

    def test_deleted_file_location_reads_base_and_requires_removed_status(self):
        finding = {'path': 'src/a.py', 'base': BASE, 'line': 1}
        get, calls = self.reader({
            'compare/' + BASE + '...' + HEAD: {'files': [
                {'filename': 'src/a.py', 'status': 'removed'}]},
            'contents/src/a.py?ref=' + BASE: self.file_item()})
        result = targets.file_location(finding, 'deleted-file', get, HEAD,
                                       lambda: dict(RECEIPT), ATTEMPT, INPUT)
        self.assertEqual(result, 'src/a.py:1 (base ' + BASE + ')')
        self.assertEqual(calls, ['compare/' + BASE + '...' + HEAD,
                                 'contents/src/a.py?ref=' + BASE])

    def test_deleted_file_passes_through_validate_targets(self):
        finding = {'path': 'src/a.py', 'target': 'deleted-file', 'base': BASE,
                   'line': 1, 'reason': 'deleted'}
        get, _ = self.reader({'compare/' + BASE + '...' + HEAD: {'files': [
            {'filename': 'src/a.py', 'status': 'removed'}]},
            'contents/src/a.py?ref=' + BASE: self.file_item()})
        self.assertEqual(targets.validate_targets([finding], '7', HEAD,
                                                  lambda: dict(RECEIPT), ATTEMPT, INPUT, get),
                         ['src/a.py:1 (base ' + BASE + '): deleted'])

    def test_base64_invalid_alphabet_is_refused(self):
        item = self.file_item()
        item['content'] += '!'
        get, _ = self.reader({'contents/src/a.py?ref=' + HEAD: item})
        self.refused(lambda: targets.file_location(
            {'path': 'src/a.py', 'line': 1}, 'file', get, HEAD, lambda: {}, ATTEMPT, INPUT),
            'Excess data after padding')

    def test_previous_filename_only_matches_deleted_target(self):
        get = lambda endpoint: {'files': [{'filename': 'src/new.py',
                                           'previous_filename': 'src/a.py',
                                           'status': 'removed'}]}
        targets.check_diff(get, BASE, HEAD, 'src/a.py', 'deleted-file')

    def test_duplicate_diff_matches_are_refused(self):
        get = lambda endpoint: {'files': [
            {'filename': 'src/a.py'}, {'previous_filename': 'src/a.py'}]}
        self.refused(lambda: targets.check_diff(get, BASE, HEAD, 'src/a.py', 'base-file'),
                     'base-side target is not in the exact diff')

    def test_missing_diff_match_is_refused(self):
        get = lambda endpoint: {'files': [{'filename': 'src/b.py'}]}
        self.refused(lambda: targets.check_diff(get, BASE, HEAD, 'src/a.py', 'base-file'),
                     'base-side target is not in the exact diff')

    def test_metadata_requires_string_text_and_present_head(self):
        for item in ({'head': {'sha': HEAD}, 'title': 4}, {'title': 'x'}):
            with self.subTest(item=item):
                self.refused(lambda: targets.metadata_location(
                    {'line': 1}, 'pr-title', lambda endpoint: item, '7', HEAD),
                    'metadata target head moved' if 'head' not in item else 'invalid PR metadata line')

    def test_metadata_missing_head_is_refused(self):
        item = {'title': 'title'}
        self.refused(lambda: targets.metadata_location(
            {'line': 1}, 'pr-title', lambda endpoint: item, '7', HEAD),
            'metadata target head moved')

    def test_main_joins_multiple_findings_with_newlines(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'findings.json'
            path.write_text(json.dumps([{'path': 'src/a.py', 'line': 1, 'reason': 'one'},
                                        {'path': 'src/a.py', 'line': 2, 'reason': 'two'}]))
            get, _ = self.reader({'contents/src/a.py?ref=' + HEAD: self.file_item()})
            output = io.StringIO()
            with patch.object(targets, 'gh_reader', return_value=get), \
                    patch.object(sys, 'stdout', output):
                targets.main([str(path), 'org/repo', '7', HEAD, str(path), ATTEMPT, INPUT])
            self.assertEqual(output.getvalue(), 'src/a.py:1: one\nsrc/a.py:2: two\n')

    def test_main_loads_the_deployment_receipt_argument(self):
        with tempfile.TemporaryDirectory() as temp:
            findings = Path(temp) / 'findings.json'
            receipt = Path(temp) / 'deployment.json'
            other = Path(temp) / 'wrong.json'
            findings.write_text(json.dumps([{'path': 'src/a.py', 'target': 'base-file',
                                             'base': BASE, 'line': 1, 'reason': 'x'}]))
            receipt.write_text(json.dumps(RECEIPT))
            other.write_text('{}')
            get, _ = self.reader({'compare/' + BASE + '...' + HEAD:
                                  {'files': [{'filename': 'src/a.py'}]},
                                  'contents/src/a.py?ref=' + BASE: self.file_item()})
            output = io.StringIO()
            with patch.object(targets, 'gh_reader', return_value=get), \
                    patch.object(sys, 'stdout', output):
                targets.main([str(findings), 'org/repo', '7', HEAD, str(receipt), ATTEMPT, INPUT])
            self.assertEqual(output.getvalue(), 'src/a.py:1 (base ' + BASE + '): x\n')

    def test_schema_import_precedes_reading_findings(self):
        import builtins

        order = []
        original_import = builtins.__import__
        original_read_text = Path.read_text

        def tracked_import(name, *args, **kwargs):
            if name == 'jsonschema':
                order.append('import')
            return original_import(name, *args, **kwargs)

        def tracked_read(path, *args, **kwargs):
            order.append('read')
            return original_read_text(path, *args, **kwargs)

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'findings.json'
            path.write_text('[{"line": 1, "reason": "x"}]')
            with patch('builtins.__import__', side_effect=tracked_import), \
                    patch.object(Path, 'read_text', tracked_read):
                targets.load_findings(path)
        self.assertEqual(order[:2], ['import', 'read'])

    def test_receipt_is_loaded_before_base_diff_read(self):
        events = []
        finding = {'path': 'src/a.py', 'target': 'base-file', 'base': BASE,
                   'line': 1, 'reason': 'x'}

        def receipt():
            events.append('receipt')
            return dict(RECEIPT)

        def get(endpoint):
            events.append(endpoint)
            if endpoint.startswith('compare/'):
                return {'files': [{'filename': 'src/a.py'}]}
            return self.file_item()

        targets.validate_targets([finding], '7', HEAD, receipt, ATTEMPT, INPUT, get)
        self.assertEqual(events, ['receipt', 'compare/' + BASE + '...' + HEAD,
                                  'contents/src/a.py?ref=' + BASE])

    def test_receipt_is_loaded_for_each_base_side_finding(self):
        calls = []
        get, _ = self.reader({'compare/' + BASE + '...' + HEAD:
                              {'files': [{'filename': 'src/a.py'}]},
                              'contents/src/a.py?ref=' + BASE: self.file_item()})
        finding = {'path': 'src/a.py', 'target': 'base-file', 'base': BASE,
                   'line': 1, 'reason': 'x'}
        targets.validate_targets([finding, finding], '7', HEAD,
                                 lambda: calls.append(True) or dict(RECEIPT),
                                 ATTEMPT, INPUT, get)
        self.assertEqual(calls, [True, True])

    def test_receipt_is_bound_to_head_input_and_base(self):
        finding = {'path': 'src/a.py', 'target': 'base-file', 'base': BASE,
                   'line': 1, 'reason': 'x'}
        for key, value in (('head', 'd' * 40), ('input_sha256', 'e' * 64),
                           ('base', 'f' * 40)):
            with self.subTest(key=key):
                get, calls = self.reader({})
                receipt = dict(RECEIPT, **{key: value})
                self.refused(lambda: targets.validate_targets(
                    [finding], '7', HEAD, lambda: receipt, ATTEMPT, INPUT, get),
                    'base-side finding is not bound to the dispatched snapshot')
                self.assertEqual(calls, [])

    def test_missing_base_is_refused_after_receipt_read(self):
        calls = []
        finding = {'path': 'src/a.py', 'target': 'base-file', 'line': 1, 'reason': 'x'}
        get, endpoints = self.reader({})
        self.refused(lambda: targets.validate_targets(
            [finding], '7', HEAD,
            lambda: calls.append(True) or {key: value for key, value in RECEIPT.items()
                                           if key != 'base'},
            ATTEMPT, INPUT, get),
            'base-side finding is not bound to the dispatched snapshot')
        self.assertEqual(calls, [True])
        self.assertEqual(endpoints, [])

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
