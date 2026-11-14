"""Public call-time dependency and static extraction contracts."""
from pathlib import Path
import unittest
from unittest.mock import patch
from sup.checks.landing_extraction import verify
from sup.tests import test_landing as fixture


class LandingExtraction(unittest.TestCase):
    def test_extraction_preserves_original_bodies_and_assertions(self):
        result=verify(Path(__file__).resolve().parents[2])
        self.assertGreater(result['functions'],40)
        self.assertGreater(result['tests']['Landing'],50)

    def test_public_dependency_is_resolved_at_each_call(self):
        with patch.object(fixture.land,'run',return_value=b'injected') as run:
            self.assertEqual(fixture.land.git(Path('/fixture'),'status'),'injected')
        run.assert_called_once()

    def test_discovery_retains_public_class(self):
        names=unittest.defaultTestLoader.getTestCaseNames(fixture.Landing)
        self.assertEqual(len(names),len(set(names)))
        self.assertTrue(all(fixture.Landing(name).id().endswith('.Landing.'+name) for name in names))
