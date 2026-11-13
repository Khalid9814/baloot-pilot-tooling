"""Regression coverage for affected-test lane docs-only classification."""

import tempfile
import unittest
from pathlib import Path

from gate import CommandSpec, add_test_specs, render_summary, run_spec
from gate_test_inputs import docs_only_changed_paths, is_documentation_path


class DocsOnlyAffectedTests(unittest.TestCase):
    def test_markdown_only_changes_are_not_applicable(self):
        changed = ["README.md", "docs/guide/rules.md"]
        self.assertTrue(docs_only_changed_paths(changed))
        spec = CommandSpec(
            label="affected tests",
            display="NOT_APPLICABLE: docs-only; no test inputs by construction",
            not_applicable="docs-only change; every changed path is documentation",
        )
        result = run_spec(spec, Path("."))
        self.assertEqual(result.exit_code, 0)
        self.assertIn("NOT_APPLICABLE", render_summary("a" * 40, [result], None, Path("gate.md")))

    def test_classifier_exclusions_match_repository_ci(self):
        for path in ("AGENTS.md", "CLAUDE.md", ".codex/policy.md", ".github/ci.md",
                     "docs/agents/policy.md", "docs/rules/rules-v1.4.md"):
            with self.subTest(path=path):
                self.assertFalse(is_documentation_path(path))

    def test_markdown_plus_non_documentation_path_remains_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            specs = add_test_specs(
                Path(temp), [], ["docs/guide.md", "scripts/tool.py"], False,
                Path("/tools/heavy.sh"),
            )
        self.assertTrue(specs)
        self.assertTrue(any(spec.unavailable for spec in specs))
        self.assertTrue(any("no affected test inputs" in (spec.unavailable or "") for spec in specs))


if __name__ == "__main__":
    unittest.main()
