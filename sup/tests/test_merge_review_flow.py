from pathlib import Path
import os; from sup.checks.baloot_source import read_baloot
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
class MergeReviewTests(unittest.TestCase):
 def test_actual_review_dispatch_uses_readonly_flow(self):
  text=read_baloot(ROOT/'baloot.sh')
  function=text[text.index('codex_run() {'):text.index('\n}\n',text.index('codex_run() {'))+3]
  line=next(l.strip() for l in text.splitlines() if 'CODEX_MODEL=$rm_try codex_run' in l)
  with tempfile.TemporaryDirectory() as t:
   p=Path(t)/'timeout';p.write_text('#!/bin/sh\ncat >/dev/null\nprintf "%s\n" "$@" > "$CAPTURE"\n');p.chmod(0o755)
   (Path(t)/'rules').mkdir()
   for name in ('reuse-before-invent.md','library-docs.md','heavy-check-lock.md','standing-lessons.md'):
    (Path(t)/'rules'/name).write_text('fixture')
   (Path(t)/'review.md').write_text('review fixture')
   env=dict(os.environ,PATH=t+':'+os.environ['PATH'],CAPTURE=t+'/args')
   # Keep the real conditional callsite balanced; a failed launcher remains a
   # failed test rather than becoming success through the wrapper's final fi.
   self.assertTrue(line.startswith('if ') and line.endswith('; then'))
   script='W='+t+'; D='+t+'; S='+t+'; MODEL=fixture; rm_try=fixture; DOCS_FLAGS=(); '+function+'\n'+line+'\n:; else exit "$?"; fi\n'
   subprocess.run(['bash','-c',script],env=env,check=True)
   argv=Path(t+'/args').read_text().splitlines()
   self.assertEqual(argv[argv.index('--flow')+1],'prep-review')
   self.assertEqual(argv[argv.index('-s')+1],'read-only')
