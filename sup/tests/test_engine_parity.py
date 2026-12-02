"""Golden behaviour checks for the shipped tooling profiles."""
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from sup.tests import test_tooling_pilot

FIXTURES = ROOT / 'sup/tests/fixtures/engine_parity'
PROFILES = ('baloot-platform', 'baloot-pilot-tooling')
TRANSIENT = re.compile(r'\b[0-9]{8}T[0-9]{6}Z\b')
ISO_TIME = re.compile(r'\b[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.+-]+Z\b')
SHA = re.compile(r'\b[0-9a-f]{40}\b')


class EngineParity(unittest.TestCase):
    def profile_env(self, profile):
        env = dict(os.environ)
        for key in tuple(env):
            if key.startswith('PILOT_REQUIRE_') or key in ('PILOT_OWNER_CHANNEL', 'PILOT_CODEX_MODEL'):
                env.pop(key)
        env['PILOT_PROFILE_DIR'] = str(ROOT / 'profiles')
        result = subprocess.run(
            [sys.executable, '-I', '-B', str(ROOT / 'sup/engine/pilot_profile.py'), profile],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout

    def test_profile_cli_output_is_pinned(self):
        for profile in PROFILES:
            with self.subTest(profile=profile):
                self.assertEqual(
                    self.profile_env(profile),
                    (FIXTURES / f'{profile}.profile.txt').read_text(),
                )

    def test_shell_export_set_is_pinned(self):
        for profile in PROFILES:
            with self.subTest(profile=profile):
                self.assertEqual(self.shell_export(profile), (FIXTURES / f'{profile}.export.txt').read_text())

    def shell_export(self, profile):
        script = ROOT / 'sup/engine/pilot-profile.sh'
        command = '. "$1"; pilot_profile_load; env | LC_ALL=C sort | grep "^PILOT_"'
        env = dict(os.environ, PILOT_PROFILE=profile, PILOT_PROFILE_DIR=str(ROOT / 'profiles'))
        for key in tuple(env):
            if key.startswith('PILOT_REQUIRE_') or key in ('PILOT_OWNER_CHANNEL', 'PILOT_CODEX_MODEL'):
                env.pop(key, None)
        result = subprocess.run(
            ['bash', '-c', command, 'shell-export', str(script)],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout

    def make_slot(self, profile):
        harness = test_tooling_pilot.ToolingPilot('test_no_ready_issue_is_idle')
        harness.setUp()
        self.addCleanup(harness.doCleanups)
        profile_data = (ROOT / 'profiles' / f'{profile}.env').read_text()
        for source, target in (
            ('/home/khalid/work/baloot-autopilot3', str(harness.tmp / 'baloot-autopilot3')),
            ('/home/khalid/work/tooling-pilot', str(harness.tmp / 'tooling-pilot')),
        ):
            profile_data = profile_data.replace(source, target)
        profile_path = Path(harness.env['PILOT_PROFILE_DIR']) / f'{profile}.env'
        profile_path.write_text(profile_data)
        harness.env.update(PILOT_PROFILE=profile, TEST_ISSUE='7', TEST_ACTION='allowed')
        harness.env.pop('PILOT_REQUIRE_REQUIRED_LIBRARIES', None)
        if profile == 'baloot-pilot-tooling':
            harness.env['PILOT_REQUIRE_REQUIRED_LIBRARIES'] = '1'
        harness.env['TEST_ISSUE_BODY'] = (
            '# Test issue\n\n## Allowed files\n- `a.txt`\n\n## Acceptance\n- pass\n\n'
            '## Required libraries\n\n| need | library@version | exact API | documentation receipt | calling file |\n'
            '|---|---|---|---|---|\n| load profile | repo:sup/engine/pilot_profile.py#load | load | '
            'Python 3.12 subprocess docs, checked 2026-12-01 | sup/tests/test_engine_parity.py |\n'
        )
        harness.env['TEST_PLAN'] = json.dumps({
            'files': ['a.txt'],
            'approach': 'pin profile behaviour',
            'reuse': 'existing profile loader',
            'tests': ['test_profile_cli_output_is_pinned'],
            'library_admission': ['load profile | subprocess | subprocess.run | '
                                  'Python 3.12 subprocess docs, checked 2026-12-01 | '
                                  'sup/tests/test_engine_parity.py'],
        })
        return harness

    def normalize_flow(self, harness):
        calls = [line for line in harness.calls_made() if not line.startswith(('git fetch ', 'git status '))]
        calls = [TRANSIENT.sub('STAMP', line).replace(str(harness.tmp), 'WORK') for line in calls]
        calls = [SHA.sub('SHA', line) for line in calls]
        calls = [ISO_TIME.sub('TIME', line) for line in calls]
        log_path = next(harness.tmp.rglob('pilot-log.txt'), None)
        if log_path is None:
            log_path = next(harness.tmp.rglob('baloot-log.txt'), None)
        log = log_path.read_text() if log_path else ''
        log = TRANSIENT.sub('STAMP', log)
        log = log.replace(str(harness.tmp), 'WORK')
        log = ISO_TIME.sub('TIME', log)
        files = sorted(str(path.relative_to(harness.tmp)) for path in harness.tmp.rglob('*') if path.is_file())
        files = [path.replace(str(harness.tmp), 'WORK') for path in files]
        files = [path for path in files if path.endswith(('slot.lock', 'issues/7.md'))
                 or '/task-results/7-' in path or path.endswith('/issue.md')]
        files = [TRANSIENT.sub('STAMP', path) for path in files]
        required = ''
        for path in harness.tmp.rglob('required-issue.txt'):
            required = path.read_text().splitlines()[-1] if path.read_text().splitlines() else ''
        return json.dumps({'calls': calls, 'log': log.splitlines(), 'files': files, 'required': required}, indent=2) + '\n'

    def test_flows_are_pinned(self):
        for profile in PROFILES:
            for scenario in ('prepared', 'failed', 'nolibraries'):
                with self.subTest(profile=profile, scenario=scenario):
                    harness = self.make_slot(profile)
                    if scenario == 'failed':
                        harness.env['TEST_ACTION'] = 'extra'
                    if scenario == 'nolibraries':
                        harness.env['TEST_ISSUE_BODY'] = '# Test issue\n\n## Allowed files\n- `a.txt`\n'
                    result = harness.run_slot()
                    self.assertIn(result.returncode, (0, 1), result.stderr)
                    self.assertEqual(
                        self.normalize_flow(harness),
                        (FIXTURES / f'{profile}.{scenario}.txt').read_text(),
                    )

    @unittest.skipUnless(shutil.which('jq'), 'jq is required for filter evaluation')
    def test_selection_filters_pick_lowest_eligible_issue(self):
        selection = json.loads((FIXTURES / 'selection.json').read_text())
        script = (ROOT / 'sup/engine/tooling-pilot.sh').read_text()
        eligible = re.search(r'^ELIGIBLE="(.*)"$', script, re.MULTILINE).group(1)
        expression = eligible.replace('\\"', '"').replace('\\$', '$')
        for name, value in (('READY', 'pilot:ready'), ('WORKING', 'pilot:working'),
                            ('PREPARED', 'pilot:prepared'), ('FAILED', 'pilot:failed')):
            expression = expression.replace(f'$L_{name}', value)
        result = subprocess.run(
            [shutil.which('jq'), '-r', f'[.[] | select({expression}) | .number] | sort | .[0] // empty'],
            input=json.dumps(selection['issues']),
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertEqual(result.stdout.strip(), '6')
        view_line = next(line for line in script.splitlines() if '--json state,labels --jq' in line)
        view_expression = re.search(r'--jq "(.*)"\)', view_line).group(1)
        view_expression = view_expression.replace('\\"', '"').replace('\\$', '$')
        view_expression = view_expression.replace('$ELIGIBLE', f'({expression})')
        for name, value in (('READY', 'pilot:ready'), ('WORKING', 'pilot:working'),
                            ('PREPARED', 'pilot:prepared'), ('FAILED', 'pilot:failed')):
            view_expression = view_expression.replace(f'$L_{name}', value)
        for case in selection['views']:
            with self.subTest(view=case['name']):
                result = subprocess.run(
                    [shutil.which('jq'), '-r', view_expression],
                    input=json.dumps(case['issue']),
                    text=True,
                    capture_output=True,
                    check=True,
                )
                self.assertEqual(result.stdout.strip(), str(case['expected']).lower())


def write_fixtures():
    FIXTURES.mkdir(parents=True, exist_ok=True)
    case = EngineParity()
    for profile in PROFILES:
        (FIXTURES / f'{profile}.profile.txt').write_text(case.profile_env(profile))
        (FIXTURES / f'{profile}.export.txt').write_text(case.shell_export(profile))
        for scenario in ('prepared', 'failed', 'nolibraries'):
            harness = case.make_slot(profile)
            if scenario == 'failed':
                harness.env['TEST_ACTION'] = 'extra'
            if scenario == 'nolibraries':
                harness.env['TEST_ISSUE_BODY'] = '# Test issue\n\n## Allowed files\n- `a.txt`\n'
            harness.run_slot()
            (FIXTURES / f'{profile}.{scenario}.txt').write_text(case.normalize_flow(harness))
            harness.doCleanups()
    issues = [
        {'number': number, 'labels': [{'name': label} for label in labels]}
        for number, labels in (
            (9, ['pilot:ready']), (3, ['pilot:ready', 'pilot:working']),
            (5, ['pilot:ready', 'pilot:prepared']), (4, ['pilot:ready', 'pilot:failed']),
            (6, ['pilot:ready', 'pilot:needs-fix']), (8, ['pilot:ready', 'pilot:library-exception']),
            (2, ['other']),
        )
    ]
    views = [
        {'name': name, 'issue': {'state': state, 'labels': [{'name': label} for label in labels]},
         'expected': expected}
        for name, state, labels, expected in (
            ('open-ready', 'OPEN', ['pilot:ready'], True),
            ('closed-ready', 'CLOSED', ['pilot:ready'], False),
            ('working', 'OPEN', ['pilot:ready', 'pilot:working'], False),
            ('prepared', 'OPEN', ['pilot:ready', 'pilot:prepared'], False),
            ('failed', 'OPEN', ['pilot:ready', 'pilot:failed'], False),
            ('without-ready', 'OPEN', ['pilot:working'], False),
        )
    ]
    (FIXTURES / 'selection.json').write_text(json.dumps({'issues': issues, 'views': views}, indent=2) + '\n')


if __name__ == '__main__' and '--write' in sys.argv:
    write_fixtures()
