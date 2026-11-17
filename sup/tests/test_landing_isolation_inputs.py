"""Landing binds isolated test inputs to the invoking account."""
import json
import pwd
import tempfile
import unittest
from pathlib import Path as RealPath
from unittest.mock import patch

from sup.tests import test_landing as fixture


class LandingIsolationInputs(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home=RealPath(self.temp.name)/'home'
        self.home.mkdir()
        (self.home/'.config').mkdir()
        self.cli=self.home/'.npm-global/lib/node_modules/@openai/codex'
        self.cli.mkdir(parents=True)

    def derive(self, passwd_home=None):
        passwd_home=passwd_home or str(self.home)
        account=pwd.struct_passwd(('pilot', 'x', 1, 1, '', passwd_home, '/bin/sh'))
        # Hosted qualification runs inside test-isolated.sh, which writes the real
        # wrapper context; these account-home cases must see it as absent.
        absent=RealPath(self.temp.name)/'no-isolation-context.json'
        original=fixture.land.Path
        def path(value):
            return absent if str(value)=='/run/pilot-test-isolation.json' else original(value)
        with patch.object(fixture.land.pwd,'getpwuid',return_value=account), \
             patch.object(fixture.land,'Path',side_effect=path), \
             patch.object(fixture.land.Path,'home',return_value=self.home):
            return fixture.land.isolated_host_inputs()

    def test_caller_home_is_replaced_by_derived_values(self):
        with patch.dict('os.environ',{'PILOT_TEST_HOST_HOME':'/tmp/evil'}):
            result=self.derive()
        self.assertEqual(result['PILOT_TEST_HOST_HOME'],str(self.home))
        self.assertEqual(result['PILOT_TEST_HOST_CONFIG'],str(self.home/'.config'))
        self.assertEqual(result['PILOT_CODEX_INSTALL'],str(self.cli))

    def test_symlink_config_is_rejected(self):
        (self.home/'.config').rmdir()
        (self.home/'.config').symlink_to(self.home)
        with self.assertRaises(ValueError):self.derive()

    def test_missing_codex_is_rejected(self):
        import shutil
        shutil.rmtree(self.cli)
        with self.assertRaises((ValueError, FileNotFoundError)):self.derive()

    def test_passwd_home_must_match_path_home(self):
        other=RealPath(self.temp.name)/'other'
        other.mkdir()
        with self.assertRaises(ValueError):self.derive(str(other))

    def test_wrapper_context_supplies_host_home(self):
        context=self.home/'context.json'
        wrapped=RealPath(self.temp.name)/'wrapped'
        wrapped.mkdir()
        (wrapped/'.config').mkdir()
        context.write_text(json.dumps({'host':{'path':str(wrapped)}}))
        original=fixture.land.Path
        def path(value):
            return context if str(value)=='/run/pilot-test-isolation.json' else original(value)
        with patch.object(fixture.land,'Path',side_effect=path), \
             patch.object(fixture.land.Path,'home',return_value=self.home):
            result=fixture.land.isolated_host_inputs()
        self.assertEqual(result['PILOT_TEST_HOST_HOME'],str(wrapped))
        self.assertEqual(result['PILOT_TEST_HOST_CONFIG'],str(wrapped/'.config'))
