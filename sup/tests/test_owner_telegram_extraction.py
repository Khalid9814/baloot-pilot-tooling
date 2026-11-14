"""Public class and dependency injection contracts after the S3 extraction."""
from pathlib import Path
import unittest
from unittest.mock import patch
from sup.checks.owner_telegram_extraction import verify
from sup.tests import test_owner_telegram as fixture


class OwnerExtraction(unittest.TestCase):
    def test_all_moved_methods_and_existing_assertions_keep_original_bytes(self):
        result=verify(Path(__file__).resolve().parents[2])
        self.assertGreater(result['Bridge'],40)
        self.assertGreater(result['Telegram'],100)

    def test_discovery_stays_on_public_class_without_duplicate_cases(self):
        names=unittest.defaultTestLoader.getTestCaseNames(fixture.Telegram)
        self.assertEqual(len(names),len(set(names)))
        self.assertTrue(all(fixture.Telegram(name).id().endswith('.Telegram.'+name) for name in names))
        self.assertIn('test_scope_verification_failure_restores_previous_grant',names)
        self.assertIn('test_continue_release_retries_are_bounded_across_restarts',names)

    def test_moved_method_reads_the_public_dependency_at_call_time(self):
        case=fixture.Telegram();case.setUp()
        try:
            with patch.object(fixture.tg,'config',side_effect=fixture.tg.Refused('injected')) as config:
                with self.assertRaises(fixture.tg.Refused):case.bridge.connect()
                config.assert_called_once_with(case.config)
        finally:case.doCleanups()
