"""Scope-gap delivery preserves exact paths and binds the central incident."""
import base64
import binascii
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import sys
import shlex

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sup.prep import scope_delivery
import owner_telegram


class ScopeDelivery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.paths = ['dir/a file;$(touch nope).py', 'src/b.py']
        self.incident = ('7 SCOPE_UPDATE_REQUIRED ' + '\n'.join(self.paths) + '\n').encode()
        (self.state/'ESCALATE-7').write_bytes(self.incident)

    def run_delivery(self, paths=None, receipt_status='sent'):
        paths = paths or self.paths
        payload = base64.b64encode('\n'.join(paths).encode()).decode()
        expected = json.dumps(sorted(paths), ensure_ascii=True)
        key = 'SCOPE-UPDATE pr=#7 paths=' + hashlib.sha256(expected.encode()).hexdigest()
        question = f'Add to EXPECTED_FILES for Khalid9814/baloot-platform #7: {expected}?'
        qid = hashlib.sha256(key.encode()).hexdigest()
        (self.state/'owner-telegram-state.json').write_text(json.dumps({'questions': {qid: dict(
            key=key, question=question, status=receipt_status, message_id=10,
            scope_incident_sha256=hashlib.sha256(self.incident).hexdigest())}}))
        receipt = dict(question_id=qid, message_id=10)
        with patch.object(scope_delivery.subprocess, 'run', return_value=type('Result', (), {
                'returncode': 0, 'stdout': json.dumps(receipt).encode()})()) as ask:
            result = scope_delivery.deliver(self.state, '7', payload, ['fake-owner-ask'])
        return result, ask, key, expected

    def test_scope_gap_uses_central_owner_ask(self):
        receipt, ask, key, question = self.run_delivery()
        self.assertEqual(ask.call_args.args[0], ['fake-owner-ask'])
        self.assertEqual(receipt['question_id'], hashlib.sha256(key.encode()).hexdigest())
        self.assertTrue(owner_telegram.pr_scope(json.loads((self.state/'owner-telegram-state.json').read_text())['questions'][receipt['question_id']]['question']))

    def test_scope_incident_digest_is_exact_written_bytes(self):
        receipt, _, _, _ = self.run_delivery()
        record=json.loads((self.state/'owner-telegram-state.json').read_text())['questions'][receipt['question_id']]
        self.assertEqual(record['scope_incident_sha256'], hashlib.sha256(self.incident).hexdigest())

    def test_scope_incident_digest_mismatch_is_refused_by_real_owner_ask(self):
        transport = lambda method, payload: dict(message_id=11, chat=dict(id=123), text=payload['text'])
        bridge = owner_telegram.Bridge(self.state, self.state/'ledger', self.state/'chain',
                                       self.state/'plan', self.state/'unused-config', transport=transport)
        payload = base64.b64encode('\n'.join(self.paths).encode()).decode()
        def real_ask(ask, **kw):
            request = bridge.ask(ask[-2], ask[-1])
            data = bridge.load()
            data['questions'][request['id']]['scope_incident_sha256'] = '0'*64
            bridge.save(data)
            return type('Result', (), {'returncode': 0,
                'stdout': json.dumps(dict(question_id=request['id'], message_id=request['message_id'])).encode()})()
        with patch.object(owner_telegram, 'config', return_value=('', 123)), \
             patch.object(scope_delivery.subprocess, 'run', side_effect=real_ask):
            with self.assertRaisesRegex(ValueError, 'scope incident receipt binding mismatch'):
                scope_delivery.deliver(self.state, '7', payload)
        record = json.loads((self.state/'owner-telegram-state.json').read_text())['questions']
        self.assertEqual(len(record), 1)
        self.assertNotEqual(next(iter(record.values()))['scope_incident_sha256'],
                            hashlib.sha256(self.incident).hexdigest())

    def test_paths_are_canonical_and_key_is_bound_to_exact_sorted_array(self):
        receipt, _, key, expected = self.run_delivery()
        record=json.loads((self.state/'owner-telegram-state.json').read_text())['questions'][receipt['question_id']]
        self.assertEqual(record['question'], f'Add to EXPECTED_FILES for Khalid9814/baloot-platform #7: {expected}?')
        self.assertEqual(key.rsplit('=', 1)[1], hashlib.sha256(expected.encode()).hexdigest())
        self.assertEqual(owner_telegram.pr_scope(record['question'])['paths'], sorted(self.paths))

    def test_receipt_question_id_must_match_canonical_key(self):
        self.run_delivery()
        payload = base64.b64encode('\n'.join(self.paths).encode()).decode()
        with patch.object(scope_delivery.subprocess, 'run', return_value=type('Result', (), {
                'returncode': 0, 'stdout': json.dumps(dict(question_id='0'*64, message_id=10)).encode()})()):
            with self.assertRaisesRegex(ValueError, 'receipt missing or mismatched'):
                scope_delivery.deliver(self.state, '7', payload, ['fake-owner-ask'])

    def test_noncanonical_base64_is_rejected(self):
        self.incident = b'7 SCOPE_UPDATE_REQUIRED a.py\n'
        (self.state/'ESCALATE-7').write_bytes(self.incident)
        payload = base64.b64encode(b'a.py').decode()+'\n'
        with patch.object(scope_delivery.subprocess, 'run') as ask:
            with self.assertRaises(binascii.Error):
                scope_delivery.deliver(self.state, '7', payload)
        ask.assert_not_called()

    def test_refusal_and_missing_receipt_fail_closed(self):
        with self.assertRaisesRegex(ValueError, 'refused'):
            self.run_delivery(receipt_status='refused')
        with patch.object(scope_delivery.subprocess, 'run', return_value=type('Result', (), {
                'returncode': 1, 'stdout': b''})()):
            with self.assertRaisesRegex(ValueError, 'refused'):
                scope_delivery.deliver(self.state, '7', base64.b64encode('\n'.join(self.paths).encode()).decode())

    def test_changed_paths_and_invalid_pr_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'differs'):
            self.run_delivery(['different.py'])
        with self.assertRaisesRegex(ValueError, 'differs'):
            self.run_delivery(self.paths+['extra.py'])
        with self.assertRaisesRegex(ValueError, 'invalid PR'):
            scope_delivery.deliver(self.state, '0', base64.b64encode(b'a.py').decode(), ['unused'])

    def test_dot_directory_is_not_a_safe_scope_path(self):
        with self.assertRaisesRegex(ValueError, 'invalid scope paths'):
            scope_delivery.canonical_paths(b'.')

    def test_no_scope_gap_makes_no_owner_call(self):
        (self.state/'ESCALATE-7').unlink()
        with patch.object(scope_delivery.subprocess, 'run') as ask:
            with self.assertRaisesRegex(ValueError, 'missing'):
                scope_delivery.deliver(self.state, '7', base64.b64encode(b'a.py').decode())
        ask.assert_not_called()

    def test_lifecycle_dispatch_transports_literal_paths_on_stdin(self):
        claims = Path(__file__).resolve().parents[1] / 'prep/claims.sh'
        capture = self.state/'payload'
        paths = 'dir/a file;$(touch nope).py\nsrc/b.py'
        script = (f"source {str(claims)!r}; D={str(Path(__file__).resolve().parents[2])!r}; "
                  f"S={str(self.state)!r}; python3() {{ cat > {str(capture)!r}; }}; "
                  'lifecycle ask-scope 7 "$SCOPE_PATHS"')
        result = subprocess.run(['bash', '-c', script], capture_output=True, text=True,
                                env=dict(os.environ, BALOOT_HOST='khalidWorks', SCOPE_PATHS=paths), check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(base64.b64decode(capture.read_bytes(), validate=True).decode(), paths)

    def test_sknana_lifecycle_dispatch_keeps_paths_off_ssh_argv(self):
        claims = Path(__file__).resolve().parents[1] / 'prep/claims.sh'
        ssh = self.state/'ssh'
        args = self.state/'ssh-args'
        capture = self.state/'payload'
        ssh.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$SSH_ARGS"\ncat > "$PAYLOAD"\nprintf "{}\\n"\n')
        ssh.chmod(0o755)
        paths = 'dir/a file;$(touch nope).py\nsrc/b.py'
        script = (f"source {shlex.quote(str(claims))}; D={shlex.quote(str(Path(__file__).resolve().parents[2]))}; "
                  f"S={shlex.quote(str(self.state))}; KW_S={shlex.quote(str(self.state/'baloot-state'))}; "
                  'BALOOT_HOST=sknana; KW_SSH=ssh; lifecycle ask-scope 7 "$SCOPE_PATHS"')
        result = subprocess.run(['bash', '-c', script], capture_output=True, text=True,
                                env=dict(os.environ, PATH=str(self.state)+':'+os.environ['PATH'],
                                         SSH_ARGS=str(args), PAYLOAD=str(capture), SCOPE_PATHS=paths), check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = args.read_text().splitlines()
        self.assertEqual(len(argv), 1)
        self.assertNotIn(paths, argv[0])
        self.assertEqual(base64.b64decode(capture.read_bytes(), validate=True).decode(), paths)

    def run_repair_caller(self, scoped_paths):
        repair = Path(__file__).resolve().parents[1] / 'prep/repair-rounds.sh'
        script = f'''source {shlex.quote(str(repair))}
D={shlex.quote(str(Path(__file__).resolve().parents[2]))}; W={shlex.quote(str(self.state))}; S=$W; R=owner/repo
mkdir -p "$S" "$W/.autopilot"; printf 'evidence\\n' > "$W/.autopilot/fix-evidence.md"
cd "$W"; events="$W/caller-events"; : > "$events"; rm -f "$S/ESCALATE-7"
claim_fence() {{ :; }}; mirror_esc() {{ echo mirror >> "$events"; }}
log() {{ echo "$*" >> "$events"; }}
lifecycle() {{
  case "$1" in
    state) printf '{{"signature":"old","regate":""}}' ;;
    ask-scope) echo "ask-scope $2 $3" >> "$events"; test -s "$S/ESCALATE-$2" ;;
    *) echo "unexpected $*" >&2; return 9 ;;
  esac
}}
gh() {{ echo gh "$*" >> "$events"; }}
git() {{ echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa; }}
nochange_main_defect() {{ return 1; }}
python3() {{
  if [[ "$1" == "$D/sup/nochange_preflight.py" ]]; then
    case "$2" in signature) echo bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb;;
      stale) return 1;; scope) printf '%s' "$SCOPE_OUTPUT";; esac
  else command python3 "$@"; fi
}}
nochange_prelaunch 7 branch
'''
        return subprocess.run(['bash', '-c', script], capture_output=True, text=True,
                              env=dict(os.environ, SCOPE_OUTPUT=scoped_paths), timeout=60)

    def test_repair_round_scope_gap_calls_lifecycle_after_writing_exact_incident(self):
        paths = 'scripts/a file.py\nsrc/b.py\n'
        result = self.run_repair_caller(paths)
        self.assertEqual(result.returncode, 1, result.stderr)
        events = (self.state/'caller-events').read_text()
        self.assertIn('mirror\n', events)
        self.assertIn('ask-scope 7 scripts/a file.py\nsrc/b.py', events)
        self.assertLess(events.index('mirror'), events.index('ask-scope'))
        self.assertEqual((self.state/'ESCALATE-7').read_text(),
                         '7 SCOPE_UPDATE_REQUIRED scripts/a file.py\nsrc/b.py\n')

    def test_repair_round_empty_scope_does_not_ask(self):
        result = self.run_repair_caller('')
        self.assertEqual(result.returncode, 0, result.stderr)
        events = (self.state/'caller-events').read_text()
        self.assertNotIn('ask-scope', events)
        self.assertFalse((self.state/'ESCALATE-7').exists())



if __name__ == '__main__':
    unittest.main()
