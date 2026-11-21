"""Offline fault replays for A3-02/03/04/05; authority uses the real owner channel."""
import hashlib, json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
from sup.tests import test_owner_telegram as telegram_fixture
from sup.tests import test_audit8_b9_shell as shell_fixture
import owner_telegram as tg
import pr_lifecycle as lifecycle

class Transactions(unittest.TestCase):
    def fixture(self):
        fixture = telegram_fixture.Telegram(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        return fixture

    def test_scope_verified_crash_before_binding_replays_real_verifier(self):
        for seam in ('verified', 'binding'):
            with self.subTest(seam=seam):
                f = self.fixture(); request = f.scope_request(); fired = []
                audit, atomic = f.bridge.audit, tg.atomic
                def crash_audit(event, **fields):
                    audit(event, **fields)
                    if seam == 'verified' and event == 'scope-verified' and not fired:
                        fired.append(True); raise KeyboardInterrupt
                def crash_binding(path, raw):
                    atomic(path, raw)
                    if (seam == 'binding' and Path(path) == f.bridge.store and not fired and
                            json.loads(raw)['questions'][request['id']].get('release_binding')):
                        fired.append(True); raise KeyboardInterrupt
                with patch.object(f.bridge, 'audit', side_effect=crash_audit), \
                        patch.object(tg, 'atomic', side_effect=crash_binding), patch.object(f.bridge, 'unhold') as release:
                    with self.assertRaises(KeyboardInterrupt): f.deliver(f.update(request))
                release.assert_not_called(); self.assertEqual(fired, [True])
                receipt = next((f.state/'owner-grants').glob('scope-*.json'))
                before = receipt.read_bytes(), receipt.stat().st_mtime_ns
                f.bridge = f.make(); f.transport.updates = []
                with patch.object(f.bridge, 'verify_scope', wraps=f.bridge.verify_scope) as verify, \
                        patch.object(f.bridge, 'unhold') as release:
                    f.bridge.poll_once(); f.bridge.poll_once()
                self.assertEqual(verify.call_count, 1)
                self.assertEqual(release.call_count, 1)
                self.assertEqual((receipt.read_bytes(), receipt.stat().st_mtime_ns), before)
                self.assertEqual(f.stored_question(request)['application'], 'applied')
                self.assertEqual(len(f.extra_blocks()), 1)

    def test_unbound_legacy_scope_question_cannot_acquire_a_later_incident(self):
        f = self.fixture(); request = f.scope_request()
        data = f.bridge.load(); data['questions'][request['id']].pop('scope_incident_sha256')
        f.bridge.save(data)
        with patch.object(f.bridge, 'unhold') as release: f.deliver(f.update(request))
        release.assert_not_called()
        self.assertEqual(f.stored_question(request)['application'], 'release-unrelated')
        self.assertTrue((f.state/'ESCALATE-1726').is_file())

    def test_operator_reset_after_real_failed_edit_requires_exact_unchanged_labels(self):
        f = self.fixture()
        shell = shell_fixture.Unhold(); shell.setUp(); self.addCleanup(shell.doCleanups)
        f.state = shell.root/'baloot-state'; f.bridge = f.make()
        f.question = 'Add to EXPECTED_FILES for '+tg.REPO+' #7: ["scripts/a.py"]?'
        (f.state/'ESCALATE-7').write_text('7 SCOPE_UPDATE_REQUIRED scripts/a.py\n')
        request = f.bridge.ask('operator-reset', f.question)
        gh = shell.root/'bin/gh'
        before = ['autopilot', 'autopilot:escalated']
        labels = json.dumps(dict(state='OPEN', labels=[dict(name=v) for v in before]))
        gh.write_text('#!/bin/bash\nprintf "%s\\n" "$*" >> "'+str(shell.root/'baloot-state/calls')+'"\n'
                      'if [ "$2" = view ]; then echo \''+labels+'\'; else exit 1; fi\n')
        def unhold(pr, binding):
            result = shell.run_(str(pr), 'needs-fix', binding['grant'], str(binding['epoch']),
                                binding['handled'], binding['escalation_sha256'], 'scope', '__SOURCE_GENERATION__')
            self.assertEqual(result.returncode, 1, result.stderr)
            raise tg.Refused('definite edit failure')
        with patch.object(f.bridge, 'unhold', side_effect=unhold): f.deliver(f.update(request))
        journal = lifecycle.release_record(f.state, 7)
        self.assertEqual(journal['phase'], 'mutating')
        self.assertEqual(journal['labels_before'], sorted(before))
        f.transport.updates = []
        with patch.object(f.bridge, 'command', return_value=labels), patch.object(f.bridge, 'unhold') as release:
            f.bridge.poll_once(); f.bridge.poll_once()
        release.assert_not_called()
        for value in ('{}', '{"labels":[]}', '{"labels":[{"name":"autopilot:hold"}]}',
                      '{"labels":[{"name":"autopilot:needs-fix"}]}'):
            with patch.object(f.bridge, 'command', return_value=value), self.assertRaises((ValueError, KeyError)):
                f.bridge.retry_release(7, journal['grant'])
            self.assertEqual(lifecycle.release_record(f.state, 7)['phase'], 'mutating')
        with patch.object(f.bridge, 'command', side_effect=tg.Refused('GET unavailable')), self.assertRaises(tg.Refused):
            f.bridge.retry_release(7, journal['grant'])
        with patch.object(f.bridge, 'command', return_value=labels), patch.object(f.bridge, 'unhold') as release:
            with self.assertRaises(tg.Refused): f.bridge.retry_release(7, 'b'*64)
            f.bridge.retry_release(7, journal['grant'])
        release.assert_not_called()
        self.assertEqual(lifecycle.release_record(f.state, 7)['phase'], 'prepared')
        # The existing owner answer resumes normally; it does not get asked or recorded again.
        gh.write_text('#!/bin/bash\nprintf "%s\\n" "$*" >> "'+str(shell.root/'baloot-state/calls')+'"\n'
                      'if [ "$2" = edit ]; then touch "'+str(shell.root/'baloot-state/edited')+'"; '
                      'elif [ -e "'+str(shell.root/'baloot-state/edited')+'" ]; then echo \'{"state":"OPEN","labels":[{"name":"autopilot:needs-fix"}]}\'; '
                      'else echo \''+labels+'\'; fi\n')
        def recovered_unhold(pr, binding):
            result = shell.run_(str(pr), 'needs-fix', binding['grant'], str(binding['epoch']),
                                binding['handled'], binding['escalation_sha256'], 'scope', '__SOURCE_GENERATION__')
            self.assertEqual(result.returncode, 0, result.stderr)
        with patch.object(f.bridge, 'unhold', side_effect=recovered_unhold) as release:
            f.bridge.poll_once(); f.bridge.poll_once()
        self.assertEqual(release.call_count, 1)
        self.assertEqual(f.stored_question(request)['application'], 'applied')
        self.assertEqual(lifecycle.release_record(f.state, 7)['phase'], 'completed')
        self.assertEqual(sum(line.startswith('pr edit ') for line in (shell.root/'baloot-state/calls').read_text().splitlines()), 2)
        self.assertEqual(len(f.extra_blocks()), 1)

    def test_unconfirmed_backoff_survives_restart_and_caps_at_one_hour(self):
        f = self.fixture(); request = f.scope_request()
        with patch.object(f.bridge, 'unhold', side_effect=tg.Refused('unknown edit result')):
            f.deliver(f.update(request))
        f.transport.updates = []; now = tg.time.time()+10
        for delay in (60, 120, 240, 480, 960, 1920, 3600, 3600):
            with patch.object(tg.time, 'time', return_value=now), \
                    patch.object(f.bridge, 'command', return_value='{}') as view, patch.object(f.bridge, 'unhold') as release:
                f.bridge.poll_once(); f.bridge.poll_once()
            self.assertEqual(view.call_count, 1); release.assert_not_called()
            q = f.stored_question(request)
            self.assertEqual(q['release_reconcile_after'], now+delay)
            f.bridge = f.make()
            with patch.object(tg.time, 'time', return_value=now+delay-1), \
                    patch.object(f.bridge, 'command') as view, patch.object(f.bridge, 'unhold') as release:
                f.bridge.poll_once()
            view.assert_not_called(); release.assert_not_called()
            now += delay

    def test_worker_saves_keep_prior_fsync_contract_while_owner_custody_is_durable(self):
        f = self.fixture(); sync = lifecycle.os.fsync; observed = []
        def fsync(fd):
            target = os.readlink('/proc/self/fd/'+str(fd)); observed.append(target)
            if Path(target).is_dir(): raise OSError('injected directory fsync failure')
            return sync(fd)
        with patch.object(lifecycle.os, 'fsync', side_effect=fsync):
            lifecycle.transact(f.state, 7, 'nochange', signature='unchanged')
            self.assertEqual(lifecycle.load(f.state, 7)['count'], 1)
            with self.assertRaises(OSError): lifecycle.save_release(f.state, 7, dict(phase='prepared'))
        self.assertEqual(observed.count(str(f.state)), 1)

    def test_scope_blocker_uses_literal_producer_paths(self):
        raw=b'7 SCOPE_UPDATE_REQUIRED scripts/a.py scripts/b.py\n'
        self.assertFalse(lifecycle.scope_blocker(raw,7,['scripts/a.py','scripts/b.py']))
        self.assertTrue(lifecycle.scope_blocker(raw,7,['scripts/a.py scripts/b.py']))
        self.assertTrue(lifecycle.scope_blocker(b'7 SCOPE_UPDATE_REQUIRED scripts/a.py\nscripts/b.py\n',7,
                                               ['scripts/a.py','scripts/b.py']))
        self.assertFalse(lifecycle.scope_blocker(b'7 SCOPE_UPDATE_REQUIRED \xff\n',7,['scripts/a.py']))

    def test_scope_replacement_before_verification_and_before_release(self):
        for phase in ('before-verification', 'before-release'):
            with self.subTest(phase=phase):
                f = self.fixture(); request = f.scope_request()
                original = f.bridge.verify_scope
                def verify(pr):
                    original(pr)
                    if phase == 'before-release':
                        (f.state/'ESCALATE-1726').write_text('1726 primary-evidence-collection\n')
                if phase == 'before-verification':
                    (f.state/'ESCALATE-1726').write_text('1726 primary-evidence-collection\n')
                with patch.object(f.bridge, 'verify_scope', side_effect=verify), patch.object(f.bridge, 'unhold') as release:
                    f.deliver(f.update(request))
                release.assert_not_called()
                self.assertEqual(f.stored_question(request)['application'], 'release-unrelated')
                self.assertEqual((f.state/'ESCALATE-1726').read_text(), '1726 primary-evidence-collection\n')
                self.assertEqual(len(list((f.state/'owner-grants').glob('scope-*.json'))), 1)
                self.assertFalse(list(f.state.glob('ESCALATE-1726.handled*')))

    def test_scope_question_for_unknown_or_uncovered_blocker_grants_scope_only(self):
        for raw in ('1726 nochange-owner stop\n', '1726 SCOPE_UPDATE_REQUIRED scripts/a.py scripts/other.py\n'):
            with self.subTest(raw=raw):
                f = self.fixture(); f.question = 'Add to EXPECTED_FILES for '+tg.REPO+' #1726: ["scripts/a.py"]?'
                (f.state/'ESCALATE-1726').write_text(raw)
                request = f.bridge.ask('scope-only', f.question)
                with patch.object(f.bridge, 'unhold') as release: f.deliver(f.update(request))
                release.assert_not_called()
                self.assertEqual(f.stored_question(request)['application'], 'release-unrelated')
                self.assertEqual((f.state/'ESCALATE-1726').read_text(), raw)

    def test_consumption_process_death_after_each_write_recovers_one_epoch(self):
        # Atomic writes include a directory fsync. Die after each completed write,
        # plus compatibility write, outbox binding, and intent removal fsync.
        for seam in ('intent', 'marker', 'receipt', 'epoch', 'compatibility', 'binding', 'unlink'):
            with self.subTest(seam=seam):
                f = self.fixture(); request = f.continuation_request()
                atomic = tg.atomic; save = lifecycle.save; syncdir = tg.syncdir
                fired = []
                def die(label):
                    if seam == label and not fired:
                        fired.append(label); raise KeyboardInterrupt('durable '+label)
                def owner_write(path, raw):
                    atomic(path, raw)
                    name = Path(path).name
                    if name == '.owner-consume-1726.json': die('intent')
                    elif name == 'owner-continue-1726': die('marker')
                    elif name.startswith('continue-1726-'): die('receipt')
                    elif name == 'owner-telegram-state.json':
                        q = json.loads(raw)['questions'].get(request['id'], {})
                        if q.get('release_binding'): die('binding')
                def lifecycle_write(path, value, **kwargs):
                    save(path, value, **kwargs)
                    if Path(path).name == 'pr-lifecycle-1726.json' and value.get('epoch') == 1: die('epoch')
                    elif Path(path).name == 'nochange-count-1726': die('compatibility')
                def directory_sync(path):
                    syncdir(path)
                    if (f.state/'owner-continue-1726').exists() and not (f.state/'.owner-consume-1726.json').exists():
                        die('unlink')
                with patch.object(tg, 'atomic', side_effect=owner_write), \
                        patch.object(lifecycle, 'save', side_effect=lifecycle_write), \
                        patch.object(tg, 'syncdir', side_effect=directory_sync), \
                        patch.object(f.bridge, 'unhold') as release:
                    with self.assertRaises(KeyboardInterrupt): f.deliver(f.update(request))
                release.assert_not_called(); self.assertEqual(fired, [seam])
                f.bridge = f.make(); f.transport.updates = []
                with patch.object(f.bridge, 'unhold') as release:
                    f.bridge.poll_once(); f.bridge.poll_once()
                self.assertEqual(release.call_count, 1)
                row = lifecycle.load(f.state, 1726)
                self.assertEqual((row['epoch'], row['count'], row['stopped']), (1, 0, False))
                self.assertEqual((f.state/'nochange-count-1726').read_text(), '0\n')
                self.assertEqual(len(list((f.state/'owner-grants').glob('continue-*.json'))), 1)
                self.assertEqual(f.stored_question(request)['application'], 'applied')
                self.assertEqual(len(f.extra_blocks()), 1)

    def test_lifecycle_cannot_change_an_epoch_owned_by_consumption_recovery(self):
        f = self.fixture(); request = f.continuation_request(); original = lifecycle.save
        def crash(path, value, **kwargs):
            original(path, value, **kwargs)
            if Path(path).name == 'pr-lifecycle-1726.json' and value.get('epoch') == 1:
                raise KeyboardInterrupt
        with patch.object(lifecycle, 'save', side_effect=crash), patch.object(f.bridge, 'unhold'):
            with self.assertRaises(KeyboardInterrupt): f.deliver(f.update(request))
        before = lifecycle.load(f.state, 1726)
        for op in ('check', 'stop', 'nochange', 'regate'):
            with self.assertRaisesRegex(ValueError, 'consumption pending'):
                lifecycle.transact(f.state, 1726, op)
        self.assertEqual(lifecycle.load(f.state, 1726), before)
        f.bridge = f.make(); f.transport.updates = []
        with patch.object(f.bridge, 'unhold') as release: f.bridge.poll_once()
        self.assertEqual(release.call_count, 1)
        self.assertFalse(lifecycle.load(f.state, 1726)['stopped'])

    def test_recovery_after_lifecycle_directory_fsync_failure(self):
        f = self.fixture(); request = f.continuation_request()
        fsync = os.fsync; failed = []
        def sync(fd):
            target = os.readlink('/proc/self/fd/'+str(fd))
            # The first directory sync after authoritative epoch replacement.
            if (target == str(f.state) and not failed and
                    lifecycle.load(f.state, 1726)['epoch'] == 1):
                failed.append(True); raise OSError('directory fsync failed')
            return fsync(fd)
        with patch.object(lifecycle.os, 'fsync', side_effect=sync), patch.object(f.bridge, 'unhold') as release:
            f.deliver(f.update(request))
        release.assert_not_called(); self.assertEqual(failed, [True])
        self.assertTrue(f.stored_question(request)['completion_pending'])
        f.bridge = f.make(); f.transport.updates = []
        with patch.object(f.bridge, 'unhold') as release: f.bridge.poll_once()
        self.assertEqual(release.call_count, 1)
        self.assertEqual(lifecycle.load(f.state, 1726)['epoch'], 1)
        self.assertEqual((f.state/'nochange-count-1726').read_text(), '0\n')

    def test_release_phase_process_death_reaches_one_disposition(self):
        for seam in ('prepared', 'outbox', 'verified', 'completed'):
            with self.subTest(seam=seam):
                f = self.fixture(); request = f.scope_request(); fired = []
                save_release = lifecycle.save_release; atomic = tg.atomic
                def write_phase(state, pr, row):
                    save_release(state, pr, row)
                    if row['phase'] == seam and not fired:
                        fired.append(seam); raise KeyboardInterrupt
                def write_outbox(path, raw):
                    atomic(path, raw)
                    if seam == 'outbox' and Path(path) == f.bridge.store and not fired:
                        q = json.loads(raw)['questions'].get(request['id'], {})
                        if q.get('application') == 'releasing':
                            fired.append(seam); raise KeyboardInterrupt
                with patch.object(lifecycle, 'save_release', side_effect=write_phase), \
                        patch.object(tg, 'atomic', side_effect=write_outbox), patch.object(f.bridge, 'unhold') as first:
                    with self.assertRaises(KeyboardInterrupt): f.deliver(f.update(request))
                self.assertEqual(fired, [seam])
                f.bridge = f.make(); f.transport.updates = []
                with patch.object(f.bridge, 'unhold') as second, patch.object(f.bridge, 'command', wraps=f.bridge.command) as view:
                    f.bridge.poll_once(); f.bridge.poll_once()
                self.assertEqual(first.call_count+second.call_count, 1)
                # Verified/completed journal facts suffice after the crash;
                # prepared phases resume without mistaking pending for handled.
                self.assertFalse(any(call.args[0][:3] == ['gh', 'pr', 'view'] for call in view.call_args_list))
                self.assertEqual(f.stored_question(request)['application'], 'applied')
                self.assertEqual(lifecycle.release_record(f.state, 1726)['phase'], 'completed')

    def test_new_consumption_intent_cannot_reopen_a_settled_answer_for_the_same_pr(self):
        f=self.fixture(); first=f.continuation_request()
        with patch.object(f.bridge,'unhold'):f.deliver(f.update(first))
        settled=f.stored_question(first)
        lifecycle.transact(f.state,1726,'stop')
        incident=f.state/'ESCALATE-1726';incident.write_text('1726 nochange-owner incident\n');os.utime(incident,(1,1))
        from owner_continuation import question
        f.question=question(tg.REPO,1726,10,3,lifecycle.load(f.state,1726)['incident_sha256'])
        second=f.bridge.ask('SECOND-EPOCH-CURRENT-INCIDENT',f.question)
        original=lifecycle.save
        def crash(path,value,**kwargs):
            original(path,value,**kwargs)
            if Path(path).name=='pr-lifecycle-1726.json' and value.get('epoch')==2:raise KeyboardInterrupt
        with patch.object(lifecycle,'save',side_effect=crash),patch.object(f.bridge,'unhold') as release:
            with self.assertRaises(KeyboardInterrupt):f.deliver(f.update(second,n=11))
        release.assert_not_called()
        f.bridge=f.make();f.transport.updates=[]
        with patch.object(f.bridge,'unhold') as release:f.bridge.poll_once()
        self.assertEqual(release.call_count,1)
        self.assertEqual(f.stored_question(first),settled)
        self.assertEqual(f.stored_question(second)['application'],'applied')
        self.assertEqual(lifecycle.load(f.state,1726)['epoch'],2)
        self.assertEqual(len(list((f.state/'owner-grants').glob('continue-*.json'))),2)

    def test_recovered_receipt_directory_is_durable_before_epoch_resume(self):
        import owner_record
        f=self.fixture();request=f.continuation_request();original=owner_record.syncdir;failed=[]
        def fail_receipt_directory(path):
            if Path(path)==f.state/'owner-grants' and not failed:
                failed.append(True);raise OSError('receipt directory fsync failed after rename')
            original(path)
        with patch.object(owner_record,'syncdir',side_effect=fail_receipt_directory),patch.object(f.bridge,'unhold') as release:
            f.deliver(f.update(request))
        release.assert_not_called();self.assertEqual(failed,[True])
        self.assertEqual(lifecycle.load(f.state,1726)['epoch'],0)
        f.bridge=f.make();f.transport.updates=[];observed=[];save=lifecycle.save
        def sync(path):observed.append(Path(path));original(path)
        def epoch(path,value,**kwargs):
            if Path(path).name=='pr-lifecycle-1726.json' and value.get('epoch')==1:
                self.assertIn(f.state/'owner-grants',observed)
            save(path,value,**kwargs)
        with patch.object(tg,'syncdir',side_effect=sync),patch.object(lifecycle,'save',side_effect=epoch),patch.object(f.bridge,'unhold') as release:
            f.bridge.poll_once()
        self.assertEqual(release.call_count,1)
        self.assertEqual(lifecycle.load(f.state,1726)['epoch'],1)

    def test_consumption_oserror_after_receipt_remains_recoverable(self):
        f = self.fixture(); request = f.continuation_request(); atomic = tg.atomic
        fired = []
        def write(path, raw):
            atomic(path, raw)
            if Path(path).name.startswith('continue-1726-') and not fired:
                fired.append(True); raise OSError('directory fsync failure after replace')
        with patch.object(tg, 'atomic', side_effect=write), patch.object(f.bridge, 'unhold') as release:
            f.deliver(f.update(request))
        release.assert_not_called()
        self.assertTrue(f.stored_question(request)['completion_pending'])
        self.assertNotIn('application', f.stored_question(request))
        with patch.object(f.bridge, 'unhold') as release:
            f.transport.updates = []; f.bridge.poll_once()
        self.assertEqual(release.call_count, 1)
        self.assertEqual(lifecycle.load(f.state, 1726)['epoch'], 1)

    def test_uncertain_post_or_timeout_reconciles_open_incident_without_another_edit(self):
        for operation in ('scope', 'continue'):
            for failure in (tg.Refused('POST succeeded; GET failed'), subprocess.TimeoutExpired('unhold', 240), KeyboardInterrupt()):
                with self.subTest(operation=operation, failure=type(failure).__name__):
                    f = self.fixture(); request = f.scope_request() if operation == 'scope' else f.continuation_request()
                    def uncertain(*args):
                        row = lifecycle.release_record(f.state, 1726)
                        self.assertEqual(row['phase'], 'prepared')
                        self.assertTrue((f.state/'ESCALATE-1726').is_file())
                        self.assertFalse(list(f.state.glob('ESCALATE-1726.handled*')))
                        row['phase'] = 'mutating'; lifecycle.save_release(f.state, 1726, row)
                        raise failure
                    with patch.object(f.bridge, 'unhold', side_effect=uncertain):
                        if isinstance(failure, KeyboardInterrupt):
                            with self.assertRaises(KeyboardInterrupt): f.deliver(f.update(request))
                        else: f.deliver(f.update(request))
                    self.assertTrue((f.state/'ESCALATE-1726').is_file())
                    f.bridge = f.make(); f.transport.updates = []
                    labels = json.dumps(dict(state='OPEN', labels=[dict(name='autopilot:needs-fix')]))
                    with patch.object(f.bridge, 'command', return_value=labels) as view, patch.object(f.bridge, 'unhold') as release:
                        f.bridge.poll_once(); f.bridge.poll_once()
                    release.assert_not_called(); self.assertEqual(view.call_count, 1)
                    self.assertEqual(f.stored_question(request)['application'], 'applied')
                    self.assertFalse((f.state/'ESCALATE-1726').exists())
                    self.assertEqual(lifecycle.release_record(f.state, 1726)['phase'], 'completed')

    def test_uncertain_held_or_unknown_labels_never_repeat_mutation(self):
        f = self.fixture(); request = f.continuation_request()
        with patch.object(f.bridge, 'unhold', side_effect=tg.Refused('unknown outcome')):
            f.deliver(f.update(request))
        f.transport.updates = []
        for result in ('{}', '{"labels":[]}', '{"labels":[{"name":"autopilot:hold"}]}'):
            due = f.stored_question(request).get('release_reconcile_after', tg.time.time())
            with patch.object(tg.time, 'time', return_value=due), \
                    patch.object(f.bridge, 'command', return_value=result) as view, patch.object(f.bridge, 'unhold') as release:
                f.bridge.poll_once()
            self.assertEqual(view.call_count, 1)
            release.assert_not_called()
            self.assertEqual(f.stored_question(request)['application'], 'release-unconfirmed')
            self.assertTrue((f.state/'ESCALATE-1726').is_file())

    def test_stale_pre_mutation_deferral_preserves_another_callers_completion(self):
        f = self.fixture(); request = f.scope_request()
        def stale_result(*args):
            row=lifecycle.release_record(f.state,1726);row['phase']='verified'
            lifecycle.save_release(f.state,1726,row)
            lifecycle.finish_release_locked(f.state,1726,row)
            raise tg.ReleaseDeferred('concurrent bound caller already completed')
        with patch.object(f.bridge,'unhold',side_effect=stale_result):f.deliver(f.update(request))
        self.assertEqual(lifecycle.release_record(f.state,1726)['phase'],'completed')
        f.transport.updates=[]
        with patch.object(f.bridge,'unhold') as release,patch.object(f.bridge,'command') as view:
            f.bridge.poll_once()
        release.assert_not_called();view.assert_not_called()
        self.assertEqual(f.stored_question(request)['application'],'applied')

    def test_stale_deferral_cannot_reset_another_callers_mutating_custody(self):
        f = self.fixture(); request = f.scope_request()
        def stale_result(*args):
            row = lifecycle.release_record(f.state, 1726); row['phase'] = 'mutating'
            lifecycle.save_release(f.state, 1726, row)
            raise tg.ReleaseDeferred('another bound caller crossed mutation boundary')
        with patch.object(f.bridge, 'unhold', side_effect=stale_result): f.deliver(f.update(request))
        self.assertEqual(lifecycle.release_record(f.state, 1726)['phase'], 'mutating')
        f.transport.updates = []
        with patch.object(f.bridge, 'command', return_value='{"state":"OPEN","labels":[{"name":"autopilot:hold"}]}'), \
                patch.object(f.bridge, 'unhold') as release:
            f.bridge.poll_once(); f.bridge.poll_once()
        release.assert_not_called()
        self.assertEqual(lifecycle.release_record(f.state, 1726)['phase'], 'mutating')
        self.assertEqual(f.stored_question(request)['application'], 'release-unconfirmed')

    def test_new_owner_decision_can_resolve_replacement_after_old_disposition(self):
        f = self.fixture(); request = f.scope_request()
        with patch.object(f.bridge, 'unhold', side_effect=tg.Refused('uncertain old release')):
            f.deliver(f.update(request))
        (f.state/'ESCALATE-1726').write_text('1726 SCOPE_UPDATE_REQUIRED scripts/b.py\n')
        f.transport.updates = []
        with patch.object(f.bridge, 'unhold') as release: f.bridge.poll_once()
        release.assert_not_called()
        self.assertEqual(lifecycle.release_record(f.state, 1726)['phase'], 'unrelated')
        f.question = 'Add to EXPECTED_FILES for '+tg.REPO+' #1726: ["scripts/b.py"]?'
        new = f.bridge.ask('replacement-scope-owner-question', f.question)
        with patch.object(f.bridge, 'unhold') as release: f.deliver(f.update(new, n=11))
        self.assertEqual(release.call_count, 1)
        self.assertEqual(f.stored_question(new)['application'], 'applied')
        self.assertEqual(f.stored_question(request)['application'], 'release-unrelated')
        self.assertEqual((f.state/'ESCALATE-1726.handled-telegram-11').read_text(),
                         '1726 SCOPE_UPDATE_REQUIRED scripts/b.py\n')

    def test_replacement_after_uncertain_mutation_is_never_retired(self):
        f = self.fixture(); request = f.scope_request()
        with patch.object(f.bridge, 'unhold', side_effect=tg.Refused('unknown outcome')):
            f.deliver(f.update(request))
        (f.state/'ESCALATE-1726').write_text('1726 replacement\n'); f.transport.updates = []
        with patch.object(f.bridge, 'command') as view, patch.object(f.bridge, 'unhold') as release:
            f.bridge.poll_once()
        view.assert_not_called(); release.assert_not_called()
        self.assertEqual(f.stored_question(request)['application'], 'release-unrelated')
        self.assertEqual((f.state/'ESCALATE-1726').read_text(), '1726 replacement\n')

class FinalGuard(unittest.TestCase):
    def fixture(self):
        f = shell_fixture.Unhold(); f.setUp(); self.addCleanup(f.doCleanups)
        state = f.root/'baloot-state'
        raw = b'7 SCOPE_UPDATE_REQUIRED scripts/a.py\n'; (state/'ESCALATE-7').write_bytes(raw)
        grant = dict(operation='scope', repo=tg.REPO, pr=7, paths=['scripts/a.py'], evidence_url='fixture')
        (state/'owner-scope-7').write_text(json.dumps(grant))
        (state/'owner-grants').mkdir(); (state/'owner-grants'/('scope-7-'+('a'*64)+'.json')).write_text(json.dumps(grant))
        row = dict(operation='scope', paths=['scripts/a.py'], grant='a'*64, epoch='',
                   escalation_sha256=hashlib.sha256(raw).hexdigest(), handled='ESCALATE-7.handled-telegram-10', phase='prepared')
        lifecycle.save_release(state, 7, row)
        gh = f.root/'bin/gh'
        gh.write_text('#!/bin/bash\nprintf "%s\\n" "$*" >> "'+str(f.root/'baloot-state/calls')+'"\n'
                      'if [ "$2" = view ]; then echo \'{"state":"OPEN","labels":[{"name":"autopilot:needs-fix"}]}\'; fi\n')
        return f, state, row

    def run_bound(self, f, row):
        return f.run_('7', 'needs-fix', row['grant'], '', row['handled'], row['escalation_sha256'], 'scope', '__SOURCE_GENERATION__')

    def test_real_unhold_finishes_only_after_verified_labels(self):
        f, state, row = self.fixture(); result = self.run_bound(f, row)
        self.assertEqual(result.returncode, 0, result.stderr); self.assertEqual(lifecycle.release_record(state, 7)['phase'], 'completed')
        self.assertFalse((state/'ESCALATE-7').exists()); self.assertTrue((state/row['handled']).is_file())

    def test_real_unhold_refuses_replacement_during_sync(self):
        f, state, row = self.fixture()
        # Mutation occurs after the initial revision/sync selection and before
        # the final binding check, at the same lock boundary as the real path.
        flock = f.root/'bin/flock'
        flock.write_text('#!/bin/bash\nif [ "$3" = 7 ]; then echo "7 primary-evidence-collection" > "'+str(state/'ESCALATE-7')+'"; fi\n')
        flock.chmod(0o755)
        result = self.run_bound(f, row)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertFalse((f.root/'baloot-state/calls').exists())
        self.assertFalse((state/row['handled']).exists())
        self.assertIn('primary-evidence-collection', (state/'ESCALATE-7').read_text())

    def test_post_success_get_failure_preserves_pending_evidence_and_refuses_replay(self):
        f, state, row = self.fixture()
        gh = f.root/'bin/gh'
        gh.write_text('#!/bin/bash\nprintf "%s\\n" "$*" >> "'+str(f.root/'baloot-state/calls')+'"\n'
                      'if [ "$2" = view ]; then if [ -e "'+str(f.root/'baloot-state/posted')+'" ]; then exit 1; fi; '
                      'echo \'{"state":"OPEN","labels":[{"name":"autopilot:hold"}]}\'; else touch "'+str(f.root/'baloot-state/posted')+'"; fi\n')
        result = self.run_bound(f, row)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(lifecycle.release_record(state, 7)['phase'], 'mutating')
        self.assertTrue((state/'ESCALATE-7').is_file()); self.assertFalse((state/row['handled']).exists())
        result = self.run_bound(f, row)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(sum(line.startswith('pr edit ') for line in (f.root/'baloot-state/calls').read_text().splitlines()), 1)

    def test_parallel_bound_releasers_perform_one_label_mutation(self):
        f, state, row = self.fixture()
        # Prepare the clean synthetic source and exact cached sync without release.
        self.assertEqual(f.run_('7', 'unknown').returncode, 2)
        generation = json.loads((state/'sync-result.json').read_text())['code_generation']
        argv = ['bash', str(f.script), '7', 'needs-fix', row['grant'], '', row['handled'], row['escalation_sha256'], 'scope', generation]
        env = dict(os.environ, PATH=str(f.root/'bin')+':'+os.environ['PATH'])
        processes = [subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
        results = [process.communicate(timeout=15) for process in processes]
        self.assertEqual(sorted(process.returncode for process in processes), [0, 3], results)
        self.assertEqual(sum(line.startswith('pr edit ') for line in (f.root/'baloot-state/calls').read_text().splitlines()), 1)
        self.assertEqual(lifecycle.release_record(state, 7)['phase'], 'completed')

    def test_new_worker_at_final_lock_defers_without_retiring_incident(self):
        f, state, row = self.fixture()
        flock = f.root/'bin/flock'
        flock.write_text('#!/bin/bash\nif [ "$3" = 7 ]; then mkdir "'+str(state/'claimlock-7')+'"; fi\n')
        flock.chmod(0o755)
        result = self.run_bound(f, row)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertFalse((f.root/'baloot-state/calls').exists()); self.assertTrue((state/'ESCALATE-7').is_file())
        self.assertEqual(lifecycle.release_record(state, 7)['phase'], 'prepared')

    def test_legacy_handled_file_does_not_block_unbound_unhold_with_open_replacement(self):
        f, state, row = self.fixture()
        lifecycle.release_path(state, 7).unlink()
        (state/'ESCALATE-7').rename(state/row['handled'])
        (state/'ESCALATE-7').write_text('7 independent replacement incident\n')
        result = f.run_('7', 'needs-fix')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--add-label autopilot:needs-fix', (f.root/'baloot-state/calls').read_text())
        self.assertEqual((state/'ESCALATE-7').read_text(), '7 independent replacement incident\n')

    def test_unbound_unhold_after_terminal_owner_release(self):
        for phase in ('unrelated', 'completed'):
            with self.subTest(phase=phase):
                f, state, row = self.fixture(); row['phase'] = phase
                lifecycle.save_release(state, 7, row)
                result = f.run_('7', 'needs-fix')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(lifecycle.release_record(state, 7)['phase'], phase)
                self.assertTrue((state/'ESCALATE-7').is_file())

    def test_unbound_caller_cannot_join_pending_release(self):
        f, state, row = self.fixture(); result = f.run_('7', 'needs-fix')
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn('pending', result.stderr); self.assertFalse((f.root/'baloot-state/calls').exists())

    def test_i1_cannot_release_label_gap_during_pending_or_legacy_operation(self):
        for phase in ('mutating','legacy','completed','unrelated'):
            with self.subTest(phase=phase):
                f, state, row = self.fixture()
                row['phase']=phase if phase in ('completed','unrelated') else 'mutating'
                lifecycle.save_release(state,7,row)
                if phase in ('legacy','completed'):
                    (state/'ESCALATE-7').rename(state/row['handled'])
                if phase=='legacy':lifecycle.release_path(state,7).unlink()
                gh=f.root/'bin/gh'
                gh.write_text('#!/bin/bash\nif [ "$2" = list ]; then echo "7 autopilot"; else echo "$*" >> "'+str(f.root/'baloot-state/calls')+'"; fi\n')
                source=(tg.SUP/'state-check.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(f.root))
                script=f.root/'state-check.sh';script.write_text(source)
                result=subprocess.run(['bash',str(script)],env=dict(os.environ,PATH=str(f.root/'bin')+':'+os.environ['PATH']),capture_output=True,timeout=10)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual((f.root/'baloot-state/calls').exists(),phase in ('completed','unrelated'))
                if phase in ('completed','unrelated'):self.assertIn('--add-label autopilot:needs-fix',(f.root/'baloot-state/calls').read_text())

    def test_i3_does_not_release_pending_operation_even_with_legacy_handled_file(self):
        f, state, row = self.fixture(); (state/'ESCALATE-7').unlink()
        (state/'ESCALATE-7.handled-old').write_text('older disposition')
        gh = f.root/'bin/gh'; gh.write_text('#!/bin/bash\nif [ "$2" = list ]; then echo "7 autopilot,autopilot:escalated"; else echo "$*" >> "'+str(f.root/'baloot-state/calls')+'"; fi\n')
        source = (tg.SUP/'state-check.sh').read_text().replace('/home/khalid/work/baloot-autopilot3', str(f.root))
        script = f.root/'state-check.sh'; script.write_text(source)
        (f.root/'sup/unhold.sh').write_text('#!/bin/bash\ntouch "'+str(f.root/'baloot-state/unexpected-release')+'"\n')
        result = subprocess.run(['bash', str(script)], env=dict(os.environ, PATH=str(f.root/'bin')+':'+os.environ['PATH']), capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((f.root/'baloot-state/unexpected-release').exists())

    def test_i3_rescues_after_completed_unrelated_or_legacy_release(self):
        for phase in ('completed', 'unrelated', 'legacy'):
            with self.subTest(phase=phase):
                f, state, row = self.fixture()
                (state/'ESCALATE-7').rename(state/row['handled'])
                if phase == 'legacy': lifecycle.release_path(state, 7).unlink()
                else:
                    row['phase'] = phase; lifecycle.save_release(state, 7, row)
                gh = f.root/'bin/gh'
                gh.write_text('#!/bin/bash\nif [ "$2" = list ]; then echo "7 autopilot,autopilot:escalated"; else echo "$*" >> "'+str(f.root/'baloot-state/calls')+'"; fi\n')
                source = (tg.SUP/'state-check.sh').read_text().replace('/home/khalid/work/baloot-autopilot3', str(f.root))
                script = f.root/'state-check.sh'; script.write_text(source)
                (f.root/'sup/unhold.sh').write_text('#!/bin/bash\ntouch "'+str(f.root/'baloot-state/rescued')+'"\n')
                result = subprocess.run(['bash', str(script)], env=dict(os.environ, PATH=str(f.root/'bin')+':'+os.environ['PATH'],
                                                                        PYTHONPATH=str(tg.SUP)),
                                        capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue((f.root/'baloot-state/rescued').is_file())
