# LIBRARY_ADMISSION: edit-distance probe generation | itertools | itertools.chain.from_iterable |
#   Python 3.12 itertools docs, checked 2026-12-03 | sup/tests/test_project_hooks_exhaustive.py
# LIBRARY_ADMISSION: explicit character-domain probes | string |
#   string.ascii_lowercase, string.digits, string.ascii_letters |
#   Python 3.12 string docs, checked 2026-12-03 | sup/tests/test_project_hooks_exhaustive.py
# LIBRARY_ADMISSION: bounded FIFO subprocess probe | subprocess | subprocess.run |
#   Python 3.12 subprocess docs, checked 2026-12-03 | sup/tests/test_project_hooks_exhaustive.py
# LIBRARY_ADMISSION: isolated interpreter selection | sys | sys.executable |
#   Python 3.12 sys docs, checked 2026-12-03 | sup/tests/test_project_hooks_exhaustive.py
# LIBRARY_ADMISSION: injected short-read behavior | unittest.mock | patch.object |
#   Python 3.12 unittest.mock docs, checked 2026-12-03 | sup/tests/test_project_hooks_exhaustive.py

import itertools
import json
import os
from pathlib import Path
import string
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ENGINE = Path(__file__).resolve().parents[1] / 'engine'
sys.path.insert(0, str(ENGINE))
import hooks


ASCII = ''.join(chr(codepoint) for codepoint in range(128))
EXTRA = '\u00e9\u2028\uff21'
ALPHANUMERIC = set(string.ascii_lowercase + string.digits)
TAIL = ALPHANUMERIC | {'-'}
KEY_ALPHABET = string.ascii_letters + string.digits + ' -_'
KEYS = ('gate', 'commands', 'source', 'review')


class ExhaustiveProjectHookTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, record, name='a'):
        directory = self.root / 'projects' / name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'module.json').write_text(json.dumps(record), encoding='utf-8')

    def refusal(self, message, function, *args, **kwargs):
        with self.assertRaises(hooks.HookError) as raised:
            function(*args, **kwargs)
        self.assertEqual(str(raised.exception), message)

    def test_multibyte_oversize_uses_byte_limit_message(self):
        raw = json.dumps({'schema': 1, 'project': 'a', 'hooks': {}, 'extra': 'é' * 2100},
                         ensure_ascii=False).encode('utf-8')
        self.assertLess(len(raw.decode('utf-8')), hooks.MAX_BYTES)
        self.assertGreater(len(raw), hooks.MAX_BYTES)
        self.write({'schema': 1, 'project': 'a', 'hooks': {}})
        (self.root / 'projects' / 'a' / 'module.json').write_bytes(raw)
        self.refusal('hooks: module.json too large', hooks.load_project_hooks,
                     'a', root=self.root)

    def test_bounded_read_reduces_requested_size_after_short_reads(self):
        self.write({'schema': 1, 'project': 'a', 'hooks': {}})
        path = self.root / 'projects' / 'a' / 'module.json'
        path.write_bytes(b'x' * (hooks.MAX_BYTES * 4))
        requested_sizes = []
        original_read = os.read

        def short_read(descriptor, size):
            requested_sizes.append(size)
            return original_read(descriptor, min(size, 17))

        with patch.object(hooks.os, 'read', side_effect=short_read):
            self.refusal('hooks: module.json too large', hooks.load_project_hooks,
                         'a', root=self.root)
        self.assertGreater(len(requested_sizes), 1)
        self.assertEqual(requested_sizes[0], hooks.MAX_BYTES + 1)
        self.assertEqual(requested_sizes[1], hooks.MAX_BYTES + 1 - 17)

    def test_engine_module_loads_without_repository_package_imports(self):
        script = ('import sys\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\n'
                  'import hooks\ntry:\n    print(hooks.load_project_hooks("a", root=Path(sys.argv[2])))\n'
                  'except hooks.HookError as error:\n    print(str(error))\n')
        path = self.root / 'projects' / 'a' / 'module.json'
        path.parent.mkdir(parents=True)
        path.write_text('{"schema":1,"project":"a","hooks":{}}', encoding='utf-8')
        result = subprocess.run([sys.executable, '-I', '-c', script, str(ENGINE), str(self.root)],
                                capture_output=True, cwd=ENGINE, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '{}\n')
        path.write_text('{"schema":1,"project":"a","project":"a","hooks":{}}',
                        encoding='utf-8')
        result = subprocess.run([sys.executable, '-I', '-c', script, str(ENGINE), str(self.root)],
                                capture_output=True, cwd=ENGINE, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'hooks: duplicate key in module.json\n')

    def test_bytes_project_name_is_refused(self):
        self.refusal('hooks: invalid project name', hooks.load_project_hooks, b'a', root=self.root)

    def test_unknown_hook_point_is_refused_before_project_lookup(self):
        self.refusal('hooks: unknown hook point', hooks.project_hook, 'missing', 'unknown', root=self.root)
        self.refusal('hooks: unknown hook point', hooks.project_hook, 'INVALID', 'unknown', root=self.root)

    def test_project_name_and_schema_project_character_classes(self):
        for character in ASCII + EXTRA:
            for position, probe, allowed in (
                ('leading', character + 'a', character in ALPHANUMERIC),
                ('tail', 'a' + character, character in TAIL),
            ):
                with self.subTest(pattern='project name', character=repr(character),
                                  position=position):
                    if allowed:
                        self.write({'schema': 1, 'project': probe, 'hooks': {}}, name=probe)
                        self.assertEqual(hooks.load_project_hooks(probe, root=self.root), {})
                    else:
                        self.refusal('hooks: invalid project name', hooks.load_project_hooks,
                                     probe, root=self.root)
                with self.subTest(pattern='schema project', character=repr(character),
                                  position=position):
                    self.write({'schema': 1, 'project': probe, 'hooks': {}})
                    if allowed:
                        self.refusal('hooks: project name does not match directory',
                                     hooks.load_project_hooks, 'a', root=self.root)
                    else:
                        self.refusal('hooks: module.json does not match the contract',
                                     hooks.load_project_hooks, 'a', root=self.root)

    def test_hook_id_character_class(self):
        for character in ASCII + EXTRA:
            for position, probe, allowed in (
                ('leading', character + 'a', character in ALPHANUMERIC),
                ('tail', 'a' + character, character in TAIL),
            ):
                with self.subTest(character=repr(character), position=position):
                    self.write({'schema': 1, 'project': 'a', 'hooks': {'gate': probe}})
                    if allowed:
                        self.assertEqual(hooks.load_project_hooks('a', root=self.root),
                                         {'gate': probe})
                    else:
                        self.refusal('hooks: module.json does not match the contract',
                                     hooks.load_project_hooks, 'a', root=self.root)

    def edit_distance_one(self, word):
        candidates = set()
        for index in range(len(word)):
            candidates.add(word[:index] + word[index + 1:])
            for character in KEY_ALPHABET:
                candidates.add(word[:index] + character + word[index + 1:])
        for index in range(len(word) + 1):
            for character in KEY_ALPHABET:
                candidates.add(word[:index] + character + word[index:])
        return candidates - set(KEYS)

    def test_hook_key_edit_distance_one(self):
        for key in KEYS:
            self.write({'schema': 1, 'project': 'a', 'hooks': {key: 'valid'}})
            self.assertEqual(hooks.load_project_hooks('a', root=self.root), {key: 'valid'})
        probes = set(itertools.chain.from_iterable(self.edit_distance_one(key) for key in KEYS))
        for key in sorted(probes):
            with self.subTest(key=key):
                self.write({'schema': 1, 'project': 'a', 'hooks': {key: 'valid'}})
                self.refusal('hooks: module.json does not match the contract',
                             hooks.load_project_hooks, 'a', root=self.root)

    def run_fifo_probe(self, placement):
        script = (
            'import sys\n'
            'from pathlib import Path\n'
            'sys.path.insert(0, sys.argv[1])\n'
            'import hooks\n'
            'try:\n'
            '    hooks.load_project_hooks("a", root=Path(sys.argv[2]))\n'
            'except hooks.HookError as error:\n'
            '    print(str(error))\n'
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / 'root'
            root.mkdir()
            if placement == 'root':
                root.rmdir()
                os.mkfifo(root)
            elif placement == 'first':
                os.mkfifo(root / 'projects')
            else:
                (root / 'projects').mkdir()
                os.mkfifo(root / 'projects' / 'a')
            result = subprocess.run(
                [sys.executable, '-I', '-c', script, str(ENGINE), str(root)],
                capture_output=True,
                cwd=temporary,
                text=True,
                timeout=5,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'hooks: unsafe path\n')

    def test_fifo_refused_at_root_first_and_intermediate_directory(self):
        for placement in ('root', 'first', 'intermediate'):
            with self.subTest(placement=placement):
                self.run_fifo_probe(placement)


if __name__ == '__main__':
    unittest.main()
