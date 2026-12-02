import itertools
import json
import os
from pathlib import Path
import string
import subprocess
import sys
import tempfile
import unittest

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
