"""Trusted, reviewed revisions for the standalone cmdlink size exception."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sup.checks.size_inventory import check_tools


class SizeRevision(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'pilot';self.tools=Path(self.temp.name)/'tools'
        source=self.root/'sup/cmdlink-worker.sh';source.parent.mkdir(parents=True);source.write_bytes(b'worker')
        self.target=self.tools/'sknana-tools/cmdlink.sh';self.target.parent.mkdir(parents=True)
        self.original=b'historical\n';self.changed=b'revised\n'
        self.certificate=json.dumps(dict(parent_blob='a'*40,parent_sha256=self.digest(self.original))).encode()
        self.rows={'version':1,'revisions':[]}

    @staticmethod
    def digest(raw):return hashlib.sha256(raw).hexdigest()

    def inspect(self,output,rows=None):
        self.target.write_bytes(output)
        trusted=json.dumps(rows if rows is not None else self.rows).encode()
        def git(_repo,*args):
            if args[0]=='cat-file':return self.original
            if args[0]=='show' and args[1].endswith('sup/cmdlink/extraction.json'):return self.certificate
            if args[0]=='show' and args[1].endswith('sup/checks/size-revisions.json'):return trusted
            raise AssertionError(args)
        with patch('sup.cmdlink.source.read_cmdlink',return_value=output.decode()):
            return check_tools(self.root,self.tools,self.root,'trusted',git,
                lambda root,name: (root/name).read_bytes() if (root/name).is_file() else None,
                {},lambda raw:len(raw.splitlines()),262144)

    def row(self,**changes):
        row=dict(id='r1',target='sknana-tools/cmdlink.sh',from_sha256=self.digest(self.original),
                 to_sha256=self.digest(self.changed),reason='Reviewed standalone size revision',parent_row=None)
        row.update(changes);return {'version':1,'revisions':[row]}

    def test_historical_output_passes_without_revision(self):
        self.assertEqual(self.inspect(self.original)['sha256'],self.digest(self.original))

    def test_exact_trusted_chain_head_passes(self):
        self.assertEqual(self.inspect(self.changed,self.row())['sha256'],self.digest(self.changed))

    def test_unrecorded_or_candidate_only_revision_fails(self):
        with self.assertRaisesRegex(ValueError,'generated cmdlink differs'):self.inspect(self.changed)

    def test_wrong_output_or_empty_reason_fails(self):
        with self.assertRaisesRegex(ValueError,'generated cmdlink differs'):self.inspect(b'other',self.row())
        rows=self.row();rows['revisions'][0]['reason']=' '
        with self.assertRaisesRegex(ValueError,'invalid trusted size revision chain'):self.inspect(self.changed,rows)

    def test_chain_break_and_duplicate_identifier_fail(self):
        rows=self.row();rows['revisions'][0]['from_sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'invalid trusted size revision chain'):self.inspect(self.changed,rows)
        rows=self.row();second=dict(rows['revisions'][0],from_sha256=self.digest(self.changed),parent_row='r1')
        rows['revisions'].append(second)
        with self.assertRaisesRegex(ValueError,'invalid trusted size revision chain'):self.inspect(self.changed,rows)


if __name__=='__main__':unittest.main()
