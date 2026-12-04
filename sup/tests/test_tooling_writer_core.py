"""Always-rendered writer core rules and pilot wiring."""
import hashlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / 'sup/engine/prompts/core-rules.md'
SCRIPT = ROOT / 'sup/engine/tooling-pilot.sh'
APPEND = (
    'cat "$ENGINE/sup/engine/prompts/core-rules.md" 2>/dev/null >> "$RUN/prompt.md" '
    '|| task_fail "core rules failed to load" 2'
)
sys.path.insert(0, str(ROOT))
from sup.tests import test_tooling_pilot as shared


class WriterCore(unittest.TestCase):
    def test_core_rules_digest_is_pinned(self):
        self.assertEqual(
            hashlib.sha256(CORE.read_bytes()).hexdigest(),
            '2cd7068c6ee5e515af510c851d3c11a5464e55985ba054c6cc9f7e8bee98162a',
        )

    def test_core_rules_fit_45_lines(self):
        self.assertLessEqual(len(CORE.read_bytes().splitlines()), 45)

    def test_create_prompt_is_old_prompt_plus_core(self):
        pilot = shared.ToolingPilot('runTest')
        self.addCleanup(pilot.doCleanups)
        self.addCleanup(pilot.tearDown)
        pilot.setUp()
        result = pilot.run_slot(TEST_ISSUE='7', TEST_ISSUE_BODY='## Allowed files\n- `a.txt`\n',
                                TEST_ACTION='allowed')
        self.assertEqual(result.returncode, 0, result.stderr)
        prompt = next(pilot.tmp.glob('home/runs/*/prompt.md')).read_bytes()
        self.assertTrue(prompt.endswith(CORE.read_bytes()))

    def test_repair_prompt_is_old_prompt_plus_core(self):
        from sup.tests.test_tooling_needsfix_repair import NeedsFixRepair
        repair = NeedsFixRepair('runTest')
        self.addCleanup(repair.doCleanups)
        self.addCleanup(repair.tearDown)
        repair.setUp()
        result = repair.run_repair()
        self.assertEqual(result.returncode, 0, result.stderr)
        prompt = repair.prompts.read_bytes()
        self.assertIn(CORE.read_bytes(), prompt)

    def test_pilot_wires_core_append_after_writer_render(self):
        source = SCRIPT.read_text()
        load = '. "$ENGINE/sup/engine/prompts/writer.sh" || { echo "writer prompt failed to load" >&2; exit 2; }'
        render = 'render_writer_prompt "$(cat "$RUN/admission-prompt.txt")" > "$RUN/prompt.md"'
        self.assertEqual(source.count(load), 1)
        self.assertEqual(source.count(render), 1)
        self.assertEqual(source.count(APPEND), 1)
        self.assertLess(source.index(render), source.index(APPEND))
        self.assertLess(source.index(APPEND), source.index('"$RUN/agent.sid"'))

    def test_missing_core_refuses_before_writer_invocation(self):
        source = SCRIPT.read_text()
        self.assertIn('|| task_fail "core rules failed to load" 2', source)
        self.assertLess(source.index(APPEND), source.index('"$RUN/agent.sid"'))
        self.assertIn('needs-fix repair refused for PR #${REPAIR_PR:-unknown}: $message',
                      (ROOT / 'sup/engine/needsfix.sh').read_text())


if __name__ == '__main__':
    unittest.main()
