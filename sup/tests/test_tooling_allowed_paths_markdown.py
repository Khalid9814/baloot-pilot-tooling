"""CommonMark structure checks for the issue allowlist parser."""
import random, re
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from sup.engine import tooling_pilot as pilot
def legacy_allowed_paths(text):
    """Stable pre-migration oracle and its exact refusal strings."""
    lines = text.splitlines()
    strict = [i for i, line in enumerate(lines) if line == '## Allowed files']
    if not strict:
        raise ValueError('allowed-files section missing')
    if len(strict) != 1:
        raise ValueError('allowed-files section not parseable')
    def label(line):
        core = re.sub('[\\s_-]+', ' ', line.strip().strip('>#*_: \t')).lower()
        return re.fullmatch('allowed files?', core) is not None
    if any((label(line) for i, line in enumerate(lines) if i != strict[0])):
        raise ValueError('allowed-files section not parseable')
    allowed = []
    for line in lines[strict[0] + 1:]:
        if not line.strip():
            continue
        if not re.match('\\s*[-*]\\s', line):
            break
        match = re.fullmatch('\\s*[-*]\\s+`([^`\\n]+)`(\\s+\\([^()\\n]*\\))?\\s*', line)
        if not match:
            raise ValueError('allowed-files section not parseable')
        allowed.append(match.group(1))
    if not allowed:
        raise ValueError('allowed-files section not parseable')
    return allowed
CORPUS = (
    '## Allowed files\n- `a.txt`\n- `b.txt` (description)\n',
    '# Issue\n\n## Allowed files\n\n* `sup/engine/tooling_pilot.py`\n',
    '## allowed-files\n- `a`\n',
    '## Allowed files\n- a.txt\n',
    '## Allowed files\n- `a` extra\n',
    '## Allowed files\n- `a`\n\n## Allowed files\n- `b`\n',
    '## Allowed files ##\n- `a`\n',
    '## Allowed files\n- `a`\n- `b`\n## Other\n',
    '## Allowed files\n- `a`\n- `b` and more\n',
    '## Allowed files\n- `a` and `b`\n',
    '## Allowed files\n- `a`\n\nAllowed_files\n',
    '## Allowed files\n- `a` (ok)\n',
    '## Allowed files\n- `a` (one-line `--stage-only` source assertion only)\n',
    '## Allowed files\n- `a`\n* `b`\n', '## Allowed files\n',
)
def result(parser, text):
    try:
        return ('paths', parser(text))
    except ValueError as exc:
        return ('error', str(exc))
class AllowedPathsMarkdown(unittest.TestCase):
    def test_markdown_parser_matches_legacy_corpus(self):
        for text in CORPUS:
            with self.subTest(text=text):
                self.assertEqual(result(pilot.allowed_paths, text), result(legacy_allowed_paths, text))
    def test_fenced_heading_is_not_a_section(self):
        text = '```markdown\n## Allowed files\n- `a`\n```\n'
        self.assertEqual(result(legacy_allowed_paths, text), ('paths', ['a']))
        self.assertEqual(result(pilot.allowed_paths, text), ('error', 'allowed-files section missing'))
    def test_duplicate_and_ambiguous_headings_refuse(self):
        texts = (
            '## Allowed files\n- `a`\n\n## Allowed files\n- `b`\n',
            '## Allowed files\n- `a`\n\nAllowed_files\n',
        )
        for text in texts:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, '^allowed-files section not parseable$'):
                pilot.allowed_paths(text)
    def test_list_and_legacy_boundaries_stop_collection(self):
        cases = (
            ('## Allowed files\n- `a`\n> quote\n- `b`\n', ['a']),
            ('## Allowed files\n- `a`\n```text\n- `b`\n```\n', ['a']),
            ('## Allowed files\n- `a`\n- `b`\n\n## Other\n', ['a', 'b']),
            ('## Allowed files\n- `a`\ntext\n- `b`\n', ['a']),
            ('## Allowed files\n- `a`\n-->\n- `/etc/passwd`\n', ['a']),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(legacy_allowed_paths(text), expected)
                self.assertEqual(pilot.allowed_paths(text), expected)
        tails = ('---', '***', '___', 'Notes:', 'More details follow.',
                 'Use the existing module.', 'For context, see below:')
        for tail in tails:
            text = f'## Allowed files\n- `a`\n\n{tail}\n\n- `b`\n'
            with self.subTest(tail=tail):
                self.assertEqual(legacy_allowed_paths(text), ['a'])
                self.assertEqual(pilot.allowed_paths(text), ['a'])
    def test_second_heading_refuses_at_heading_count_check(self):
        text = '## Allowed files\n- `a`\n\n## Allowed files\n- `b`\n'
        original = pilot.re.fullmatch
        def without_ambiguity(pattern, value, *args, **kwargs):
            if pattern == 'allowed files?':
                return None
            return original(pattern, value, *args, **kwargs)
        with patch.object(pilot.re, 'fullmatch', side_effect=without_ambiguity):
            with self.assertRaisesRegex(ValueError, '^allowed-files section not parseable$'):
                pilot.allowed_paths(text)
    def test_heading_source_line_must_be_exact(self):
        headings = (
            '## Allowed files ',
            ' ## Allowed files',
            '  ## Allowed files',
            '   ## Allowed files',
            '\t## Allowed files',
            'Allowed files\n-------------',
        )
        for heading in headings:
            text = heading + '\n- `a`\n'
            with self.subTest(heading=repr(heading)), self.assertRaisesRegex(
                ValueError, '^allowed-files section missing$'
            ):
                pilot.allowed_paths(text)
    def test_source_line_boundary_wins_over_overlong_item_map(self):
        original_parse = pilot.MarkdownIt.parse
        def widened_item_map(parser, source, env=None):
            tokens = original_parse(parser, source, env)
            item = next((token for token in tokens if token.type == 'list_item_open'))
            inline = next(
                token for token in tokens
                if token.type == 'inline' and token.map and token.map[0] == item.map[0]
            )
            item.map = [item.map[0], item.map[0] + 2]
            inline.map = [inline.map[0], inline.map[0] + 1]
            inline.children = [SimpleNamespace(type='code_inline', content='a', markup='`')]
            return tokens
        with patch.object(pilot.MarkdownIt, 'parse', widened_item_map):
            self.assertEqual(pilot.allowed_paths('## Allowed files\n- `a`\ntext\n'), ['a'])
    def test_inline_code_inside_parenthetical_suffix_is_kept(self):
        text = '## Allowed files\n- `a` (one-line `--stage-only` source assertion only)\n'
        self.assertEqual(pilot.allowed_paths(text), ['a'])
    def test_padded_code_span_refuses_instead_of_normalizing_path(self):
        text = '## Allowed files\n- ` a.txt `\n'
        self.assertEqual(legacy_allowed_paths(text), [' a.txt '])
        with self.assertRaisesRegex(ValueError, '^allowed-files section not parseable$'):
            pilot.allowed_paths(text)
    def test_mixed_and_indented_bullets(self):
        self.assertEqual(pilot.allowed_paths('## Allowed files\n- `a`\n* `b`\n'), ['a', 'b'])
        for marker in ('    - `a`', '\t- `a`'):
            with self.subTest(marker=repr(marker)), self.assertRaisesRegex(
                ValueError, '^allowed-files section not parseable$'
            ):
                pilot.allowed_paths('## Allowed files\n' + marker + '\n')
    def test_unicode_separator_between_path_and_note_keeps_legacy_boundary(self):
        text = '## Allowed files\n- `a.txt`\u2028(note)\n- `b.txt`\n'
        self.assertEqual(legacy_allowed_paths(text), ['a.txt'])
        with self.assertRaisesRegex(
            ValueError, '^allowed-files section not parseable$'
        ):
            pilot.allowed_paths(text)
    def test_token_map_uses_markdown_newline_model(self):
        for separator in ('\x0c', '\x85', '\u2028'):
            text = 'preamble' + separator + ' paragraph\n## Allowed files\n- `a`' + separator + '\n'
            with self.subTest(separator=repr(separator)):
                self.assertEqual(legacy_allowed_paths(text), ['a'])
                with self.assertRaisesRegex(ValueError, '^allowed-files section not parseable$'):
                    pilot.allowed_paths(text)
    def test_item_line_separators_match_legacy_refusal(self):
        separators = ('\x0b', '\x0c', '\x1c', '\x1d', '\x1e', '\x85', '\u2028', '\u2029')
        for separator in separators:
            cases = (
                ('code span', f'- `a{separator}b.py`'),
                ('parenthetical suffix', f'- `a.py` (x{separator}y)'),
            )
            for location, item in cases:
                text = '## Allowed files\n' + item + '\n'
                with self.subTest(separator=repr(separator), location=location):
                    self.assertEqual(result(pilot.allowed_paths, text), result(legacy_allowed_paths, text))
                    with self.assertRaisesRegex(ValueError, '^allowed-files section not parseable$'):
                        pilot.allowed_paths(text)
            with self.subTest(separator=repr(separator), location='after suffix'):
                text = f'## Allowed files\n- `a.py` (x){separator} trailing\n'
                self.assertEqual(legacy_allowed_paths(text), ['a.py'])
                with self.assertRaisesRegex(ValueError, '^allowed-files section not parseable$'):
                    pilot.allowed_paths(text)
    def test_generated_inputs_never_widen_legacy_paths(self):
        rng = random.Random(411412)
        atoms = ('- `a`', '* `b`', '- `c` (with `code`)', 'text', '-->',
                 '> quote', '```text', '```', '')
        for _ in range(500):
            body = '\n'.join(rng.choice(atoms) for _ in range(rng.randrange(1, 8)))
            separator = rng.choice(('', '\x0c', '\x85', '\u2028'))
            text = 'preamble' + separator + ' line\n## Allowed files\n' + body + '\n'
            old = result(legacy_allowed_paths, text)
            new = result(pilot.allowed_paths, text)
            if new[0] == 'paths':
                self.assertEqual(old[0], 'paths', text)
                self.assertLessEqual(set(new[1]), set(old[1]), text)
    def test_200_issue_body_acceptance_corpus_has_no_differences(self):
        cases = [f'## Allowed files\n{marker} `src/file-{i}.py`'
                 f'{" (note)" if i % 2 else ""}\n'
                 for i, marker in ((i, '-*'[i % 2]) for i in range(200))]
        differences = []
        for index, body in enumerate(cases):
            old = result(legacy_allowed_paths, body)[0] == 'paths'
            new = result(pilot.allowed_paths, body)[0] == 'paths'
            if old != new:
                differences.append((index, body, old, new))
        self.assertEqual(len(cases), 200)
        self.assertEqual(differences, [])
    def test_empty_allowlist_and_scan_refuse_like_legacy(self):
        for body in ('## Allowed files\n', '## Allowed files\n\nNotes\n'):
            with self.subTest(body=repr(body)):
                self.assertEqual(result(pilot.allowed_paths, body), result(legacy_allowed_paths, body))
                with self.assertRaises(ValueError):
                    pilot.allowed_paths(body)
        original = pilot.re.match
        def no_bullet_start(pattern, value, *args, **kwargs):
            if pattern == r'\s*[-*]\s':
                return None
            return original(pattern, value, *args, **kwargs)
        with patch.object(pilot.re, 'match', side_effect=no_bullet_start):
            with self.assertRaisesRegex(ValueError, '^allowed-files section not parseable$'):
                pilot.allowed_paths('## Allowed files\n- `a`\n')
    def test_duplicate_exact_heading_separated_by_carriage_return_refuses(self):
        text = '## Allowed files\r- `a`\r## Allowed files\r- `b`\r'
        with self.assertRaisesRegex(ValueError, '^allowed-files section not parseable$'):
            pilot.allowed_paths(text)
        self.assertEqual(pilot.allowed_paths('## Allowed files\r- `a`\r'), ['a'])
    def test_cr_only_body_uses_legacy_line_normalization(self):
        text = '## Allowed files\r- `a.py`\r- `b.py`\r'
        self.assertEqual(legacy_allowed_paths(text), ['a.py', 'b.py'])
        self.assertEqual(pilot.allowed_paths(text), ['a.py', 'b.py'])
    def test_malformed_list_item_refuses_before_policy_use(self):
        for item in ('- plain/path', '- `a` plus `b`', '- `a` suffix'):
            with self.subTest(item=item), self.assertRaisesRegex(ValueError, '^allowed-files section not parseable$'):
                pilot.allowed_paths('## Allowed files\n' + item + '\n')
        self.assertEqual(pilot.allowed_paths('## Allowed files\n- `a`\n  nested\n  - `b`\n'), ['a'])
    def test_path_policy_still_runs_after_token_extraction(self):
        allowed = pilot.allowed_paths('## Allowed files\n- `a.txt`\n')
        with self.assertRaises(ValueError):
            pilot.normalize({'files': ['other.txt'], 'approach': 'a', 'reuse': 'b', 'tests': ['c']}, allowed)
    def test_reviewed_prior_item_widenings_refuse(self):
        tails = ('- `b` bad\ncont', ' - |', ' -\t)', '- - `y`', '* * *\n-  `a.py`', '- ```\n```')
        for tail in tails:
            body = '## Allowed files\n- `a`\n' + tail + '\n'
            with self.subTest(tail=tail), self.assertRaisesRegex(ValueError, 'allowed-files section not parseable'):
                pilot.allowed_paths(body)
        for tail in ('plain text', '-->', '---', '***'):
            with self.subTest(tail=tail):
                self.assertEqual(pilot.allowed_paths('## Allowed files\n- `a`\n' + tail + '\n- `b`\n'), ['a'])
    def test_separator_split_headings_and_trailing_backtick_refuse(self):
        for separator in ('\x85', '\u2028', '\u2029'):
            body = '## Allowed files' + separator + '- `a.py`'
            with self.subTest(separator=repr(separator)), self.assertRaisesRegex(
                ValueError, 'allowed-files section missing'
            ):
                pilot.allowed_paths(body)
        with self.assertRaisesRegex(ValueError, 'allowed-files section not parseable'):
            pilot.allowed_paths('## Allowed files\n- `a.py`\n`\n')
    def test_MUTATION_DOUBLE_BACKTICK_is_rejected(self):
        with self.assertRaises(ValueError):
            pilot.allowed_paths('## Allowed files\n- `prior`\n- ``a``\n')
    def test_MUTATION_EMPTY_OR_MULTILINE_CODE_CONTENT_is_rejected(self):
        original = pilot.MarkdownIt
        for content, source in (('', 'a'), ('a\nb', 'a b')):
            class MutatedCode(original):
                def parse(self, text):
                    tokens = super().parse(text)
                    for token in tokens:
                        for child in token.children or []:
                            if child.type == 'code_inline':
                                child.content = content
                    return tokens
            pilot.MarkdownIt = MutatedCode
            with self.subTest(content=repr(content)), self.assertRaises(ValueError):
                pilot.allowed_paths(f'## Allowed files\n- `{source}`\n')
        self.addCleanup(setattr, pilot, 'MarkdownIt', original)
    def test_MUTATION_SUFFIX_grammar_rejects_attached_or_empty_space(self):
        with self.assertRaises(ValueError):
            pilot.allowed_paths('## Allowed files\n- `a`(x)\n')
        with self.assertRaises(ValueError):
            pilot.allowed_paths('## Allowed files\n- `a` (x(y))\n')
        self.assertEqual(pilot.allowed_paths('## Allowed files\n- `a` (x)\n'), ['a'])
    def test_parenthesized_note_preserves_legacy_markdown_markup(self):
        items = (
            '- `a` (reuse *existing* helper)',
            '- `a` (use **existing** helper)',
            '- `a` (reuse `existing_helper`)',
        )
        for item in items:
            with self.subTest(item=item):
                self.assertEqual(legacy_allowed_paths('## Allowed files\n' + item + '\n'), ['a'])
                self.assertEqual(pilot.allowed_paths('## Allowed files\n' + item + '\n'), ['a'])
    def test_MUTATION_nontext_suffix_children_refuse(self):
        items = (
            '- `a` (x) *em*',
            '- `a` (x)*em*',
            '- `a` (x)[l](u)',
            '- `a` (x)<b>',
            '- `a` [l](u)',
        )
        for item in items:
            with self.subTest(item=item), self.assertRaisesRegex(
                ValueError, '^allowed-files section not parseable$'
            ):
                pilot.allowed_paths('## Allowed files\n' + item + '\n')
    def test_MUTATION_nested_item_level_guard(self):
        original = pilot.MarkdownIt
        class NestedItemLevel(original):
            def parse(self, text):
                tokens = super().parse(text)
                item = next((token for token in tokens if token.type == 'list_item_open'))
                item.level += 1
                return tokens
        pilot.MarkdownIt = NestedItemLevel
        self.addCleanup(setattr, pilot, 'MarkdownIt', original)
        with self.assertRaises(ValueError):
            pilot.allowed_paths('## Allowed files\n- `a`\n')
    def test_MUTATION_nested_bullet_and_text_between_lists_refuse(self):
        items = ('- - `y`', '-\t- `y`', ' - `y`', '   * `y`', '    - `a`')
        for item in items:
            with self.subTest(item=item), self.assertRaises(ValueError):
                pilot.allowed_paths('## Allowed files\n- `prior`\n' + item + '\n')
        body = '## Allowed files\n- `a`\n\nNotes:\n\n- `b`\n'
        self.assertEqual(pilot.allowed_paths(body), ['a'])
    def test_MUTATION_item_map_cannot_hide_lazy_continuation(self):
        for tail in ('plain text', '-->'):
            with self.subTest(tail=tail):
                body = '## Allowed files\n- `prior`\n' + tail + '\n- `later`\n'
                self.assertEqual(pilot.allowed_paths(body), ['prior'])
        with self.assertRaises(ValueError):
            pilot.allowed_paths('## Allowed files\n- `prior`\n- `b` bad\ncont\n')
    def test_MUTATION_item_map_inline_must_match_item_start(self):
        original = pilot.MarkdownIt
        class ShiftedInlineMap(original):
            def parse(self, text):
                tokens = super().parse(text)
                item = next((token for token in tokens if token.type == 'list_item_open'))
                inline = next(
                    token for token in tokens
                    if token.type == 'inline' and token.children
                    and token.children[0].content == 'a'
                )
                inline.map = [item.map[0] + 1, item.map[0] + 2]
                return tokens
        pilot.MarkdownIt = ShiftedInlineMap
        self.addCleanup(setattr, pilot, 'MarkdownIt', original)
        with self.assertRaises(ValueError):
            pilot.allowed_paths('## Allowed files\n- `a`\n')
    def test_fixed_seed_100k_differential_has_no_new_acceptances(self):
        rng = random.Random(412)
        separators = ('\x0b', '\x0c', '\x1c', '\x1d', '\x1e', '\x85', '\u2028', '\u2029')
        atoms = (
            '- `a`', '* `b` (note)', '- - `y`', '-\t- `y`', '* * *', '-->',
            '- ``double``', '- `a`(x)', '- `a` (x) *em*', '- `a` [l](u)', 'plain text',
            ' - `indent`', '- `x` bad\ncont', '- `../x`',
            *(item.replace('X', s) for s in separators for item in ('- `aXb.py`', '- `a.py` (xXy)')),
        )
        widenings = []
        differences = {}
        for case in range(100000):
            rows = [rng.choice(atoms) for _ in range(rng.randint(1, 4))]
            heading = '## Allowed files'
            if case % 5 == 1:
                heading = '```markdown\n' + heading
                suffix = '\n```'
            else:
                suffix = ''
            if case % 5 == 2:
                marker = rng.choice(('- `a`', '* `b` (note)'))
                indent = '\t' if case % 10 == 2 else ' ' * rng.randint(1, 4)
                rows[0] = indent + marker
            elif case % 5 == 3:
                heading += '\u2028'
            elif case % 5 == 4:
                rows.append('`')
            body = heading + '\n' + '\n'.join(rows) + suffix
            old_result = result(legacy_allowed_paths, body)
            new_result = result(pilot.allowed_paths, body)
            old = old_result[1] if old_result[0] == 'paths' else None
            new = new_result[1] if new_result[0] == 'paths' else None
            if new is not None and old is None:
                widenings.append(body)
            elif new is not None and old is not None and (not set(new) <= set(old)):
                widenings.append(body)
            elif old is not None and new is None:
                if any((separator in row for separator in separators for row in rows)):
                    key = 'item-line-separator'
                elif body.startswith('```markdown'):
                    key = 'fenced-heading'
                elif '\u2028' in body:
                    key = 'separator-split-heading'
                elif re.search('(?m)^`\\s*$', body):
                    key = 'trailing-backtick-line'
                elif re.search('(?m)^(?: {1,4}|\\t)[-*]\\s', body):
                    key = 'indented-bullet'
                else:
                    key = 'unexpected'
                differences[key] = differences.get(key, 0) + 1
        report = dict(sorted(differences.items()))
        print(
            f'FIXED_SEED_DIFFERENTIAL inputs=100000 widenings={len(widenings)} '
            f'accept_to_refuse={report}'
        )
        self.assertEqual(widenings, [], widenings[:3])
        self.assertEqual(differences.get('unexpected', 0), 0)
        self.assertGreater(differences.get('item-line-separator', 0), 0)
