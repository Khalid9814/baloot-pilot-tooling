"""Contract tests for the frozen primary evidence producer registry."""
import unittest
from types import MappingProxyType

from sup.primary_evidence_parts import KIND_REQUIRED_BINDINGS, validate_receipt


def valid_receipt(kind='gate'):
    return dict(kind=kind, content_sha256='a' * 64, pr=1, head='b' * 40,
                attempt='attempt-1', fencing_generation='c' * 32)


class ProducerRegistry(unittest.TestCase):
    def test_registry_is_frozen_and_has_exact_kinds_and_bindings(self):
        expected={'content_sha256', 'pr', 'head', 'attempt', 'fencing_generation'}
        self.assertIsInstance(KIND_REQUIRED_BINDINGS, MappingProxyType)
        self.assertEqual(set(KIND_REQUIRED_BINDINGS),
                         {'gate', 'review', 'merge-send-back', 'cloud-review'})
        for required in KIND_REQUIRED_BINDINGS.values():
            self.assertEqual(required, expected)
            with self.assertRaises(AttributeError):
                required.add('other')
        with self.assertRaises(TypeError):
            KIND_REQUIRED_BINDINGS['future-kind'] = expected

    def test_valid_receipt_for_every_registered_kind(self):
        for kind in KIND_REQUIRED_BINDINGS:
            with self.subTest(kind=kind):
                self.assertTrue(validate_receipt(kind, valid_receipt(kind)))

    def test_mutation_kind_removed_is_rejected(self):
        receipt=valid_receipt()
        self.assertTrue(validate_receipt('gate', receipt))
        with self.assertRaisesRegex(ValueError, '^unknown producer kind$'):
            validate_receipt('future-kind', dict(receipt, kind='future-kind'))

    def test_mutation_binding_field_dropped_is_rejected(self):
        receipt=valid_receipt()
        del receipt['head']
        with self.assertRaisesRegex(ValueError, '^receipt fields differ$'):
            validate_receipt('gate', receipt)
        self.assertIn('head', KIND_REQUIRED_BINDINGS['gate'])

    def test_mutation_unknown_kind_accepted_is_rejected(self):
        receipt=valid_receipt('future-kind')
        with self.assertRaisesRegex(ValueError, '^unknown producer kind$'):
            validate_receipt('future-kind', receipt)

    def test_invalid_types_and_formats_fail_closed(self):
        mutations=(
            ('content_sha256', 'A' * 64), ('content_sha256', 'a' * 63),
            ('content_sha256', 'a' * 65), ('pr', True), ('pr', 0),
            ('head', 'b' * 39), ('attempt', ''), ('attempt', 'has space'),
            ('attempt', 'a' * 129), ('fencing_generation', 'C' * 32),
            ('fencing_generation', 'c' * 16), ('fencing_generation', 'c' * 33),
        )
        for field, value in mutations:
            with self.subTest(field=field, value=value):
                receipt=valid_receipt();receipt[field]=value
                with self.assertRaises(ValueError):
                    validate_receipt('gate', receipt)
        with self.assertRaisesRegex(ValueError, '^unknown producer kind$'):
            validate_receipt([], valid_receipt())

    def test_kind_mismatch_missing_extra_and_non_mapping_refuse(self):
        with self.assertRaises(ValueError): validate_receipt('gate', valid_receipt('review'))
        missing=valid_receipt();del missing['head']
        with self.assertRaises(ValueError): validate_receipt('gate', missing)
        extra=dict(valid_receipt(), surprise=True)
        with self.assertRaises(ValueError): validate_receipt('gate', extra)
        with self.assertRaises(ValueError): validate_receipt('gate', None)


if __name__ == '__main__':
    unittest.main()
