import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from sup.decision_inventory import _reject_json_constant, _unique_json_object


IDS = [
    "R1", "R2", "R3", "W4", "D8", "V1", "V2", "V3", "V4", "V5",
    "V6", "V7", "W1", "W2", "W3", "W5", "W6", "W7", "W8", "A1",
    "D4", "D9", "E1", "D5", "K1", "T1", "T2", "T3", "T4", "T5",
    "T6", "T8", "Z2", "B2", "D1", "D2", "D3", "D6", "D7", "D10",
    "D11", "L1", "L2", "L3", "L4", "B1", "P1", "P7", "G1", "C16",
]


def strict_load(data):
    text = data.decode("utf-8", errors="strict")
    try:
        value = json.loads(
            text,
            object_pairs_hook=_unique_json_object,
            parse_constant=_reject_json_constant,
        )
    except RecursionError as exc:
        raise ValueError("payload JSON nesting limit exceeded") from exc
    if not isinstance(value, dict):
        raise ValueError("payload root must be an object")
    return value


class RuleCardPayloads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload_bytes = (ROOT / "sup/engine/rule_cards/cards.json").read_bytes()
        cls.payload = strict_load(cls.payload_bytes)
        cls.catalog = strict_load((ROOT / "sup/engine/rule_cards/catalog.json").read_bytes())

    def test_payload_bytes_and_digest_are_pinned(self):
        self.assertEqual(len(self.payload_bytes), 27899)
        self.assertEqual(self.payload_bytes.count(b"\n"), 321)
        self.assertEqual(
            hashlib.sha256(self.payload_bytes).hexdigest(),
            "5643fc6b0435338e693914e712d59b95ab3a452d03951087554f63c5311d5705",
        )

    def test_payload_ids_match_catalog_references(self):
        ids = [card["id"] for card in self.payload["cards"]]
        refs = [row["payload_ref"] for row in self.catalog["id_inventory"]]
        self.assertEqual(ids, IDS)
        self.assertEqual(refs, [f"cards.json#{card_id}" for card_id in IDS])
        self.assertEqual(len(ids), len(set(ids)))

    def test_payload_schema_is_closed(self):
        self.assertEqual(set(self.payload), {"schema_version", "cards"})
        self.assertEqual(self.payload["schema_version"], 1)
        self.assertIs(type(self.payload["schema_version"]), int)
        self.assertIsInstance(self.payload["cards"], list)
        for card in self.payload["cards"]:
            with self.subTest(card=card.get("id")):
                self.assertEqual(set(card), {"id", "lines"})
                self.assertIsInstance(card["lines"], list)

    def test_payload_card_lines_are_complete(self):
        for card in self.payload["cards"]:
            with self.subTest(card=card["id"]):
                lines = card["lines"]
                self.assertTrue(all(isinstance(line, str) for line in lines))
                self.assertTrue(lines[0].startswith(card["id"] + " | WHEN "))
                self.assertTrue(any(line.startswith(("DO ", "FINAL ")) for line in lines[1:]))
                self.assertTrue(any(line.startswith(("PROVE ", "FINAL ")) for line in lines[1:]))

    def test_c16_payload_matches_mandatory_contract(self):
        matches = [card for card in self.payload["cards"] if card["id"] == "C16"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["lines"], [
            "C16 | WHEN a move or rename is requested or can arise in scope",
            "DO search the whole tree for old paths, modules, symbols, and references, then correct stale references",
            "PROVE record old-reference-search evidence",
        ])

    def test_json_loader_rejects_invalid_utf8_duplicates_constants_and_utf16(self):
        valid = json.dumps({"value": "PLACEHOLDER"}).encode("utf-8")
        self.assertEqual(strict_load(valid), {"value": "PLACEHOLDER"})
        with self.assertRaises(UnicodeDecodeError):
            strict_load(valid.replace(b"PLACEHOLDER", b"\xff"))
        with self.assertRaises(UnicodeDecodeError):
            strict_load('{"value": 1}'.encode("utf-16"))
        with self.assertRaisesRegex(ValueError, "^duplicate JSON key$"):
            strict_load(b'{"x": 1, "x": 2}')
        with self.assertRaisesRegex(ValueError, "^invalid JSON constant: NaN$"):
            strict_load(b'{"x": NaN}')

    def test_json_loader_rejects_non_object_roots_and_deep_nesting(self):
        for data in (b"[1]", b"null"):
            with self.subTest(data=data):
                with self.assertRaisesRegex(ValueError, "^payload root must be an object$"):
                    strict_load(data)
        with self.assertRaisesRegex(ValueError, "^payload JSON nesting limit exceeded$"):
            strict_load((b"[" * 100000) + (b"]" * 100000))


if __name__ == "__main__":
    unittest.main()
