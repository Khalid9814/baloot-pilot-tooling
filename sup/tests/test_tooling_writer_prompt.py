"""Parity and wiring checks for the extracted writer prompt."""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'sup/engine/tooling-pilot.sh'
WRITER = ROOT / 'sup/engine/prompts/writer.sh'
PILOT_LOAD_SNIPPET = (
    '. "$ENGINE/sup/engine/prompts/writer.sh" || '
    '{ echo "writer prompt failed to load" >&2; exit 2; }'
)
PILOT_RENDER_SNIPPET = (
    'render_writer_prompt "$(cat "$RUN/admission-prompt.txt")" > "$RUN/prompt.md"'
)
sys.path.insert(0, str(ROOT))
from sup.tests import test_tooling_pilot as shared

DIGESTS = {
    ('create', True, False): '24c0f675a5a772c9b3eb0d28996828d6536f2760fc63701960a3704b185b5e36',
    ('create', False, False): '21fbabf20a158660c14824d5b42dbb130b2ec3360ab0d03184956296499eccb7',
    ('repair', True, False): '1c366d78b555855c4ecd747b1a6d7fd24b53c32d0fa04bc75df4345660c51d39',
    ('repair', False, False): '52a335a766aa59ac1176a1ec31e055fd496d8136d86ee2627c7a5b56c066f689',
    ('repair', True, True): '70e5ff19d9ca3ed649cc7bede0238cea00566838b3c9e8f3ab855352db32b006',
    ('repair', False, True): '88f2cb148221a4f1ca623237754c46e3276b9109b264de9d6837604d8c6fd8bb',
}


class WriterPrompt(unittest.TestCase):
    def test_module_discovery_does_not_collect_shared_fixture_cases(self):
        module = sys.modules[__name__]
        tests = unittest.defaultTestLoader.loadTestsFromModule(module)
        self.assertEqual(tests.countTestCases(), 8)

    def run_shell(self, args, env=None, **kwargs):
        clean_env = {
            'PATH': '/usr/bin:/bin',
            'LC_ALL': 'C.UTF-8',
            'PYTHONHASHSEED': '0',
        }
        clean_env.update(env or {})
        with patch.dict(os.environ, clean_env, clear=True):
            return subprocess.run(
                args, env=os.environ.copy(), **kwargs,
            )

    def render(self, mode, guide_present, special=False):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'docs/engine').mkdir(parents=True)
            (root / 'run').mkdir()
            if guide_present:
                (root / 'docs/engine/SEALED-FILES.md').write_text('SEALED GUIDE')
            (root / 'run/issue.md').write_text('issue body\n## Allowed files\n- `a.txt`')
            (root / 'run/plan-summary.txt').write_text('plan text')
            (root / 'run/admission-prompt.txt').write_text('admission text')
            evidence = 'finding one'
            if special:
                evidence = '%s \\n $x `y`\n\n\n'
            env = {
                'ENGINE': temp, 'RUN': str(root / 'run'), 'REPO': 'o/r',
                'BRANCH': 'pilot/x', 'REPAIR_PR': '77' if mode == 'repair' else '',
                'REPAIR_SHA': 'abc123', 'REPAIR_EVIDENCE': evidence,
            }
            command = '. "$1"; render_writer_prompt "admission text"'
            result = self.run_shell(
                ['bash', '-c', command, 'bash', str(WRITER)],
                env=env, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, b'')
            return result.stdout

    def test_prompt_bytes_match_the_original_heredoc(self):
        for (mode, guide, special), digest in DIGESTS.items():
            with self.subTest(mode=mode, guide=guide, special=special):
                output = self.render(mode, guide, special)
                self.assertEqual(hashlib.sha256(output).hexdigest(), digest)

    def test_modes_differ_only_in_the_two_repair_lines(self):
        create = self.render('create', True).decode()
        repair = self.render('repair', True).decode()
        self.assertIn('fresh clone on branch pilot/x', create)
        self.assertIn('existing PR branch at abc123', repair)
        self.assertNotIn('Repair target:', create)
        self.assertIn('Repair target: existing PR branch at abc123;', repair)
        self.assertIn('## Validated implementation plan', repair)

    def test_sourcing_the_module_has_no_side_effects(self):
        result = self.run_shell(
            ['bash', '-c', '. "$1"; type -t render_writer_prompt', 'bash', str(WRITER)],
            capture_output=True, check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b'function\n')
        self.assertEqual(result.stderr, b'')

    def test_helper_variables_do_not_leak_into_the_pilot_shell(self):
        script = (
            '. "$1"; REPO=x BRANCH=y REPAIR_PR= REPAIR_SHA=z '
            'ENGINE=/missing RUN="$2"; render_writer_prompt a >/dev/null; '
            'for v in admission tree guide repair fallback; do '
            'declare -p "$v" >/dev/null 2>&1 && exit 1; done; exit 0'
        )
        with tempfile.TemporaryDirectory() as temp:
            Path(temp, 'issue.md').write_text('issue')
            Path(temp, 'plan-summary.txt').write_text('plan')
            result = self.run_shell(
                ['bash', '-c', script, 'bash', str(WRITER), temp],
                capture_output=True,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_pilot_script_only_wires_the_module(self):
        source = SCRIPT.read_text()
        self.assertEqual(source.count(PILOT_LOAD_SNIPPET), 1)
        self.assertEqual(source.count(PILOT_RENDER_SNIPPET), 1)
        self.assertNotIn('You are the implementing agent', source)
        self.assertNotIn('## Sealed-file guide', source)

    def test_missing_prompt_module_stops_before_any_work(self):
        pilot = shared.ToolingPilot('runTest')
        with tempfile.TemporaryDirectory() as home:
            with patch.dict(
                os.environ,
                {'HOME': home, 'PATH': '/usr/bin:/bin', 'LC_ALL': 'C.UTF-8'},
                clear=True,
            ):
                pilot.setUp()
                self.addCleanup(pilot.doCleanups)
                self.addCleanup(pilot.tearDown)
                engine = pilot.tmp / 'engine'
                (engine / 'sup/engine').mkdir(parents=True)
                for name in (
                    'tooling-pilot.sh', 'pilot-profile.sh', 'pilot_profile.py', 'needsfix.sh',
                ):
                    source = ROOT / 'sup/engine' / name
                    if source.exists():
                        shutil.copy2(source, engine / 'sup/engine' / name)
                result = self.run_shell(
                    ['bash', str(engine / 'sup/engine/tooling-pilot.sh')],
                    env=dict(pilot.env, TEST_ENGINE=str(engine)),
                    capture_output=True,
                )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.decode().splitlines()[-1], 'writer prompt failed to load')
        self.assertEqual(pilot.calls_made(), [])

    def test_create_run_writes_the_rendered_prompt(self):
        pilot = shared.ToolingPilot('runTest')
        plan = (
            '{"files":["a.txt"],"approach":"write the allowed file",'
            '"reuse":"none","tests":["writer prompt"],'
            '"library_admission":["none | no generic logic is added"]}'
        )
        with tempfile.TemporaryDirectory() as home:
            with patch.dict(
                os.environ,
                {'HOME': home, 'PATH': '/usr/bin:/bin', 'LC_ALL': 'C.UTF-8'},
                clear=True,
            ):
                pilot.setUp()
                self.addCleanup(pilot.doCleanups)
                self.addCleanup(pilot.tearDown)
                result = pilot.run_slot(
                    TEST_ISSUE='7',
                    TEST_ISSUE_BODY='## Allowed files\n- `a.txt`\n',
                    TEST_ACTION='allowed',
                    TEST_PLAN=plan,
                )
        self.assertEqual(result.returncode, 0, result.stderr + (pilot.log.read_text() if pilot.log.exists() else ''))
        prompt = next(pilot.tmp.glob('home/runs/*/prompt.md')).read_text()
        self.assertIn('fresh clone on branch pilot/issue-7-', prompt)
        self.assertNotIn('Repair target:', prompt)


def render_pinned_prompt(mode):
    output = WriterPrompt('runTest').render(mode, True)
    expected = DIGESTS[(mode, True, False)]
    return output, hashlib.sha256(output).hexdigest(), expected
