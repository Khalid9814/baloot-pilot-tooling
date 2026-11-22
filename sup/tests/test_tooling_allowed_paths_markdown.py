"""CommonMark structure checks for the issue allowlist parser."""
import re
import unittest

from sup.engine import tooling_pilot as pilot


def legacy_allowed_paths(text):
    """Stable pre-migration oracle; retain its exact refusal strings."""
    lines = text.splitlines()
    strict = [i for i, line in enumerate(lines) if line == '## Allowed files']
    if not strict:
        raise ValueError('allowed-files section missing')
    if len(strict) != 1:
        raise ValueError('allowed-files section not parseable')

    def label(line):
        core = re.sub(r'[\s_-]+', ' ', line.strip().strip('>#*_: \t')).lower()
        return re.fullmatch(r'allowed files?', core) is not None

    if any(label(line) for i, line in enumerate(lines) if i != strict[0]):
        raise ValueError('allowed-files section not parseable')
    allowed = []
    for line in lines[strict[0] + 1:]:
        if not line.strip():
            continue
        if not re.match(r'\s*[-*]\s', line):
            break
        match = re.fullmatch(r'\s*[-*]\s+`([^`\n]+)`(\s+\([^()\n]*\))?\s*', line)
        if not match:
            raise ValueError('allowed-files section not parseable')
        allowed.append(match.group(1))
    if not allowed:
        raise ValueError('allowed-files section not parseable')
    return allowed


CORPUS = [
    '## Allowed files\n- `a.txt`\n- `b.txt` (description)\n',
    '# Issue\n\n## Allowed files\n\n* `sup/engine/tooling_pilot.py`\n\nDone\n',
    '## allowed-files\n- `a`\n',
    '## Allowed files\n- a.txt\n',
    '## Allowed files\n- `a` extra\n',
    '## Allowed files\n- `a`\n\n## Allowed files\n- `b`\n',
    '## Allowed files ##\n- `a`\n',
    '## Allowed files\ntext\n- `a`\n',
    '## Allowed files\n- `a`\n- `b`\n\n## Other\n',
    '## Allowed files\n- `a`\n- `b` and more\n',
    '## Allowed files\n- `a`\n  continuation\n',
    '## Allowed files\n- `a` and `b`\n',
    '## Allowed files\n- `a`\n\nAllowed_files\n',
    '## Allowed files\n- `a` (ok)\n',
]


def result(parser, text):
    try:
        return ('paths', parser(text))
    except ValueError as exc:
        return ('error', str(exc))


class AllowedPathsMarkdown(unittest.TestCase):
    def test_markdown_parser_matches_legacy_corpus(self):
        for text in CORPUS:
            with self.subTest(text=text):
                self.assertEqual(result(pilot.allowed_paths, text),
                                 result(legacy_allowed_paths, text))

    def test_fenced_heading_is_not_a_section(self):
        text = '```markdown\n## Allowed files\n- `a`\n```\n'
        self.assertEqual(result(legacy_allowed_paths, text), ('paths', ['a']))
        self.assertEqual(result(pilot.allowed_paths, text),
                         ('error', 'allowed-files section missing'))

    def test_duplicate_and_ambiguous_headings_refuse(self):
        for text in ('## Allowed files\n- `a`\n\n## Allowed files\n- `b`\n',
                     '## Allowed files\n- `a`\n\nAllowed_files\n'):
            with self.subTest(text=text), self.assertRaisesRegex(
                    ValueError, '^allowed-files section not parseable$'):
                pilot.allowed_paths(text)

    def test_malformed_list_item_refuses_before_policy_use(self):
        for item in ('- plain/path', '- `a` plus `b`', '- `a` suffix', '- `a`\n  nested\n  - `b`'):
            with self.subTest(item=item), self.assertRaisesRegex(
                    ValueError, '^allowed-files section not parseable$'):
                pilot.allowed_paths('## Allowed files\n' + item + '\n')

    def test_path_policy_still_runs_after_token_extraction(self):
        allowed = pilot.allowed_paths('## Allowed files\n- `a.txt`\n')
        with self.assertRaises(ValueError):
            pilot.normalize({'files': ['other.txt'], 'approach': 'a',
                             'reuse': 'b', 'tests': ['c']}, allowed)


if __name__ == '__main__':
    unittest.main()
