import json
import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / "sup"
sys.path.insert(0, str(SUP))

from engine.module_roles import RoleError, classify, frozen_paths, load_roles


class ModuleInventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.roles = load_roles(
            (ROOT / "sup/engine/modules.json").read_text(encoding="utf-8")
        )
        cls.frozen = frozen_paths(
            (ROOT / cls.roles["frozen_inventory"]).read_text(encoding="utf-8")
        )
        cls.rules = cls.roles["rules"]

    def test_every_tracked_path_is_classified(self):
        tracked = subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True
        ).stdout.decode("utf-8").split("\0")
        untracked = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard", "-z"],
            cwd=ROOT,
            check=True,
            capture_output=True,
        ).stdout.decode("utf-8").split("\0")
        for path in sorted(set(tracked + untracked) - {""}):
            with self.subTest(path=path):
                self.assertIn(classify(path, self.rules, self.frozen), ("engine", "project", "vendor", "frozen"))

    def test_inventory_and_debt_paths_are_frozen(self):
        inventory = self.frozen
        debt = json.loads(
            (ROOT / "sup/checks/other-text-debt.json").read_text(encoding="utf-8")
        )
        expected = {row["path"] for row in debt["exceptions"]}
        expected.update(("sup/enforce-0b-manifest.json", "sup/enforce-0c-manifest.json"))
        self.assertTrue(expected.issubset(self.rules))
        for path in inventory | expected:
            with self.subTest(path=path):
                self.assertEqual(classify(path, self.rules, inventory), "frozen")

    def test_sealed_vendor_members_are_vendor(self):
        manifest = json.loads(
            (ROOT / "companion/manifest.json").read_text(encoding="utf-8")
        )
        for member in manifest["files"]:
            path = "companion/" + member
            expected = "frozen" if path in self.frozen else "vendor"
            with self.subTest(path=path):
                self.assertEqual(classify(path, self.rules, self.frozen), expected)

    def test_no_stale_rule(self):
        tracked = subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True
        ).stdout.decode("utf-8").split("\0")
        paths = set(tracked)
        for rule in self.rules:
            matches = (
                any(path.startswith(rule) for path in paths)
                if rule.endswith("/")
                else rule in paths
            )
            with self.subTest(rule=rule):
                self.assertTrue(matches, f"stale module role rule: {rule}")

    def test_unclassified_path_refused(self):
        with self.assertRaisesRegex(RoleError, "^unclassified path: new_top.py$"):
            classify("new_top.py", {}, set())

    def test_longest_directory_wins(self):
        rules = {"sup/": "project", "sup/engine/": "engine"}
        self.assertEqual(classify("sup/engine/a.py", rules, set()), "engine")

    def test_directory_rule_needs_component_boundary(self):
        with self.assertRaisesRegex(RoleError, "^unclassified path: sup/engineering.py$"):
            classify("sup/engineering.py", {"sup/engine/": "engine"}, set())

    def test_frozen_inventory_beats_rows(self):
        self.assertEqual(classify("x.py", {"x.py": "engine"}, {"x.py"}), "frozen")

    def test_exact_row_beats_directory(self):
        self.assertEqual(classify("sup/a.md", {"sup/": "engine", "sup/a.md": "project"}, set()), "project")

    def test_malformed_documents_refused(self):
        documents = (
            ("{}", "malformed module roles"),
            (self._document(version=2), "malformed module roles"),
            (self._document(frozen_inventory="/bad"), "malformed module roles"),
            (
                self._document(rules=[{"path": "a/", "role": "engine", "extra": 1}]),
                "malformed module role rule",
            ),
            (
                self._document(rules=[{"path": "a/", "role": "oneoff"}]),
                "unknown role: oneoff",
            ),
            (
                self._document(
                    rules=[
                        {"path": "a/", "role": "engine"},
                        {"path": "a/", "role": "project"},
                    ]
                ),
                "duplicate rule path: a/",
            ),
            (self._document(version=True), "malformed module roles"),
        )
        for text, message in documents:
            with self.subTest(message=message):
                with self.assertRaisesRegex(RoleError, "^" + message + "$"):
                    load_roles(text)
        with self.assertRaisesRegex(RoleError, "^malformed module roles$"):
            load_roles("[" * 20000 + "]" * 20000)

    @staticmethod
    def _document(**updates):
        document = {
            "version": 1,
            "frozen_inventory": "sup/tests/runtime-entry-inventory.json",
            "rules": [],
        }
        document.update(updates)
        return json.dumps(document)

    def test_unsafe_rule_paths_refused(self):
        for path in ("", ".", "..", "a/./b", "a/../b", "/abs", "a//b", None, 4):
            text = json.dumps(
                {
                    "version": 1,
                    "frozen_inventory": "sup/tests/runtime-entry-inventory.json",
                    "rules": [{"path": path, "role": "engine"}],
                }
            )
            with self.subTest(path=path):
                with self.assertRaisesRegex(RoleError, "^unsafe rule path:"):
                    load_roles(text)

    def test_frozen_inventory_shape_refused(self):
        malformed = ("{}", "null", "[{}]", '[{"path":4}]', '[{"path":""}]')
        for text in malformed:
            with self.subTest(text=text):
                with self.assertRaisesRegex(RoleError, "^malformed frozen inventory$"):
                    frozen_paths(text)
        with self.assertRaisesRegex(RoleError, "^malformed frozen inventory$"):
            frozen_paths("[" * 20000 + "]" * 20000)


if __name__ == "__main__":
    unittest.main()
