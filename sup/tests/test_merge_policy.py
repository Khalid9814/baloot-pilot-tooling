"""Facts validation and ordered merge-policy decisions."""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup' / 'engine'))
import merge_policy


def good_facts():
    sha = 'a' * 40
    return {
        'pr': 1, 'state': 'open', 'draft': False, 'base_ref': 'main',
        'same_repo': True, 'head': sha, 'head_now': sha, 'base_sha': sha,
        'base_sha_now': sha, 'changed_files': ['README.md'], 'labels': [],
        'stop': False, 'pilot_gate': 'success', 'checks_green': True,
        'threads_unresolved': 0, 'caps': 'ok', 'claude': 'pass', 'codex': 'clean',
    }


class FactsShape(unittest.TestCase):
    def test_missing_key_is_invalid(self):
        facts = good_facts()
        for key in tuple(facts):
            with self.subTest(key=key):
                altered = dict(facts)
                del altered[key]
                self.assertEqual(merge_policy.merge_policy(altered, ('pilot', 2), True),
                                 ('wait', 'merge facts invalid'))
        self.assertEqual(merge_policy.merge_policy(facts, ('pilot', 2), True),
                         ('merge', 'all gates hold'))

    def test_wrong_type_is_invalid(self):
        cases = {
            'pr': True, 'state': 5, 'draft': 0, 'base_ref': 1,
            'same_repo': 'no', 'head': 4, 'head_now': None, 'base_sha': [],
            'base_sha_now': {}, 'changed_files': 'README.md', 'labels': [1],
            'stop': 1, 'pilot_gate': 1, 'checks_green': 1,
            'threads_unresolved': '0', 'caps': None, 'claude': 'PASS', 'codex': 'Clean',
        }
        for key, value in cases.items():
            with self.subTest(key=key):
                altered = good_facts()
                altered[key] = value
                self.assertEqual(merge_policy.merge_policy(altered, ('pilot', 2), True),
                                 ('wait', 'merge facts invalid'))

    def test_pr_must_be_positive_integer(self):
        for value in (0, 1.5):
            facts = good_facts()
            facts['pr'] = value
            with self.subTest(value=value):
                self.assertEqual(merge_policy.merge_policy(facts, ('pilot', 2), True),
                                 ('wait', 'merge facts invalid'))

    def test_unresolved_thread_count_cannot_be_negative(self):
        facts = good_facts()
        facts['threads_unresolved'] = -1
        self.assertEqual(merge_policy.merge_policy(facts, ('pilot', 2), True),
                         ('wait', 'merge facts invalid'))

    def test_changed_file_items_must_be_strings(self):
        for value in (1, None):
            facts = good_facts()
            facts['changed_files'] = [value]
            with self.subTest(value=value):
                self.assertEqual(merge_policy.merge_policy(facts, ('pilot', 2), True),
                                 ('wait', 'merge facts invalid'))

    def test_extra_key_is_invalid(self):
        facts = good_facts()
        facts['admin'] = True
        self.assertEqual(merge_policy.merge_policy(facts, ('pilot', 2), True),
                         ('wait', 'merge facts invalid'))

    def test_sha_keys_are_strict(self):
        for key in ('head', 'head_now', 'base_sha', 'base_sha_now'):
            for value in ('a' * 39, 'a' * 41, 'A' * 40, 'g' * 40, 'a' * 40 + '\n'):
                with self.subTest(key=key, value=value):
                    facts = good_facts()
                    facts[key] = value
                    self.assertEqual(merge_policy.merge_policy(facts, ('pilot', 2), True),
                                     ('wait', 'merge facts invalid'))

    def test_non_object_facts_are_invalid(self):
        for facts in ([], None, 'facts', 1):
            with self.subTest(facts=facts):
                self.assertEqual(merge_policy.merge_policy(facts, ('pilot', 2), True),
                                 ('wait', 'merge facts invalid'))


class PolicyDecisions(unittest.TestCase):
    def decide(self, facts=None, settings=('pilot', 2), enabled=True):
        return merge_policy.merge_policy(facts or good_facts(), settings, enabled)

    def test_enabled_must_be_exactly_true(self):
        for value in (False, 1, 'yes', [True]):
            with self.subTest(value=value):
                self.assertEqual(self.decide(enabled=value), ('owner', 'pilot merging is off'))

    def test_flag_off_is_owner(self):
        self.assertEqual(self.decide(enabled=False), ('owner', 'pilot merging is off'))

    def test_merge_by_owner_is_owner(self):
        self.assertEqual(self.decide(settings=('owner', 2)), ('owner', 'merge_by is owner'))

    def test_invalid_settings_pair_is_safe(self):
        for settings in (None, 'pilot', ('pilot',), ('Pilot', 2)):
            with self.subTest(settings=settings):
                self.assertEqual(self.decide(settings=settings), ('owner', 'merge_by is owner'))

    def test_invalid_required_reviews_acts_as_two(self):
        facts = good_facts()
        facts['claude'] = 'pass'
        facts['codex'] = 'none'
        for value in (1.0, True, 7, '1', None, -1):
            with self.subTest(value=value):
                self.assertEqual(self.decide(facts, ('pilot', value)),
                                 ('wait', 'codex review none'))

    def test_stop_blocks(self):
        facts = good_facts()
        facts['stop'] = True
        self.assertEqual(self.decide(facts), ('wait', 'STOP file present'))

    def test_closed_or_merged_blocks(self):
        for state in ('closed', 'merged'):
            facts = good_facts()
            facts['state'] = state
            with self.subTest(state=state):
                self.assertEqual(self.decide(facts), ('wait', 'pull request is not open'))

    def test_draft_blocks(self):
        facts = good_facts()
        facts['draft'] = True
        self.assertEqual(self.decide(facts), ('wait', 'pull request is a draft'))

    def test_base_must_be_main(self):
        facts = good_facts()
        facts['base_ref'] = 'release'
        self.assertEqual(self.decide(facts), ('wait', 'base is not main'))

    def test_fork_head_blocks(self):
        facts = good_facts()
        facts['same_repo'] = False
        self.assertEqual(self.decide(facts), ('wait', 'head repository is not this repository'))

    def test_head_moved_blocks(self):
        facts = good_facts()
        facts['head_now'] = 'b' * 40
        self.assertEqual(self.decide(facts), ('wait', 'head moved since the evidence was read'))

    def test_base_moved_blocks(self):
        facts = good_facts()
        facts['base_sha_now'] = 'b' * 40
        self.assertEqual(self.decide(facts), ('wait', 'base moved since the evidence was read'))

    def test_protected_paths_go_to_owner(self):
        cases = ('.github/workflows/x.yml', 'profiles/baloot-platform.env',
                 'sup/engine/merge_policy.py', 'sup/engine/pilot_profile.py')
        for path in cases:
            facts = good_facts()
            facts['changed_files'] = [path]
            with self.subTest(path=path):
                self.assertEqual(self.decide(facts), ('owner', f'protected path changed: {path}'))
        for path in ('docs/profiles/x.env', 'docs/.github/x', 'sup/engine/merge_policy_notes.md'):
            facts = good_facts()
            facts['changed_files'] = [path]
            with self.subTest(path=path):
                self.assertEqual(self.decide(facts), ('merge', 'all gates hold'))
        facts = good_facts()
        facts['changed_files'] = ['profiles/z.env', '.github/a.yml']
        self.assertEqual(self.decide(facts), ('owner', 'protected path changed: .github/a.yml'))

    def test_blocking_labels(self):
        for labels, reason in ((['pilot:needs-fix'], 'pilot:needs-fix'),
                               (['pilot:failed'], 'pilot:failed'),
                               (['pilot:needs-fix', 'pilot:failed'], 'pilot:failed')):
            facts = good_facts()
            facts['labels'] = labels
            with self.subTest(labels=labels):
                self.assertEqual(self.decide(facts), ('wait', f'blocking label present: {reason}'))
        facts = good_facts()
        facts['labels'] = ['pilot:prepared']
        self.assertEqual(self.decide(facts), ('merge', 'all gates hold'))

    def test_caps_must_be_ok(self):
        for caps in ('violation', 'unknown', ''):
            facts = good_facts()
            facts['caps'] = caps
            with self.subTest(caps=caps):
                self.assertEqual(self.decide(facts), ('wait', 'size or format caps not verified'))

    def test_pilot_gate_must_be_success(self):
        for gate in ('failure', 'pending', 'none', ''):
            facts = good_facts()
            facts['pilot_gate'] = gate
            with self.subTest(gate=gate):
                self.assertEqual(self.decide(facts),
                                 ('wait', 'hosted qualification not green on this head'))

    def test_required_checks_must_be_green(self):
        facts = good_facts()
        facts['checks_green'] = False
        self.assertEqual(self.decide(facts), ('wait', 'required checks not green'))

    def test_threads_gate(self):
        for count, reason in ((None, 'review threads unreadable'),
                              (1, '1 unresolved review threads'),
                              (3, '3 unresolved review threads')):
            facts = good_facts()
            facts['threads_unresolved'] = count
            with self.subTest(count=count):
                self.assertEqual(self.decide(facts), ('wait', reason))
        facts = good_facts()
        self.assertEqual(self.decide(facts), ('merge', 'all gates hold'))

    def test_negative_verdict_blocks_at_every_count(self):
        for count in (0, 1, 2):
            facts = good_facts()
            facts['claude'] = 'changes'
            with self.subTest(reviewer='claude', count=count):
                self.assertEqual(self.decide(facts, ('pilot', count)),
                                 ('wait', 'claude review changes'))
            facts = good_facts()
            facts['codex'] = 'findings'
            with self.subTest(reviewer='codex', count=count):
                self.assertEqual(self.decide(facts, ('pilot', count)),
                                 ('wait', 'codex review findings'))

    def test_required_reviews_counts(self):
        for count, claude, codex, expected in (
            (0, 'none', 'none', ('merge', 'all gates hold')),
            (1, 'none', 'none', ('wait', 'claude review none')),
            (1, 'pass', 'none', ('merge', 'all gates hold')),
            (2, 'none', 'clean', ('wait', 'claude review none')),
            (2, 'pass', 'none', ('wait', 'codex review none')),
            (2, 'pass', 'clean', ('merge', 'all gates hold')),
        ):
            facts = good_facts()
            facts['claude'] = claude
            facts['codex'] = codex
            with self.subTest(count=count, claude=claude, codex=codex):
                self.assertEqual(self.decide(facts, ('pilot', count)), expected)

    def test_guards_fire_in_documented_order(self):
        facts = good_facts()
        facts.update({
            'stop': True, 'state': 'closed', 'draft': True, 'base_ref': 'release',
            'same_repo': False, 'head_now': 'b' * 40, 'base_sha_now': 'b' * 40,
            'changed_files': ['profiles/z.env', '.github/a'],
            'labels': ['pilot:needs-fix', 'pilot:failed'], 'caps': 'unknown',
            'pilot_gate': 'pending', 'checks_green': False,
            'threads_unresolved': None, 'claude': 'changes', 'codex': 'findings',
        })
        cases = [
            ('wait', 'STOP file present', 'stop', True),
            ('wait', 'pull request is not open', 'state', 'closed'),
            ('wait', 'pull request is a draft', 'draft', True),
            ('wait', 'base is not main', 'base_ref', 'release'),
            ('wait', 'head repository is not this repository', 'same_repo', False),
            ('wait', 'head moved since the evidence was read', 'head_now', 'b' * 40),
            ('wait', 'base moved since the evidence was read', 'base_sha_now', 'b' * 40),
            ('owner', 'protected path changed: .github/a', 'changed_files', ['.github/a']),
            ('wait', 'blocking label present: pilot:failed', 'labels', ['pilot:failed']),
            ('wait', 'size or format caps not verified', 'caps', 'unknown'),
            ('wait', 'hosted qualification not green on this head', 'pilot_gate', 'pending'),
            ('wait', 'required checks not green', 'checks_green', False),
            ('wait', 'review threads unreadable', 'threads_unresolved', None),
            ('wait', 'claude review changes', 'claude', 'changes'),
            ('wait', 'codex review findings', 'codex', 'findings'),
            ('wait', 'claude review none', 'claude', 'none'),
            ('wait', 'codex review none', 'codex', 'none'),
        ]
        defaults = good_facts()
        for action, reason, key, value in cases:
            self.assertEqual(self.decide(facts), (action, reason))
            if key in ('claude', 'codex') and value in ('changes', 'findings'):
                facts[key] = 'none'
            else:
                facts[key] = defaults[key]
        self.assertEqual(self.decide(facts), ('merge', 'all gates hold'))
        self.assertEqual(self.decide(enabled=False), ('owner', 'pilot merging is off'))
        self.assertEqual(self.decide(settings=('owner', 2)), ('owner', 'merge_by is owner'))
        self.assertEqual(self.decide(facts, ('pilot', 1)), ('merge', 'all gates hold'))
        self.assertEqual(self.decide(facts, ('pilot', 2)), ('merge', 'all gates hold'))

    def test_adjacent_policy_guards_keep_first_failure(self):
        cases = (
            ({'stop': True, 'state': 'closed'}, ('wait', 'STOP file present')),
            ({'state': 'closed', 'draft': True},
             ('wait', 'pull request is not open')),
            ({'draft': True, 'base_ref': 'release'},
             ('wait', 'pull request is a draft')),
        )
        for changes, expected in cases:
            facts = good_facts()
            facts.update(changes)
            with self.subTest(changes=changes):
                self.assertEqual(self.decide(facts), expected)

    def test_policy_does_not_mutate_facts(self):
        facts = good_facts()
        facts['changed_files'] = ['profiles/z.env', '.github/a.yml']
        facts['labels'] = ['pilot:needs-fix', 'pilot:failed']
        original = copy.deepcopy(facts)
        self.decide(facts)
        self.assertEqual(facts, original)

    def test_policy_module_never_merges(self):
        source = (ROOT / 'sup' / 'engine' / 'merge_policy.py').read_text(encoding='utf-8')
        for forbidden in ('pr merge', '--admin', 'merge_method'):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)
