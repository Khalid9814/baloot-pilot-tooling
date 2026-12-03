"""Golden behaviour checks for the shipped tooling profiles."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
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
    def neutral_env(self, root):
        return {
            'HOME': str(root / 'home'),
            'PATH': '/usr/bin:/bin',
            'LC_ALL': 'C.UTF-8',
            'PYTHONHASHSEED': '0',
        }

    def write_neutral_profiles(self, root, profile_dir=None):
        profiles = profile_dir or root / 'profiles'
        profiles.mkdir(parents=True, exist_ok=True)
        (root / 'home').mkdir(parents=True, exist_ok=True)
        for profile in PROFILES:
            source = (ROOT / 'profiles' / f'{profile}.env').read_text()
            home = root / ('baloot-autopilot3' if profile == 'baloot-platform' else 'tooling-pilot')
            product = root / 'products' / profile
            values = {
                'PILOT_HOME': home,
                'PILOT_STATE_DIR': home / ('baloot-state' if profile == 'baloot-platform' else 'state'),
                'PILOT_LOG_FILE': home / ('baloot-log.txt' if profile == 'baloot-platform' else 'pilot-log.txt'),
                'PILOT_PRODUCT_DIR': product,
            }
            rows = []
            for line in source.splitlines():
                key, separator, value = line.partition('=')
                if separator and key in values:
                    line = f'{key}={values[key]}'
                rows.append(line)
            (profiles / f'{profile}.env').write_text('\n'.join(rows) + '\n')
        return profiles

    def normalize_checkout(self, text, root):
        return text.replace(str(root), '<ROOT>').replace(str(ROOT), '<CHECKOUT>')

    def profile_env(self, profile, root):
        profiles = self.write_neutral_profiles(root)
        env = self.neutral_env(root)
        env['PILOT_PROFILE_DIR'] = str(profiles)
        result = subprocess.run(
            [sys.executable, '-I', '-B', str(ROOT / 'sup/engine/pilot_profile.py'), profile],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        return self.normalize_checkout(result.stdout, root)

    def test_profile_cli_output_is_pinned(self):
        for profile in PROFILES:
            with self.subTest(profile=profile):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    ambient = {
                        'PILOT_MAX_DIFF_LINES': '1499',
                        'PATH': '/usr/bin:/bin',
                        'HOME': str(root / 'ambient-home'),
                    }
                    with patch.dict(os.environ, ambient, clear=True):
                        actual = self.profile_env(profile, root)
                    expected = (FIXTURES / f'{profile}.profile.txt').read_text()
                    self.assertEqual(actual, expected)

    def test_shell_export_set_is_pinned(self):
        for profile in PROFILES:
            with self.subTest(profile=profile):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    ambient = {
                        'PILOT_MAX_DIFF_LINES': '1499',
                        'PATH': '/usr/bin:/bin',
                        'HOME': str(root / 'ambient-home'),
                    }
                    with patch.dict(os.environ, ambient, clear=True):
                        actual = self.shell_export(profile, root)
                    expected = (FIXTURES / f'{profile}.export.txt').read_text()
                    self.assertEqual(actual, expected)

    def shell_export(self, profile, root):
        script = ROOT / 'sup/engine/pilot-profile.sh'
        command = '. "$1"; pilot_profile_load; env | LC_ALL=C sort | grep "^PILOT_"'
        profiles = self.write_neutral_profiles(root)
        env = self.neutral_env(root)
        env.update(PILOT_PROFILE=profile, PILOT_PROFILE_DIR=str(profiles))
        result = subprocess.run(
            ['bash', '-c', command, 'shell-export', str(script)],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        return self.normalize_checkout(result.stdout, root)

    def make_slot(self, profile, valid_admission=False):
        harness = test_tooling_pilot.ToolingPilot('test_no_ready_issue_is_idle')
        with tempfile.TemporaryDirectory() as environment_directory:
            environment_root = Path(environment_directory)
            ambient = self.neutral_env(environment_root)
            ambient['PILOT_MAX_DIFF_LINES'] = '1499'
            with patch.dict(os.environ, ambient, clear=True):
                harness.setUp()
        self.addCleanup(harness.doCleanups)
        profiles = self.write_neutral_profiles(harness.tmp, Path(harness.env['PILOT_PROFILE_DIR']))
        stub_path = harness.env['PATH'].split(':')[0]
        home = harness.tmp / ('baloot-autopilot3' if profile == 'baloot-platform' else 'tooling-pilot')
        harness.state = home / ('baloot-state' if profile == 'baloot-platform' else 'state')
        harness.log = home / ('baloot-log.txt' if profile == 'baloot-platform' else 'pilot-log.txt')
        harness.env.clear()
        harness.env.update(
            HOME=str(harness.tmp / 'home'),
            PATH=f'{stub_path}:/usr/bin:/bin',
            LC_ALL='C.UTF-8',
            PYTHONHASHSEED='0',
            PILOT_PROFILE_DIR=str(profiles),
            PILOT_MIN_MEM_MB='0',
            TEST_CALLS=str(harness.calls),
            REAL_GIT=shutil.which('git'),
            REAL_PYTHON=shutil.which('python3'),
            TEST_ENGINE=str(ROOT),
            TEST_PARENT_BLOB='b822e0f6fefcae3647ce248db6d0594630bd5f97',
            PILOT_PROFILE=profile,
            TEST_ISSUE='7',
            TEST_ACTION='allowed',
        )
        if profile == 'baloot-pilot-tooling':
            harness.env['PILOT_REQUIRE_REQUIRED_LIBRARIES'] = '1'
        if valid_admission and profile == 'baloot-platform':
            provider = 'pathlib (stdlib)'
            api = 'Path'
            receipt = 'Python 3.12 pathlib docs, checked 2026-12-03'
            plan_provider = 'pathlib'
        else:
            provider = 'repo:sup/engine/pilot_profile.py#load'
            api = 'load(name=None)'
            receipt = 'pilot_profile.py, checked 2026-12-01'
            plan_provider = provider
        harness.env['TEST_ISSUE_BODY'] = (
            '# Test issue\n\n## Allowed files\n- `a.txt`\n\n## Acceptance\n- pass\n\n'
            '## Required libraries\n\n| need | library@version | exact API the writer must call | calling file |\n'
            f'|---|---|---|---|\n| load profile | {provider} | {api} | '
            'sup/tests/test_engine_parity.py |\n'
        )
        harness.env['TEST_PLAN'] = json.dumps({
            'files': ['a.txt'],
            'approach': 'pin profile behaviour',
            'reuse': 'existing profile loader',
            'tests': ['test_profile_cli_output_is_pinned'],
            'library_admission': [f'load profile | {plan_provider} | {api} | {receipt} | '
                                  'sup/tests/test_engine_parity.py'],
        })
        date = Path(harness.env['PATH'].split(':')[0]) / 'date'
        date.write_text(
            '#!/bin/sh\n'
            'case "$*" in\n'
            '  "-u +%Y%m%dT%H%M%SZ") printf "20261203T000000Z\\n" ;;\n'
            '  "-u +%FT%TZ") printf "2026-12-03T00:00:00Z\\n" ;;\n'
            '  *) exec /usr/bin/date "$@" ;;\n'
            'esac\n'
        )
        date.chmod(0o755)
        return harness

    def normalize_flow(self, harness):
        calls = [line for line in harness.calls_made() if not line.startswith(('git fetch ', 'git status '))]
        calls = [TRANSIENT.sub('STAMP', line).replace(str(harness.tmp), 'WORK') for line in calls]
        calls = [line.replace(str(ROOT), '<CHECKOUT>') for line in calls]
        calls = [re.sub(r'issue library gate: Traceback.*?(?= Run directory on|$)',
                        'issue library gate: <TRACEBACK>', line) for line in calls]
        calls = [SHA.sub('SHA', line) for line in calls]
        calls = [ISO_TIME.sub('TIME', line) for line in calls]
        log_path = next(harness.tmp.rglob('pilot-log.txt'), None)
        if log_path is None:
            log_path = next(harness.tmp.rglob('baloot-log.txt'), None)
        log = log_path.read_text() if log_path else ''
        log = TRANSIENT.sub('STAMP', log)
        log = log.replace(str(harness.tmp), 'WORK')
        log = log.replace(str(ROOT), '<CHECKOUT>')
        log = re.sub(r'issue library gate: Traceback.*?(?= Run directory on|$)',
                     'issue library gate: <TRACEBACK>', log)
        log = ISO_TIME.sub('TIME', log)
        files = sorted(str(path.relative_to(harness.tmp)) for path in harness.tmp.rglob('*') if path.is_file())
        files = [path.replace(str(harness.tmp), 'WORK') for path in files]
        files = [path for path in files if path.endswith(('slot.lock', 'issues/7.md'))
                 or '/task-results/7-' in path or path.endswith('/issue.md')]
        files = [TRANSIENT.sub('STAMP', path) for path in files]
        required = ''
        for path in harness.tmp.rglob('required-issue.txt'):
            required = path.read_text().splitlines()[-1] if path.read_text().splitlines() else ''
        payload = {'calls': calls, 'log': log.splitlines(), 'files': files, 'required': required}
        return json.dumps(payload, indent=2) + '\n'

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
                    if profile == 'baloot-pilot-tooling' and scenario == 'prepared':
                        self.assertEqual(result.returncode, 0, result.stderr + harness.log.read_text())
                        calls = harness.calls_made()
                        self.assertTrue(any(call.startswith('codex ') for call in calls), calls)
                        self.assertTrue(any('pr create' in call for call in calls), calls)
                    elif profile == 'baloot-pilot-tooling' and scenario == 'failed':
                        self.assertEqual(result.returncode, 1, result.stderr + harness.log.read_text())
                        self.assertTrue(any('--add-label pilot:failed' in call
                                            for call in harness.calls_made()), harness.calls_made())
                        failures = [
                            line.split('] ', 1)[1]
                            for line in harness.log.read_text().splitlines()
                            if 'issue #7 failed:' in line
                        ]
                        self.assertEqual(
                            failures,
                            ['issue #7 failed: touched a file outside the allowed list: b.txt'],
                        )
                    elif profile == 'baloot-pilot-tooling' and scenario == 'nolibraries':
                        self.assertEqual(result.returncode, 1, result.stderr + harness.log.read_text())
                        required = next(harness.tmp.rglob('required-issue.txt')).read_text()
                        self.assertEqual(
                            required.splitlines()[-1],
                            'ValueError: DEPENDENCY_REQUEST: malformed Required libraries',
                        )
                    elif profile == 'baloot-platform':
                        self.assertEqual(result.returncode, 1, result.stderr + harness.log.read_text())
                        failures = [
                            line.split('] ', 1)[1]
                            for line in harness.log.read_text().splitlines()
                            if 'issue #7 failed:' in line
                        ]
                        self.assertEqual(
                            failures,
                            ['issue #7 failed: plan refused: plan library not admitted '
                             'DEPENDENCY_REQUEST: repo:sup/engine/pilot_profile.py#load | load profile | '
                             'missing from admitted lock '],
                        )
                    else:
                        self.assertIn(result.returncode, (0, 1), result.stderr)
                    self.assertEqual(
                        self.normalize_flow(harness),
                        (FIXTURES / f'{profile}.{scenario}.txt').read_text(),
                    )

    def test_platform_flows_reach_intended_outcomes(self):
        for scenario in ('prepared', 'failed', 'nolibraries'):
            with self.subTest(scenario=scenario):
                harness = self.make_slot('baloot-platform', valid_admission=True)
                if scenario == 'failed':
                    harness.env['TEST_ACTION'] = 'extra'
                if scenario == 'nolibraries':
                    harness.env['TEST_ISSUE_BODY'] = (
                        '# Test issue\n\n## Allowed files\n- `a.txt`\n'
                    )
                result = harness.run_slot()
                calls = harness.calls_made()
                if scenario == 'failed':
                    self.assertEqual(result.returncode, 1, result.stderr + harness.log.read_text())
                    failures = [
                        line.split('] ', 1)[1]
                        for line in harness.log.read_text().splitlines()
                        if 'issue #7 failed:' in line
                    ]
                    self.assertEqual(
                        failures,
                        ['issue #7 failed: touched a file outside the allowed list: b.txt'],
                    )
                else:
                    self.assertEqual(result.returncode, 0, result.stderr + harness.log.read_text())
                    self.assertTrue(any('pr create' in call for call in calls), calls)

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
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.dict(os.environ, {}, clear=True):
                (FIXTURES / f'{profile}.profile.txt').write_text(case.profile_env(profile, root))
                (FIXTURES / f'{profile}.export.txt').write_text(case.shell_export(profile, root))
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
