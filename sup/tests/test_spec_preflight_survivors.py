"""Regression tests for surviving spec preflight branches."""
from unittest.mock import patch

from sup.engine import spec_preflight
from sup.tests.support.spec_preflight import SpecPreflightFixture


class SpecPreflightSurvivorTests(SpecPreflightFixture):
    def test_capitalized_none_admission_row_is_ignored(self):
        text = self.valid_spec().replace('none | no generic logic is added',
                                         'None | ignored | ignored | ignored')
        with patch.object(spec_preflight.library_gate, 'derive_plan_rows', return_value=[]):
            self.assertEqual([], self.check_text(text))

    def test_nested_sealed_bullet_does_not_declare_file(self):
        second = 'sup/tests/other.py'
        (self.root / second).write_text('class Other: pass\n', encoding='utf-8')
        self.ref = self.commit('add second test fixture')
        self.add_seal('sup/tests/test_existing.py')
        self.add_seal(second, 'sup/checks/other-extraction.json')
        text = self.spec_for_paths(['sup/tests/test_existing.py', second])
        text = text.replace('| `sup/tests/test_existing.py` | 1 | 0 |',
                            '| `sup/tests/test_existing.py` | 3 | 0 |')
        text = text.replace('## Allowed files',
                            '## Sealed files\n\n- `sup/tests/test_existing.py`\n'
                            '  - `sup/tests/other.py`\n\n## Allowed files')
        self.assertEqual(['sealed file not declared: ' + second], self.check_text(text))
