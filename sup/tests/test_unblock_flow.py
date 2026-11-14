"""Batch 1 unit 1: packet quarantine and the shared admission wire contract."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from sup.tests.packet_receipt_fixture import write_receipt
from sup.tests.test_plan_enforcement import Base, sl, PN
from packet_receipt import load, problem, encode
from packet_scope import parse_expected
from plan_inputs import quarantine_alerts


class QueueQuarantine(Base):
    def test_alert_retires_on_remove_claim_or_move(self):
        item=sl('S1',1);self.packet(item)
        path=self.state/'priority-queue/broken.md'
        for destination in (None,self.state/'claims/slot1',self.state/'dedicated-queue/moved.md'):
            with self.subTest(destination=destination):
                path.write_text('TASK_CODE: BAD\n')
                self.assertEqual(self.run_plan([item])['result'],'ADMIT')
                alert=next(p for p in self.state.glob('ALERTS-queue-packet-*.json') if json.loads(p.read_text())['packet']=='priority-queue/broken.md')
                if destination: path.rename(destination)
                else: path.unlink()
                self.assertNotIn('priority-queue/broken.md',str(quarantine_alerts(self.state)))
                self.run_plan([item])
                self.assertEqual(json.loads(alert.read_text())['status'],'RESOLVED')
                if destination: destination.unlink()

    def test_symlinked_alert_archive_and_evidence_isolate_only_affected_packet(self):
        item=sl('S1',1);self.packet(item)
        path=self.state/'priority-queue/broken.md';path.write_text('TASK_CODE: BAD\n')
        row=self.run_plan([item])['quarantined_queue'][0]
        evidence=self.state/row['evidence']
        alert=next(self.state.glob('ALERTS-queue-packet-*.json'))
        outside=self.root/'outside';outside.mkdir();sentinel=outside/'sentinel';sentinel.write_text('untouched')
        import shutil
        for member in (alert,evidence,evidence.parent):
            with self.subTest(member=member):
                if member.is_dir(): shutil.rmtree(member)
                else: member.unlink()
                member.symlink_to(outside if member==evidence.parent else sentinel)
                out=self.run_plan([item])
                self.assertEqual(out['result'],'ADMIT')
                self.assertTrue(out['quarantined_queue'])
                self.assertIn('symlinked',str(out['quarantined_queue']))
                self.assertEqual(sentinel.read_text(),'untouched')
                self.assertEqual(list(outside.iterdir()),[sentinel])
                member.unlink()
                self.run_plan([item])

    def test_legacy_and_malformed_packets_beside_valid_item(self):
        item=sl('S1',1);self.packet(item)
        legacy=self.state/'dedicated-queue/legacy.md'
        good='TASK_CODE: OTHER\nGATE-MERGED: 123\n**EXPECTED_FILES:** ["docs/unrelated.md"]\n'
        legacy.write_text(good)
        self.assertEqual(parse_expected(good.splitlines()),(['docs/unrelated.md'],[]))
        self.assertEqual(self.run_plan([item])['result'],'ADMIT')
        for malformed in ('TASK_CODE: OTHER\n',good.replace('["docs/unrelated.md"]','docs/x.md or another file'),
                          good+'EXPECTED_FILES: ["docs/conflicting.md"]\n'):
            with self.subTest(malformed=malformed):
                legacy.write_text(malformed)
                out=self.run_plan([item])
                self.assertEqual(out['result'],'ADMIT')
                row=out['quarantined_queue'][0]
                self.assertEqual(row['packet'],'dedicated-queue/legacy.md')
                self.assertEqual(json.loads((self.state/row['evidence']).read_text())['packet_text'],malformed)
                self.assertEqual(row['packet_sha256'],hashlib.sha256(legacy.read_bytes()).hexdigest())
                self.assertTrue(row['reason']);self.assertTrue(row['remedy'])
                self.assertEqual(legacy.read_text(),malformed)
                self.assertIn('dedicated-queue/legacy.md',str(quarantine_alerts(self.state)))
                self.assertTrue(list((self.state/'queue-quarantine').glob('*.json')))
        legacy.write_text(good.replace('docs/unrelated.md',item['expected_files'][0]))
        self.assertNotEqual(self.run_plan([item])['result'],'ADMIT')
        self.assertIn('queued task OTHER',self.reason(self.run_plan([item]),'S1'))
        self.assertEqual(quarantine_alerts(self.state),{})

    def test_invalid_utf8_quarantines_only_its_packet(self):
        item=sl('S1',1);self.packet(item)
        (self.state/'priority-queue/broken.md').write_bytes(b'TASK_CODE: BAD\nEXPECTED_FILES: \xff\n')
        out=self.run_plan([item])
        self.assertEqual(out['result'],'ADMIT')
        self.assertEqual(out['quarantined_queue'][0]['reason'],'packet is not valid UTF-8')
        PN.publish_action(self.state,{},dict(out,result='ERROR'))
        self.assertTrue((self.state/'plan-next-action.json').is_file())

    def test_quarantine_archive_preserves_original_crlf_and_binary_bytes(self):
        item=sl('S1',1);self.packet(item)
        raw=b'TASK_CODE: BAD\r\nEXPECTED_FILES: \xff or unknown\r\n'
        (self.state/'priority-queue/broken.md').write_bytes(raw)
        row=self.run_plan([item])['quarantined_queue'][0]
        saved=json.loads((self.state/row['evidence']).read_text())
        self.assertEqual(saved['packet_text'].encode('utf-8',errors='surrogateescape'),raw)
        self.assertEqual(saved['packet_sha256'],hashlib.sha256(raw).hexdigest())


class Receipts(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.state=Path(temp.name);self.packet=self.state/'packet.md'
        self.packet.write_text('TASK_CODE: T\nEXPECTED_FILES: ["docs/a.md"]\nMEASURED_BASE: '+'a'*40+'\n')
        self.hash=hashlib.sha256(self.packet.read_bytes()).hexdigest()
        self.path=write_receipt(self.state,self.packet,self.hash)
        self.row=json.loads(self.path.read_text())

    def test_canonical_and_pretty_multiline_roundtrip(self):
        self.assertEqual(load(self.state,self.hash,self.packet.read_text()),self.row)
        self.path.write_text(json.dumps(self.row,indent=2))
        self.assertEqual(load(self.state,self.hash,self.packet.read_text()),self.row)

    def test_all_consumers_share_strict_rejections(self):
        variants=['','{} trailing','2026-11-12T00:00:00Z dry run SCOPE_OK\n',
                  json.dumps(dict(self.row,packet_sha256='b'*64)),
                  json.dumps(dict(self.row,base='b'*40)),json.dumps(dict(self.row,complete=False)),
                  json.dumps(dict(self.row,report_sha256='b'*64)),json.dumps(dict(self.row,reviewed_base=None)),
                  json.dumps(dict(self.row,report=None,report_sha256=None)),
                  json.dumps(dict(self.row,override={'kind':'supervisor-acceptance'})),
                  json.dumps(self.row).replace('"version": 2','"version": 2, "version": 2',1)]
        for raw in variants:
            with self.subTest(raw=raw):
                self.path.write_text(raw)
                self.assertIsNotNone(problem(self.state,self.hash,self.packet.read_text()))
        self.path.unlink();self.path.symlink_to(self.packet)
        self.assertIn('symlinked',problem(self.state,self.hash,self.packet.read_text()))

    def test_report_change_and_wrong_scope_are_refused(self):
        for key,value in (('verdict','SCOPE_GAPS'),('expected_files',['docs/other.md']),('gaps',[{}])):
            row=json.loads(json.dumps(self.row));row['report'][key]=value
            self.path.write_text(json.dumps(row))
            self.assertIsNotNone(problem(self.state,self.hash,self.packet.read_text()))

    def test_explicit_override_preserves_reason_and_packet_binding(self):
        reason='Resolved scope gap in recorded #1527 supervisor decision'
        self.path.write_bytes(encode(self.hash,self.packet.read_text(),'2026-11-12T00:00:00Z',reason=reason))
        self.assertEqual(load(self.state,self.hash,self.packet.read_text())['override']['reason'],reason)
        self.assertIsNotNone(problem(self.state,'c'*64,self.packet.read_text()))


if __name__=='__main__':unittest.main()
