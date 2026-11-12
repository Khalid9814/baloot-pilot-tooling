"""Real cloud collector, isolated state and offline GitHub publications."""
import base64
import json
import os
from pathlib import Path
import subprocess
import unittest
from sup.tests import test_audit8_b2_cloud as fixture

ROOT=Path(os.environ.get('POLISH3_B2_SOURCE_ROOT',fixture.ROOT))
HEAD=fixture.HEAD
ATTEMPT=fixture.ATTEMPT


class Cloud(unittest.TestCase):
    adapter=fixture.Cloud.adapter
    run_bridge=fixture.Cloud.run_bridge
    busy=fixture.Cloud.busy
    comment=fixture.Cloud.comment

    def setUp(self):
        fixture.SOURCE=ROOT/'baloot-autoreview-cloud.sh'
        fixture.Cloud.setUp(self)
        self.state['files']={'sup/example.py':'\n'.join('line' for _ in range(20))}
        gh=self.root/'bin/gh';s=gh.read_text()
        start=s.index("if a[:2]==['pr','edit']:");end=s.index("if a[:2]==['pr','list']:",start)
        s=s[:start]+'''if a[:2]==['pr','edit']:
 if s['label_rc']:sys.exit(s['label_rc'])
 labels={l['name'] for l in s['pr']['labels']}
 for i,k in enumerate(a):
  if k=='--remove-label':labels.discard(a[i+1])
  if k=='--add-label':labels.add(a[i+1])
 s['pr']['labels']=[{'name':l} for l in sorted(labels)];(r/'state.json').write_text(json.dumps(s));sys.exit()
'''+s[end:]
        needle=" endpoint=next((x for x in a if x.startswith('repos/')), '')\n"
        s=s.replace(needle,needle+''' if '/contents/' in endpoint:
  import urllib.parse,base64
  path=urllib.parse.unquote(endpoint.split('/contents/',1)[1].split('?',1)[0])
  if path not in s['files']:sys.exit(1)
  print(json.dumps(dict(type='file',path=path,encoding='base64',content=base64.b64encode(s['files'][path].encode()).decode())));sys.exit()
''')
        gh.write_text(s)

    def result(self, verdict='CHANGES REQUESTED', cid=1, extra='', findings=None):
        c=self.comment(verdict,cid,extra)
        c['updated_at']=c['created_at']=f'2026-11-12T00:00:{cid:02d}Z'
        c['html_url']=f'https://github.com/Khalid9814/baloot-platform/issues/7#issuecomment-{cid}'
        if findings is not None:
            lines=c['body'].splitlines()
            c['body']='\n'.join('REVIEW-FINDINGS: '+json.dumps(findings) if line.startswith('REVIEW-FINDINGS: ') else line for line in lines)
        return c

    def test_G098_thread_only_pending_pass_restores_prepared_and_retires_own_evidence(self):
        self.busy();self.state['threads']=1;self.state['comments']=[self.result('PASS')]
        self.run_bridge(NODISPATCH='1',MARK_OK='1')
        self.state=json.loads((self.root/'state.json').read_text());self.state['threads']=0
        self.run_bridge(NODISPATCH='1',MARK_OK='1')
        labels={l['name'] for l in json.loads((self.root/'state.json').read_text())['pr']['labels']}
        self.assertIn('autopilot:prepared',labels);self.assertNotIn('autopilot:needs-fix',labels)
        self.assertFalse((self.s/'evidence-7.md').exists())

    def test_G098_newer_evidence_is_never_retired_or_requeued(self):
        self.busy();self.state['threads']=1;self.state['comments']=[self.result('PASS')]
        self.run_bridge(NODISPATCH='1',MARK_OK='1')
        self.state=json.loads((self.root/'state.json').read_text());self.state['threads']=0
        (self.s/'evidence-7.md').write_text('new independent blocker')
        self.run_bridge(NODISPATCH='1',MARK_OK='1')
        self.assertEqual((self.s/'evidence-7.md').read_text(),'new independent blocker')
        labels={l['name'] for l in json.loads((self.root/'state.json').read_text())['pr']['labels']}
        self.assertIn('autopilot:needs-fix',labels)

    def test_G100_newer_disposition_supersedes_busy_result_in_both_directions(self):
        for phase in ('busy','deferred','pending'):
            for old,new in [('CHANGES REQUESTED','PASS'),('PASS','CHANGES REQUESTED')]:
                job=self.busy()
                if phase!='busy':
                    dest=self.c/('deferred/7-'+HEAD if phase=='deferred' else 'passpending-7-'+HEAD)
                    if phase=='pending':job.write_text(job.read_text().replace('acknowledged','pending'))
                    job.rename(dest);job=dest
                self.state['comments']=[self.result(old),self.result(new,2)]
                self.state['comments'][1]['body']=self.state['comments'][1]['body'].replace(ATTEMPT,'other-attempt')
                self.run_bridge(NODISPATCH='1',MARK_OK='1')
                self.assertFalse((self.s/'evidence-7.md').exists())
                self.assertFalse((self.root/'marks').exists())
                self.assertFalse(job.exists())

    def test_G101_normal_asset_unicode_and_space_paths_are_actionable(self):
        paths=['apps/mobile/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-20x20@1x.png','assets/صورة + 1.txt']
        for path in paths:
            self.state['files'][path]='content\n';self.busy()
            self.state['comments']=[self.result(findings=[dict(path=path,line=1,reason='Concrete asset defect')])]
            self.run_bridge(NODISPATCH='1')
            self.assertFalse((self.c/'busy/session').exists())
            self.assertIn(path,(self.s/'evidence-7.md').read_text())

    def test_G102_invalid_or_unusable_targets_never_charge_repair(self):
        for path,line in [('.',1),('../outside',1),('missing.py',1),('sup/example.py',21),('sup/example.py',True)]:
            self.busy();self.state['comments']=[self.result(findings=[dict(path=path,line=line,reason='defect')])]
            self.run_bridge(NODISPATCH='1')
            self.assertTrue((self.c/'busy/session').exists())
            self.assertFalse((self.s/'evidence-7.md').exists())

    def test_G102_delivered_findings_come_from_validated_json(self):
        self.busy();self.state['comments']=[self.result(findings=[dict(path='sup/example.py',line=3,reason='JSON defect, not stale prose')])]
        self.run_bridge(NODISPATCH='1')
        evidence=(self.s/'evidence-7.md').read_text()
        self.assertIn('sup/example.py:3',evidence);self.assertIn('JSON defect',evidence)
        self.assertNotIn('sup/example.py:12',evidence)

    def test_G105_malformed_job_is_quarantined_with_specific_rearm_alert(self):
        for bad in ('bad-time','99999999999999999999999999999999'):
            p=self.busy();fields=p.read_text().split();fields[2]=bad;p.write_text(' '.join(fields)+'\n')
            self.run_bridge(NODISPATCH='1')
            self.assertFalse(p.exists());self.assertTrue((self.c/'uncertain/session').exists())
            self.assertIn('reconcile-session',(self.s/'ESCALATE-reviewjob-session').read_text())
            self.assertFalse((self.root/'dispatched').exists())
            (self.c/'uncertain/session').unlink()

    def test_G105_leading_zero_decimal_timestamp_is_accepted(self):
        p=self.busy();fields=p.read_text().split();fields[2]='0'+fields[2];p.write_text(' '.join(fields)+'\n')
        self.state['comments']=[self.result('PASS')]
        r=self.run_bridge(NODISPATCH='1',MARK_OK='1')
        self.assertNotIn('value too great',r.stderr);self.assertTrue((self.root/'marks').exists())

    def test_G106_followup_slug_collisions_preserve_each_thread(self):
        self.busy();self.state['comments']=[self.result('PASS',extra='## FOLLOWUP repeated!\nTHREAD-ID: PRRT_first\nfirst reason\n## FOLLOWUP repeated?\nTHREAD-ID: PRRT_second\nsecond reason\n')]
        self.run_bridge(NODISPATCH='1',MARK_OK='1')
        for tid in ('PRRT_first','PRRT_second'):self.assertTrue((self.s/f'followup-proposals/{tid}.md').exists())

    def test_G106_ambiguous_thread_identity_is_never_acknowledged(self):
        self.busy();self.state['comments']=[self.result('PASS',extra='## FOLLOWUP repeated\nTHREAD-ID: PRRT_first\nTHREAD-ID: PRRT_second\nreason\n')]
        self.run_bridge(NODISPATCH='1',MARK_OK='1')
        self.assertTrue((self.c/'busy/session').exists())
        self.assertFalse((self.root/'marks').exists())

    def test_G105_corrupt_session_field_never_releases_filename_custody(self):
        p=self.busy();fields=p.read_text().split();fields[-1]='other-session';raw=' '.join(fields)+'\n';p.write_text(raw)
        self.run_bridge(NODISPATCH='1')
        self.assertFalse(p.exists())
        self.assertEqual((self.c/'uncertain/session').read_text(),raw)

    def test_G105_explicit_remote_completion_rearms_quarantined_session(self):
        p=self.busy();fields=p.read_text().split();fields[2]='bad-time';p.write_text(' '.join(fields)+'\n')
        self.run_bridge(NODISPATCH='1')
        result=subprocess.run(['bash',str(self.root/'bridge.sh'),'--reconcile-session','session','--remote-complete'],env=self.env,capture_output=True,text=True,timeout=5)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertFalse((self.c/'uncertain/session').exists())
        self.assertEqual(len(list((self.c/'results').glob('reconciled-session-*'))),1)
        self.run_bridge()
        self.assertTrue((self.root/'dispatched').exists())

    def test_G102_explicit_pr_metadata_target_is_actionable(self):
        self.busy();self.state['comments']=[self.result(findings=[dict(target='pr-body',line=1,reason='Required body evidence is missing')])]
        self.run_bridge(NODISPATCH='1')
        self.assertIn('pr-body:1',(self.s/'evidence-7.md').read_text())

    def test_G106_identical_slugs_and_fenced_fake_sections_keep_two_threads(self):
        self.busy();self.state['comments']=[self.result('PASS',extra='## FOLLOWUP repeated\nTHREAD-ID: PRRT_first\n```md\n## FOLLOWUP fake\n```\n## FOLLOWUP repeated\nTHREAD-ID: PRRT_second\nsecond reason\n')]
        self.run_bridge(NODISPATCH='1',MARK_OK='1')
        for tid in ('PRRT_first','PRRT_second'):self.assertTrue((self.s/f'followup-proposals/{tid}.md').exists())
