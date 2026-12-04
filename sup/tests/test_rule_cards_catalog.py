"""Contract tests for the passive versioned rule-card catalog."""

import hashlib
import json
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sup"))
from decision_inventory import _reject_json_constant, _unique_json_object


CATALOG_PATH = ROOT / "sup/engine/rule_cards/catalog.json"
CORE_PATH = ROOT / "sup/engine/prompts/core-rules.md"
CATALOG_SHA256 = "fc13862af3d5c9cd1ae3ef43c0cd9707c0655f2f48581c4df243bfbaef69e7e4"
CORE_SHA256 = "4d5293b5d8c17a4e5ea7b2465f5c93e210bb2ce3098f91ab15279e6843459e66"
IDS = """R1 R2 R3 W4 D8 V1 V2 V3 V4 V5 V6 V7 W1 W2 W3 W5 W6 W7 W8 A1 D4
D9 E1 D5 K1 T1 T2 T3 T4 T5 T6 T8 Z2 B2 D1 D2 D3 D6 D7 D10 D11 L1 L2
L3 L4 B1 P1 P7 G1 C16""".split()
OBLIGATIONS = [
    ("CORE-01", 3, 4), ("CORE-02", 5, 6), ("CORE-03", 7, 8),
    ("CORE-04", 9, 10), ("CORE-05", 11, 12), ("CORE-06", 13, 14),
    ("CORE-07", 15, 16), ("CORE-08", 17, 18), ("CORE-09", 19, 20),
    ("CORE-10", 21, 22), ("CORE-11", 23, 24), ("CORE-12", 25, 26),
    ("CORE-13", 27, 27), ("CORE-14", 28, 29), ("CORE-15", 30, 31),
    ("CORE-16", 32, 33),
]
C16 = {
    "id": "C16",
    "condition": "move_or_rename_requested_or_can_arise_in_scope",
    "delivery": "mandatory_when_condition_holds",
    "actions": [
        "whole_tree_search_for_old_paths_modules_symbols_and_references",
        "correct_stale_references",
        "record_old_reference_search_evidence",
    ],
    "phases": ["plan", "write", "test", "final"],
}


def load_catalog(raw=None):
    data = CATALOG_PATH.read_bytes() if raw is None else raw
    decoded = data.decode("utf-8", errors="strict")
    return json.loads(
        decoded,
        object_pairs_hook=_unique_json_object,
        parse_constant=_reject_json_constant,
    )


class RuleCardCatalog(unittest.TestCase):
    def test_catalog_bytes_and_digest_are_pinned(self):
        raw = CATALOG_PATH.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), CATALOG_SHA256)
        self.assertEqual(len(raw), 5554)
        self.assertEqual(raw.count(b"\n"), 308)

    def test_catalog_contains_all_50_entries(self):
        self.assertEqual(len(load_catalog()["id_inventory"]), 50)

    def test_id_inventory_matches_independent_draft_manifest(self):
        self.assertEqual([item["id"] for item in load_catalog()["id_inventory"]], IDS)

    def test_payload_references_are_unique_and_stable(self):
        refs = [item["payload_ref"] for item in load_catalog()["id_inventory"]]
        self.assertEqual(refs, [f"cards.json#{item}" for item in IDS])
        self.assertEqual(len(set(refs)), 50)

    def test_core_bytes_and_digest_are_pinned(self):
        raw = CORE_PATH.read_bytes()
        catalog = load_catalog()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), CORE_SHA256)
        self.assertEqual(len(raw.decode("utf-8", errors="strict").splitlines()), 33)
        self.assertEqual(catalog["core"]["sha256"], CORE_SHA256)
        self.assertEqual(catalog["core"]["path"], "sup/engine/prompts/core-rules.md")

    def test_crosswalk_matches_independent_core_inventory(self):
        crosswalk = load_catalog()["core"]["obligation_crosswalk"]
        actual = [(row["id"], row["line_start"], row["line_end"]) for row in crosswalk]
        self.assertEqual(actual, OBLIGATIONS)
        self.assertEqual((crosswalk[0]["line_start"], crosswalk[-1]["line_end"]), (3, 33))

    def test_c16_is_mandatory_for_requested_or_implicit_move(self):
        self.assertEqual(load_catalog()["c16_contract"], C16)

    def test_schema_is_closed_and_catalog_is_passive(self):
        catalog = load_catalog()
        self.assertEqual(set(catalog), {"schema_version", "id_inventory", "core", "c16_contract"})
        self.assertEqual(catalog["schema_version"], 1)
        self.assertEqual(catalog["core"]["placement"], "always_rendered_outside_selection")
        self.assertEqual(set(catalog["core"]), {"path", "sha256", "placement", "obligation_crosswalk"})
        for item in catalog["id_inventory"]:
            self.assertEqual(set(item), {"id", "payload_ref"})
        for row in catalog["core"]["obligation_crosswalk"]:
            self.assertEqual(set(row), {"id", "line_start", "line_end"})
        self.assertEqual(set(catalog["c16_contract"]), set(C16))

    def test_json_loader_rejects_invalid_utf8_duplicate_keys_and_constants(self):
        for raw in (b"\xff", b"\xff\xfe{}\x00\x00"):
            with self.assertRaises(UnicodeDecodeError):
                load_catalog(raw)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            load_catalog(b'{"a": 1, "a": 2}')
        with self.assertRaisesRegex(ValueError, "constant"):
            load_catalog(b'{"a": NaN}')


if __name__ == "__main__":
    unittest.main()
