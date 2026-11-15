"""Hosted private journal/actual prep consumer tests; no application/model calls."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('prep_journal_fixture', SUP/'prep/journal.py')
journal = importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(journal)


class PrepJournal(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name);self.addCleanup(self.writable)
        self.state = self.root/'state';self.state.mkdir();self.source = self.state/'JOURNAL.md'

    def writable(self):
        for parent, _, _ in os.walk(self.root, followlinks=False):Path(parent).chmod(0o700)

    def work(self, name='run'):
        work = self.root/name;(work/'repo/.autopilot').mkdir(parents=True);return work

    def cli(self, *args):
        return subprocess.run([sys.executable, '-B', str(SUP/'prep/journal.py'), *map(str, args)],
                              capture_output=True, timeout=15)

    def capture(self, work, pr='7'):
        result = self.cli('capture', self.state, work, pr)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        token = result.stdout.decode().strip();base = work/'supervisor-journal'/token.split(':')[0]
        return token, json.loads((base/'capture.json').read_bytes()), base

    def test_missing_zero_whitespace_and_current_are_identified_without_empty_success(self):
        for index, value in enumerate((None, b'', b' \r\n\t', '2026-11-15 #7 أصلح السبب\n'.encode())):
            if value is not None:self.source.write_bytes(value)
            work = self.work(str(index));token, record, base = self.capture(work)
            expected = 'missing' if value is None else 'empty' if not value.strip() else 'available'
            self.assertEqual(record['status'], expected)
            result = self.cli('render', work, token);self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertIn(('Status: '+expected).encode(), result.stdout)
            self.assertTrue(result.stdout);self.assertIn(b'NOT complete history', result.stdout)
            if value is None:
                self.assertIsNone(record['artifact']);self.assertIsNone(record['artifact_sha256'])
            else:
                self.assertTrue(record['full']);self.assertEqual((base/'JOURNAL.raw').read_bytes(), value)
                self.assertEqual(record['artifact_sha256'], journal.digest(value))
            self.assertFalse(record['selection']['complete_history'])

    def test_exact_pr_relevance_bounded_unicode_and_raw_links_are_not_rewritten(self):
        lines = ['2026-11-15 #7 '+('ع'*12000)+' [raw](../still/raw.md)', '2026-11-15 #70 foreign']
        lines += ['2026-11-15 global '+str(n) for n in range(80)]
        value = ('\r\n'.join(lines)+'\r\n').encode();self.source.write_bytes(value)
        work = self.work();token, record, base = self.capture(work)
        context = journal.render(work, token);context.decode('utf-8')
        self.assertLessEqual(len(context), journal.VIEW_BYTES)
        self.assertEqual(record['selection']['matched'], 1)
        self.assertLessEqual(len(record['selection']['selected']), 30)
        self.assertTrue(record['selection']['clipped']);self.assertGreater(record['selection']['omitted'], 0)
        self.assertEqual((base/'JOURNAL.raw').read_bytes(), value)
        self.assertIn(b'excerpt; see full raw line', context)
        self.assertNotIn(b'](../still/raw.md)', context)

    def test_new_task_recent_context_does_not_guess_a_pr(self):
        self.source.write_text('\n'.join('2026-11-15 #'+str(n)+' action' for n in range(80)))
        work = self.work();token, record, _ = self.capture(work, '')
        self.assertIsNone(record['pr']);self.assertEqual(record['selection']['matched'], 0)
        self.assertEqual(len(record['selection']['selected']), 30)
        self.assertIn(b'none; recent global context', journal.render(work, token))

    def test_nonregular_leaf_and_invalid_utf8_never_use_an_alternative_ledger(self):
        (self.state/'ledger.md').write_text('not the declared journal')
        (self.state/'claude-ledger.md').write_text('also not a substitute')
        for index, kind in enumerate(('fifo', 'directory', 'symlink', 'encoding')):
            if kind == 'fifo':os.mkfifo(self.source)
            elif kind == 'directory':self.source.mkdir()
            elif kind == 'symlink':self.source.symlink_to(self.state/'ledger.md')
            else:self.source.write_bytes(b'\xffinvalid')
            try:
                work = self.work(str(index));token, record, base = self.capture(work)
                self.assertEqual(record['status'], 'unavailable')
                self.assertEqual(record['reason'], 'invalid_encoding' if kind == 'encoding' else 'nonregular')
                self.assertNotIn(b'not the declared journal', journal.render(work, token))
                if kind == 'encoding':self.assertEqual((base/'JOURNAL.raw').read_bytes(), b'\xffinvalid')
                else:self.assertFalse(record['full'])
            finally:
                if self.source.is_dir() and not self.source.is_symlink():self.source.rmdir()
                else:self.source.unlink()

    def test_code_owned_runtime_root_alias_uses_actual_regular_source(self):
        self.source.write_text('2026-11-15 #7 valid\n');alias = self.root/'runtime-alias';alias.symlink_to(self.state)
        work = self.work();token = journal.capture(alias, work, 7)
        record = json.loads((work/'supervisor-journal'/token.split(':')[0]/'capture.json').read_bytes())
        self.assertEqual(record['actual_source'], str(self.source))
        self.assertIn(b'valid', journal.render(work, token))

    def test_observed_size_limit_refuses_without_a_truncated_full_artifact(self):
        self.source.write_bytes(b'0123456789');work = self.work()
        with patch.object(journal, 'MAX_SOURCE', 4):token = journal.capture(self.state, work, 7)
        record = json.loads((work/'supervisor-journal'/token.split(':')[0]/'capture.json').read_bytes())
        self.assertEqual(record['reason'], 'size_limit');self.assertFalse(record['full'])
        self.assertIsNone(record['artifact']);self.assertIn(b'unavailable', journal.render(work, token))

    def test_source_read_deadline_and_actual_mutation_keep_partial_unavailable(self):
        self.source.write_bytes(b'old bytes');original = os.fdopen
        class ReadAdapter:
            def __init__(adapter, stream, mode):adapter.stream = stream;adapter.mode = mode;adapter.done = False
            def __getattr__(adapter, key):return getattr(adapter.stream, key)
            def read(adapter, size):
                if not adapter.done:
                    adapter.done = True
                    if adapter.mode == 'slow':time.sleep(0.1)
                    else:self.source.write_bytes(b'new producer bytes remain')
                return adapter.stream.read(size)
        for mode in ('slow', 'change'):
            self.source.write_bytes(b'old bytes');work = self.work(mode)
            def opened(*args, **kwargs):
                stream = original(*args, **kwargs)
                return ReadAdapter(stream, mode) if kwargs.get('buffering') == 0 else stream
            with patch.object(journal, 'READ_SECONDS', 0.01), patch.object(journal.os, 'fdopen', side_effect=opened):
                token = journal.capture(self.state, work, 7)
            record = json.loads((work/'supervisor-journal'/token.split(':')[0]/'capture.json').read_bytes())
            self.assertEqual(record['reason'], 'time_limit' if mode == 'slow' else 'changed')
            self.assertFalse(record['full']);self.assertEqual(record['artifact'], 'JOURNAL.partial')
            self.assertIn(b'unavailable', journal.render(work, token))
            self.assertEqual(signal.getitimer(signal.ITIMER_REAL)[0], 0)
        self.assertEqual(self.source.read_bytes(), b'new producer bytes remain')

    def test_read_permission_failure_is_explicit_and_does_not_change_source(self):
        self.source.write_bytes(b'2026-11-15 #7 retained')
        original = journal.os.open
        def opened(path, *args, **kwargs):
            if path == 'JOURNAL.md':raise PermissionError('private fixture denial')
            return original(path, *args, **kwargs)
        work = self.work()
        with patch.object(journal.os, 'open', side_effect=opened):token = journal.capture(self.state, work, 7)
        record = json.loads((work/'supervisor-journal'/token.split(':')[0]/'capture.json').read_bytes())
        self.assertEqual(record['status'], 'unavailable');self.assertEqual(record['reason'], 'unreadable')
        self.assertEqual(self.source.read_bytes(), b'2026-11-15 #7 retained')

    def test_raw_view_and_consistent_manifest_tamper_refuse_with_original_token(self):
        self.source.write_bytes(b'2026-11-15 #7 retained\n')
        for kind in ('raw', 'view', 'manifest'):
            work = self.work(kind);token, record, base = self.capture(work)
            path = base/'JOURNAL.raw' if kind == 'raw' else work/'repo/.autopilot/supervisor-journal.md' if kind == 'view' else base/'capture.json'
            path.chmod(0o600)
            if kind == 'manifest':record['reason'] = 'rewritten';path.write_bytes(journal.encoded(record))
            else:path.write_bytes(b'tampered')
            with self.assertRaises(ValueError):journal.render(work, token)
            self.assertTrue(path.exists());self.assertIn(b'tamper' if kind != 'manifest' else b'rewritten', path.read_bytes())

    def test_repeated_capture_does_not_overwrite_a_prior_context(self):
        self.source.write_text('2026-11-15 #7 one\n');work = self.work();token, _, _ = self.capture(work)
        context = journal.render(work, token);self.source.write_text('2026-11-15 #7 two\n')
        with self.assertRaises(FileExistsError):journal.capture(self.state, work, 7)
        self.assertEqual(journal.render(work, token), context)

    def make_runs(self, pilot):
        (pilot/'baloot-runs').mkdir()

    def test_actual_clone_select_task_and_repair_prompt_use_same_verified_capture(self):
        # Inert transport/resource/chooser adapters replace only external effects.
        # The clone module, chooser module, helper and repair prompt fragment are
        # the actual production bytes, not mirrored test implementations.
        pilot = self.root/'pilot';state = pilot/'baloot-state';state.mkdir(parents=True)
        self.make_runs(pilot);(pilot/'sup').mkdir();code = self.root/'code'
        (code/'sup/prep').mkdir(parents=True);shutil.copy2(SUP/'prep/journal.py', code/'sup/prep/journal.py')
        (code/'sup/resource-lifetime.sh').write_text('resource_lease() { return 0; }\n')
        (pilot/'sup/preparation_stage.py').write_text('import subprocess,sys\nraise SystemExit(subprocess.call(sys.argv[4:]) if sys.argv[2]=="clone" else 0)\n')
        script = '''set -eu
D=$PILOT; S=$D/baloot-state; SLOT=1; fixpr=7; adopt=''; R=private/fixture
log() { :; }; ensure_draft() { return 0; }; gh() { return 0; }
_gh_call() { mkdir -p "$4" "$(dirname "$4")/gitdir"; }; export -f _gh_call
. "$ACTUAL_SUP/prep/clone.sh"
printf '%s\\n' "$W" "$JOURNAL_CAPTURE"
'''
        env = dict(os.environ, PILOT=str(pilot), PREP_SOURCE_ROOT=str(code), ACTUAL_SUP=str(SUP), BALOOT_HOST='khalidWorks',
                   PRIO_ORIGIN='', EVIDENCE_RETIRED='0')
        result = subprocess.run(['bash', '-c', script], env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        work, token = result.stdout.strip().splitlines()[-2:];work = Path(work)
        context = journal.render(work, token);self.assertIn(b'Status: missing', context)
        select = '''set -u
D=$PILOT; S=$D/baloot-state; SLOT=1; QUEUE_SLOT=1; DED=''; DED_PRIO=''; cap=0; R=private/fixture
log() { :; }; bail() { echo "$*" >&2; exit 1; }; gh() { echo 'private PR state'; }; nice() { echo NO_TASK; }
. "$ACTUAL_SUP/prep/select-task.sh"
'''
        env.update(W=str(work), JOURNAL_CAPTURE=token)
        result = subprocess.run(['bash', '-c', select], env=env, cwd=work/'repo', capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertIn(context.rstrip(), (work/'repo/.autopilot/github-state.md').read_bytes())
        source = (SUP/'prep/repair-existing.sh').read_text()
        start = source.index('  # Journal context is verified')
        end = source.index("  printf '%s\\n' 'MANDATORY: end this round", start)
        fragment = self.root/'actual-repair-prompt.sh';fragment.write_text(source[start:end])
        prompt = '''set -eu
D=$PILOT; fixpr=7; br=private; GATE_PROMPT=''; R=private/fixture
gh() { echo 'private PR body'; }; bail() { echo "$*" >&2; exit 1; }
. "$PROMPT_FRAGMENT"
'''
        env['PROMPT_FRAGMENT'] = str(fragment)
        result = subprocess.run(['bash', '-c', prompt], env=env, cwd=work/'repo', capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertIn(context.rstrip(), (work/'fix.md').read_bytes())
        (work/'fix.md').unlink();view = work/'repo/.autopilot/supervisor-journal.md'
        view.chmod(0o600);view.write_bytes(b'changed')
        result = subprocess.run(['bash', '-c', prompt], env=env, cwd=work/'repo', capture_output=True, text=True, timeout=20)
        self.assertNotEqual(result.returncode, 0);self.assertFalse((work/'fix.md').exists())


if __name__ == '__main__':unittest.main()
