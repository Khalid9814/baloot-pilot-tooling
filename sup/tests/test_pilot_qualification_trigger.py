"""Trigger and isolation contract of .github/workflows/pilot-qualification.yml (owner decision 2026-12-02)."""
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / '.github/workflows/pilot-qualification.yml'
AUTO_ACTIONS = '["opened","reopened","synchronize","ready_for_review"]'
EXPECTED_TYPES = ['opened', 'reopened', 'ready_for_review', 'converted_to_draft', 'synchronize', 'closed', 'labeled']
PR_CONDITION = (
    "github.event_name == 'merge_group' || "
    "(github.event_name == 'pull_request_target' && "
    "(contains(fromJSON('" + AUTO_ACTIONS + "'), github.event.action) || "
    "(github.event.action == 'labeled' && github.event.label.name == 'pilot-qualification')) && "
    "github.event.pull_request.state == 'open' && !github.event.pull_request.draft && "
    "github.event.pull_request.base.ref == 'main' && "
    "github.event.pull_request.head.repo.full_name == github.repository)"
)
WORKFLOW_GROUP = (
    "pilot-qualification-${{ github.event.pull_request.number || github.ref }}"
    "${{ github.event.action == 'labeled' && github.event.label.name != 'pilot-qualification' "
    "&& '-metadata' || '' }}"
)
SHARD_GROUP = (
    "pilot-qualification-hosted-${{ github.event.pull_request.number || github.ref }}-shard-${{ matrix.shard }}"
)
HEAD_EXPR = "${{ github.event.pull_request.head.sha || github.event.merge_group.head_sha || github.sha }}"
PUBLISH_IF = (
    "${{ always() && needs.qualification.result != 'skipped' && github.event.pull_request.base.ref == 'main' "
    "&& github.ref == 'refs/heads/main' }}"
)


def flat(value):
    return ' '.join(str(value).split())


def violations(text):
    """Return the names of the broken invariants for a workflow text."""
    found = []
    doc = yaml.safe_load(text)
    trigger = doc[True]
    jobs = doc['jobs']
    qual = jobs['qualification']
    agg = jobs['required-qualification']
    pub = jobs['publish-gate']
    if list(trigger) != ['pull_request_target', 'merge_group']:
        found.append('event-set')
    pr_target = trigger.get('pull_request_target', {})
    if pr_target.get('types') != EXPECTED_TYPES:
        found.append('event-types')
    if pr_target.get('branches') != ['main']:
        found.append('base-branch-filter')
    if trigger.get('merge_group') != {'types': ['checks_requested']}:
        found.append('merge-group')
    if doc['permissions'] != {'contents': 'read'}:
        found.append('token-permissions')
    if doc['concurrency'] != {'group': WORKFLOW_GROUP, 'cancel-in-progress': True}:
        found.append('workflow-concurrency')
    if qual['concurrency'] != {'group': SHARD_GROUP, 'cancel-in-progress': False}:
        found.append('shard-concurrency')
    if flat(qual['if']) != '${{ ' + PR_CONDITION + ' }}':
        found.append('qualification-condition')
    if flat(agg['if']) != '${{ always() && (' + PR_CONDITION + ') }}':
        found.append('aggregator-condition')
    steps = qual['steps']
    checkout = steps[0]
    if checkout['with'].get('ref') != HEAD_EXPR:
        found.append('head-sha-pinning')
    if checkout['with'].get('persist-credentials') is not False:
        found.append('persist-credentials')
    if qual['env']['CANDIDATE_SHA'] != HEAD_EXPR:
        found.append('candidate-sha-env')
    qual_text = yaml.safe_dump(qual)
    if 'secrets.' in qual_text or 'environment' in qual or 'vars.' in qual_text or 'GH_TOKEN' in qual_text:
        found.append('shard-secret')
    if 'secrets.' in yaml.safe_dump(agg) or 'environment' in agg:
        found.append('aggregator-secret')
    if agg.get('permissions') != {} or agg.get('needs') != 'qualification':
        found.append('aggregator-isolation')
    if pub.get('environment') != 'pilot-gate' or pub.get('needs') != 'qualification':
        found.append('publish-environment')
    if flat(pub['if']) != PUBLISH_IF:
        found.append('publish-condition')
    if 'pull_request:' in text.replace('pull_request_target:', ''):
        found.append('untrusted-pull-request-event')
    return found


class TriggerContract(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text()

    def mutate(self, old, new, count=1):
        self.assertEqual(self.text.count(old), count, old)
        return self.text.replace(old, new)

    def test_current_workflow_has_no_violations(self):
        self.assertEqual(violations(self.text), [])

    def test_event_types_exact(self):
        doc = yaml.safe_load(self.text)
        self.assertEqual(doc[True]['pull_request_target']['types'], EXPECTED_TYPES)

    def test_no_label_required_for_push_events(self):
        cond = flat(yaml.safe_load(self.text)['jobs']['qualification']['if'])
        self.assertIn("contains(fromJSON('" + AUTO_ACTIONS + "'), github.event.action)", cond)
        self.assertIn("(github.event.action == 'labeled' && github.event.label.name == 'pilot-qualification')", cond)

    def test_header_records_owner_decision(self):
        self.assertIn('Owner decision (2026-12-02)', self.text)

    def test_unrelated_label_uses_metadata_group(self):
        self.assertIn("github.event.label.name != 'pilot-qualification' && '-metadata'", self.text)

    # Mutation table: every security-relevant condition has a killing assertion.
    def kill(self, old, new, expected, count=1):
        self.assertIn(expected, violations(self.mutate(old, new, count)))

    def test_mutation_fork_exclusion_removed(self):
        self.kill(
            " &&\n      github.event.pull_request.head.repo.full_name == github.repository)",
            ")",
            'qualification-condition',
            2,
        )

    def test_mutation_fork_comparison_inverted(self):
        self.kill('head.repo.full_name == github.repository', 'head.repo.full_name != github.repository',
                  'qualification-condition', 2)

    def test_mutation_draft_exclusion_removed(self):
        self.kill(" && !github.event.pull_request.draft", "", 'qualification-condition', 2)

    def test_mutation_base_not_main(self):
        self.kill("github.event.pull_request.base.ref == 'main' &&\n      github.event.pull_request.head",
                  "github.event.pull_request.head", 'qualification-condition', 2)

    def test_mutation_open_state_removed(self):
        self.kill("github.event.pull_request.state == 'open' && ", "", 'qualification-condition', 2)

    def test_mutation_base_branch_filter_widened(self):
        self.kill('branches: [main]', 'branches: [main, dev]', 'base-branch-filter')

    def test_mutation_head_sha_pinning_removed(self):
        self.kill("          ref: " + HEAD_EXPR, "          ref: ${{ github.sha }}", 'head-sha-pinning')

    def test_mutation_candidate_sha_env(self):
        self.kill("      CANDIDATE_SHA: " + HEAD_EXPR, "      CANDIDATE_SHA: ${{ github.sha }}", 'candidate-sha-env')

    def test_mutation_persist_credentials(self):
        self.kill('persist-credentials: false', 'persist-credentials: true', 'persist-credentials')

    def test_mutation_secret_in_shard(self):
        self.kill("      PYTHONDONTWRITEBYTECODE: '1'",
                  "      PYTHONDONTWRITEBYTECODE: '1'\n      LEAK: ${{ secrets.PILOT_GATE_PRIVATE_KEY }}",
                  'shard-secret')

    def test_mutation_environment_on_shard(self):
        self.kill("    timeout-minutes: 55", "    timeout-minutes: 55\n    environment: pilot-gate", 'shard-secret')

    def test_mutation_write_permission(self):
        self.kill("permissions:\n  contents: read\n", "permissions:\n  contents: write\n", 'token-permissions')

    def test_mutation_workflow_cancel_in_progress_off(self):
        self.kill("  cancel-in-progress: true", "  cancel-in-progress: false", 'workflow-concurrency')

    def test_mutation_shard_group_cancelled(self):
        self.kill("      cancel-in-progress: false", "      cancel-in-progress: true", 'shard-concurrency')

    def test_mutation_shard_group_not_per_pr(self):
        self.kill("pilot-qualification-hosted-${{ github.event.pull_request.number || github.ref }}",
                  "pilot-qualification-hosted-${{ github.ref }}", 'shard-concurrency')

    def test_mutation_metadata_group_removed(self):
        self.kill(" && '-metadata'", " && ''", 'workflow-concurrency')

    def test_mutation_event_type_dropped(self):
        self.kill('synchronize, closed', 'closed', 'event-types')

    def test_mutation_converted_to_draft_dropped(self):
        self.kill('converted_to_draft, ', '', 'event-types')

    def test_mutation_auto_action_list_widened(self):
        self.kill('"synchronize","ready_for_review"]', '"synchronize","ready_for_review","labeled"]',
                  'qualification-condition', 2)

    def test_mutation_label_name_unchecked(self):
        self.kill(" && github.event.label.name == 'pilot-qualification')) &&",
                  ")) &&", 'qualification-condition', 2)

    def test_mutation_event_name_unchecked(self):
        self.kill("(github.event_name == 'pull_request_target' &&\n      ", "(", 'qualification-condition', 2)

    def test_mutation_plain_pull_request_event(self):
        self.kill("on:\n  pull_request_target:", "on:\n  pull_request:\n    branches: [main]\n  pull_request_target:",
                  'event-set')

    def test_mutation_merge_group_types(self):
        self.kill('types: [checks_requested]', 'types: [checks_requested, destroyed]', 'merge-group')

    def test_mutation_publish_runs_on_skipped(self):
        self.kill("needs.qualification.result != 'skipped' && ", "", 'publish-condition')

    def test_mutation_publish_not_main_ref(self):
        self.kill(" && github.ref == 'refs/heads/main'", "", 'publish-condition')

    def test_mutation_publish_environment_removed(self):
        self.kill("    environment: pilot-gate\n", "", 'publish-environment')

    def test_mutation_aggregator_gets_token(self):
        self.kill("    permissions: {}\n", "    permissions:\n      contents: read\n", 'aggregator-isolation')


if __name__ == '__main__':
    unittest.main()
