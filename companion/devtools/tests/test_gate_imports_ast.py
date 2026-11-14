"""AST-based module reference discovery for the machine gate."""

import os
import tempfile
import unittest
from pathlib import Path

from gate_test_inputs import (
    IMPORT_DEPENDENCY_CACHE,
    IMPORT_SCAN_FAILED,
    affected_node_tests,
    imported_paths,
)
from common import PackageManifest
from gate import add_test_specs


class ImportAstTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.write("package.json", "{}")
        module = os.environ.get("GATE_TYPESCRIPT_MODULE")
        if module:
            compiler = Path(module)
        else:
            worktree = Path(os.environ.get(
                "GATE_TEST_WORKTREE", Path(__file__).resolve().parents[3] / "baloot-platform"
            ))
            compiler = worktree / "node_modules/typescript"
        self.assertTrue(compiler.is_dir(), f"repository TypeScript is required: {compiler}")
        (self.repo / "node_modules").mkdir()
        (self.repo / "node_modules/typescript").symlink_to(compiler, target_is_directory=True)

    def tearDown(self):
        for path in list(IMPORT_DEPENDENCY_CACHE):
            if path.is_relative_to(self.repo):
                IMPORT_DEPENDENCY_CACHE.pop(path, None)

    def write(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def refs(self, source):
        entry = self.write("src/entry.ts", source)
        return imported_paths(self.repo, entry)

    def test_multiline_import_and_type_only_import(self):
        self.write("src/multi.ts", "export const value = 1;\n")
        self.write("src/types.ts", "export interface Shape { value: number }\n")
        paths = self.refs(
            "import {\n  value,\n} from './multi';\n"
            "import type { Shape } from './types';\n"
            "export const result: Shape = { value };\n"
        )
        self.assertIn((self.repo / "src/multi.ts").resolve(), paths)
        self.assertIn((self.repo / "src/types.ts").resolve(), paths)
        self.assertNotIn(IMPORT_SCAN_FAILED, paths)

    def test_comments_containing_import_are_not_module_references(self):
        self.write("src/not-imported.ts", "export const value = 1;\n")
        paths = self.refs("// import './not-imported';\n/* import('./not-imported') */\nexport {};\n")
        self.assertNotIn((self.repo / "src/not-imported.ts").resolve(), paths)

    def test_incidental_path_string_is_not_a_module_dependency(self):
        self.write("scripts/changed.mjs", "export const value = 1;\n")
        paths = self.refs(
            "import test from 'node:test';\n"
            "test('documents a fixture', () => {\n"
            "  const documentation = 'scripts/changed.mjs';\n"
            "  void documentation;\n"
            "});\n"
        )
        self.assertNotIn((self.repo / "scripts/changed.mjs").resolve(), paths)

    def test_reexports_and_literal_dynamic_import_are_discovered(self):
        self.write("src/reexport.ts", "export const value = 1;\n")
        self.write("src/dynamic.ts", "export const value = 2;\n")
        paths = self.refs("export { value } from './reexport';\nvoid import('./dynamic');\n")
        self.assertIn((self.repo / "src/reexport.ts").resolve(), paths)
        self.assertIn((self.repo / "src/dynamic.ts").resolve(), paths)

    def test_unrelated_template_import_does_not_select_full_node_group(self):
        entry = self.write("src/entry.test.ts", "import test from 'node:test';\nvoid import(`./dynamic.ts`);\n")
        other = self.write("src/other.test.ts", "import test from 'node:test';\ntest('other', () => {});\n")
        paths = imported_paths(self.repo, entry)
        self.assertIn(IMPORT_SCAN_FAILED, paths)
        self.assertEqual(affected_node_tests(self.repo, ["src/dynamic.ts"], set()), set())
        self.assertTrue(entry.is_file())
        self.assertTrue(other.is_file())

    def test_unparseable_source_fails_closed(self):
        paths = self.refs("import { from './broken';\n")
        self.assertIn(IMPORT_SCAN_FAILED, paths)

    def test_unrelated_nonliteral_import_does_not_widen_vitest_selection(self):
        root_manifest = self.write("package.json", "{}")
        api_manifest_path = self.write("apps/api/package.json", "{}")
        self.write("apps/api/src/changed.ts", "export const value = 1;\n")
        first = self.write(
            "apps/api/src/first.test.ts",
            "import { test } from 'vitest';\nvoid import(`./changed.ts`);\ntest('one', () => {});\n",
        )
        second = self.write(
            "apps/api/src/second.test.ts",
            "import { test } from 'vitest';\nvoid import(`./unrelated-${Date.now()}.ts`);\ntest('two', () => {});\n",
        )
        smoke = self.write(
            "apps/api/src/game/runtime-recovery-007g-multi-instance.smoke.spec.ts",
            "import { test } from 'vitest';\ntest('smoke', () => {});\n",
        )
        specs = add_test_specs(
            self.repo,
            [PackageManifest(root_manifest, {}), PackageManifest(api_manifest_path, {})],
            ["apps/api/src/changed.ts"], False, Path("/tools/heavy.sh"),
        )
        vitest = next(spec for spec in specs if spec.label.startswith("affected Vitest"))
        related_inputs = vitest.argv[vitest.argv.index("related") + 1 :]
        related_inputs = related_inputs[: related_inputs.index("--exclude")]
        self.assertEqual(related_inputs, ["src/changed.ts"])
        self.assertFalse(any(spec.label == "007G multi-instance smoke" for spec in specs))
        self.assertEqual(first.resolve().relative_to(self.repo), Path("apps/api/src/first.test.ts"))
        self.assertEqual(second.resolve().relative_to(self.repo), Path("apps/api/src/second.test.ts"))
        self.assertTrue(smoke.is_file())

    def test_unrelated_node_import_scan_failure_does_not_select_every_node_test(self):
        changed = self.write("scripts/affected.mjs", "export const value = 1;\n")
        direct = self.write(
            "scripts/affected.test.mjs",
            "import test from 'node:test';\nimport './affected.mjs';\ntest('affected', () => {});\n",
        )
        unrelated = self.write(
            "scripts/unrelated.test.mjs",
            "import test from 'node:test';\nvoid import(`./unknown-${Date.now()}.mjs`);\ntest('unrelated', () => {});\n",
        )
        selected = affected_node_tests(
            self.repo,
            [changed.relative_to(self.repo).as_posix()],
            set(),
        )
        self.assertEqual(selected, {direct.resolve()})
        self.assertNotIn(unrelated.resolve(), selected)


if __name__ == "__main__":
    unittest.main()
