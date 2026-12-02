"""Keep the operator guide aligned with landed owner Telegram behavior."""
from pathlib import Path
import unittest

from markdown_it import MarkdownIt

# LIBRARY_ADMISSION: Markdown parsing | markdown-it-py@3.0.0 |
#   MarkdownIt('commonmark').parse | markdown-it-py 3.0.0 docs, checked 2026-12-02 |
#   test_owner_telegram_guide.py

SUP = Path(__file__).resolve().parents[1]
GUIDE = SUP / 'owner-telegram.md'


def cited_sup_paths(markdown):
    cited = []
    for block in MarkdownIt('commonmark').parse(markdown):
        if block.type != 'inline':
            continue
        for token in block.children or []:
            if token.type == 'code_inline' and token.content.startswith('sup/'):
                cited.append(token.content)
    return cited


class OwnerTelegramGuide(unittest.TestCase):
    def test_no_stale_open_markers(self):
        text = GUIDE.read_text()
        for marker in ('A3-06 remains open', 'A3-08 remains open'):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, text)

    def test_cited_sup_paths_exist(self):
        text = GUIDE.read_text()
        cited = cited_sup_paths(text)
        missing = [path for path in cited if not (SUP.parent / path).exists()]
        self.assertEqual(missing, [])

    def test_inline_code_sup_path_is_cited(self):
        markdown = 'See `README.md` and `sup/example.py`.'
        self.assertEqual(cited_sup_paths(markdown), ['sup/example.py'])

    def test_fenced_sup_path_is_not_cited(self):
        markdown = '```text\n`sup/example.py`\n```'
        self.assertEqual(cited_sup_paths(markdown), [])

    def test_escaped_backticks_do_not_create_a_citation(self):
        markdown = r'Escaped \`sup/example.py\` text.'
        self.assertEqual(cited_sup_paths(markdown), [])

    def test_double_backtick_code_span_is_cited(self):
        self.assertEqual(cited_sup_paths('See ``sup/example.py``.'), ['sup/example.py'])

    def test_plain_text_sup_path_is_not_cited(self):
        self.assertEqual(cited_sup_paths('sup/example.py.'), [])

    def test_stalled_alert_documented(self):
        self.assertIn('sup/watchdog_parts/owner_operations.py', GUIDE.read_text())
