"""Agreement extraction certificates, discovery and chooser cache contract."""
from pathlib import Path
import unittest
from sup.checks.function_extraction import verify as functions
from sup.checks.owner_telegram_extraction import verify as methods
from sup.tests import test_agreement_producer as fixture


class AgreementExtraction(unittest.TestCase):
    def test_production_functions_and_test_methods_keep_original_bytes(self):
        root=Path(__file__).resolve().parents[2]
        self.assertEqual(functions(root,'sup/agreement_producer.py',
                                   'sup/agreement_producer_parts/extraction.json'),12)
        self.assertEqual(methods(root,'sup/agreement_producer_parts/test-extraction.json'),
                         {'ProducerTests':55})

    def test_public_chooser_still_owns_the_single_entry_cache(self):
        self.assertEqual(fixture.ap.chooser.cache_parameters(),dict(maxsize=1,typed=False))
        self.assertEqual(fixture.ap.chooser.__wrapped__.__name__,'chooser')

    def test_discovery_stays_on_original_public_class(self):
        names=unittest.defaultTestLoader.getTestCaseNames(fixture.ProducerTests)
        self.assertEqual(len(names),len(set(names)))
        self.assertTrue(all(fixture.ProducerTests(n).id().endswith('.ProducerTests.'+n) for n in names))
