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
        for name in ('a/b', 'a\n', 'a ', 'a' * 65, '-a', '../x'):
            with self.subTest(name=name):
                self.refusal('hooks: invalid project name', hooks.load_project_hooks, name,
                             root=self.root)
        self.write('a' * 64)
        self.assertEqual(hooks.load_project_hooks('a' * 64, root=self.root), {})

    def test_absent_project_and_file(self):
        self.refusal('hooks: file not found', hooks.load_project_hooks, 'missing', root=self.root)
        (self.root / 'projects' / 'a').mkdir(parents=True)
        self.refusal('hooks: file not found', hooks.load_project_hooks, 'a', root=self.root)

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
            {'schema': 1, 'project': 'a', 'hooks': {'gate': None}},
            {'schema': 1, 'project': 'a', 'hooks': {'gate': []}},
            {'schema': 1, 'project': 'A', 'hooks': {}},
            {'schema': 1, 'project': 5, 'hooks': {}},
            [1], None, 'x',
        ]
        for record in invalid:
            with self.subTest(record=record):
                self.write(record=record)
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
