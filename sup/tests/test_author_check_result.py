"""Hosted pure diagnostic schema tests; no authority or model adapters."""
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from author_check_result import Report,admission_result,encoded,sha,validate,write


class AuthorCheckResult(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)

    def report(self):
        report=Report()
        report.add('file-size.discovery','pass','FILE_SIZE_DISCOVERED',scripts=[])
        report.add('library-admission','pass','ADMISSION_OK')
        report.add('expected-files','pass','EXPECTED_FILES_OK')
        return report

    def test_seven_frozen_five_body_identifies_exact_two_without_changing_inputs(self):
        entries=[f'LIBRARY_ADMISSION: API {n} | Python@3 | module | proof' for n in range(7)]
        frozen='\n'.join(entries);body='Complete narrative\n'+'\n'.join(entries[:5])
        row=admission_result(body,frozen,'NONE: unrelated legacy')
        self.assertEqual(row['status'],'fail');self.assertEqual(row['code'],'ADMISSION_BODY_INCOMPLETE')
        self.assertEqual(row['details']['missing_entries'],entries[5:]);self.assertEqual(row['details']['required_entries'],entries)
        self.assertEqual(row['details']['source'],'frozen');self.assertTrue(row['details']['heading_present'])
        self.assertEqual(admission_result(body+'\n'+'\n'.join(entries[5:]),frozen,'')['status'],'pass')
        self.assertEqual(frozen,'\n'.join(entries));self.assertTrue(body.endswith(entries[4]))

    def test_missing_authority_heading_and_legacy_none_have_distinct_results(self):
        missing=admission_result('## LIBRARY_ADMISSION\n','','')
        self.assertEqual(missing['code'],'ADMISSION_AUTHORITY_MISSING');self.assertEqual(missing['details']['source'],'missing')
        self.assertEqual(missing['details']['required_entries'],[])
        for frozen in ('','Archive without entries'):
            row=admission_result('## LIBRARY_ADMISSION\nNONE: existing helpers only\n',frozen,'Old narrative\nNONE: existing helpers only\n')
            self.assertEqual(row['status'],'pass');self.assertEqual(row['details']['source'],'legacy-current-body')
            self.assertEqual(row['details']['required_entries'],['NONE: existing helpers only'])
        row=admission_result('NONE: existing helpers only\n','NONE: existing helpers only\n','')
        self.assertEqual(row['status'],'fail');self.assertFalse(row['details']['heading_present'])

    def test_raw_byte_digests_are_distinct_from_newline_normalized_check_text(self):
        path=self.root/'frozen.md';raw='LIBRARY_ADMISSION: مثال\r\nNONE: helpers\r'.encode();path.write_bytes(raw)
        report=self.report();text=report.observe('frozen',path)
        self.assertEqual(text,'LIBRARY_ADMISSION: مثال\nNONE: helpers\n')
        row=report.result();self.assertEqual(row['inputs']['frozen']['sha256'],hashlib.sha256(raw).hexdigest())
        self.assertEqual(row['inputs']['frozen']['length'],len(raw));self.assertEqual(path.read_bytes(),raw)
        payload={k:v for k,v in row.items() if k!='payload_sha256'}
        self.assertEqual(row['payload_sha256'],sha(encoded(payload)))
        self.assertEqual(row,report.result());path.write_bytes(raw+b'changed')
        report.observe('frozen',path);self.assertNotEqual(row['payload_sha256'],report.result()['payload_sha256'])

    def test_missing_input_is_explicit_and_does_not_fabricate_digest(self):
        report=self.report();self.assertEqual(report.observe('missing',self.root/'absent'),'')
        row=report.result()['inputs']['missing'];self.assertFalse(row['present'])
        self.assertIsNone(row['sha256']);self.assertIsNone(row['length'])

    def test_schema_refuses_omitted_duplicate_unknown_or_inconsistent_checks(self):
        value=self.report().result();payload={k:v for k,v in value.items() if k!='payload_sha256'}
        for mutate in (lambda v:v['checks'].pop(),lambda v:v['checks'].append(v['checks'][0]),
                       lambda v:v['checks'][0].update(status='unknown'),lambda v:v.update(ok=False),
                       lambda v:v.update(version=True),lambda v:v.update(unrecognized=True)):
            broken=copy.deepcopy(payload);mutate(broken)
            with self.assertRaises(ValueError):validate(broken)
        report=self.report()
        with self.assertRaises(ValueError):report.add('library-admission','pass','ADMISSION_OK')
        report.add('file-size.command.0','infrastructure','FILE_SIZE_EXECUTION_ERROR',returncode=None)
        self.assertFalse(report.result()['ok'])
        for descriptor in (dict(path='input',present=True,sha256='bad',length=1),
                           dict(path='input',present=False,sha256='0'*64,length=0),
                           dict(path='input',present=True,sha256='0'*64,length=True)):
            broken=copy.deepcopy(payload);broken['inputs']['bad']=descriptor
            with self.assertRaisesRegex(ValueError,'input digest'):validate(broken)

    def test_optional_output_is_atomic_bound_and_cannot_replace_source_inputs(self):
        report=self.report();source=self.root/'source';source.write_bytes(b'original input')
        report.observe('input',source);value=report.result();output=self.root/'diagnostics.json'
        write(output,value,[source]);self.assertEqual(json.loads(output.read_bytes()),value)
        self.assertEqual(os.stat(output).st_mode&0o777,0o600)
        before=output.read_bytes()
        with patch('author_check_result.os.replace',side_effect=OSError('injected full disk')),self.assertRaises(OSError):
            write(output,value,[source])
        self.assertEqual(output.read_bytes(),before);self.assertEqual(list(self.root.glob('.author-check-*')),[])
        with self.assertRaisesRegex(ValueError,'check input'):write(source,value,[source])
        self.assertEqual(source.read_bytes(),b'original input')
        tampered=dict(value,payload_sha256='0'*64)
        with self.assertRaisesRegex(ValueError,'digest'):write(output,tampered,[])

    def test_output_refuses_symlink_ancestry_nonregular_and_source_root(self):
        value=self.report().result();real=self.root/'directory';real.mkdir()
        alias=self.root/'alias';alias.symlink_to(real,target_is_directory=True)
        leaf=self.root/'leaf';leaf.symlink_to(real/'unused')
        with self.assertRaises(OSError):write(alias/'report.json',value,[])
        with self.assertRaisesRegex(ValueError,'nonregular'):write(leaf,value,[])
        with self.assertRaisesRegex(ValueError,'nonregular'):write(real,value,[])
        with self.assertRaisesRegex(ValueError,'outside source'):write(real/'report.json',value,[],roots=[real])
        with self.assertRaisesRegex(ValueError,'ambiguous'):write(real/'..'/'report.json',value,[])
        self.assertEqual(list(real.iterdir()),[])

    def test_output_byte_budget_and_file_fsync_failure_refuse_successful_write(self):
        report=self.report();report.context['oversized']='x'*(512*1024);value=report.result()
        output=self.root/'diagnostics.json'
        with self.assertRaisesRegex(ValueError,'byte budget'):write(output,value,[])
        self.assertFalse(output.exists())
        with patch('author_check_result.os.fsync',side_effect=OSError('injected fsync')),self.assertRaises(OSError):
            write(output,self.report().result(),[])
        self.assertFalse(output.exists());self.assertEqual(list(self.root.glob('.author-check-*')),[])


if __name__=='__main__':unittest.main()
