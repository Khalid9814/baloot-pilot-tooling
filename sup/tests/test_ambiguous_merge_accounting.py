"""F14: a lost merge response must still reach normal completion accounting."""
# LIBRARY_ADMISSION: fixtures | Python@3.12 stdlib | pathlib/subprocess/tempfile | docs 2026-11-25 | test_ambiguous.py
from pathlib import Path
import subprocess
import tempfile
import unittest

from sup.checks.baloot_source import read_baloot

ROOT = Path(__file__).resolve().parents[2]
SOURCE = read_baloot(ROOT / 'baloot.sh')


class AmbiguousMergeAccounting(unittest.TestCase):
    def test_confirmed_ambiguous_merge_retains_slot_until_count_and_tracker(self):
        start = SOURCE.index('    if [ "$(gh api "repos/$R/pulls/$pr" --jq .merged')
        ambiguous = SOURCE[start:SOURCE.index('    _mf=', start)]
        start = SOURCE.index('  if [ "$state" = MERGED ]; then')
        normal = SOURCE[start:SOURCE.index('  if [ "$state" = CLOSED ];', start)]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            work = root / 'work'
            (work / 'repo').mkdir(parents=True)
            installed = root / 'installed'
            cli = installed / 'sup' / 'task_close'
            cli.mkdir(parents=True)
            (cli / 'cli.py').write_text('raise SystemExit(0)\n')
            values = {
                'current': f'7 {work}',
                'merged': '0',
                'fix': '1',
                'reviewed': 'head',
            }
            for name, value in values.items():
                (root / name).write_text(value)
            pre = '''S="$1"
D="$1/installed"
W="$1/work"
pr=7
R=fixture
GOAL=10
state=MERGED
log() {
  echo "$*" >> "$S/events"
}
tg() {
  echo notify >> "$S/events"
}
gh() {
  case "$*" in
    *repos/*/pulls/*--jq\ .merged*) echo true ;;
    *--jq*) echo false ;;
    *) echo '{"state":"MERGED","headRefOid":"head"}' ;;
  esac
}
slot_merge_reconcile() {
  echo reconcile >> "$S/events"
}
systemd-run() {
  echo tracker >> "$S/events"
}
'''

            def run(code):
                return subprocess.run(
                    ['bash', '-c', pre + code, '_', str(root)],
                    capture_output=True,
                    text=True,
                )

            result = run(ambiguous)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((root / 'current').exists())
            self.assertEqual((root / 'merged').read_text(), '0')
            events = (root / 'events').read_text().splitlines()
            self.assertEqual(events.count('reconcile'), 1)
            tick = '[ -s "$S/current" ] || exit 0\nmerged=$(cat "$S/merged")\n' + normal
            result = run(tick)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((root / 'current').exists())
            self.assertEqual((root / 'merged').read_text().strip(), '1')
            events = (root / 'events').read_text().splitlines()
            self.assertEqual(events.count('tracker'), 1)
            run(tick)
            self.assertEqual((root / 'merged').read_text().strip(), '1')
            events = (root / 'events').read_text().splitlines()
            self.assertEqual(events.count('tracker'), 1)


if __name__ == '__main__':
    unittest.main()
