"""Run the real bridge against disposable state and offline gh/claude adapters."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(os.environ.get('AUDIT8_B2_CLOUD', ROOT / 'baloot-autoreview-cloud.sh'))
HEAD = 'a' * 40
ATTEMPT = 'audit8-fixture-attempt'
INPUT = 'd' * 64


class Cloud(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for d in ('sup', 'autoreview/cloud/busy', 'autoreview/cloud/deferred', 'autoreview/done',
                  'baloot-state/priority-queue', 'rules', 'bin'):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        from shutil import copyfile, copytree
        (self.root/'sup').mkdir(exist_ok=True)
        helpers = ('pr_lifecycle.py', 'owner_continuation.py', 'continuation_record.py',
                   'resource-lifetime.sh', 'resource_lifetime.py', 'lease-publish.py',
                   'claim_identity.py', 'primary_evidence.py', 'publication_fence.py',
                   'claim_snapshot.py')
        for helper in helpers:
            copyfile(ROOT/'sup'/helper,self.root/'sup'/helper)
        copytree(SOURCE.parent/'sup/cloud_review', self.root/'sup/cloud_review')
        self.c = self.root / 'autoreview/cloud'
        self.s = self.root / 'baloot-state'
        from sup import decision_inventory
        (self.s/'decision-inventory.json').write_text(json.dumps(decision_inventory.snapshot(self.s)))
        (self.c / 'pool').write_text('session\n')
        # G120: dispatch includes current permanent system policy.
        (self.c / 'system.md').write_text('CURRENT SYSTEM POLICY\n')
        # G110: guidance must pass the shared publisher before installation.
        (self.root / 'sup/publish-guidance.sh').write_text('cp "$2" "$FIXTURE/baloot-state/guidance-$1.md"\n')
        (self.root / 'rules/standing-lessons.md').write_text('CURRENT POLICY\n')
        (self.root / 'sup/ghwrap.sh').write_text('_gh_call(){ command gh "$@"; }; export -f _gh_call\n')
        shadow = (ROOT / 'sup/shadow.sh').read_text().replace('/home/khalid/work/baloot-autopilot3', str(self.root))
        (self.root / 'sup/shadow.sh').write_text(shadow)
        (self.root / 'sup/claim.sh').write_text((ROOT / 'sup/claim.sh').read_text())
        (self.root / 'sup/review.sh').write_text('''#!/bin/bash
[ "$2" = --check ] && exit 1
[ "${MARK_OK:-0}" = 1 ] || exit 1
echo "$*" >> "$FIXTURE/marks"
''')
        (self.root / 'sup/lessons-digest.py').write_text('import shutil,sys; shutil.copyfile(sys.argv[1],sys.argv[2])\n')
        (self.root / 'mergegate.sh').write_text('bot_state(){ echo clean; }\n')
        self.state = {'pr': {'state': 'open', 'head': {'sha': HEAD}, 'base': {'sha': 'b'*40},
                             'body': 'original', 'title': 'fixture', 'labels': [{'name': 'autopilot:prepared'}]},
                      'comments': [], 'label_rc': 0, 'threads': 0,
                      'files': {'sup/example.py': '\n'.join('line' for _ in range(20))}}
        self.adapter('gh', '''#!/usr/bin/python3
import json,os,sys,subprocess
from pathlib import Path
r=Path(os.environ['FIXTURE']); a=sys.argv[1:]; s=json.loads((r/'state.json').read_text())
with (r/'calls').open('a') as f:f.write(json.dumps(a)+'\\n')
if a[:2]==['pr','edit']:
 if not s['label_rc']:
  # G098: model the requested mutation, including removal/restoration.
  labels={l['name'] for l in s['pr']['labels']}
  for i,k in enumerate(a):
   if k=='--remove-label':labels.discard(a[i+1])
   if k=='--add-label':labels.add(a[i+1])
  s['pr']['labels']=[{'name':l} for l in sorted(labels)];(r/'state.json').write_text(json.dumps(s))
 sys.exit(s['label_rc'])
if a[:2]==['pr','list']:
 print(('8 '+s['pr']['head']['sha']+' unrelated') if s.get('saturated') else ('7 '+s['pr']['head']['sha']+' autopilot:prepared'));sys.exit()
if a[:2]==['api','graphql']:
 print(s['threads'] if '--jq' in a else json.dumps({'nodes': [{'isResolved': False}] * s['threads'], 'pageInfo': {'hasNextPage': False}}));sys.exit()
if a and a[0]=='api':
 endpoint=next((x for x in a if x.startswith('repos/')), '')
 # G101/G102: current file targets need real base64 Contents API evidence.
 if '/contents/' in endpoint:
  import urllib.parse,base64
  path=urllib.parse.unquote(endpoint.split('/contents/',1)[1].split('?',1)[0])
  if path not in s['files']:sys.exit(1)
  print(json.dumps(dict(type='file',path=path,encoding='base64',content=base64.b64encode(s['files'][path].encode()).decode())));sys.exit()
 if '/rules/branches/main' in endpoint:
  print('["quality"]');sys.exit()
 if '/pulls/7/comments' in endpoint:
  print('[[]]' if '--slurp' in a else '[]');sys.exit()
 if 'comments' in endpoint:
  data=s['comments']
  if '--slurp' in a:data=[data]
 elif '/pulls?' in endpoint:data=[dict(s['pr'],number=7)]
 else:data=s['pr']
 if '--jq' in a:
  p=subprocess.run(['jq','-c' if '{title' in a[a.index('--jq')+1] else '-r',a[a.index('--jq')+1]],input=json.dumps(data),text=True,capture_output=True)
  print(p.stdout,end='');sys.exit(p.returncode)
 print(json.dumps(data));sys.exit()
sys.exit(2)
''')
        self.adapter('claude', '''#!/bin/bash
[ -s "$FIXTURE/autoreview/cloud/busy/session" ] && echo yes >> "$FIXTURE/reserved-at-dispatch"
cat >> "$FIXTURE/dispatched"
[ "${DISPATCH_SLEEP:-}" = '' ] || sleep "$DISPATCH_SLEEP"
exit "${DISPATCH_RC:-0}"
''')
        self.env = dict(os.environ, FIXTURE=str(self.root), BALOOT2_SHADOW='0',
                        BALOOT_BIN_DIR=str(self.root / 'bin'), PATH=str(self.root / 'bin')+':'+os.environ['PATH'])

    def adapter(self, name, body):
        p = self.root / 'bin' / name
        p.write_text(body); p.chmod(0o755)

    def comment(self, verdict='CHANGES REQUESTED', cid=1, extra=''):
        return {'id': cid, 'created_at': '2026-11-12T00:00:00Z',
                # G105/G109: result coordinates and actionable structured findings.
                'body': (f'Claude review {verdict} at head {HEAD}\n'
                         f'REVIEW-ATTEMPT: {ATTEMPT}\nREVIEW-INPUT: {INPUT}\n'
                         '## Blocking findings\nsup/example.py:12 causes a concrete failure\n'
                         '## Repair guidance\nRepair the concrete failure with a failing-first test.\n'
                         'REVIEW-FINDINGS: [{"path":"sup/example.py","line":12,"reason":"Concrete failure"}]\n'+extra)}

    def busy(self, age=0):
        import time
        # G105: bind fetched results to this acknowledged job, never a legacy head alone.
        (self.s/'review-deployments'/(ATTEMPT+'.json')).unlink(missing_ok=True)
        p = self.c / 'busy/session'; p.write_text(f'7 {HEAD} {int(time.time())-age} 0 acknowledged {ATTEMPT} {INPUT} session\n'); return p

    def run_bridge(self, **env):
        from sup.tests.review_fixture import prepare_cloud
        prepare_cloud(self,env)
        (self.root / 'state.json').write_text(json.dumps(self.state))
        text = SOURCE.read_text().replace('/home/khalid/work/baloot-autopilot3', str(self.root))
        # Legacy fixed PATH and new configurable PATH are both redirected safely.
        text = text.replace('/home/khalid/.npm-global/bin', str(self.root / 'bin'))
        path = self.root / 'bridge.sh'; path.write_text(text)
        # The fixture owns the whole scanner group, including its bounded
        # wrappers; a harness timeout must not leak writers into later cases.
        import signal
        proc=subprocess.Popen(['bash',str(path)],env=dict(self.env,**env),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,start_new_session=True)
        try:stdout,stderr=proc.communicate(timeout=12)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid,signal.SIGTERM)
            try:proc.communicate(timeout=3)
            except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL);proc.communicate()
            raise
        result=subprocess.CompletedProcess(proc.args,proc.returncode,stdout,stderr)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_f128_shadow_has_no_state_or_child_effects(self):
        busy = self.busy(); self.state['comments'] = [self.comment()]
        old = self.s / f'review-batch-7-{HEAD}'; old.write_text('fixture'); os.utime(old, (1, 1))
        before = {str(p.relative_to(self.root)):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        self.run_bridge(BALOOT2_SHADOW='1', MARK_OK='1')
        for name, data in before.items():
            self.assertTrue((self.root / name).exists(), name)
            self.assertEqual((self.root / name).read_bytes(), data, name)
        self.assertFalse((self.root / 'dispatched').exists())
        self.assertFalse((self.root / 'marks').exists())
        self.assertTrue(busy.exists())

    def test_f110_metadata_change_rearms_same_head_with_new_comment_cursor(self):
        self.busy(); self.state['comments'] = [self.comment()]
        self.run_bridge(NODISPATCH='1')
        self.state['pr']['body'] = 'corrected body'
        self.run_bridge()
        self.assertTrue((self.root / 'dispatched').exists())
        job = (self.c / 'busy/session').read_text()
        self.run_bridge(NODISPATCH='1')
        self.assertEqual((self.c / 'busy/session').read_text(), job, 'old CHANGES was consumed again')

    def test_f110_unchanged_inputs_do_not_redispatch(self):
        self.busy(); self.state['comments'] = [self.comment()]
        self.run_bridge(NODISPATCH='1'); self.run_bridge()
        self.assertFalse((self.root / 'dispatched').exists())

    def test_f130_dryrun_preserves_live_records_and_never_dispatches(self):
        busy = self.busy(); self.state['comments'] = [self.comment()]
        before = busy.read_bytes(); self.run_bridge(DRYRUN='1')
        self.assertEqual(busy.read_bytes(), before)
        self.assertFalse((self.root / 'dispatched').exists())
        self.assertFalse((self.s / 'evidence-7.md').exists())

    def test_f117_failed_label_edit_keeps_retryable_verdict(self):
        busy = self.busy(); self.state['comments'] = [self.comment()]; self.state['label_rc'] = 1
        self.run_bridge(NODISPATCH='1')
        self.assertTrue(busy.exists())
        self.assertFalse((self.root / f'autoreview/done/7-{HEAD}').exists())
        self.state['label_rc'] = 0; self.run_bridge(NODISPATCH='1')
        self.assertFalse(busy.exists())

    def test_f117_failed_pass_thread_label_edit_keeps_retryable_verdict(self):
        busy = self.busy(); self.state['comments'] = [self.comment('PASS')]
        self.state.update(label_rc=1, threads=1)
        self.run_bridge(NODISPATCH='1')
        self.assertTrue(busy.exists())
        self.assertFalse((self.c / f'passpending-7-{HEAD}').exists())

    def test_f116_live_central_claim_defers_even_without_batch_marker(self):
        busy = self.busy(); self.state['comments'] = [self.comment()]
        claim = self.s / 'claimlock-7'; claim.mkdir(); (claim / 'holder').write_text(f'khalidWorks {os.getpid()}')
        self.run_bridge(NODISPATCH='1')
        self.assertFalse((self.s / 'evidence-7.md').exists())
        self.assertTrue((self.c / f'deferred/7-{HEAD}').exists())
        self.assertEqual((claim / 'holder').read_text(), f'khalidWorks {os.getpid()}')

    def test_f116_applier_reservation_blocks_competing_prep_claim(self):
        self.busy(); self.state['comments'] = [self.comment()]
        # Attempt a real competing claim during the label transition.
        adapter = self.root / 'bin/gh'; text = adapter.read_text()
        text = text.replace("if a[:2]==['pr','edit']:", """if a[:2]==['pr','edit']:
 p=subprocess.run(['bash',str(r/'sup/claim.sh'),'claim','7','khalidWorks',str(os.getpid())],env=dict(os.environ,BALOOT_STATE=str(r/'baloot-state')))
 (r/'competitor-rc').write_text(str(p.returncode))""")
        adapter.write_text(text)
        self.run_bridge(NODISPATCH='1')
        self.assertEqual((self.root / 'competitor-rc').read_text(), '1')
        self.assertFalse((self.s / 'claimlock-7').exists())

    def test_f123_deferred_pass_has_terminal_timeout_with_evidence(self):
        self.busy(age=20000).rename(self.c / f'deferred/7-{HEAD}')
        self.state['comments'] = [self.comment('PASS')]
        (self.root / 'mergegate.sh').write_text('bot_state(){ echo none; }\n')
        self.run_bridge(NODISPATCH='1')
        self.assertFalse((self.c / f'deferred/7-{HEAD}').exists())
        self.assertTrue((self.s / 'ESCALATE-reviewdeferred-7').exists())
        # G105/G106: timeout retains session custody in quarantine.
        self.assertTrue((self.c / 'uncertain/session').exists())
        self.assertFalse((self.root / 'dispatched').exists())

    def test_f125_followups_are_proposals_outside_executable_queues(self):
        self.busy(); self.state['comments'] = [self.comment(extra='## FOLLOWUP sample\nTHREAD-ID: PRRT_sample\nImplement later\n')]
        self.run_bridge(NODISPATCH='1')
        self.assertEqual(list((self.s / 'priority-queue').glob('*')), [])
        proposals = list((self.s / 'followup-proposals').glob('*.md'))
        self.assertEqual(len(proposals), 1)
        self.assertIn('PRRT_sample', proposals[0].read_text())

    def test_f126_failed_proposal_publication_is_not_acknowledged(self):
        busy = self.busy(); self.state['comments'] = [self.comment(extra='## FOLLOWUP sample\nTHREAD-ID: PRRT_sample\nImplement later\n')]
        (self.s / 'followup-proposals').write_text('blocked directory')
        self.run_bridge(NODISPATCH='1')
        self.assertTrue(busy.exists())
        self.assertFalse((self.s / 'followup-registry.tsv').exists())
        (self.s / 'followup-proposals').unlink(); self.run_bridge(NODISPATCH='1')
        self.assertFalse(busy.exists())
        self.assertIn('PRRT_sample', (self.s / 'followup-registry.tsv').read_text())

    def test_f131_reservation_precedes_dispatch_and_failure_stays_ambiguous(self):
        self.run_bridge(DISPATCH_RC='1')
        self.assertTrue((self.root / 'reserved-at-dispatch').exists())
        self.assertTrue((self.c / 'busy/session').exists())
        before = (self.root / 'dispatched').read_bytes()
        self.run_bridge(DISPATCH_RC='1')
        self.assertEqual((self.root / 'dispatched').read_bytes(), before)

    def test_f132_dispatch_deadline_keeps_recoverable_reservation(self):
        self.run_bridge(CLOUD_DISPATCH_TIMEOUT='1', DISPATCH_SLEEP='3')
        self.assertTrue((self.c / 'busy/session').exists())
        self.assertIn('uncertain', (self.c / 'busy/session').read_text())

    def test_f136_failed_digest_uses_current_source_not_stale_digest(self):
        (self.root / 'rules/standing-lessons.digest.md').write_text('STALE POLICY')
        (self.root / 'sup/lessons-digest.py').write_text('raise SystemExit(1)\n')
        self.run_bridge()
        msg = (self.root / 'dispatched').read_text()
        self.assertIn('CURRENT POLICY', msg); self.assertNotIn('STALE POLICY', msg)

    def test_f136_missing_policy_does_not_dispatch(self):
        (self.root / 'rules/standing-lessons.md').unlink()
        self.run_bridge()
        self.assertFalse((self.root / 'dispatched').exists())

    def test_f129_graphql_query_wrapper_preserves_output_and_error(self):
        source = SOURCE.read_text()
        a = source.index('SHADOW_LOG='); b = source.index('exec 8>', a)
        setup = source[a:b].replace('/home/khalid/work/baloot-autopilot3', str(self.root))
        (self.root / 'state.json').write_text(json.dumps(self.state))
        r = subprocess.run(['bash', '-c', 'A="$FIXTURE"; BALOOT2_SHADOW=1; '+setup+'\ngh api graphql -f query=query -F n=7 --jq fixture-count'], env=self.env, text=True, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), '0')
        self.adapter('gh', '#!/bin/bash\necho QUERY_ERROR >&2\nexit 9\n')
        r = subprocess.run(['bash', '-c', 'A="$FIXTURE"; BALOOT2_SHADOW=1; '+setup+'\ngh api graphql -f query=query -F n=7 --jq fixture-count'], env=self.env, text=True, capture_output=True)
        self.assertEqual(r.returncode, 9)
        self.assertIn('QUERY_ERROR', r.stderr)

    def test_f133_cloud_candidate_listing_is_paginated(self):
        self.state['saturated'] = True
        self.run_bridge()
        self.assertTrue((self.root / 'dispatched').exists())
        calls = [json.loads(line) for line in (self.root / 'calls').read_text().splitlines()]
        self.assertTrue(any('--paginate' in call and any('/pulls?' in arg for arg in call) for call in calls))

    def test_f123_replaced_head_deferred_result_is_superseded(self):
        self.busy().rename(self.c / f'deferred/7-{HEAD}')
        self.state['comments'] = [self.comment('PASS')]
        self.state['pr']['head']['sha'] = 'c'*40
        self.run_bridge(NODISPATCH='1')
        self.assertFalse((self.c / f'deferred/7-{HEAD}').exists())
        self.assertFalse((self.s / 'evidence-7.md').exists())

    def test_f126_registry_without_proposal_recovers_durable_artifact(self):
        self.busy(); self.state['comments'] = [self.comment(extra='## FOLLOWUP sample\nTHREAD-ID: PRRT_sample\nImplement later\n')]
        (self.s / 'followup-registry.tsv').write_text('PRRT_sample\t7\tlegacy-missing\t2026-11-11\n')
        self.run_bridge(NODISPATCH='1')
        self.assertTrue((self.s / 'followup-proposals/PRRT_sample.md').exists())

    def test_f117_unwritable_evidence_keeps_verdict(self):
        busy = self.busy(); self.state['comments'] = [self.comment()]
        (self.s / 'evidence-7.md').mkdir()
        self.run_bridge(NODISPATCH='1')
        self.assertTrue(busy.exists())
        self.assertFalse((self.root / f'autoreview/done/7-{HEAD}').exists())
        calls = [json.loads(line) for line in (self.root / 'calls').read_text().splitlines()]
        self.assertFalse(any(call[:2] == ['pr', 'edit'] for call in calls))

    def test_f110_scope_evidence_comment_rearms_same_head(self):
        self.busy(); self.state['comments'] = [self.comment()]
        self.run_bridge(NODISPATCH='1')
        self.state['comments'].append(dict(id=2, body='Scope agreement and corrected evidence', updated_at='2026-11-12T01:00:00Z'))
        self.run_bridge()
        self.assertTrue((self.root / 'dispatched').exists())

    def test_f110_substantive_owner_thread_input_rearms_same_head(self):
        self.busy(); self.state['comments'] = [self.comment()]
        self.run_bridge(NODISPATCH='1')
        self.state['comments'].append(dict(id=2,body='Owner task clarification: verify the changed server interface',updated_at='2026-11-12T00:01:00Z'))
        self.run_bridge()
        self.assertTrue((self.root / 'dispatched').exists())

    def test_f131_uncertain_job_never_redispatches_on_another_free_session(self):
        import time
        (self.c / 'pool').write_text('session\nother-session\n')
        (self.c / 'busy/session').write_text(f'7 {HEAD} {int(time.time())-5000} 0 uncertain\n')
        self.run_bridge()
        self.assertTrue((self.c / 'uncertain/session').exists())
        self.assertFalse((self.root / 'dispatched').exists())

if __name__ == '__main__':
    unittest.main()
