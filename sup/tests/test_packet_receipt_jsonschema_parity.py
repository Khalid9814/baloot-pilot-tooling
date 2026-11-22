"""Draft 7 structure checks must retain the receipt's public behavior."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from packet_receipt import canonical, digest, encode, validate
from packet_scope import parse_expected
from packet_receipt_fixture import write_receipt

PACKET = 'TASK_CODE: C\nEXPECTED_FILES: src/a.py\n'
HASH = hashlib.sha256(b'packet').hexdigest()
STAMP = '2026-11-12T00:00:00Z'


def valid_report(text=PACKET):
    paths, _ = parse_expected(text.splitlines())
    return dict(version=2, complete=True, blockers=[], verdict='SCOPE_OK',
                expected_files=sorted(paths), gaps=[], notes=[])


def legacy_validate(row, packet_hash, text):
    """Frozen pre-schema validator used as the parity oracle."""
    import re
    from datetime import datetime
    from packet_receipt import measured_base, canonical, digest
    if not isinstance(packet_hash, str) or not re.fullmatch('[0-9a-f]{64}', packet_hash):
        raise ValueError('invalid packet hash')
    if (not isinstance(row, dict) or set(row) != {'version','packet_sha256','base','reviewed_base','issued_at',
                                               'verdict','complete','report','report_sha256','override'} or
        type(row['version']) is not int or row['version'] != 2 or row['packet_sha256'] != packet_hash or
        row['base'] != measured_base(text) or row['verdict'] != 'SCOPE_OK' or row['complete'] is not True):
        raise ValueError('receipt version, packet, base or completeness mismatch')
    datetime.strptime(row['issued_at'], '%Y-%m-%dT%H:%M:%SZ')
    paths, bad = parse_expected(text.splitlines())
    if not paths or bad: raise ValueError('receipt packet scope unavailable')
    if row['override'] is not None:
        proof = row['override']
        if (not isinstance(proof, dict) or set(proof) != {'kind','reason'} or
            proof['kind'] != 'supervisor-acceptance' or not isinstance(proof['reason'], str) or
            len(proof['reason'].strip()) < 20 or row['report'] is not None or row['report_sha256'] is not None or
            row['reviewed_base'] is not None):
            raise ValueError('explicit override provenance missing')
    else:
        report = row['report']
        if (not isinstance(row['reviewed_base'], str) or not re.fullmatch('[0-9a-f]{40}', row['reviewed_base']) or
            not isinstance(report, dict) or set(report) != {'version','complete','blockers','verdict','expected_files','gaps','notes'} or
            type(report['version']) is not int or report['version'] != 2 or report['verdict'] != 'SCOPE_OK' or
            report['complete'] is not True or report['blockers'] != [] or
            report['gaps'] != [] or not isinstance(report['notes'], list) or
            report['expected_files'] != sorted(paths) or row['report_sha256'] != digest(canonical(report))):
            raise ValueError('reviewed report identity, scope or verdict mismatch')
    return row


def outcome(check, row, packet_hash=HASH, text=PACKET):
    try:
        check(row, packet_hash, text)
    except Exception as error:
        return type(error), str(error)
    return None


class ReceiptJsonschemaParity(unittest.TestCase):
    def setUp(self):
        self.report = valid_report()
        self.receipt = json.loads(encode(HASH, PACKET, STAMP, self.report, 'a' * 40))

    def assert_parity(self, row):
        self.assertEqual(outcome(legacy_validate, row), outcome(validate, row))

    def test_valid_receipt_bytes_and_digest_are_unchanged(self):
        expected_report = valid_report()
        raw = encode(HASH, PACKET, STAMP, expected_report, 'a' * 40)
        established = (json.dumps(dict(version=2, packet_sha256=HASH, base=None, reviewed_base='a'*40,
                        issued_at=STAMP, verdict='SCOPE_OK', complete=True, report=expected_report,
                        report_sha256=digest(canonical(expected_report)), override=None), sort_keys=True,
                        separators=(',', ':'), ensure_ascii=True) + '\n').encode()
        self.assertEqual(raw, established)
        self.assertEqual(json.loads(raw)['report_sha256'], digest(canonical(expected_report)))

    def test_receipt_fixture_producer_roundtrips(self):
        with tempfile.TemporaryDirectory() as root:
            packet = Path(root) / 'packet.md'
            state = Path(root) / 'state'
            packet.write_text(PACKET)
            path = write_receipt(state, packet, HASH)
            stored = json.loads(path.read_bytes())
            self.assert_parity(stored)
            self.assertEqual(validate(stored, HASH, PACKET), stored)

    def test_outer_shape_refusals_match_legacy(self):
        row = copy.deepcopy(self.receipt)
        row['unapproved'] = 'extra'
        self.assertEqual(outcome(validate, row),
                         (ValueError, 'receipt version, packet, base or completeness mismatch'))
        self.assert_parity(row)

    def test_non_object_and_missing_outer_fields_refuse(self):
        expected = (ValueError, 'receipt version, packet, base or completeness mismatch')
        for value in (None, [], 0, 's'):
            with self.subTest(row=value):
                self.assertEqual(outcome(validate, value), expected)
                self.assert_parity(value)
        for field in self.receipt:
            row = copy.deepcopy(self.receipt)
            del row[field]
            with self.subTest(missing=field):
                self.assertEqual(outcome(validate, row), expected)
                self.assert_parity(row)

    def test_exact_integer_semantics_are_preserved(self):
        for value in (2.0, True):
            row = copy.deepcopy(self.receipt)
            row['version'] = value
            self.assertEqual(outcome(validate, row),
                             (ValueError, 'receipt version, packet, base or completeness mismatch'))
            self.assert_parity(row)

    def test_override_refusal_matches_legacy(self):
        row = json.loads(encode(HASH, PACKET, STAMP, reason='This is a sufficiently long reason.'))
        row['override']['extra'] = 1
        self.assertEqual(outcome(validate, row), (ValueError, 'explicit override provenance missing'))
        self.assert_parity(row)

    def test_report_shape_refusal_matches_legacy(self):
        for change in ('remove', 'extra'):
            row = copy.deepcopy(self.receipt)
            if change == 'remove':
                del row['report']['notes']
            else:
                row['report']['extra'] = 'x'
                row['report_sha256'] = digest(canonical(row['report']))
            self.assertEqual(outcome(validate, row),
                             (ValueError, 'reviewed report identity, scope or verdict mismatch'))
            self.assert_parity(row)

    def test_each_report_required_field_is_enforced(self):
        expected = (ValueError, 'reviewed report identity, scope or verdict mismatch')
        for field in valid_report():
            row = copy.deepcopy(self.receipt)
            del row['report'][field]
            row['report_sha256'] = digest(canonical(row['report']))
            with self.subTest(missing=field):
                self.assertEqual(outcome(validate, row), expected)
                self.assert_parity(row)

    def test_override_required_fields_refuse(self):
        expected = (ValueError, 'explicit override provenance missing')
        for field in ('kind', 'reason'):
            row = json.loads(encode(HASH, PACKET, STAMP,
                                    reason='This is a sufficiently long reason.'))
            del row['override'][field]
            with self.subTest(missing=field):
                self.assertEqual(outcome(validate, row), expected)
                self.assert_parity(row)

    def test_semantic_binding_remains_outside_schema(self):
        wrong_packet = copy.deepcopy(self.receipt)
        wrong_packet['packet_sha256'] = 'b' * 64
        self.assertEqual(outcome(validate, wrong_packet),
                         (ValueError, 'receipt version, packet, base or completeness mismatch'))
        wrong_digest = copy.deepcopy(self.receipt)
        wrong_digest['report_sha256'] = '0' * 64
        self.assertEqual(outcome(validate, wrong_digest),
                         (ValueError, 'reviewed report identity, scope or verdict mismatch'))
        self.assert_parity(wrong_packet)
        self.assert_parity(wrong_digest)

    def test_each_receipt_field_type_mutation_matches_legacy(self):
        mutations = {
            'version': [None, '2', True, 2.0], 'packet_sha256': [None, [], 0],
            'base': [[], 0, None], 'reviewed_base': [[], 0, None],
            'issued_at': [None, [], 0], 'verdict': [None, [], 0],
            'complete': [None, 0, 'true'], 'report': [[], 0, None],
            'report_sha256': [[], 0, None], 'override': [[], 0, None],
        }
        for field, values in mutations.items():
            for value in values:
                row = copy.deepcopy(self.receipt)
                row[field] = value
                with self.subTest(field=field, value=value):
                    self.assert_parity(row)

    def test_nested_field_mutations_match_legacy(self):
        for field, values in {'kind': [None, [], 0], 'reason': [None, [], 0]}.items():
            override = json.loads(encode(HASH, PACKET, STAMP,
                                         reason='This is a sufficiently long reason.'))
            for value in values:
                row = copy.deepcopy(override)
                row['override'][field] = value
                with self.subTest(field=field, value=value):
                    self.assert_parity(row)
        for field in valid_report():
            for value in (None, [], 0):
                row = copy.deepcopy(self.receipt)
                row['report'][field] = value
                row['report_sha256'] = digest(canonical(row['report']))
                with self.subTest(field=field, value=value):
                    self.assert_parity(row)


if __name__ == '__main__':
    unittest.main()
