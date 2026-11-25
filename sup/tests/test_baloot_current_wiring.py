"""Full static extraction verifier accepts only the explicit external gate delta."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from sup.checks.baloot_wiring_revision import (
    ENTRY_HISTORY,
    CLOSURE_HISTORY,
    verify_current_wiring,
)
from sup.checks.verify_baloot_extraction import verify

ROOT=Path(__file__).resolve().parents[2]

def legacy_row(path):
    row=json.loads(path.read_bytes()); old={k:v for k,v in row.items() if k!='revisions'}
    old['_review_records']=[r for r in row['revisions'] if r['policy']=='review']
    for r in row['revisions']:
        d=r['declaration']; name=r['member']; p=r['policy']
        if p=='external':old['external_revision']={'path':name,'before_sha256':r['source_sha256'],'after_sha256':r['destination_sha256']}
        elif p=='review':
            boundary=old.setdefault('review_boundary',dict(r['declaration'],members={}))
            member_records = [
                record for record in old['_review_records']
                if record['member'] == name
            ]
            if len(member_records) > 1:
                boundary['members'].setdefault(
                    name,
                    {
                        'historical_sha256': member_records[0]['source_sha256'],
                        'current_sha256': member_records[-1]['destination_sha256'],
                    },
                )
            else:
                boundary['members'].setdefault(
                    name,
                    {
                        'historical_sha256': r['source_sha256'],
                        'current_sha256': r['destination_sha256'],
                    },
                )
        elif p in ('rollout','sources','ledger'):
            old[{'rollout':'enforcement_rollout','sources':'review_batch_sources','ledger':'review_batch_ledger'}[p]]=d
        elif p=='review_batch_ledger_complete':
            old['review_batch_ledger_complete']=d
        elif p=='helper':
            parent='review_batch_sources' if name.endswith('sources.py') else 'review_batch_ledger'
            key='review_batch_sources' if parent=='review_batch_sources' else 'review_batch_ledger'
            old.setdefault(key,{'schema':'baloot-review-batch-'+('sources' if key.endswith('sources') else 'ledger')+'/v1','reason':r['reason']})
            old[key]['helper']={'path':name,'sha256':r['destination_sha256']}
    return old

def generic_row(row):
    omitted=('external_revision','review_boundary','enforcement_rollout','review_batch_sources',
             'review_batch_ledger','review_batch_ledger_complete','_review_records')
    out={key:value for key,value in row.items() if key not in omitted}
    records=[]
    def add(i,policy,name,src,dst,reason,parent=None,hpath=None,hsha=None,declaration=None):
        records.append({'id':i,'policy':policy,'member':name,'source_sha256':src,'destination_sha256':dst,'reason':reason,'parent':parent,'history_path':hpath,'history_sha256':hsha,'declaration':declaration or {}})
    x=row['external_revision'];add('gate-summary','external',x['path'],x['before_sha256'],x['after_sha256'],row['reason'])
    b=row.get('review_boundary')
    if b:
        for name,m in b['members'].items():
            if row.get('_review_records'):
                continue
            hp='sup/baloot/history/before-review-boundary-'+Path(name).name+'.txt';add('review-'+Path(name).name,'review',name,m['historical_sha256'],m['current_sha256'],b['reason'],hpath=hp,hsha=m['historical_sha256'],declaration={k:v for k,v in b.items() if k!='members'})
    if row.get('_review_records'):
        seen=set()
        for record in row['_review_records']:
            if record['policy'] == 'review' and (
                not b or record['member'] not in b['members']
            ):
                continue
            copied=dict(record)
            member_records = [
                item for item in row['_review_records']
                if item['policy'] == 'review' and item['member'] == record['member']
            ]
            if (
                len(member_records) == 1
                and record['member'] not in seen
                and record['policy'] == 'review'
                and record['member'] in b['members']
            ):
                member=b['members'][record['member']]
                copied['source_sha256']=member['historical_sha256']
                copied['destination_sha256']=member['current_sha256']
                copied['declaration']={k:v for k,v in b.items() if k!='members'}
                copied['reason']=b['reason']
            if record['policy'] == 'review' and b and record['member'] in b['members']:
                seen.add(record['member'])
            records.append(copied)
        if b:
            for name,member in b['members'].items():
                if name not in seen:
                    history='sup/baloot/history/before-review-boundary-'+Path(name).name+'.txt'
                    add('review-'+Path(name).name,'review',name,member['historical_sha256'],
                        member['current_sha256'],b['reason'],hpath=history,
                        hsha=member['historical_sha256'],
                        declaration={k:v for k,v in b.items() if k!='members'})
    x=row.get('enforcement_rollout')
    if x:
        m=x['member'];add('rollout','rollout',m['path'],m['historical_sha256'],m['current_sha256'],x['reason'],hpath='sup/baloot/history/before-enforcement-rollout-mergegate.sh.txt',hsha=m['historical_sha256'],declaration=x)
    x=row.get('review_batch_sources')
    if x:
        m=x['member'];add('sources','sources',m['path'],m['historical_sha256'],m['current_sha256'],x['reason'],hpath='sup/baloot/history/before-review-batch-sources-review-batch.sh.txt',hsha=m['historical_sha256'],declaration=x)
        h=x['helper'];add('sources-helper','helper',h['path'],h['sha256'],h['sha256'],x['reason'])
    x=row.get('review_batch_ledger')
    if x:
        m=x['member'];add('ledger','ledger',m['path'],m['historical_sha256'],m['current_sha256'],x['reason'],parent='sources',hpath='sup/baloot/history/before-review-batch-ledger-review-batch.sh.txt',hsha=m['historical_sha256'],declaration=x)
        h=x['helper'];add('ledger-helper','helper',h['path'],h['sha256'],h['sha256'],x['reason'])
    x=row.get('review_batch_ledger_complete')
    if x:
        member=x['member']
        add('ledger-complete','review_batch_ledger_complete',member['path'],
            member['historical_sha256'],member['current_sha256'],x['reason'],parent='ledger',
            hpath='sup/baloot/history/before-review-findings-ledger-review-batch.sh.txt',
            hsha=member['historical_sha256'],declaration=x)
    out['revisions']=records;return out


def review_record(root, ident, member, source, destination, parent, history):
    history_path = 'sup/baloot/history/revision-{}-{}.txt'.format(
        member.replace('/', '-'), source
    )
    path = root / history_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(history)
    return {
        'id': ident,
        'policy': 'review',
        'member': member,
        'source_sha256': source,
        'destination_sha256': destination,
        'reason': 'record ordered review transition',
        'parent': parent,
        'history_path': history_path,
        'history_sha256': hashlib.sha256(history).hexdigest(),
        'declaration': {
            'schema': 'baloot-review-boundary/v1',
            'reason': 'record ordered review transition',
        },
    }


class CurrentBalootWiring(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        shutil.copytree(ROOT/'sup/baloot',self.root/'sup/baloot')
        closure=json.loads((ROOT/'sup/baloot/closure.json').read_bytes())
        for name in ['baloot.sh',*closure['files']]:
            dest=self.root/name;dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(ROOT/name,dest)
        self.sidecar=self.root/'sup/baloot/current-wiring.json'
        if getattr(self, 'normalize_chained', True):
            self.restore_chained_baseline()

    def restore_chained_baseline(self):
        chained = {'gate.sh', 'sup/primary-evidence.sh', 'sup/review-batch.sh'}
        row = json.loads(self.sidecar.read_bytes())
        closure_path = self.root / 'sup/baloot/closure.json'
        closure = json.loads(closure_path.read_bytes())
        records = row['revisions']
        for record in records[:]:
            if record['policy'] == 'review' and record['member'] in chained:
                raw = (self.root / record['history_path']).read_bytes()
                (self.root / record['member']).write_bytes(raw)
                closure['files'][record['member']] = record['source_sha256']
                records.remove(record)
        closure_path.write_text(json.dumps(closure, indent=2) + '\n')
        self._save_generic_and_repin(row)

    def row(self):return legacy_row(self.sidecar)

    def save_row(self,row):self.sidecar.write_text(json.dumps(generic_row(row),indent=2)+'\n')

    def install_active_slot_chain(self):
        generic = json.loads(self.sidecar.read_bytes())
        parent = next(
            record for record in generic['revisions']
            if record['id'] == 'review-active-slot.sh'
        )
        existing_chain = [
            record for record in generic['revisions']
            if record['policy'] == 'review' and record['member'] == parent['member']
        ]
        if len(existing_chain) > 1:
            original = (self.root / existing_chain[0]['history_path']).read_bytes()
            return original, generic
        original = (self.root / parent['history_path']).read_bytes()
        intermediate = original + b'\n# intermediate revision\n'
        final = intermediate + b'\n# final revision\n'
        intermediate_sha = hashlib.sha256(intermediate).hexdigest()
        final_sha = hashlib.sha256(final).hexdigest()
        parent['destination_sha256'] = intermediate_sha
        (self.root / parent['member']).write_bytes(final)
        child = review_record(
            self.root,
            'active-slot-child',
            parent['member'],
            intermediate_sha,
            final_sha,
            parent['id'],
            intermediate,
        )
        generic['revisions'].append(child)
        closure_path = self.root / 'sup/baloot/closure.json'
        closure = json.loads(closure_path.read_bytes())
        closure['files'][parent['member']] = final_sha
        closure_path.write_text(json.dumps(closure, indent=2) + '\n')
        self._save_generic_and_repin(generic)
        return original, generic

    def with_ledger_complete(self):
        row=self.row()
        source=self.root/'sup/review-batch.sh'
        source_bytes=source.read_bytes()
        history=self.root/'sup/baloot/history/before-review-findings-ledger-review-batch.sh.txt'
        history.write_bytes(source_bytes)
        findings=self.root/'sup/review_batch/findings.py'
        findings.parent.mkdir(parents=True,exist_ok=True)
        if not findings.exists():
            findings.write_bytes(b'def findings(): return None\n')
        if 'review_batch_ledger' not in row:
            ledger_history=self.root/'sup/baloot/history/before-review-batch-ledger-review-batch.sh.txt'
            ledger_history.write_bytes(source_bytes)
            row['review_batch_ledger']={'schema':'baloot-review-batch-ledger/v1',
                'reason':'declare the parent ledger revision',
                'member':{'path':'sup/review-batch.sh','historical_sha256':hashlib.sha256(source_bytes).hexdigest(),
                          'current_sha256':hashlib.sha256(source_bytes).hexdigest()},
                'helper':{'path':'sup/review_batch/findings.py',
                          'sha256':hashlib.sha256(findings.read_bytes()).hexdigest()}}
        ledger=self.root/'sup/review_batch/ledger.py'
        ledger.write_bytes(b'def ledger(): return None\n')
        row['review_batch_ledger_complete']={'schema':'baloot-review-batch-ledger-complete/v1',
            'reason':'declare dormant ledger completion transition',
            'member':{'path':'sup/review-batch.sh','historical_sha256':hashlib.sha256(source_bytes).hexdigest(),
                      'current_sha256':hashlib.sha256(source_bytes).hexdigest()},
            'helpers':[{'path':'sup/review_batch/findings.py',
                        'sha256':hashlib.sha256(findings.read_bytes()).hexdigest()},
                       {'path':'sup/review_batch/ledger.py',
                        'sha256':hashlib.sha256(ledger.read_bytes()).hexdigest()}]}
        self.save_row(row)
        closure_path=self.root/'sup/baloot/closure.json'
        closure=json.loads(closure_path.read_bytes())
        closure['files']['sup/review_batch/findings.py']=hashlib.sha256(findings.read_bytes()).hexdigest()
        closure['files']['sup/review_batch/ledger.py']=hashlib.sha256(ledger.read_bytes()).hexdigest()
        closure_path.write_text(json.dumps(closure,indent=2)+'\n')
        self.repin_current()
        return self.row()

    def repin_current(self):
        """An updated claimed hash is insufficient to authorize a larger delta."""
        row=self.row();path=self.root/'sup/baloot/closure.json'
        new=hashlib.sha256(path.read_bytes()).hexdigest()
        entry=self.root/'baloot.sh'
        entry.write_bytes(entry.read_bytes().replace(row['current_closure_sha256'].encode(),new.encode(),1))
        row['current_closure_sha256']=new
        row['current_entry_sha256']=hashlib.sha256(entry.read_bytes()).hexdigest()
        self.save_row(row)

    def test_real_full_verifier_reconstructs_original_with_explicit_current_gate(self):
        certificate=json.loads((self.root/'sup/baloot/extraction.json').read_bytes())
        result=verify(self.root)
        self.assertEqual(result['reconstruction'],'PASS')
        self.assertEqual(result['modules'],12)
        self.assertEqual(result['parent_blob'],certificate['parent_blob'])
        self.assertEqual(hashlib.sha256((self.root/ENTRY_HISTORY).read_bytes()).hexdigest(),certificate['entry_sha256'])
        self.assertEqual(hashlib.sha256((self.root/CLOSURE_HISTORY).read_bytes()).hexdigest(),certificate['closure_sha256'])

    def test_ledger_complete_policy_is_allowed_and_history_bound(self):
        row=self.with_ledger_complete()
        self.assertEqual(verify(self.root)['reconstruction'],'PASS')
        generic=generic_row(row)
        record=next(item for item in generic['revisions'] if item['policy']=='review_batch_ledger_complete')
        record['member']='mergegate.sh'
        self._save_generic_and_repin(generic)
        with self.assertRaisesRegex(ValueError,'^unknown declared revision member$'):
            verify(self.root)
        row=self.with_ledger_complete()
        generic=generic_row(row)
        record=next(item for item in generic['revisions'] if item['policy']=='review_batch_ledger_complete')
        record['history_path']='sup/baloot/history/other.txt'
        self._save_generic_and_repin(generic)
        with self.assertRaisesRegex(ValueError,'^invalid declared revision history reference$'):
            verify(self.root)

    def test_save_row_round_trips_ledger_complete(self):
        row=self.with_ledger_complete()
        self.assertEqual(self.row()['review_batch_ledger_complete'],row['review_batch_ledger_complete'])
        self.assertEqual(verify(self.root)['reconstruction'],'PASS')

    def _save_generic_and_repin(self, row):
        self.sidecar.write_text(json.dumps(row,indent=2)+'\n')
        digest=hashlib.sha256((self.root/'sup/baloot/closure.json').read_bytes()).hexdigest()
        row['current_closure_sha256']=digest
        entry=self.root/'baloot.sh'
        old=json.loads(self.sidecar.read_bytes())['current_closure_sha256'].encode()
        entry.write_bytes(entry.read_bytes().replace(old,digest.encode(),1))
        row['current_entry_sha256']=hashlib.sha256(entry.read_bytes()).hexdigest()
        self.sidecar.write_text(json.dumps(row,indent=2)+'\n')

    def test_current_wiring_dispatch_skips_parent_script_checks_for_later_child(self):
        row=self.with_ledger_complete()
        script=self.root/'sup/review-batch.sh'
        original=script.read_bytes()
        child=original+b'\n# later child revision\n'
        script.write_bytes(child)
        child_sha=hashlib.sha256(child).hexdigest()
        closure_path=self.root/'sup/baloot/closure.json'
        closure=json.loads(closure_path.read_bytes())
        closure['files']['sup/review-batch.sh']=child_sha
        closure_path.write_text(json.dumps(closure,indent=2)+'\n')
        generic=generic_row(row)
        parent=next(record for record in generic['revisions']
                    if record['id']=='ledger-complete')
        boundary=json.loads(json.dumps(parent['declaration']))
        boundary['member']['current_sha256']=child_sha
        boundary['helpers']=[helper for helper in boundary['helpers']
                             if helper['path']=='sup/review_batch/findings.py']
        generic['revisions'].append({
            'id':'ledger-complete-child',
            'policy':'review_batch_ledger_complete',
            'member':'sup/review-batch.sh',
            'source_sha256':parent['destination_sha256'],
            'destination_sha256':child_sha,
            'reason':'later complete child',
            'parent':'ledger-complete',
            'history_path':'sup/baloot/history/before-review-findings-ledger-review-batch.sh.txt',
            'history_sha256':parent['destination_sha256'],
            'declaration':boundary,
        })
        self._save_generic_and_repin(generic)
        certificate=json.loads((self.root/'sup/baloot/extraction.json').read_bytes())
        result=verify_current_wiring(self.root,certificate)
        self.assertIsInstance(result,dict)

    def _complete_revision_chain(self, share_history=False):
        row=self.with_ledger_complete()
        generic=generic_row(row)
        parent=next(record for record in generic['revisions']
                    if record['id']=='ledger-complete')
        script=self.root/'sup/review-batch.sh'
        original=script.read_bytes()
        revision_b=original+b'\n# complete revision B\n'
        revision_c=revision_b+b'\n# complete revision C\n'
        sha_b=hashlib.sha256(revision_b).hexdigest()
        sha_c=hashlib.sha256(revision_c).hexdigest()
        history_b='sup/baloot/history/review-batch-ledger-complete-'+sha_b+'.txt'
        history_path=self.root/history_b
        history_path.parent.mkdir(parents=True,exist_ok=True)
        history_path.write_bytes(revision_b)
        parent['destination_sha256']=sha_b
        parent['declaration']['member']['current_sha256']=sha_b
        script.write_bytes(revision_c)
        closure_path=self.root/'sup/baloot/closure.json'
        closure=json.loads(closure_path.read_bytes())
        closure['files']['sup/review-batch.sh']=sha_c
        closure_path.write_text(json.dumps(closure,indent=2)+'\n')
        boundary=json.loads(json.dumps(parent['declaration']))
        boundary['member']['historical_sha256']=sha_b
        boundary['member']['current_sha256']=sha_c
        boundary['helpers']=[helper for helper in boundary['helpers']
                             if helper['path']=='sup/review_batch/findings.py']
        child_history=parent['history_path'] if share_history else history_b
        generic['revisions'].append({
            'id':'ledger-complete-child',
            'policy':'review_batch_ledger_complete',
            'member':'sup/review-batch.sh',
            'source_sha256':sha_b,
            'destination_sha256':sha_c,
            'reason':'later complete child',
            'parent':'ledger-complete',
            'history_path':child_history,
            'history_sha256':sha_b,
            'declaration':boundary,
        })
        self._save_generic_and_repin(generic)
        certificate=json.loads((self.root/'sup/baloot/extraction.json').read_bytes())
        return certificate

    def test_current_wiring_accepts_two_complete_script_revisions(self):
        certificate=self._complete_revision_chain()
        self.assertIsInstance(verify_current_wiring(self.root,certificate),dict)

    def test_current_wiring_refuses_shared_complete_revision_history(self):
        certificate=self._complete_revision_chain(share_history=True)
        with self.assertRaisesRegex(ValueError,'^invalid review batch ledger complete history$'):
            verify_current_wiring(self.root,certificate)

    def test_current_wiring_dispatch_skips_non_tip_helper_bytes(self):
        row=self.with_ledger_complete()
        generic=generic_row(row)
        parent=next(record for record in generic['revisions']
                    if record['id']=='ledger-complete')
        findings=self.root/'sup/review_batch/findings.py'
        changed_findings=b'def findings(): return "later helper revision"\n'
        findings.write_bytes(changed_findings)
        findings_sha=hashlib.sha256(changed_findings).hexdigest()
        closure_path=self.root/'sup/baloot/closure.json'
        closure=json.loads(closure_path.read_bytes())
        closure['files']['sup/review_batch/findings.py']=findings_sha
        closure_path.write_text(json.dumps(closure,indent=2)+'\n')
        boundary=json.loads(json.dumps(parent['declaration']))
        boundary['helpers']=[helper for helper in boundary['helpers']
                             if helper['path']=='sup/review_batch/findings.py']
        boundary['helpers'][0]['sha256']=findings_sha
        generic['revisions'].append({
            'id':'ledger-complete-findings-child',
            'policy':'review_batch_ledger_complete',
            'member':'sup/review-batch.sh',
            'source_sha256':parent['destination_sha256'],
            'destination_sha256':parent['destination_sha256'],
            'reason':'later findings helper revision',
            'parent':'ledger-complete',
            'history_path':'sup/baloot/history/before-review-findings-ledger-review-batch.sh.txt',
            'history_sha256':parent['destination_sha256'],
            'declaration':boundary,
        })
        self._save_generic_and_repin(generic)
        certificate=json.loads((self.root/'sup/baloot/extraction.json').read_bytes())
        result=verify_current_wiring(self.root,certificate)
        self.assertIsInstance(result,dict)

        ledger=self.root/'sup/review_batch/ledger.py'
        ledger.write_bytes(ledger.read_bytes()+b'# tampered current-tip helper\n')
        with self.assertRaisesRegex(ValueError,'^invalid review batch ledger complete helper$'):
            verify_current_wiring(self.root,certificate)

    def _append_findings_helper_revision(self, stale=False):
        row=self.with_ledger_complete()
        generic=generic_row(row)
        parent=next(record for record in generic['revisions']
                    if record['id']=='ledger-complete')
        findings=self.root/'sup/review_batch/findings.py'
        old_sha=hashlib.sha256(findings.read_bytes()).hexdigest()
        new_bytes=b'def findings(): return "replacement helper"\n'
        findings.write_bytes(new_bytes)
        new_sha=hashlib.sha256(new_bytes).hexdigest()
        parent['declaration']['helpers']=[
            helper for helper in parent['declaration']['helpers']
            if helper['path']!='sup/review_batch/findings.py']
        parent['declaration']['helpers'].append(
            {'path':'sup/review_batch/findings.py','sha256':new_sha})
        closure_path=self.root/'sup/baloot/closure.json'
        closure=json.loads(closure_path.read_bytes())
        closure['files']['sup/review_batch/findings.py']=new_sha
        closure_path.write_text(json.dumps(closure,indent=2)+'\n')
        source_sha=old_sha if stale else new_sha
        generic['revisions'].append({
            'id':'findings-helper-child',
            'policy':'helper',
            'member':'sup/review_batch/findings.py',
            'source_sha256':source_sha,
            'destination_sha256':new_sha,
            'reason':'record the findings helper state',
            'parent':'ledger-complete',
            'history_path':None,
            'history_sha256':None,
            'declaration':{},
        })
        self._save_generic_and_repin(generic)
        certificate=json.loads((self.root/'sup/baloot/extraction.json').read_bytes())
        return certificate

    def test_current_wiring_helper_follows_complete_revision_findings_digest(self):
        certificate=self._append_findings_helper_revision()
        self.assertIsInstance(verify_current_wiring(self.root,certificate),dict)

    def test_current_wiring_helper_rejects_stale_complete_revision_findings_digest(self):
        certificate=self._append_findings_helper_revision(stale=True)
        with self.assertRaisesRegex(ValueError,'^declared revision hash mismatch$'):
            verify_current_wiring(self.root,certificate)

    def test_full_verifier_rejects_unvalidated_helper_path_rewind(self):
        row=self.with_ledger_complete()
        generic=generic_row(row)
        complete=next(record for record in generic['revisions']
                      if record['id']=='ledger-complete')
        findings=self.root/'sup/review_batch/findings.py'
        old_sha=hashlib.sha256(findings.read_bytes()).hexdigest()
        new_bytes=b'def findings(): return "replacement helper"\n'
        findings.write_bytes(new_bytes)
        new_sha=hashlib.sha256(new_bytes).hexdigest()
        declared=complete['declaration']['helpers']
        finding=next(helper for helper in declared
                     if helper['path']=='sup/review_batch/findings.py')
        finding['sha256']=new_sha
        closure_path=self.root/'sup/baloot/closure.json'
        closure=json.loads(closure_path.read_bytes())
        closure['files']['sup/review_batch/findings.py']=new_sha
        closure_path.write_text(json.dumps(closure,indent=2)+'\n')
        sources=self.root/'sup/review_batch/sources.py'
        sources_sha=hashlib.sha256(sources.read_bytes()).hexdigest()
        generic['revisions'].extend(({
            'id':'unrelated-sources-helper',
            'policy':'helper',
            'member':'sup/review_batch/sources.py',
            'source_sha256':sources_sha,
            'destination_sha256':sources_sha,
            'reason':'record an unrelated sources helper',
            'parent':'sources-helper',
            'history_path':None,
            'history_sha256':None,
            'declaration':{'helpers':[{'path':'sup/review_batch/findings.py',
                                       'sha256':old_sha}]},
        },{
            'id':'stale-findings-child',
            'policy':'helper',
            'member':'sup/review_batch/findings.py',
            'source_sha256':old_sha,
            'destination_sha256':new_sha,
            'reason':'advance findings from the stale digest',
            'parent':'unrelated-sources-helper',
            'history_path':None,
            'history_sha256':None,
            'declaration':{},
        }))
        self._save_generic_and_repin(generic)
        with self.assertRaisesRegex(ValueError,'^invalid declared revision record$'):
            verify(self.root)

    def test_absent_ledger_complete_record_preserves_legacy_reconstruction(self):
        self.assertNotIn('review_batch_ledger_complete',self.row())
        self.assertEqual(verify(self.root)['reconstruction'],'PASS')

    def test_original_certificate_bytes_cannot_be_resealed_by_current_entry_pins(self):
        path=self.root/'sup/baloot/extraction.json';path.write_bytes(path.read_bytes()+b'\n')
        self.repin_current()
        with self.assertRaisesRegex(ValueError,'original baloot certificate changed'):verify(self.root)

    def test_historical_entry_or_closure_tamper_is_rejected(self):
        for name in (ENTRY_HISTORY,CLOSURE_HISTORY):
            with self.subTest(history=name):
                path=self.root/name;raw=path.read_bytes()
                try:
                    path.write_bytes(raw+b'\n')
                    with self.assertRaisesRegex(ValueError,'original baloot wiring history changed'):verify(self.root)
                finally:path.write_bytes(raw)

    def test_repinning_an_extra_entry_edit_does_not_authorize_it(self):
        path=self.root/'baloot.sh';path.write_bytes(path.read_bytes()+b'\n# unrelated entry edit\n')
        self.repin_current()
        with self.assertRaisesRegex(ValueError,'beyond the unique closure pin'):verify(self.root)

    def test_updated_extra_member_hash_cannot_expand_the_declared_closure_delta(self):
        name='threads.sh';path=self.root/name;path.write_bytes(path.read_bytes()+b'\n# unrelated member\n')
        closure=self.root/'sup/baloot/closure.json';row=json.loads(closure.read_bytes())
        row['files'][name]=hashlib.sha256(path.read_bytes()).hexdigest()
        closure.write_text(json.dumps(row,indent=2)+'\n');self.repin_current()
        with self.assertRaisesRegex(ValueError,'^declared revision hash mismatch$'):verify(self.root)

    def test_updated_source_wiring_is_not_part_of_the_gate_hash_revision(self):
        path=self.root/'sup/baloot/closure.json';row=json.loads(path.read_bytes())
        row['source_wiring']['gate-summary.sh'].append(['old-unrelated','new-unrelated'])
        path.write_text(json.dumps(row,indent=2)+'\n');self.repin_current()
        with self.assertRaisesRegex(ValueError,'beyond the external gate revision'):verify(self.root)

    def test_missing_unknown_or_malformed_sidecar_cannot_opt_out(self):
        original=self.sidecar.read_bytes()
        try:
            self.sidecar.unlink()
            with self.assertRaisesRegex(ValueError,'unreviewed extraction wiring'):verify(self.root)
        finally:self.sidecar.write_bytes(original)
        for change in (dict(schema='unrecognized'),dict(extra=True)):
            with self.subTest(change=change):
                row=json.loads(original);row.update(change);self.sidecar.write_text(json.dumps(row))
                with self.assertRaisesRegex(ValueError,'revision schema'):verify(self.root)
        self.sidecar.write_text('{broken')
        with self.assertRaises(json.JSONDecodeError):verify(self.root)

    def test_foreign_external_revision_cannot_authorize_another_path(self):
        row=self.row();row['external_revision']['path']='threads.sh';self.save_row(row)
        with self.assertRaisesRegex(ValueError,'unknown declared revision member'):verify(self.root)

    def test_gate_bytes_and_original_module_behavior_checks_remain_mandatory(self):
        path=self.root/'gate-summary.sh';original=path.read_bytes()
        path.write_bytes(original+b'\n# unreviewed gate edit\n')
        with self.assertRaisesRegex(ValueError,'changed baloot closure member'):verify(self.root)
        path.write_bytes(original)
        revision=self.root/'sup/baloot/mutation-revision.json'
        revision.write_bytes(revision.read_bytes()+b'\n')
        with self.assertRaisesRegex(ValueError,'unreviewed baloot behavior revision'):verify(self.root)
