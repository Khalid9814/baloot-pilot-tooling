"""Tests for the pure typed incident disposition contract."""

import json
import tempfile
import unittest
from pathlib import Path

from sup.disposition.record import SCHEMA, validate_disposition


INCIDENT = '1' * 64
RESOLUTION = '2' * 64
GENERATION = '3' * 64
NEXT_STATE = 'ready-for-reentry'


def valid_record():
    return {
        'schema': SCHEMA,
        'incident_id': INCIDENT,
        'resolution_id': RESOLUTION,
        'tooling_generation': GENERATION,
        'next_state': NEXT_STATE,
        'completion': 'completed',
    }


class DispositionRecordTests(unittest.TestCase):
    def validate(self, record, **overrides):
        expected = dict(incident_id=INCIDENT, resolution_id=RESOLUTION,
                        tooling_generation=GENERATION, next_state=NEXT_STATE)
        expected.update(overrides)
        return validate_disposition(record, **expected)

    def test_round_trip_and_exact_custody_match(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'disposition.json'
            path.write_text(json.dumps(valid_record()))
            record = json.loads(path.read_text())
        result = self.validate(record)
        self.assertEqual(result, valid_record())
        self.assertIsNot(result, record)

    def test_schema_requires_exact_fields(self):
        for field in valid_record():
            record = valid_record()
            del record[field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                self.validate(record)
        record = valid_record()
        record['extra'] = 'value'
        with self.assertRaises(ValueError):
            self.validate(record)

    def test_schema_requires_supported_version(self):
        record = valid_record()
        record['schema'] = 'disposition/v2'
        with self.assertRaises(ValueError):
            self.validate(record)

    def test_identity_fields_require_sha256_hex(self):
        invalid_values = ('A' * 64, 'f' * 63, 'a' * 65, 'g' * 64)
        for field in ('incident_id', 'resolution_id', 'tooling_generation'):
            for value in invalid_values:
                record = valid_record()
                record[field] = value
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    self.validate(record, **{field: value})

    def test_record_fields_require_strings(self):
        for field, value in (('schema', None), ('incident_id', 1),
                             ('resolution_id', True), ('tooling_generation', []),
                             ('next_state', 4), ('completion', None)):
            record = valid_record()
            record[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.validate(record)

    def test_mismatched_incident_refuses(self):
        with self.assertRaises(ValueError):
            self.validate(valid_record(), incident_id='4' * 64)

    def test_mismatched_resolution_refuses(self):
        with self.assertRaises(ValueError):
            self.validate(valid_record(), resolution_id='4' * 64)

    def test_stale_tooling_generation_refuses(self):
        with self.assertRaises(ValueError):
            self.validate(valid_record(), tooling_generation='4' * 64)

    def test_mismatched_next_state_refuses(self):
        with self.assertRaises(ValueError):
            self.validate(valid_record(), next_state='held')

    def test_missing_expected_custody_refuses(self):
        for name in ('incident_id', 'resolution_id', 'tooling_generation', 'next_state'):
            kwargs = dict(incident_id=INCIDENT, resolution_id=RESOLUTION,
                          tooling_generation=GENERATION, next_state=NEXT_STATE)
            kwargs[name] = None
            with self.subTest(expected=name), self.assertRaises(ValueError):
                validate_disposition(valid_record(), **kwargs)
        for value in ('', 7):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_disposition(valid_record(), incident_id=value,
                                     resolution_id=RESOLUTION,
                                     tooling_generation=GENERATION,
                                     next_state=NEXT_STATE)

    def test_pending_unknown_and_failed_completion_refuse(self):
        for completion in ('pending', 'unknown', '', 'failed', 'Completed'):
            record = valid_record()
            record['completion'] = completion
            with self.subTest(completion=completion), self.assertRaises(ValueError):
                self.validate(record)

    def test_empty_next_state_refuses(self):
        record = valid_record()
        record['next_state'] = ''
        with self.assertRaisesRegex(ValueError, 'next_state must be non-empty'):
            self.validate(record)


if __name__ == '__main__':
    unittest.main()
