"""UnholdSync: sync unhold methods; dependencies resolve through the public entry."""


class SyncUnholdMethods:
    def test_exact_sync_refusal_explains_mismatch_without_labels_or_raw_receipt(self):
        from sup.tests.c2_fixture_runtime import install as runtime
        for failure in ('revision', 'generation', 'stale', 'failed', 'duplicate', 'malformed'):
            with self.subTest(failure=failure), self._test_api.tempfile.TemporaryDirectory() as d:
                root = self._test_api.Path(d); pilot = root/'baloot-autopilot3'; state = pilot/'baloot-state'
                state.mkdir(parents=True); runtime(pilot/'sup')
                (state/'evidence-7.md').write_text('unchanged authoritative evidence')
                commands = root/'codex-tasks/sknana-cmd'; commands.mkdir(parents=True)
                bins = root/'bin'; bins.mkdir()
                for name, body in {'git': 'echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n',
                                   'gh': '''case "$*" in
  'pr view '*) printf '%s\\n' '{"state":"OPEN","labels":[{"name":"autopilot:needs-fix"}]}' ;;
  'pr edit '*) touch "$TEST_LABEL_WRITES" ;;
esac
'''}.items():
                    p = bins/name; p.write_text('#!/bin/bash\n'+body); p.chmod(0o755)
                sleeper = bins/'sleep'
                sleeper.write_text('#!'+self._test_api.sys.executable+'\n'+'''import json,os,time
from pathlib import Path
failure=os.environ['TEST_FAILURE']
for command in Path(os.environ['TEST_COMMANDS']).glob('*.cmd'):
    _,pr,revision,generation=command.read_text().split()
    row=dict(version=1,status='ok',observed=time.time(),state_revision='a'*64,
             code_generation=generation,pr_revisions={pr:revision},reason='PRIVATE_RECEIPT_TEXT')
    if failure=='revision':row['pr_revisions'][pr]='b'*64
    elif failure=='generation':row['code_generation']='c'*64
    elif failure=='stale':row['observed']-=721
    elif failure=='failed':row['status']='failed'
    line='SYNC-RESULT: '+json.dumps(row)+'\\n'
    if failure=='duplicate':line+=line
    elif failure=='malformed':line='SYNC-RESULT: {\\n'
    command.with_suffix('.out').write_text(line)
'''); sleeper.chmod(0o755)
                script = root/'unhold.sh'
                script.write_text((self._test_api.SUP/'unhold.sh').read_text().replace('/home/khalid/work', str(root)))
                env = dict(self._test_api.os.environ, PATH=str(bins)+':'+self._test_api.os.environ['PATH'], TEST_COMMANDS=str(commands),
                           TEST_FAILURE=failure, TEST_LABEL_WRITES=str(root/'labels'))
                r = self._test_api.subprocess.run(['bash', str(script), '7'], env=env, capture_output=True, text=True, timeout=15)
                self.assertEqual(r.returncode, 3, r.stdout+r.stderr)
                self.assertFalse((root/'labels').exists())
                self.assertIn('release deferred', r.stderr)
                self.assertNotIn('PRIVATE_RECEIPT_TEXT', r.stderr)
                if failure in ('duplicate', 'malformed'):
                    self.assertIn('sync exact snapshot unavailable or malformed', r.stderr)
                else:
                    self.assertIn('sync exact snapshot refused for PR #7', r.stderr)
                    request = next(commands.glob('*.cmd')).read_text().split()
                    self.assertIn('expected_revision='+request[2], r.stderr)
                    self.assertIn('expected_generation='+request[3], r.stderr)
                    if failure=='revision': self.assertIn('received_revision='+('b'*64), r.stderr)
                    elif failure=='generation': self.assertIn('received_generation='+('c'*64), r.stderr)
                    elif failure=='stale': self.assertIn('required -120..720', r.stderr)
                    else: self.assertIn('status=failed', r.stderr)

    def test_release_lock_timeout_has_diagnostic(self):
        from sup.tests.test_audit8_b9_shell import Unhold as Fixture
        fixture = Fixture(); fixture.setUp()
        try:
            flock = fixture.root/'bin/flock'; flock.write_text('#!/bin/bash\nexit 1\n'); flock.chmod(0o755)
            r = fixture.run_('7', 'prepared')
            self.assertEqual(r.returncode, 3, r.stdout+r.stderr)
            self.assertIn('prep claim lock timeout; release deferred', r.stderr)
            self.assertFalse((fixture.root/'baloot-state/calls').exists())
        finally: fixture.doCleanups()

    def test_bound_release_rejects_changes_even_before_first_sync_revision(self):
        import hashlib
        from sup.tests.test_audit8_b9_shell import Unhold as Fixture
        for change in ('grant', 'epoch', 'open-incident', 'handled-bytes'):
            with self.subTest(change=change):
                fixture = Fixture(); fixture.setUp()
                try:
                    state = fixture.root/'baloot-state'; identity = 'a'*64
                    row = dict(epoch=1, count=0, signature='', regate='', stopped=False, grant=identity)
                    from pr_lifecycle import save_release
                    handled = state/'ESCALATE-7.handled-telegram-10'
                    incident = state/'ESCALATE-7'; incident.write_text('approved incident')
                    digest = hashlib.sha256(incident.read_bytes()).hexdigest()
                    marker = dict(operation='continue', repo='Khalid9814/baloot-platform', pr=7,
                                  checkpoint=0, allowance=3, evidence_url='fixture')
                    (state/'owner-continue-7').write_text(self._test_api.json.dumps(marker))
                    (state/'owner-grants').mkdir()
                    (state/'owner-grants'/f'continue-7-{identity}.json').write_text(self._test_api.json.dumps(marker))
                    save_release(state,7,dict(operation='continue',grant=identity,epoch=1,
                        handled=handled.name,escalation_sha256=digest,phase='prepared'))
                    if change == 'grant': row['grant'] = 'b'*64
                    elif change == 'epoch': row['epoch'] = 2
                    elif change == 'open-incident': (state/'ESCALATE-7').write_text('new incident')
                    else: handled.write_text('new archived incident')
                    (state/'pr-lifecycle-7.json').write_text(self._test_api.json.dumps(row))
                    r = fixture.run_('7', 'needs-fix', identity, '1', handled.name, digest,
                                     'continue', '__SOURCE_GENERATION__')
                    self.assertEqual(r.returncode, 3, r.stdout+r.stderr)
                    self.assertIn('release binding changed', r.stderr)
                    self.assertFalse((fixture.root/'baloot-state/calls').exists())
                finally: fixture.doCleanups()

    def test_github_exit_3_after_mutation_boundary_is_uncertain_not_retryable(self):
        from sup.tests.test_audit8_b9_shell import Unhold as Fixture
        fixture = Fixture(); fixture.setUp()
        try:
            gh = fixture.root/'bin/gh'; gh.write_text('''#!/bin/bash
case "$*" in
  'pr view '*) printf '%s\\n' '{"state":"OPEN","labels":[{"name":"autopilot:needs-fix"}]}' ;;
  'pr edit '*) exit 3 ;;
  *) exit 3 ;;
esac
''')
            r = fixture.run_('7', 'prepared')
            self.assertEqual(r.returncode, 1, r.stdout+r.stderr)
        finally: fixture.doCleanups()

    def test_exact_sync_still_defers_real_authority_race_but_allows_bookkeeping(self):
        from sup.tests.c2_fixture_runtime import install as runtime
        for mutation, expected in (('evidence-7.md', 3), ('guidance-7.md', 3),
                                   ('pr-lifecycle-7.json', 3), ('ESCALATE-7', 3),
                                   ('owner-telegram-state.json', 0), ('decision-inventory.json', 0),
                                   ('lastclaim-7', 0)):
            with self.subTest(mutation=mutation), self._test_api.tempfile.TemporaryDirectory() as d:
                root = self._test_api.Path(d); pilot = root/'baloot-autopilot3'; state = pilot/'baloot-state'
                state.mkdir(parents=True); runtime(pilot/'sup')
                commands = root/'codex-tasks/sknana-cmd'; commands.mkdir(parents=True)
                bins = root/'bin'; bins.mkdir()
                for name, body in {'git': 'echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n',
                                   'gh': '''case "$*" in
  'pr view '*) label=needs-fix; [ -e "$TEST_LABEL_WRITES" ] && label=prepared
               printf '%s\\n' '{"state":"OPEN","labels":[{"name":"autopilot:'$label'"}]}' ;;
  'pr edit '*) touch "$TEST_LABEL_WRITES" ;;
esac
'''}.items():
                    p = bins/name; p.write_text('#!/bin/bash\n'+body); p.chmod(0o755)
                sleeper = bins/'sleep'
                sleeper.write_text('#!'+self._test_api.sys.executable+'\n'+'''import json,os,time
from pathlib import Path
for command in Path(os.environ['TEST_COMMANDS']).glob('*.cmd'):
    _,pr,revision,generation=command.read_text().split()
    row=dict(version=1,status='ok',observed=time.time(),state_revision='a'*64,code_generation=generation,pr_revisions={pr:revision})
    command.with_suffix('.out').write_text('SYNC-RESULT: '+json.dumps(row)+'\\n')
path=Path(os.environ['TEST_STATE'])/os.environ['TEST_MUTATION']
if path.name.startswith('pr-lifecycle'):
    path.write_text(json.dumps(dict(epoch=1,count=0,signature='',regate='',stopped=False,grant='')))
else:path.write_text('changed during sync')
'''); sleeper.chmod(0o755)
                (state/'evidence-7.md').write_text('original')
                script = root/'unhold.sh'
                script.write_text((self._test_api.SUP/'unhold.sh').read_text().replace('/home/khalid/work', str(root)))
                env = dict(self._test_api.os.environ, PATH=str(bins)+':'+self._test_api.os.environ['PATH'], TEST_COMMANDS=str(commands),
                           TEST_STATE=str(state), TEST_MUTATION=mutation, TEST_LABEL_WRITES=str(root/'labels'))
                r = self._test_api.subprocess.run(['bash', str(script), '7'], env=env, capture_output=True, text=True, timeout=15)
                self.assertEqual(r.returncode, expected, r.stdout+r.stderr)
                self.assertEqual((root/'labels').exists(), expected == 0)
                if expected: self.assertIn('PR state changed during sync; release deferred', r.stderr)

    def test_generic_success_cannot_release_a_pr_without_exact_receipt(self):
        from sup.tests.c2_fixture_runtime import install as runtime
        with self._test_api.tempfile.TemporaryDirectory() as d:
            root = self._test_api.Path(d); pilot = root/'baloot-autopilot3'; state = pilot/'baloot-state'
            state.mkdir(parents=True); runtime(pilot/'sup')
            commands = root/'codex-tasks/sknana-cmd'; commands.mkdir(parents=True)
            bin_dir = root/'bin'; bin_dir.mkdir()
            for name, body in {
                'git': 'echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n',
                'gh': 'touch "$TEST_LABEL_WRITES"\n',
                'sleep': '''[ ! -e "$TEST_SLEEP_SEEN" ] || exit 7
touch "$TEST_SLEEP_SEEN"
for p in "$TEST_COMMANDS"/*.cmd; do printf 'SYNC-VERIFY OK\\n' > "${p%.cmd}.out"; done
''',
            }.items():
                p = bin_dir/name; p.write_text('#!/bin/bash\n'+body); p.chmod(0o755)
            (state/'evidence-7.md').write_text('exact evidence')
            script = root/'unhold.sh'
            script.write_text((self._test_api.SUP/'unhold.sh').read_text().replace('/home/khalid/work', str(root)))
            env = dict(self._test_api.os.environ, PATH=str(bin_dir)+':'+self._test_api.os.environ['PATH'], TEST_COMMANDS=str(commands),
                       TEST_SLEEP_SEEN=str(root/'polled'), TEST_LABEL_WRITES=str(root/'labels'))
            r = self._test_api.subprocess.run(['bash', str(script), '7'], env=env, capture_output=True, text=True, timeout=10)
            self.assertNotEqual(r.returncode, 0, r.stdout+r.stderr)
            self.assertFalse((root/'labels').exists())
            rows = list(commands.glob('*.cmd')); self.assertEqual(len(rows), 1)
            request = rows[0].read_text().split()
            self.assertEqual(request[:2], ['ap3-sync', '7'])
            self.assertEqual(len(request), 4)
            self.assertTrue(all(len(digest) == 64 for digest in request[2:]))
