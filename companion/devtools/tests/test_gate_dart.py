"""Dart affected-lane contracts; fixtures never modify a repository worktree."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from common import PackageManifest
from gate import add_test_specs, run_spec


class DartSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.mobile = self.repo / "apps/mobile"
        self.write(".fvmrc", '{"flutter":"3.44.1"}')
        self.write("package.json", "{}")
        self.write("apps/api/package.json", "{}")
        self.write("apps/mobile/pubspec.yaml", "name: baloot_mobile\nenvironment:\n  sdk: '>=3.4.0 <4.0.0'\n")
        self.write("apps/mobile/.dart_tool/package_config.json", '{"configVersion":2,"packages":[]}')
        self.manifests = [PackageManifest(self.repo / "package.json", {}),
                          PackageManifest(self.repo / "apps/api/package.json", {})]

    def write(self, name, content="void main() {}\n"):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def select(self, changed, *, full=False):
        return add_test_specs(self.repo, self.manifests, changed, full, Path("/tools/heavy.sh"))

    def dart_specs(self, specs):
        self.assertFalse([spec.unavailable for spec in specs if spec.unavailable])
        return [spec for spec in specs if spec.label.startswith("affected Dart")]

    def assert_refusal(self, specs, detail):
        unavailable = [spec for spec in specs if spec.unavailable]
        self.assertEqual(len(unavailable), 1, specs)
        self.assertIn(detail, unavailable[0].unavailable)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(run_spec(unavailable[0], self.repo).exit_code, 127)

    def test_changed_nested_dart_test_runs_analyze_and_exact_test(self):
        name = "apps/mobile/test/game/ui/scene_test.dart"
        self.write(name)
        specs = self.dart_specs(self.select([name]))
        self.assertEqual(len(specs), 2)
        self.assertEqual(specs[0].argv[1:], ["analyze", "--no-pub", "test/game/ui/scene_test.dart"])
        self.assertEqual(specs[1].argv[1:], ["test", "--no-pub", "test/game/ui/scene_test.dart"])
        self.assertTrue(all(spec.cwd == self.mobile for spec in specs))
        self.assertTrue(all(Path(spec.argv[0]).is_absolute() for spec in specs))

    def test_lib_selects_mirror_and_real_package_relative_conditional_imports(self):
        source = "apps/mobile/lib/game/ui/scene.dart"
        self.write(source)
        mirror = "test/game/ui/scene_test.dart"
        self.write("apps/mobile/" + mirror)
        self.write("apps/mobile/test/other/package_test.dart", "import 'package:baloot_mobile/game/ui/scene.dart';\n")
        self.write("apps/mobile/test/other/relative_test.dart", "import '../../lib/game/ui/scene.dart';\n")
        self.write("apps/mobile/test/other/conditional_test.dart", "import 'fallback.dart' if (dart.library.io) 'package:baloot_mobile/game/ui/scene.dart';\n")
        self.write("apps/mobile/test/other/escaped_test.dart", r"import 'package:baloot_mobile/game/ui/sc\u0065ne.dart';" + "\n")
        self.write("apps/mobile/test/other/comment_test.dart", "// import 'package:baloot_mobile/game/ui/scene.dart';\nconst note = \"import 'package:baloot_mobile/game/ui/scene.dart';\";\n")
        self.write("apps/mobile/test/other/sibling_test.dart", "import 'package:baloot_mobile/game/ui/scene_extra.dart';\n")
        specs = self.dart_specs(self.select([source]))
        self.assertEqual(len(specs), 2)
        self.assertEqual(specs[0].argv[3:], ["lib/game/ui/scene.dart"])
        self.assertEqual(set(specs[1].argv[3:]), {mirror, "test/other/package_test.dart",
                         "test/other/relative_test.dart", "test/other/conditional_test.dart",
                         "test/other/escaped_test.dart"})

    def test_no_selected_dart_test_keeps_real_exit_127(self):
        source = "apps/mobile/lib/game/uncovered.dart"
        self.write(source)
        self.assert_refusal(self.select([source]), "no affected Dart tests")

    def test_uncovered_source_cannot_borrow_an_unrelated_changed_test(self):
        source = "apps/mobile/lib/game/uncovered.dart"
        test = "apps/mobile/test/unrelated_test.dart"
        self.write(source)
        self.write(test)
        self.assert_refusal(self.select([source, test]), "no affected Dart tests")

    def test_two_sources_each_need_test_coverage(self):
        self.write("apps/mobile/lib/covered.dart")
        self.write("apps/mobile/test/covered_test.dart")
        self.write("apps/mobile/lib/uncovered.dart")
        self.assert_refusal(self.select(["apps/mobile/lib/covered.dart", "apps/mobile/lib/uncovered.dart"]),
                            "no affected Dart tests")

    def test_comment_or_string_is_not_import_coverage(self):
        self.write("apps/mobile/lib/scene.dart")
        self.write("apps/mobile/test/other_test.dart", "// import '../lib/scene.dart';\nconst text = \"import '../lib/scene.dart';\";\n")
        self.assert_refusal(self.select(["apps/mobile/lib/scene.dart"]), "no affected Dart tests")

    def test_mixed_typescript_and_dart_union_preserves_vitest_argv(self):
        test = "apps/mobile/test/scene_test.dart"
        self.write(test)
        self.write("apps/api/src/example.ts", "export const value = 1;\n")
        before = self.select(["apps/api/src/example.ts"])
        after = self.select(["apps/api/src/example.ts", test])
        self.assertEqual([(s.argv, s.cwd, s.env, s.unavailable) for s in before],
                         [(s.argv, s.cwd, s.env, s.unavailable) for s in after if not s.label.startswith("affected Dart")])
        self.assertEqual(len(self.dart_specs(after)), 2)

    def test_uncovered_dart_still_blocks_when_typescript_has_tests(self):
        self.write("apps/mobile/lib/uncovered.dart")
        self.write("apps/api/src/example.ts", "export const value = 1;\n")
        self.assert_refusal(self.select(["apps/api/src/example.ts", "apps/mobile/lib/uncovered.dart"]),
                            "no affected Dart tests")

    def test_missing_sdk_stops_instead_of_using_path_flutter(self):
        test = "apps/mobile/test/scene_test.dart"
        self.write(test)
        with patch.dict(os.environ, {"FLUTTER_ROOT": str(self.repo / "missing-sdk")}):
            self.assert_refusal(self.select([test]), "SDK")

    def test_wrong_sdk_version_stops_before_analyze_or_test(self):
        test = "apps/mobile/test/scene_test.dart"
        self.write(test)
        sdk = self.repo / "wrong-sdk"
        machine = json.dumps({"frameworkVersion": "3.43.0", "dartSdkVersion": "3.12.1"})
        flutter = self.write("wrong-sdk/bin/flutter", "#!/bin/sh\nprintf '%s\\n' '" + machine + "'\n")
        flutter.chmod(0o755)
        with patch.dict(os.environ, {"FLUTTER_ROOT": str(sdk)}):
            self.assert_refusal(self.select([test]), "3.43.0")

    def test_incompatible_dart_constraint_fails_closed(self):
        test = "apps/mobile/test/scene_test.dart"
        self.write(test)
        self.write("apps/mobile/pubspec.yaml", "name: baloot_mobile\nenvironment:\n  sdk: '>=99.0.0 <100.0.0'\n")
        self.assert_refusal(self.select([test]), "Dart")

    def test_missing_package_resolution_fails_closed(self):
        test = "apps/mobile/test/scene_test.dart"
        self.write(test)
        (self.mobile / ".dart_tool/package_config.json").unlink()
        self.assert_refusal(self.select([test]), "package_config.json")

    def test_missing_changed_file_or_deleted_test_fails_closed(self):
        for name in ["apps/mobile/lib/missing.dart", "apps/mobile/test/deleted_test.dart"]:
            with self.subTest(name=name):
                self.assert_refusal(self.select([name]), "missing")

    def test_unsupported_or_escaping_dart_inputs_fail_closed(self):
        for name in ["apps/mobile/tool/helper.dart", "apps/mobile/test/helper.dart",
                     "apps/other/lib/scene.dart", "../escape.dart", "/absolute.dart"]:
            with self.subTest(name=name):
                self.assert_refusal(self.select([name]), "Dart")

    def test_symlink_test_outside_mobile_is_never_coverage(self):
        source = "apps/mobile/lib/scene.dart"
        self.write(source)
        outside = self.write("outside_test.dart")
        mirror = self.mobile / "test/scene_test.dart"
        mirror.parent.mkdir(parents=True)
        mirror.symlink_to(outside)
        self.assert_refusal(self.select([source]), "outside")

    def test_malformed_test_cannot_manufacture_import_coverage(self):
        self.write("apps/mobile/lib/scene.dart")
        self.write("apps/mobile/test/scene_test.dart", "import 'unterminated\n")
        self.assert_refusal(self.select(["apps/mobile/lib/scene.dart"]), "Dart")

    def test_no_dart_diff_does_not_inspect_sdk(self):
        with patch.dict(os.environ, {"FLUTTER_ROOT": str(self.repo / "missing-sdk")}):
            self.assert_refusal(self.select(["docs/note.md"]), "no affected test inputs")

    def test_full_mode_cannot_bypass_the_dart_lane(self):
        test = "apps/mobile/test/scene_test.dart"
        self.write(test)
        self.manifests[0].scripts["test"] = "node --test"
        specs = self.select([test], full=True)
        self.assertEqual(len(self.dart_specs(specs)), 2)
        self.assertEqual(len([spec for spec in specs if spec.label.startswith("full suite:")]), 1)


if __name__ == "__main__":
    unittest.main()
