"""Always-rendered writer core rules and pilot wiring."""
import hashlib
import os
import shutil
import subprocess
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
WRITER = ROOT / 'sup/engine/prompts/writer.sh'
sys.path.insert(0, str(ROOT))
from sup.tests import test_tooling_pilot as shared
from sup.tests.test_tooling_writer_prompt import DIGESTS, WriterPrompt


def render_pinned_prompt(mode):
    output = WriterPrompt('runTest').render(mode, True)
    expected = DIGESTS[(mode, True, False)]
    return output, hashlib.sha256(output).hexdigest(), expected


class WriterCore(unittest.TestCase):
    def assert_old_writer_bytes_are_pinned(self, mode):
        _, actual_digest, expected_digest = render_pinned_prompt(mode)
        self.assertEqual(actual_digest, expected_digest)

    def rendered_prompt(self, run, mode, branch='', repair=None):
        env = dict(os.environ)
        env.update({
            'ENGINE': str(ROOT),
            'RUN': str(run),
            'REPO': 'example/repo',
            'BRANCH': branch,
            'REPAIR_PR': str(repair.pr) if mode == 'repair' else '',
            'REPAIR_SHA': repair.sha if mode == 'repair' else '',
            'REPAIR_EVIDENCE': (run / 'repair-evidence.txt').read_text()
            if mode == 'repair' else '',
        })
        command = '. "$1"\nrender_writer_prompt "$(cat "$RUN/admission-prompt.txt")"'
        result = subprocess.run(
            ['bash', '-c', command, 'bash', str(WRITER)],
            env=env,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b'')
        return result.stdout + CORE.read_bytes()

    def run_with_missing_core(self, instance):
        engine = instance.tmp / 'engine'
        shutil.copytree(ROOT / 'sup', engine / 'sup')
        (engine / 'sup/engine/prompts/core-rules.md').unlink()
        script = engine / 'sup/engine/tooling-pilot.sh'
        from sup.tests import test_tooling_pilot
        previous_script = test_tooling_pilot.SCRIPT
        test_tooling_pilot.SCRIPT = script
        self.addCleanup(setattr, test_tooling_pilot, 'SCRIPT', previous_script)
        if isinstance(instance, shared.ToolingPilot):
            return instance.run_slot(
                TEST_ISSUE='7',
                TEST_ISSUE_BODY='## Allowed files\n- `a.txt`\n',
                TEST_ACTION='allowed',
            )
        return instance.run_repair()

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
        prompt_path = next(pilot.tmp.glob('home/runs/*/prompt.md'))
        run = prompt_path.parent
        self.assert_old_writer_bytes_are_pinned('create')
        branch = subprocess.run(
            [shutil.which('git'), '-C', str(run / 'repo'), 'branch', '--show-current'],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        self.assertEqual(prompt_path.read_bytes(), self.rendered_prompt(run, 'create', branch))

    def test_repair_prompt_is_old_prompt_plus_core(self):
        from sup.tests.test_tooling_needsfix_repair import NeedsFixRepair
        repair = NeedsFixRepair('runTest')
        self.addCleanup(repair.doCleanups)
        self.addCleanup(repair.tearDown)
        repair.setUp()
        result = repair.run_repair()
        self.assertEqual(result.returncode, 0, result.stderr)
        prompt_path = next(repair.tmp.glob('home/runs/needs-fix-*/prompt.md'))
        run = prompt_path.parent
        self.assert_old_writer_bytes_are_pinned('repair')
        self.assertEqual(
            prompt_path.read_bytes(),
            self.rendered_prompt(run, 'repair', repair=repair),
        )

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
        create = shared.ToolingPilot('runTest')
        create.setUp()
        self.addCleanup(create.doCleanups)
        self.addCleanup(create.tearDown)
        create_result = self.run_with_missing_core(create)
        self.assertEqual(create_result.returncode, 1, create_result.stderr)
        create_calls = create.calls_made()
        run = next(create.tmp.glob('home/runs/issue-7-*'))
        expected_comment = (
            'gh issue comment 7 -R example/repo --body Pilot could not prepare this issue: '
            f'core rules failed to load. Run directory on Suknana: `{run}`. '
            'Remove `pilot:failed` and add `pilot:ready` to retry.'
        )
        comments = [call for call in create_calls if call.startswith('gh issue comment ')]
        self.assertEqual(comments, [expected_comment])
        self.assertEqual(
            create.log.read_text().split('[tooling-pilot] ')[-1].strip(),
            'issue #7 failed: core rules failed to load',
        )
        self.assertFalse(any('codex exec' in call and 'workspace-write' in call
                             for call in create_calls), create_calls)

        from sup.tests.test_tooling_needsfix_repair import NeedsFixRepair
        repair = NeedsFixRepair('runTest')
        repair.setUp()
        self.addCleanup(repair.doCleanups)
        self.addCleanup(repair.tearDown)
        repair_result = self.run_with_missing_core(repair)
        self.assertEqual(repair_result.returncode, 2, repair_result.stderr)
        refusal = repair.state / 'needs-fix-repair-refusal-42.txt'
        self.assertEqual(
            refusal.read_bytes(),
            b'needs-fix repair refused for PR #42: core rules failed to load\n',
        )
        self.assertEqual(
            repair.log.read_text().split('[tooling-pilot] ')[-1].strip(),
            'needs-fix repair refused for PR #42: core rules failed to load',
        )
        self.assertFalse(any('codex exec' in call and 'workspace-write' in call
                             for call in repair.calls_made()), repair.calls_made())


if __name__ == '__main__':
    unittest.main()
