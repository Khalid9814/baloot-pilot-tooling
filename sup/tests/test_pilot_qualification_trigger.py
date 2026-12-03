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

TRUSTED_BASE_EXPR = (
    "${{ github.event.pull_request.base.sha || github.event.merge_group.base_sha || github.event.before }}"
)
QUAL_ENV = {'PYTHONDONTWRITEBYTECODE': '1', 'TRUSTED_PR_BASE': TRUSTED_BASE_EXPR, 'CANDIDATE_SHA': HEAD_EXPR}
USES = [
    'actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803',
    'actions/setup-python@ece7cb06caefa5fff74198d8649806c4678c61a1',
    'actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f',
    'actions/create-github-app-token@64ab729a6294000f5aa4a4bc0b73d1f32bc45510',
]
CHECKOUT_WITH = {'ref': HEAD_EXPR, 'fetch-depth': 0, 'persist-credentials': False}
IDENTITY_LINES = [
    'set -euo pipefail',
    'mkdir -p "$RUNNER_TEMP/pilot-logs"',
    '[[ "$CANDIDATE_SHA" =~ ^[0-9a-f]{40}$ ]]',
    '[[ "$TRUSTED_PR_BASE" =~ ^[0-9a-f]{40}$ ]]',
    'actual_sha=$(git rev-parse --verify HEAD^{commit})',
    'test "$actual_sha" = "$CANDIDATE_SHA"',
    'git cat-file -e "$TRUSTED_PR_BASE^{commit}"',
]
IDENTITY_JQ = [
    'jq -n \\',
    '--arg candidate_sha "$CANDIDATE_SHA" \\',
    '--arg checkout_sha "$actual_sha" \\',
    '--arg trusted_base "$TRUSTED_PR_BASE" \\',
    '--arg event "$GITHUB_EVENT_NAME" \\',
    '--arg event_sha "$GITHUB_SHA" \\',
    '--arg run_id "$GITHUB_RUN_ID" \\',
    '--arg run_attempt "$GITHUB_RUN_ATTEMPT" \\',
    "'{candidate_sha: $candidate_sha, checkout_sha: $checkout_sha,",
    'trusted_base: $trusted_base, event: $event, event_sha: $event_sha,',
    "run_id: $run_id, run_attempt: $run_attempt}' \\",
    '> "$RUNNER_TEMP/pilot-logs/qualification-identity.json"',
    'cat "$RUNNER_TEMP/pilot-logs/qualification-identity.json"',
]
SETUP_ENV = {'AGENT_TOOLSDIRECTORY': '/usr/local/lib/pilot-python'}
UPLOAD_WITH = {
    'name': 'pilot-qualification-${{ github.run_id }}-${{ github.run_attempt }}-${{ matrix.shard }}',
    'path': '${{ runner.temp }}/pilot-logs',
    'if-no-files-found': 'error',
    'retention-days': 14,
}
E2E_IF = "${{ matrix.shard == 1 && !cancelled() && steps.provision.outcome == 'success' }}"
PROVISION_LINES = [
    'set -euo pipefail',
    'export PATH=/usr/bin:/bin:/usr/sbin:/sbin',
    'mkdir -p "$RUNNER_TEMP/pilot-logs"',
    '[[ "$TRUSTED_PR_BASE" =~ ^[0-9a-f]{40}$ ]]',
    'git cat-file -e "$TRUSTED_PR_BASE^{commit}"',
    'export PILOT_SIZE_GIT_ROOT="$GITHUB_WORKSPACE"',
    'bash sup/ci/provision.sh --install "$GITHUB_WORKSPACE" "$RUNNER_TEMP/pilot-qualification" \\',
    '2>&1 | tee "$RUNNER_TEMP/pilot-logs/provision.log"',
]
SELFTEST_LINES = [
    'set -euo pipefail',
    'source "$RUNNER_TEMP/pilot-qualification/env.sh"',
    'export PILOT_SIZE_GIT_ROOT="$GITHUB_WORKSPACE"',
    'export PILOT_TEST_LOG_DIR="$RUNNER_TEMP/pilot-logs/selftest"',
    'timeout --signal=TERM --kill-after=15s 45m bash "$PILOT_TREE/sup/selftest.sh" '
    '2>&1 | tee "$RUNNER_TEMP/pilot-logs/selftest.log"',
]
E2E_LINES = [
    'set -euo pipefail',
    'source "$RUNNER_TEMP/pilot-qualification/env.sh"',
    'export PILOT_SIZE_GIT_ROOT="$GITHUB_WORKSPACE"',
    'export PILOT_TEST_LOG_DIR="$RUNNER_TEMP/pilot-logs/e2e"',
    'bash "$PILOT_TREE/sup/tests/e2e/run.sh" "$PILOT_TREE" \\',
    '2>&1 | tee "$RUNNER_TEMP/pilot-logs/e2e.log"',
]
AGG_LINES = ['set -euo pipefail', 'test "$QUALIFICATION_RESULT" = success']
TOKEN_WITH = {
    'client-id': '${{ vars.PILOT_GATE_CLIENT_ID }}',
    'private-key': '${{ secrets.PILOT_GATE_PRIVATE_KEY }}',
    'permission-statuses': 'write',
}
PUB_ENV = {
    'GH_TOKEN': '${{ steps.gate-token.outputs.token }}',
    'RESULT': '${{ needs.qualification.result }}',
    'CANDIDATE_SHA': '${{ github.event.pull_request.head.sha }}',
}
PUB_LINES = [
    'set -euo pipefail',
    '[[ "$CANDIDATE_SHA" =~ ^[0-9a-f]{40}$ ]]',
    'state=failure; description="hosted qualification $RESULT"',
    'if [ "$RESULT" = success ]; then state=success; '
    "description='hosted full qualification passed (selftest + E2E)'; fi",
    'gh api -X POST "repos/$GITHUB_REPOSITORY/statuses/$CANDIDATE_SHA" -f state="$state" -f context=pilot-gate \\',
    '-f description="$description" \\',
    '-f target_url="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID" > /dev/null',
]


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
    found.extend(step_violations(qual, agg, pub))
    if 'pull_request:' in text.replace('pull_request_target:', ''):
        found.append('untrusted-pull-request-event')
    return found


def script_lines(step):
    return [line.strip() for line in step.get('run', '').splitlines() if line.strip()]


def named(job):
    return {step.get('name'): step for step in job['steps']}


def step_violations(qual, agg, pub):
    """Exact-value checks for every env, with, permission, runner and script line of the three jobs."""
    found = []
    qsteps = named(qual)
    checkout = qsteps.get('Check out candidate and policy history', {})
    identity = qsteps.get('Verify and record qualification identity', {})
    provision = qsteps.get('Provision pinned runtime and isolated candidate', {})
    selftest = qsteps.get('Run complete selftest', {})
    setup = qsteps.get('Install qualified Python series', {})
    upload = qsteps.get('Retain qualification evidence', {})
    e2e = qsteps.get('Run connected E2E scenario', {})
    require = named(agg).get('Require all qualification shards', {})
    token = named(pub).get('Create pilot-gate status token', {})
    publish = named(pub).get('Publish pilot-gate result', {})
    checks = [
        ('shard-env', qual.get('env') == QUAL_ENV),
        ('shard-runner', qual.get('runs-on') == 'ubuntu-22.04' and qual.get('timeout-minutes') == 55),
        ('shard-matrix', qual.get('strategy') == {'fail-fast': False, 'matrix': {'shard': [1, 2, 3, 4]}}),
        ('shard-permissions', 'permissions' not in qual and 'permissions' not in pub),
        ('checkout-pin', checkout.get('uses') == USES[0]),
        ('checkout-with', checkout.get('with') == CHECKOUT_WITH),
        ('identity-script', script_lines(identity) == IDENTITY_LINES + IDENTITY_JQ),
        ('provision-script', script_lines(provision) == PROVISION_LINES),
        ('selftest-script', script_lines(selftest) == SELFTEST_LINES),
        ('e2e-script', script_lines(e2e) == E2E_LINES),
        ('provision-env', provision.get('env') == {'PILOT_CI_PYTHON': '${{ steps.python.outputs.python-path }}'}),
        ('setup-python-config', setup.get('with') == {'python-version': '3.12.16'} and setup.get('env') == SETUP_ENV),
        ('upload-config', upload.get('with') == UPLOAD_WITH and upload.get('if') == '${{ always() }}'),
        ('selftest-env', selftest.get('env') == {
            'PILOT_TEST_SHARD': '${{ matrix.shard }}/4',
            'PILOT_TEST_SCOPE': 'full',
        }),
        ('e2e-condition', e2e.get('if') == E2E_IF),
        ('action-pins', [s['uses'] for s in qual['steps'] + pub['steps'] if 'uses' in s] == USES),
        ('aggregator-env', require.get('env') == {'QUALIFICATION_RESULT': '${{ needs.qualification.result }}'}),
        ('aggregator-script', script_lines(require) == AGG_LINES),
        ('aggregator-runner', agg.get('runs-on') == 'ubuntu-22.04' and agg.get('timeout-minutes') == 5),
        ('publish-runner', pub.get('runs-on') == 'ubuntu-22.04' and pub.get('timeout-minutes') == 5),
        ('token-with', token.get('with') == TOKEN_WITH),
        ('publish-env', publish.get('env') == PUB_ENV),
        ('publish-script', script_lines(publish) == PUB_LINES),
        ('no-expression-in-run', not any('${{' in s.get('run', '') for j in (qual, agg, pub) for s in j['steps'])),
    ]
    found.extend(name for name, ok in checks if not ok)
    return found


PUBLISH_SHA = "CANDIDATE_SHA: ${{ github.event.pull_request.head.sha }}"
# (name, old text, new text, expected violation, expected occurrences of old text)
STEP_MUTATIONS = [
    ('publish_env_candidate_sha', PUBLISH_SHA, "CANDIDATE_SHA: ${{ github.sha }}", 'publish-env', 1),
    ('publish_status_target_sha', 'statuses/$CANDIDATE_SHA', 'statuses/$GITHUB_SHA', 'publish-script', 1),
    ('publish_env_head_sha_event', PUBLISH_SHA, "CANDIDATE_SHA: ${{ github.event.before }}", 'publish-env', 1),
    ('publish_env_gh_token', 'GH_TOKEN: ${{ steps.gate-token.outputs.token }}', 'GH_TOKEN: ${{ github.token }}',
     'publish-env', 1),
    ('publish_env_result', '          RESULT: ${{ needs.qualification.result }}',
        '          RESULT: success', 'publish-env', 1),
    ('publish_sha_regex_removed', '          [[ "$CANDIDATE_SHA" =~ ^[0-9a-f]{40}$ ]]\n          state=',
        '          state=',
     'publish-script', 1),
    ('publish_default_state_success', 'state=failure;', 'state=success;', 'publish-script', 1),
    ('publish_result_compare_inverted', 'if [ "$RESULT" = success ]', 'if [ "$RESULT" != success ]',
     'publish-script', 1),
    ('publish_context_changed', 'context=pilot-gate', 'context=other-gate', 'publish-script', 1),
    ('publish_pipefail_removed', '          set -euo pipefail\n          [[ "$CANDIDATE_SHA" =~ ^[0-9a-f]{40}$ ]]\n'
     '          state=', '          [[ "$CANDIDATE_SHA" =~ ^[0-9a-f]{40}$ ]]\n          state=', 'publish-script', 1),
    ('publish_timeout', 'timeout-minutes: 5\n    steps:\n      - name: Create pilot-gate',
     'timeout-minutes: 360\n    steps:\n      - name: Create pilot-gate', 'publish-runner', 1),
    ('publish_job_permissions_added', "    environment: pilot-gate\n",
     "    environment: pilot-gate\n    permissions:\n      contents: write\n", 'shard-permissions', 1),
    ('shard_job_permissions_added',
        "    timeout-minutes: 55\n", "    timeout-minutes: 55\n    permissions: write-all\n",
     'shard-permissions', 1),
    ('token_permission_key_changed', 'permission-statuses: write', 'permission-contents: write', 'token-with', 1),
    ('token_permission_level_changed', 'permission-statuses: write', 'permission-statuses: read', 'token-with', 1),
    ('token_extra_permission', 'permission-statuses: write',
        'permission-statuses: write\n          permission-contents: write',
     'token-with', 1),
    ('token_client_id_changed', 'client-id: ${{ vars.PILOT_GATE_CLIENT_ID }}', 'client-id: ${{ vars.OTHER }}',
     'token-with', 1),
    ('token_private_key_changed', 'private-key: ${{ secrets.PILOT_GATE_PRIVATE_KEY }}',
     'private-key: ${{ secrets.OTHER }}', 'token-with', 1),
    ('shard_trusted_base_event_before', 'github.event.pull_request.base.sha || github.event.merge_group.base_sha || '
     'github.event.before', 'github.event.before', 'shard-env', 1),
    ('shard_trusted_base_head', 'TRUSTED_PR_BASE: >-\n        ${{ github.event.pull_request.base.sha',
     'TRUSTED_PR_BASE: >-\n        ${{ github.event.pull_request.head.sha', 'shard-env', 1),
    ('shard_env_extra_variable',
        "      PYTHONDONTWRITEBYTECODE: '1'\n", "      PYTHONDONTWRITEBYTECODE: '1'\n      X: y\n",
     'shard-env', 1),
    ('shard_runner_changed', 'runs-on: ubuntu-22.04 # Pin', 'runs-on: self-hosted # Pin', 'shard-runner', 1),
    ('shard_timeout_changed', 'timeout-minutes: 55', 'timeout-minutes: 360', 'shard-runner', 1),
    ('shard_matrix_shrunk', 'shard: [1, 2, 3, 4]', 'shard: [1, 2, 3]', 'shard-matrix', 1),
    ('shard_fail_fast_enabled', 'fail-fast: false', 'fail-fast: true', 'shard-matrix', 1),
    ('shard_env_shard_count', "PILOT_TEST_SHARD: ${{ matrix.shard }}/4", "PILOT_TEST_SHARD: ${{ matrix.shard }}/1",
     'selftest-env', 1),
    ('selftest_scope_removed', "          PILOT_TEST_SCOPE: full\n", '', 'selftest-env', 1),
    ('selftest_scope_changed', 'PILOT_TEST_SCOPE: full', 'PILOT_TEST_SCOPE: scoped', 'selftest-env', 1),
    ('e2e_condition_dropped_cancelled', ' && !cancelled()', '', 'e2e-condition', 1),
    ('checkout_fetch_depth_one', 'fetch-depth: 0', 'fetch-depth: 1', 'checkout-with', 1),
    ('checkout_fetch_depth_removed', '          fetch-depth: 0\n', '', 'checkout-with', 1),
    ('checkout_ref_removed', '          ref: ' + HEAD_EXPR + '\n', '', 'checkout-with', 1),
    ('checkout_unpinned', 'actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803', 'actions/checkout@v6',
     'checkout-pin', 1),
    ('setup_python_unpinned', 'actions/setup-python@ece7cb06caefa5fff74198d8649806c4678c61a1',
        'actions/setup-python@v6',
     'action-pins', 1),
    ('upload_artifact_unpinned', 'actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f',
     'actions/upload-artifact@v6', 'action-pins', 1),
    ('token_action_unpinned', 'actions/create-github-app-token@64ab729a6294000f5aa4a4bc0b73d1f32bc45510',
     'actions/create-github-app-token@v3', 'action-pins', 1),
    ('aggregator_test_replaced_by_true', 'test "$QUALIFICATION_RESULT" = success', 'true', 'aggregator-script', 1),
    ('aggregator_compare_inverted', 'test "$QUALIFICATION_RESULT" = success', 'test "$QUALIFICATION_RESULT" != success',
     'aggregator-script', 1),
    ('aggregator_env_result', 'QUALIFICATION_RESULT: ${{ needs.qualification.result }}',
        'QUALIFICATION_RESULT: success',
     'aggregator-env', 1),
    ('aggregator_runner_changed', 'runs-on: ubuntu-22.04\n    timeout-minutes: 5\n    permissions: {}',
     'runs-on: self-hosted\n    timeout-minutes: 5\n    permissions: {}', 'aggregator-runner', 1),
    ('aggregator_needs_changed', 'needs: qualification\n    if: >-\n      ${{ always() && (',
     'needs: publish-gate\n    if: >-\n      ${{ always() && (', 'aggregator-isolation', 1),
    ('identity_check_removed', '          test "$actual_sha" = "$CANDIDATE_SHA"\n', '', 'identity-script', 1),
    ('identity_check_inverted', 'test "$actual_sha" = "$CANDIDATE_SHA"', 'test "$actual_sha" != "$CANDIDATE_SHA"',
     'identity-script', 1),
    ('identity_candidate_regex_removed', '          [[ "$CANDIDATE_SHA" =~ ^[0-9a-f]{40}$ ]]\n          [[ "$TRUSTED',
     '          [[ "$TRUSTED', 'identity-script', 1),
    ('identity_base_regex_removed', '          [[ "$TRUSTED_PR_BASE" =~ ^[0-9a-f]{40}$ ]]\n          actual_sha',
     '          actual_sha', 'identity-script', 1),
    ('identity_base_object_check_removed', '          git cat-file -e "$TRUSTED_PR_BASE^{commit}"\n          jq',
     '          jq', 'identity-script', 1),
    ('identity_pipefail_removed', '          set -euo pipefail\n          mkdir -p', '          mkdir -p',
     'identity-script', 1),
    ('provision_base_regex_removed', '          [[ "$TRUSTED_PR_BASE" =~ ^[0-9a-f]{40}$ ]]\n          git cat-file -e '
     '"$TRUSTED_PR_BASE^{commit}"\n          export PILOT_SIZE', '          export PILOT_SIZE', 'provision-script', 1),
    ('expression_injected_in_run', 'test "$QUALIFICATION_RESULT" = success',
     'test "${{ needs.qualification.result }}" = success', 'no-expression-in-run', 1),
    ('provision_python_env_changed', 'PILOT_CI_PYTHON: ${{ steps.python.outputs.python-path }}',
     'PILOT_CI_PYTHON: python3', 'provision-env', 1),
    ('provision_path_reset_removed', '          export PATH=/usr/bin:/bin:/usr/sbin:/sbin\n', '',
     'provision-script', 1),
    ('selftest_source_removed', '          source "$RUNNER_TEMP/pilot-qualification/env.sh"\n'
     '          export PILOT_SIZE_GIT_ROOT="$GITHUB_WORKSPACE"\n'
     '          export PILOT_TEST_LOG_DIR="$RUNNER_TEMP/pilot-logs/selftest"\n',
     '          export PILOT_TEST_LOG_DIR="$RUNNER_TEMP/pilot-logs/selftest"\n', 'selftest-script', 1),
    ('e2e_script_dropped_tree', '"$PILOT_TREE/sup/tests/e2e/run.sh" "$PILOT_TREE"',
     '"sup/tests/e2e/run.sh" "$PILOT_TREE"', 'e2e-script', 1),
    ('setup_python_version_changed', "python-version: '3.12.16'", "python-version: '3.12'", 'setup-python-config', 1),
    ('setup_python_toolsdir_changed', 'AGENT_TOOLSDIRECTORY: /usr/local/lib/pilot-python',
     'AGENT_TOOLSDIRECTORY: /tmp/x', 'setup-python-config', 1),
    ('upload_retention_changed', 'retention-days: 14', 'retention-days: 90', 'upload-config', 1),
    ('upload_missing_files_ignored', 'if-no-files-found: error', 'if-no-files-found: ignore', 'upload-config', 1),
    ('upload_not_always', "        if: ${{ always() }}\n", '', 'upload-config', 1),
]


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


def make_step_mutation_test(old, new, expected, count):
    def test(self):
        self.kill(old, new, expected, count)

    return test


for _name, _old, _new, _expected, _count in STEP_MUTATIONS:
    setattr(TriggerContract, 'test_step_mutation_' + _name, make_step_mutation_test(_old, _new, _expected, _count))


if __name__ == '__main__':
    unittest.main()
