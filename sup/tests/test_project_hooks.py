# LIBRARY_ADMISSION: duplicate JSON helper integration test | repo:sup/lesson_index.py#unique_object |
#   unique_object(pairs) through hooks.load_project_hooks object_pairs_hook |
#   source receipt sup/lesson_index.py at 7f65ee72, checked 2026-12-02 | sup/tests/test_project_hooks.py

import errno
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch

import sys
ENGINE = Path(__file__).resolve().parents[1] / 'engine'
sys.path.insert(0, str(ENGINE))
import hooks


_MISSING = object()


class ProjectHooksTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, name='a', record=_MISSING, raw=None):
        directory = self.root / 'projects' / name
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / 'module.json'
        if raw is None:
            if record is _MISSING:
                record = {'schema': 1, 'project': name, 'hooks': {}}
            raw = json.dumps(record).encode()
        path.write_bytes(raw)
        return path

    def refusal(self, message, function, *args, **kwargs):
        with self.assertRaises(hooks.HookError) as raised:
            function(*args, **kwargs)
        self.assertEqual(str(raised.exception), message)

    def test_module_identity(self):
        self.assertEqual(Path(hooks.__file__).resolve(), ENGINE / 'hooks.py')

    def test_project_name_grammar(self):
        for name in (
            '', 'a/b', 'a\n', 'a ', 'a' * 65, '-a', '../x', 'A', 'aB', 'a_b', 'a.b', 5, None,
        ):
            with self.subTest(name=name):
                self.refusal('hooks: invalid project name', hooks.load_project_hooks, name,
                             root=self.root)
        self.write('a' * 64)
        self.assertEqual(hooks.load_project_hooks('a' * 64, root=self.root), {})

    def test_project_name_grammar_accepts_digit_leading_name(self):
        self.write('9x')
        self.assertEqual(hooks.load_project_hooks('9x', root=self.root), {})

    def test_project_name_grammar_accepts_inner_hyphen(self):
        self.write('a-b')
        self.assertEqual(hooks.load_project_hooks('a-b', root=self.root), {})

    def test_project_name_grammar_accepts_digits_in_tail(self):
        for name in ('a1', 'a-1b'):
            with self.subTest(name=name):
                self.write(name)
                self.assertEqual(hooks.load_project_hooks(name, root=self.root), {})

    def test_project_name_grammar_boundaries(self):
        for name in ('0', 'z', 'a0', 'az', 'a9', '0a', 'za'):
            with self.subTest(name=name):
                self.write(name)
                self.assertEqual(hooks.load_project_hooks(name, root=self.root), {})
        for name in ('.', '/', ' ', '\n', 'aA'):
            with self.subTest(name=name):
                self.refusal('hooks: invalid project name', hooks.load_project_hooks, name,
                             root=self.root)

    def test_project_name_grammar_accepts_every_class_member(self):
        for character in 'abcdefghijklmnopqrstuvwxyz0123456789':
            with self.subTest(position='leading', character=character):
                self.write(character)
                self.assertEqual(hooks.load_project_hooks(character, root=self.root), {})
            name = 'a' + character
            with self.subTest(position='tail', character=character):
                self.write(name)
                self.assertEqual(hooks.load_project_hooks(name, root=self.root), {})
        self.write('a-')
        self.assertEqual(hooks.load_project_hooks('a-', root=self.root), {})

    def test_project_name_grammar_refuses_leading_underscore(self):
        for name in ('_a', '_template'):
            with self.subTest(name=name):
                self.refusal('hooks: invalid project name', hooks.load_project_hooks, name,
                             root=self.root)

    def test_absent_project_and_file(self):
        self.refusal('hooks: file not found', hooks.load_project_hooks, 'missing', root=self.root)
        (self.root / 'projects' / 'a').mkdir(parents=True)
        self.refusal('hooks: file not found', hooks.load_project_hooks, 'a', root=self.root)

    def test_engine_root_open_failures(self):
        missing_root = self.root / 'missing-root'
        self.refusal('hooks: file not found', hooks.load_project_hooks, 'a', root=missing_root)

        regular_root = self.root / 'regular-root'
        regular_root.write_text('root file', encoding='utf-8')
        self.refusal('hooks: unsafe path', hooks.load_project_hooks, 'a', root=regular_root)

        original_open = os.open

        def deny_root_open(path, *args, **kwargs):
            if Path(path) == self.root:
                raise PermissionError(errno.EACCES, 'permission denied')
            return original_open(path, *args, **kwargs)

        with patch.object(hooks.os, 'open', side_effect=deny_root_open):
            self.refusal('hooks: unsafe path', hooks.load_project_hooks, 'a', root=self.root)

    def test_default_engine_root_is_used(self):
        self.assertEqual(hooks.ENGINE_ROOT, Path(__file__).resolve().parents[2])
        self.assertEqual(hooks.load_project_hooks.__defaults__, (hooks.ENGINE_ROOT,))
        self.assertEqual(hooks.project_hook.__defaults__, (hooks.ENGINE_ROOT,))
        self.write()
        with patch.object(hooks.load_project_hooks, '__defaults__', (self.root,)):
            self.assertEqual(hooks.load_project_hooks('a'), {})

    def test_project_hook_uses_default_engine_root(self):
        self.write(record={'schema': 1, 'project': 'a', 'hooks': {'gate': 'trusted'}})
        trusted = self.root / 'trusted.py'
        trusted.write_text('pass\n', encoding='utf-8')
        with patch.dict(hooks.TRUSTED['gate'], {'trusted': ('trusted.py',)}):
            with patch.object(hooks, 'ENGINE_ROOT', self.root):
                with patch.object(hooks.project_hook, '__defaults__', (self.root,)):
                    result = hooks.project_hook('a', 'gate')
        self.assertEqual(result, trusted.absolute())

    def test_symlinked_engine_root_accepted(self):
        actual = self.root / 'engine'
        actual.mkdir()
        self.write()
        link = self.root / 'engine-link'
        link.symlink_to(self.root, target_is_directory=True)
        self.assertEqual(hooks.load_project_hooks('a', root=link), {})

    def test_symlinked_components_refused(self):
        real = self.root / 'real'
        (real / 'projects' / 'a').mkdir(parents=True)
        (real / 'projects' / 'a' / 'module.json').write_text(
            '{"schema":1,"project":"a","hooks":{}}', encoding='utf-8')
        (self.root / 'projects').symlink_to(real / 'projects', target_is_directory=True)
        self.refusal('hooks: unsafe path', hooks.load_project_hooks, 'a', root=self.root)
        (self.root / 'projects').unlink()
        (self.root / 'projects').mkdir()
        (self.root / 'projects' / 'a').symlink_to(real / 'projects' / 'a', target_is_directory=True)
        self.refusal('hooks: unsafe path', hooks.load_project_hooks, 'a', root=self.root)
        (self.root / 'projects' / 'a').unlink()
        (self.root / 'projects' / 'a').mkdir()
        (self.root / 'projects' / 'a' / 'module.json').symlink_to(
            real / 'projects' / 'a' / 'module.json')
        self.refusal('hooks: unsafe path', hooks.load_project_hooks, 'a', root=self.root)
        (self.root / 'projects' / 'a' / 'module.json').unlink()
        (self.root / 'projects' / 'a' / 'module.json').symlink_to(self.root / 'absent')
        self.refusal('hooks: unsafe path', hooks.load_project_hooks, 'a', root=self.root)

    def test_non_regular_leaf_refused(self):
        path = self.write()
        path.unlink()
        path.mkdir()
        self.refusal('hooks: unsafe path', hooks.load_project_hooks, 'a', root=self.root)
        path.rmdir()
        os.mkfifo(path)
        outcome = []
        worker = threading.Thread(target=lambda: outcome.append(
            self.capture_refusal('hooks: unsafe path', hooks.load_project_hooks, 'a', root=self.root)))
        worker.start()
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(outcome, [True])

    def capture_refusal(self, message, function, *args, **kwargs):
        try:
            self.refusal(message, function, *args, **kwargs)
        except Exception:
            return False
        return True

    def test_size_cap_boundary(self):
        raw = b'{"schema":1,"project":"a","hooks":{}}'
        self.write(raw=raw + b' ' * (hooks.MAX_BYTES - len(raw)))
        self.assertEqual(hooks.load_project_hooks('a', root=self.root), {})
        self.write(raw=raw + b' ' * (hooks.MAX_BYTES + 1 - len(raw)))
        self.refusal('hooks: module.json too large', hooks.load_project_hooks, 'a', root=self.root)

    def test_size_refusal_reads_only_cap_plus_one(self):
        self.write(raw=b'x' * (hooks.MAX_BYTES * 4))
        read_sizes = []
        original_read = os.read

        def read_spy(descriptor, size):
            data = original_read(descriptor, size)
            read_sizes.append(len(data))
            return data

        with patch.object(hooks.os, 'read', side_effect=read_spy):
            self.refusal('hooks: module.json too large', hooks.load_project_hooks,
                         'a', root=self.root)
        self.assertEqual(sum(read_sizes), 4097)

    def test_short_reads_are_completed(self):
        self.write()
        read_count = []
        original_read = os.read

        def short_read(descriptor, size):
            data = original_read(descriptor, 1)
            read_count.append(len(data))
            return data

        with patch.object(hooks.os, 'read', side_effect=short_read):
            result = hooks.load_project_hooks('a', root=self.root)
        self.assertEqual(result, {})
        self.assertGreater(len(read_count), 1)

    def test_strict_utf8(self):
        self.write(raw=b'{"schema":1,"project":"\xff","hooks":{}}')
        self.refusal('hooks: module.json is not valid UTF-8', hooks.load_project_hooks, 'a', root=self.root)
        self.write(raw='{"schema":1,"project":"a","hooks":{}}'.encode('utf-16'))
        self.refusal('hooks: module.json is not valid UTF-8', hooks.load_project_hooks, 'a', root=self.root)

    def test_malformed_json(self):
        for raw in (b'{', b'', b'{}x', b'\xef\xbb\xbf{}'):
            with self.subTest(raw=raw):
                self.write(raw=raw)
                self.refusal('hooks: module.json is not valid JSON', hooks.load_project_hooks,
                             'a', root=self.root)

    def test_duplicate_keys(self):
        for raw in (
            b'{"schema":1,"project":"a","project":"a","hooks":{}}',
            b'{"schema":1,"project":"a","hooks":{"gate":"x","gate":"y"}}',
        ):
            with self.subTest(raw=raw):
                self.write(raw=raw)
                self.refusal('hooks: duplicate key in module.json', hooks.load_project_hooks,
                             'a', root=self.root)

        self.write(raw=b'{"schema":1,"project":"a","hooks":{"gate\\n":"g"}}')
        self.refusal('hooks: module.json does not match the contract', hooks.load_project_hooks,
                     'a', root=self.root)

    def test_duplicate_keys_use_shared_helper(self):
        from sup import lesson_index

        self.write(raw=b'{"schema":1,"project":"a","project":"a","hooks":{}}')
        with patch.object(lesson_index, 'unique_object', wraps=lesson_index.unique_object) as helper:
            self.refusal('hooks: duplicate key in module.json', hooks.load_project_hooks,
                         'a', root=self.root)
        self.assertEqual(helper.call_count, 2)

    def test_contract_shape(self):
        valid = {'schema': 1, 'project': 'a', 'hooks': {}}
        for key in ('schema', 'project', 'hooks'):
            record = dict(valid)
            del record[key]
            self.write(record=record)
            self.refusal('hooks: module.json does not match the contract', hooks.load_project_hooks,
                         'a', root=self.root)
        invalid = [
            {'schema': 2, 'project': 'a', 'hooks': {}},
            {'schema': True, 'project': 'a', 'hooks': {}},
            {'schema': '1', 'project': 'a', 'hooks': {}},
            {'schema': 1, 'project': 'a', 'hooks': {}, 'extra': 1},
            {'schema': 1, 'project': 'a', 'hooks': {'exec': 'x'}},
            {'schema': 1, 'project': 'a', 'hooks': {'gate': '../x'}},
            {'schema': 1, 'project': 'a', 'hooks': {'gate': 'a/b'}},
            {'schema': 1, 'project': 'a', 'hooks': {'gate': '/etc/passwd'}},
            {'schema': 1, 'project': 'a', 'hooks': {'gate': 'a\n'}},
            {'schema': 1, 'project': 'a', 'hooks': {'gate': 'A'}},
            {'schema': 1, 'project': 'a', 'hooks': {'xgatex': 'x'}},
            {'schema': 1, 'project': 'a', 'hooks': {'commandsx': 'x'}},
            {'schema': 1, 'project': 'a', 'hooks': {'sourcex': 'x'}},
            {'schema': 1, 'project': 'a', 'hooks': {'gate': '-x'}},
            {'schema': 1, 'project': 'a', 'hooks': {'gate': 'a' * 65}},
            {'schema': 1, 'project': 'a', 'hooks': {'gate': None}},
            {'schema': 1, 'project': 'a', 'hooks': {'gate': []}},
            {'schema': 1, 'project': 'A', 'hooks': {}},
            {'schema': 1, 'project': '-a', 'hooks': {}},
            {'schema': 1, 'project': 5, 'hooks': {}},
            [1], None, 'x',
        ]
        for record in invalid:
            with self.subTest(record=record):
                self.write(record=record)
                self.refusal('hooks: module.json does not match the contract',
                             hooks.load_project_hooks, 'a', root=self.root)

        self.write(record={'schema': 1, 'project': 'a\n', 'hooks': {}})
        self.refusal('hooks: module.json does not match the contract',
                     hooks.load_project_hooks, 'a', root=self.root)
        self.write(
            name='a' * 64,
            record={'schema': 1, 'project': 'a' * 65, 'hooks': {}},
        )
        self.refusal('hooks: module.json does not match the contract',
                     hooks.load_project_hooks, 'a' * 64, root=self.root)
        self.write(record={'schema': 1, 'project': 'a', 'hooks': {'gate': 'a' * 64}})
        self.assertEqual(hooks.load_project_hooks('a', root=self.root), {'gate': 'a' * 64})

    def test_schema_project_pattern_accepts_digit_leading_name(self):
        record = {'schema': 1, 'project': '2048', 'hooks': {}}
        self.assertEqual(list(hooks.Draft202012Validator(hooks.SCHEMA).iter_errors(record)), [])

    def test_schema_project_pattern_refuses_invalid_names(self):
        for project in ('', '-a', 'A', 'a' * 65):
            with self.subTest(project=project):
                record = {'schema': 1, 'project': project, 'hooks': {}}
                self.assertEqual(
                    bool(list(hooks.Draft202012Validator(hooks.SCHEMA).iter_errors(record))),
                    True,
                )
                self.write(record=record)
                self.refusal('hooks: module.json does not match the contract',
                             hooks.load_project_hooks, 'a', root=self.root)

    def test_schema_project_pattern_refuses_invalid_class_members(self):
        for project in ('.a', '/a', ' a', '\na', '_a', 'a.', 'a/', 'a ', 'aA', 'a_'):
            with self.subTest(project=project):
                self.write(record={'schema': 1, 'project': project, 'hooks': {}})
                self.refusal('hooks: module.json does not match the contract',
                             hooks.load_project_hooks, 'a', root=self.root)

    def test_schema_hook_id_pattern_accepts_digit_leading_id(self):
        record = {'schema': 1, 'project': 'a', 'hooks': {'gate': '9x'}}
        self.assertEqual(list(hooks.Draft202012Validator(hooks.SCHEMA).iter_errors(record)), [])

    def test_schema_hook_id_pattern_accepts_inner_hyphen(self):
        self.write(record={'schema': 1, 'project': 'a', 'hooks': {'gate': 'a-b'}})
        self.assertEqual(hooks.load_project_hooks('a', root=self.root), {'gate': 'a-b'})

    def test_schema_hook_id_pattern_accepts_digits_in_tail(self):
        self.write(record={'schema': 1, 'project': 'a', 'hooks': {'gate': 'a1'}})
        self.assertEqual(hooks.load_project_hooks('a', root=self.root), {'gate': 'a1'})

    def test_schema_hook_id_pattern_boundaries(self):
        for hook_id in ('0a', 'za', 'a0', 'az', 'a9'):
            with self.subTest(hook_id=hook_id):
                self.write(record={'schema': 1, 'project': 'a', 'hooks': {'gate': hook_id}})
                self.assertEqual(hooks.load_project_hooks('a', root=self.root), {'gate': hook_id})
        for hook_id in ('.a', '/a', ' a', '\na', 'a.', 'a b', 'aA'):
            with self.subTest(hook_id=hook_id):
                self.write(record={'schema': 1, 'project': 'a', 'hooks': {'gate': hook_id}})
                self.refusal('hooks: module.json does not match the contract',
                             hooks.load_project_hooks, 'a', root=self.root)

    def test_schema_hook_id_pattern_accepts_every_class_member(self):
        for character in 'abcdefghijklmnopqrstuvwxyz0123456789':
            hook_id = character
            with self.subTest(position='leading', character=character):
                self.write(record={'schema': 1, 'project': 'a', 'hooks': {'gate': hook_id}})
                self.assertEqual(hooks.load_project_hooks('a', root=self.root), {'gate': hook_id})
            hook_id = 'a' + character
            with self.subTest(position='tail', character=character):
                self.write(record={'schema': 1, 'project': 'a', 'hooks': {'gate': hook_id}})
                self.assertEqual(hooks.load_project_hooks('a', root=self.root), {'gate': hook_id})
        self.write(record={'schema': 1, 'project': 'a', 'hooks': {'gate': 'a-'}})
        self.assertEqual(hooks.load_project_hooks('a', root=self.root), {'gate': 'a-'})

    def test_schema_hook_keys_refuse_near_misses(self):
        for key in ('gates', 'gat', 'Gate', 'GATE', 'sources', 'reviews'):
            with self.subTest(key=key):
                self.write(record={'schema': 1, 'project': 'a', 'hooks': {key: 'valid'}})
                self.refusal('hooks: module.json does not match the contract',
                             hooks.load_project_hooks, 'a', root=self.root)

    def test_schema_hook_id_pattern_refuses_invalid_tail_characters(self):
        for hook_id in ('aB', 'a_b'):
            with self.subTest(hook_id=hook_id):
                self.write(record={'schema': 1, 'project': 'a', 'hooks': {'gate': hook_id}})
                self.refusal('hooks: module.json does not match the contract',
                             hooks.load_project_hooks, 'a', root=self.root)

    def test_schema_hook_id_pattern_refuses_leading_underscore(self):
        self.write(record={'schema': 1, 'project': 'a', 'hooks': {'gate': '_x'}})
        self.refusal('hooks: module.json does not match the contract',
                     hooks.load_project_hooks, 'a', root=self.root)

    def test_schema_hook_keys_refuse_leading_junk_and_unknown_keys(self):
        for key in ('xgate', 'xcommands', 'xsource', 'xreview', 'x', ''):
            with self.subTest(key=key):
                self.write(record={'schema': 1, 'project': 'a', 'hooks': {key: 'valid'}})
                self.refusal('hooks: module.json does not match the contract',
                             hooks.load_project_hooks, 'a', root=self.root)

    def test_schema_hook_id_pattern_refuses_invalid_ids(self):
        for hook_id in ('', '-a', 'A', 'a' * 65):
            with self.subTest(hook_id=hook_id):
                record = {'schema': 1, 'project': 'a', 'hooks': {'gate': hook_id}}
                self.assertEqual(
                    bool(list(hooks.Draft202012Validator(hooks.SCHEMA).iter_errors(record))),
                    True,
                )
                self.write(record=record)
                self.refusal('hooks: module.json does not match the contract',
                             hooks.load_project_hooks, 'a', root=self.root)

    def test_hook_error_is_a_value_error(self):
        self.assertEqual(issubclass(hooks.HookError, ValueError), True)
        with self.assertRaises(ValueError) as raised:
            hooks.load_project_hooks('', root=self.root)
        self.assertEqual(type(raised.exception), hooks.HookError)
        self.assertEqual(str(raised.exception), 'hooks: invalid project name')

    def test_hook_points_are_valid(self):
        for point in hooks.POINTS:
            self.write(record={'schema': 1, 'project': 'a', 'hooks': {point: 'x'}})
            self.assertEqual(hooks.load_project_hooks('a', root=self.root), {point: 'x'})

    def test_hooks_value_must_be_object(self):
        for value in ([], 'x'):
            with self.subTest(value=value):
                self.write(record={'schema': 1, 'project': 'a', 'hooks': value})
                self.refusal('hooks: module.json does not match the contract',
                             hooks.project_hook, 'a', 'gate', root=self.root)
                self.refusal('hooks: module.json does not match the contract',
                             hooks.load_project_hooks, 'a', root=self.root)

    def test_project_must_match_directory(self):
        self.write(record={'schema': 1, 'project': 'other', 'hooks': {}})
        self.refusal('hooks: project name does not match directory', hooks.load_project_hooks,
                     'a', root=self.root)

    def test_project_hook_selection(self):
        self.write(record={'schema': 1, 'project': 'a', 'hooks': {'gate': 'g', 'review': 'g'}})
        with patch.dict(hooks.TRUSTED['gate'], {'g': ('trusted.py',)}):
            target = self.root / 'trusted.py'
            target.write_text('pass\n', encoding='utf-8')
            self.assertEqual(hooks.project_hook('a', 'gate', root=self.root), target.absolute())
            self.assertIsNone(hooks.project_hook('a', 'commands', root=self.root))
            self.refusal('hooks: module is not in the trusted list', hooks.project_hook,
                         'a', 'review', root=self.root)
        self.refusal('hooks: unknown hook point', hooks.project_hook, 'a', 'unknown', root=self.root)
        self.refusal('hooks: module is not in the trusted list', hooks.project_hook,
                     'a', 'gate', root=self.root)
        hooks.TRUSTED['gate']['g'] = ('trusted.py',)
        try:
            self.refusal('hooks: module is not in the trusted list', hooks.project_hook,
                         'a', 'review', root=self.root)
        finally:
            hooks.TRUSTED['gate'].clear()

    def test_project_hook_returns_absolute_path_for_relative_root(self):
        self.write(record={'schema': 1, 'project': 'a', 'hooks': {'gate': 'g'}})
        target = self.root / 'trusted.py'
        target.write_text('pass\n', encoding='utf-8')
        relative_root = os.path.relpath(self.root, Path.cwd())
        with patch.dict(hooks.TRUSTED['gate'], {'g': ('trusted.py',)}):
            result = hooks.project_hook('a', 'gate', root=relative_root)
        self.assertTrue(result.is_absolute())
        self.assertEqual(result, (Path(relative_root) / 'trusted.py').absolute())

    def test_open_descriptors_are_non_inheritable_and_closed(self):
        proc_fds = Path('/proc/self/fd')
        if not proc_fds.is_dir():
            self.skipTest('/proc/self/fd is unavailable')

        self.write()
        flags_seen = []
        open_flags_seen = []
        original_open = os.open

        def open_spy(*args, **kwargs):
            descriptor = original_open(*args, **kwargs)
            flags_seen.append(os.get_inheritable(descriptor))
            open_flags_seen.append(args[1])
            return descriptor

        before = len(os.listdir(proc_fds))
        with patch.object(hooks.os, 'open', side_effect=open_spy):
            self.assertEqual(hooks.load_project_hooks('a', root=self.root), {})
        after_success = len(os.listdir(proc_fds))
        self.assertEqual(flags_seen, [False, False, False, False])
        self.assertEqual(len(open_flags_seen), 4)
        self.assertTrue(all(flags & os.O_CLOEXEC for flags in open_flags_seen))
        self.assertEqual(after_success, before)

        flags_seen.clear()
        open_flags_seen.clear()
        path = self.root / 'projects' / 'a' / 'module.json'
        path.unlink()
        path.mkdir()
        before_failure = len(os.listdir(proc_fds))
        with patch.object(hooks.os, 'open', side_effect=open_spy):
            self.refusal('hooks: unsafe path', hooks.load_project_hooks, 'a', root=self.root)
        after_failure = len(os.listdir(proc_fds))
        self.assertEqual(flags_seen, [False, False, False, False])
        self.assertEqual(len(open_flags_seen), 4)
        self.assertTrue(all(flags & os.O_CLOEXEC for flags in open_flags_seen))
        self.assertEqual(after_failure, before_failure)

        path.rmdir()
        self.write()
        before_oserror = len(os.listdir(proc_fds))
        with patch.object(hooks.os, 'fstat', side_effect=OSError('injected')):
            self.refusal('hooks: unsafe path', hooks.load_project_hooks, 'a', root=self.root)
        self.assertEqual(len(os.listdir(proc_fds)), before_oserror)

        self.write(record={'schema': 1, 'project': 'a', 'hooks': {'gate': 'g'}})
        trusted = self.root / 'trusted.py'
        trusted.write_text('pass\n', encoding='utf-8')
        with patch.dict(hooks.TRUSTED['gate'], {'g': ('trusted.py',)}):
            before_selection = len(os.listdir(proc_fds))
            with patch.object(hooks.os, 'open', side_effect=open_spy):
                self.assertEqual(
                    hooks.project_hook('a', 'gate', root=self.root), trusted.absolute())
            self.assertEqual(len(os.listdir(proc_fds)), before_selection)

    def test_read_failure_closes_descriptor(self):
        self.write()
        closed_descriptors = []
        original_close = os.close

        def close_spy(descriptor):
            closed_descriptors.append(descriptor)
            original_close(descriptor)

        with patch.object(hooks.os, 'read', side_effect=OSError('injected read failure')):
            with patch.object(hooks.os, 'close', side_effect=close_spy):
                with self.assertRaises(OSError) as raised:
                    hooks.load_project_hooks('a', root=self.root)
        self.assertEqual(str(raised.exception), 'injected read failure')
        self.assertEqual(len(closed_descriptors), 4)

    def test_trusted_module_walk(self):
        self.write(record={'schema': 1, 'project': 'a', 'hooks': {'gate': 'g'}})
        trusted = self.root / 'trusted'
        trusted.mkdir()
        target = trusted / 'module.py'
        target.write_text('pass\n', encoding='utf-8')
        with patch.dict(hooks.TRUSTED['gate'], {'g': ('trusted', 'module.py')}):
            self.assertEqual(hooks.project_hook('a', 'gate', root=self.root), target.absolute())
            target.unlink()
            target.symlink_to(self.write('b'))
            self.refusal('hooks: unsafe path', hooks.project_hook, 'a', 'gate', root=self.root)
            target.unlink()
            target.write_text('pass\n', encoding='utf-8')
            trusted.rename(self.root / 'real-trusted')
            trusted.symlink_to(self.root / 'real-trusted', target_is_directory=True)
            self.refusal('hooks: unsafe path', hooks.project_hook, 'a', 'gate', root=self.root)
        with patch.dict(hooks.TRUSTED['gate'], {'g': ('missing.py',)}):
            self.refusal('hooks: file not found', hooks.project_hook, 'a', 'gate', root=self.root)

    def test_registered_parts_refused(self):
        self.write(record={'schema': 1, 'project': 'a', 'hooks': {'gate': 'g'}})
        (self.root / 'x').mkdir()
        (self.root / 'x' / 'target').write_text('ok', encoding='utf-8')
        for parts in (('x', '', 'target'), ('x', '.', 'target'), ('..', 'x'),
                      ('x/target',), ()):
            with self.subTest(parts=parts), patch.dict(hooks.TRUSTED['gate'], {'g': parts}):
                self.refusal('hooks: unsafe path', hooks.project_hook, 'a', 'gate', root=self.root)

    def test_template_and_constants(self):
        self.assertEqual(hooks.POINTS, ('gate', 'commands', 'source', 'review'))
        self.assertEqual(hooks.MAX_BYTES, 4096)
        self.assertEqual(hooks.TRUSTED, {point: {} for point in hooks.POINTS})
        path = Path(__file__).resolve().parents[2] / 'projects' / '_template' / 'module.json'
        template = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(template, {'schema': 1, 'project': 'example', 'hooks': {}})
        project = self.root / 'projects' / 'example'
        project.mkdir(parents=True)
        shutil.copyfile(path, project / 'module.json')
        self.assertEqual(hooks.load_project_hooks('example', root=self.root), {})


if __name__ == '__main__':
    unittest.main()
