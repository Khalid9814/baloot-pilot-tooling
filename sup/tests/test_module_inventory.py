import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / "sup"
sys.path.insert(0, str(SUP))

from code_generation import RUNTIME_DIRS, RUNTIME_FILES, pilot_runtime_member
from engine.module_roles import RoleError, classify, frozen_paths, load_roles


def _repository_paths(root=ROOT):
    paths = []
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if ".git" in relative.parts:
            continue
        member = relative.as_posix()
        if (path.is_file() or path.is_symlink()) and not pilot_runtime_member(member):
            paths.append(member)
    return sorted(paths)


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

    def test_every_repository_path_is_classified(self):
        for path in _repository_paths():
            with self.subTest(path=path):
                self.assertIn(
                    classify(path, self.rules, self.frozen),
                    ("engine", "project", "vendor", "frozen"),
                )

    def test_repository_paths_use_git_free_tree(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "sup").mkdir()
            (root / "sup/source.py").write_text("source\n", encoding="utf-8")
            self.assertEqual(_repository_paths(root), ["sup/source.py"])

    def test_repository_paths_exclude_runtime_members(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "sup").mkdir()
            (root / "sup/source.py").write_text("source\n", encoding="utf-8")
            runtime_files = (*RUNTIME_FILES, "sup/worker.rlock", "sup/worker.mutex", "sup/worker.tmp")
            for member in runtime_files:
                path = root / member
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            for directory in RUNTIME_DIRS:
                path = root / directory / "nested/state.json"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            self.assertEqual(_repository_paths(root), ["sup/source.py"])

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
        paths = set(_repository_paths())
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
