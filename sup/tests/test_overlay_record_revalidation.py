"""Exact malformed TSV cannot become approved MINI authority after overlays."""
import copy
import csv
import io
import json
import unittest
from unittest.mock import patch

from sup.tests import test_issue02_effective_inputs as effective_fixture
from plan_evidence import Provider
from plan_overlays import load_effective
from plan_records import COLUMNS,read_records,revalidate_records,sha
import agreement_sources as sources


class OverlayRecordRevalidation(unittest.TestCase):
    def fixture(self):
        f=effective_fixture.EffectiveInputs();f.setUp();self.addCleanup(f.doCleanups)
        return f

    def path(self,f):return f.f.root/'plan-completions.tsv'

    def write(self,f,rows):
        stream=io.StringIO();writer=csv.writer(stream,delimiter='\t',lineterminator='\n')
        writer.writerow(COLUMNS);writer.writerows(rows);self.path(f).write_text(stream.getvalue())

    def columns(self,f):return list(csv.reader(io.StringIO(self.path(f).read_text()),delimiter='\t'))[1:]

    def effective(self,f):
        path=f.f.root/sources.V53_FILE
        with patch.object(Provider,'queue_tasks',return_value={}):
            return load_effective(path,f.state,f.f.root,self.path(f),
                                  context=dict(plan=path,completions=self.path(f)))

    def nested(self,f):
        f.child['kind']='CHECK';f.seal()
        child=dict(slice_id='GRAND',kind='PR',order=f.child['order']+1/1000,
                   objective='Reviewed grandchild objective.',expected_files=['docs/original.md'],
                   packet_state='TO_WRITE',depends_on=[],generated_by='CHILD')
        bundle=[child];digest=sha(json.dumps(bundle,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode())
        block='- 2026-11-12T00:00:02Z OWNER chat CHILD Question: «Approve mini-replan CHILD sha256='+digest+'?» Answer verbatim: «yes»'
        f.ledger([*f.extra,block]);reviews=[]
        for number,agent in ((41,'Claude'),(42,'Codex')):
            reviews.append(f.save(number,dict(slice_id='CHILD',sha256=digest,outcome='PASS',
                reviewer=dict(agent=agent,model=agent,instance=agent+' grandchild review'))))
        payload=dict(slices=bundle,digest=digest,
                     owner=dict(evidence_url='ledger:2026-11-12T00:00:02Z',evidence_sha256=sha(block.encode())),
                     reviews=reviews,author=dict(agent='supervisor',instance='grandchild author'))
        reference=f.save(40,payload)
        row=dict(row_id='mini-2',slice_id='CHILD',kind='MINI-REPLAN-APPROVED',attempt='1',supersedes='-',
                 utc_date='2026-11-12T01:00:01Z',outcome='PASS',who='supervisor',**reference)
        rows=[*self.columns(f),[row[k] for k in COLUMNS]];self.write(f,rows)
        return rows

    def test_eleventh_column_never_materializes_otherwise_approved_mini(self):
        f=self.fixture();rows=self.columns(f);rows[0].append('extra source column');self.write(f,rows)
        parsed=read_records(self.path(f).read_text(),{'S1'})
        self.assertEqual(parsed[0]['invalid'],'expected ten nonempty columns')
        self.assertEqual(set(parsed[0]),set(COLUMNS)|{'sid','line','invalid'})
        self.assertNotIn('CHILD',{s['slice_id'] for s in self.effective(f)['slices']})
        with self.assertRaises(ValueError):f.generate()
        self.assertFalse((f.f.root/'agreement-inputs/CHILD.json').exists())

    def test_malformed_later_attempt_contaminates_earlier_valid_pass_after_every_reparse(self):
        f=self.fixture();rows=self.columns(f);later=list(rows[0])
        later[0]='mini-later';later[3]='2';later[4]=rows[0][0];later.append('unaccepted column')
        self.write(f,[*rows,later]);parsed=read_records(self.path(f).read_text(),{'S1'})
        for _ in range(3):
            self.assertTrue(all(row['invalid'] for row in parsed))
            self.assertEqual({row['sid'] for row in parsed},{'S1'})
            parsed=revalidate_records(parsed,{'S1','CHILD'})
        self.assertNotIn('CHILD',{s['slice_id'] for s in self.effective(f)['slices']})

    def test_malformed_multiline_csv_keeps_starting_identity_and_contagious_error(self):
        f=self.fixture();self.path(f).write_text(self.path(f).read_text()+'"broken\tS1\tCHECK\nunclosed tail')
        parsed=read_records(self.path(f).read_text(),{'S1'})
        self.assertEqual(parsed[-1]['sid'],'S1');self.assertIn('malformed TSV',parsed[-1]['invalid'])
        for _ in range(2):
            self.assertTrue(parsed[0]['invalid']);parsed=revalidate_records(parsed,{'S1','CHILD'})
            self.assertIn('malformed TSV',parsed[-1]['invalid']);self.assertEqual(parsed[-1]['sid'],'S1')
        self.assertNotIn('CHILD',{s['slice_id'] for s in self.effective(f)['slices']})

    def test_malformed_tail_with_quoted_sid_invalidates_prior_pass(self):
        f=self.fixture()
        self.path(f).write_text(self.path(f).read_text()+'bad\t"S1"\t"unclosed')
        parsed=read_records(self.path(f).read_text(),{'S1'})
        self.assertEqual(parsed[-1]['sid'],'S1')
        self.assertIn('malformed TSV',parsed[-1]['invalid'])
        self.assertTrue(parsed[0]['invalid'])
        self.assertNotIn('CHILD',{s['slice_id'] for s in self.effective(f)['slices']})

    def test_malformed_tail_parses_quoted_multiline_row_id_before_sid(self):
        f=self.fixture()
        for row_id in ('"row\tOTHER"','"row\nOTHER"','"row\r\nOTHER"','"row""quoted\tOTHER"'):
            with self.subTest(row_id=row_id):
                text=self.path(f).read_text()+row_id+'\t"S1"\t"unclosed'
                parsed=read_records(text,{'S1','OTHER'})
                self.assertEqual(parsed[-1]['sid'],'S1')
                self.assertIn('malformed TSV',parsed[-1]['invalid'])
                self.assertTrue(parsed[0]['invalid'])
                self.assertTrue(revalidate_records(parsed,{'S1','OTHER','CHILD'})[0]['invalid'])

    def test_valid_prefix_never_takes_sid_from_inside_quoted_row_id(self):
        f=self.fixture()
        for target,known in (('S2',{'S1','S2'}),('UNKNOWN',{'S1'})):
            with self.subTest(target=target):
                text=self.path(f).read_text()+'"row\tS1\tinside\nrow"\t"'+target+'"\t"unclosed'
                parsed=read_records(text,known)
                self.assertEqual(parsed[-1]['sid'],target if target in known else '?')
                self.assertIn('malformed TSV',parsed[-1]['invalid'])
                self.assertIsNone(parsed[0]['invalid'])
                reparsed=revalidate_records(parsed,known|{'UNKNOWN'})
                self.assertEqual(reparsed[-1]['sid'],target)
                self.assertIsNone(reparsed[0]['invalid'])

    def test_only_unknown_identity_clears_when_real_parent_materializes(self):
        f=self.fixture();self.nested(f)
        parsed=read_records(self.path(f).read_text(),{'S1'})
        self.assertEqual(parsed[-1]['invalid'],'unknown slice_id')
        self.assertIsNone(revalidate_records(parsed,{'S1','CHILD'})[-1]['invalid'])
        self.assertIn('GRAND',{s['slice_id'] for s in self.effective(f)['slices']})

    def test_unknown_identity_does_not_hide_intrinsic_fields_columns_or_duplicate_ids(self):
        f=self.fixture();rows=self.nested(f)
        mutations=[(None,'extra'),(2,'BOGUS'),(3,'3'),(4,'other-row'),(5,'not UTC'),(6,'BOGUS'),(8,'bad hash'),(0,'mini-1')]
        for index,value in mutations:
            changed=copy.deepcopy(rows)
            if index is None:changed[-1].append(value)
            else:changed[-1][index]=value
            with self.subTest(index=index):
                self.write(f,changed);parsed=read_records(self.path(f).read_text(),{'S1'})
                self.assertTrue(revalidate_records(parsed,{'S1','CHILD'})[-1]['invalid'])
                self.assertNotIn('GRAND',{s['slice_id'] for s in self.effective(f)['slices']})

    def test_csv_error_for_initially_unknown_child_remains_contagious_when_id_materializes(self):
        f=self.fixture();self.nested(f)
        self.path(f).write_text(self.path(f).read_text()+'"broken\tCHILD\tCHECK\nunclosed tail')
        parsed=read_records(self.path(f).read_text(),{'S1'})
        self.assertEqual(parsed[-1]['sid'],'?')
        rechecked=revalidate_records(parsed,{'S1','CHILD'})
        child_rows=[row for row in rechecked if row['sid']=='CHILD']
        self.assertEqual(len(child_rows),2);self.assertTrue(all(row['invalid'] for row in child_rows))
        self.assertIn('malformed TSV',child_rows[-1]['invalid'])
        effective=self.effective(f)
        self.assertIn('CHILD',{row['slice_id'] for row in effective['slices']})
        self.assertNotIn('GRAND',{row['slice_id'] for row in effective['slices']})

    def test_valid_quoted_tabs_and_newlines_keep_source_semantics(self):
        f=self.fixture();rows=self.columns(f);rows[0][-1]='reviewed author\twith quoted\ncontext';self.write(f,rows)
        parsed=read_records(self.path(f).read_text(),{'S1'})
        self.assertIsNone(parsed[0]['invalid'])
        self.assertEqual(revalidate_records(parsed,{'S1'})[0]['who'],rows[0][-1])
        self.assertIn('CHILD',{s['slice_id'] for s in self.effective(f)['slices']})

    def test_parsed_carrier_mutation_is_refused_instead_of_reusing_old_source(self):
        f=self.fixture();source=self.path(f).read_text()
        for change in ('field','invalid','clear-invalid','append','raw'):
            parsed=read_records(source,{'S1'})
            if change=='field':parsed[0]['who']='changed'
            elif change=='invalid':parsed[0]['invalid']='caller refusal'
            elif change=='clear-invalid':
                parsed=read_records(source.rstrip('\n')+'\textra\n',{'S1'});parsed[0]['invalid']=None
            elif change=='append':parsed.append(dict(parsed[0],row_id='another'))
            else:parsed.source=source+'\n'
            with self.subTest(change=change),self.assertRaisesRegex(ValueError,'changed before identity revalidation'):
                revalidate_records(parsed,{'S1','CHILD'})

    def test_plain_fixture_rows_preserve_invalidity_without_claiming_recovered_source(self):
        f=self.fixture();rows=self.columns(f);rows[0].append('extra');self.write(f,rows)
        plain=list(read_records(self.path(f).read_text(),{'S1'}))
        for _ in range(3):
            plain=revalidate_records(plain,{'S1','CHILD'})
            self.assertEqual(plain[0]['invalid'],'expected ten nonempty columns')
            self.assertEqual(plain[0]['sid'],'S1')


if __name__=='__main__':unittest.main()
