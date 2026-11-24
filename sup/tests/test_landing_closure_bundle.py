"""Landing companion closure and trusted launcher regressions."""
import unittest

from sup.tests import test_landing as fixture


class LandingClosureBundle(fixture.Landing):
    def test_companion_smoke_uses_trusted_launcher_and_scrubs_python_paths(self):
        from sup.tests.support.landing.bundle_fixture import populate_complete_landing_bundle
        populate_complete_landing_bundle(
            self.stage,
            self._test_api.SUP,
            self._test_api.SUP.parent / 'companion',
            self._test_api.land.REQUIRED,
            self._test_api.land._landing_assembly.TOOLING_CLOSURE,
            self._test_api.shutil.copy2,
        )
        sup = self.stage / 'baloot-autopilot3/sup'
        (self.stage / 'codex-tasks/devtools/helper.py').write_text('# valid fixture companion\n')
        self._test_api.shutil.copy2(self._test_api.SUP / 'test-network-filter.py', sup)
        marker = self.root / 'candidate-launcher-ran'
        (sup / 'test-isolated.sh').write_text(
            '#!/bin/sh\nprintf ran > ' + self._test_api.shlex.quote(str(marker)) + '\nexit 97\n'
        )
        calls = []

        def run(command, **kwargs):
            if command[0] == 'bash':
                calls.append((command, kwargs['env']))
            return self._test_api.subprocess.CompletedProcess(command, 0)

        with self._test_api.patch.dict(
            self._test_api.os.environ,
            {'PYTHONPATH': '/untrusted/pythonpath', 'PYTHONHOME': '/untrusted/pythonhome'},
        ), self._test_api.patch.object(
            self._test_api.subprocess, 'run', side_effect=run
        ), self._test_api.patch.object(
            self._test_api.land, 'isolated_host_inputs', return_value={}
        ):
            self._test_api.land.check_companions(self.stage)

        trusted = self._test_api.SUP / 'test-isolated.sh'
        self.assertGreaterEqual(len(calls), 2)
        for command, env in calls:
            self.assertEqual(command[1], str(trusted))
            self.assertNotIn('PYTHONPATH', env)
            self.assertNotIn('PYTHONHOME', env)
        self.assertFalse(marker.exists())

    def test_companion_smoke_refuses_missing_external_dependency(self):
        from sup.tests.support.landing.bundle_fixture import populate_complete_landing_bundle
        populate_complete_landing_bundle(
            self.stage,
            self._test_api.SUP,
            self._test_api.SUP.parent / 'companion',
            self._test_api.land.REQUIRED,
            self._test_api.land._landing_assembly.TOOLING_CLOSURE,
            self._test_api.shutil.copy2,
        )
        calls = []

        def run(command, **kwargs):
            calls.append(command)
            missing = command[-1] == 'yaml'
            return self._test_api.subprocess.CompletedProcess(command, int(missing))

        with self._test_api.patch.object(
            self._test_api.subprocess, 'run', side_effect=run
        ):
            with self.assertRaisesRegex(ValueError, 'external dependency unavailable: yaml'):
                self._test_api.land._landing_assembly.check_companion_bundle(
                    self.stage,
                    members=self._test_api.land._landing_assembly.TOOLING_CLOSURE,
                )
        self.assertEqual([command[-1] for command in calls], ['yaml'])


def load_tests(loader, tests, pattern):
    names = (
        'test_companion_smoke_uses_trusted_launcher_and_scrubs_python_paths',
        'test_companion_smoke_refuses_missing_external_dependency',
    )
    suite = unittest.TestSuite()
    for name in names:
        suite.addTest(LandingClosureBundle(name))
    return suite
