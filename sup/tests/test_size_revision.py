"""Trusted, reviewed revisions for the standalone cmdlink size exception."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sup.checks.size_inventory import check_tools


class SizeRevision(unittest.TestCase):
    revision_path='sup/checks/size-revisions.json'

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

    def inspect(self,output,trusted_rows=None,*,path_state='file',candidate_rows=None,
                trusted_base=None,base_rows=None):
        self.target.write_bytes(output)
        if candidate_rows is not None:
            candidate=self.root/self.revision_path
            candidate.parent.mkdir(parents=True,exist_ok=True)
            candidate.write_text(json.dumps(candidate_rows))
        selected_base=None
        def git(_repo,*args):
            nonlocal selected_base
            if args[0]=='cat-file':return self.original
            if args[0]=='show' and args[1].endswith('sup/cmdlink/extraction.json'):return self.certificate
            if args[:2]==('ls-tree','-z'):
                selected_base=args[2]
                if path_state=='error':raise RuntimeError('Git tree lookup failed')
                if path_state=='absent':return b''
                mode='120000' if path_state=='symlink' else '100644'
                return f'{mode} blob deadbeef\t{self.revision_path}\0'.encode()
            if args[0]=='show' and args[1].endswith(self.revision_path):
                if trusted_base is None:
                    selected=base_rows if base_rows is not None else trusted_rows
                else:
                    selected=trusted_rows if selected_base==trusted_base else base_rows
                if selected is None:
                    selected=self.rows
                return json.dumps(selected).encode()
            raise AssertionError(args)
        with patch('cmdlink.source.read_cmdlink',return_value=output.decode()):
            return check_tools(self.root,self.tools,self.root,'trusted',git,
                lambda root,name: (root/name).read_bytes() if (root/name).is_file() else None,
                {},lambda raw:len(raw.splitlines()),262144,trusted_base=trusted_base)

    def row(self,**changes):
        row=dict(id='r1',target='sknana-tools/cmdlink.sh',from_sha256=self.digest(self.original),
                 to_sha256=self.digest(self.changed),reason='Reviewed standalone size revision',parent_row=None)
        row.update(changes);return {'version':1,'revisions':[row]}

    def test_historical_output_passes_without_revision_read(self):
        malformed={'version':2,'revisions':[]}
        for path_state,trusted_rows in [('error',self.rows),('file',malformed)]:
            with self.subTest(path_state=path_state):
                self.assertEqual(self.inspect(self.original,trusted_rows,path_state=path_state)['sha256'],
                                 self.digest(self.original))

    def test_exact_trusted_chain_head_passes(self):
        self.assertEqual(self.inspect(self.changed,self.row())['sha256'],self.digest(self.changed))

    def test_explicit_trusted_base_chain_is_used_over_unrelated_base(self):
        with patch.dict('os.environ', {'TRUSTED_PR_BASE':'ambient-real-looking-sha'}):
            self.assertEqual(self.inspect(self.changed,self.row(),trusted_base='explicit-trusted')['sha256'],
                             self.digest(self.changed))

    def test_base_is_used_when_trusted_base_is_not_passed(self):
        with patch.dict('os.environ', {'TRUSTED_PR_BASE':'ambient-real-looking-sha'}):
            self.assertEqual(self.inspect(self.changed,self.rows,base_rows=self.row())['sha256'],
                             self.digest(self.changed))

    def test_explicit_trusted_base_rejects_chain_available_only_at_base(self):
        with self.assertRaisesRegex(ValueError,'generated cmdlink differs'):
            self.inspect(self.changed,self.rows,base_rows=self.row(),trusted_base='explicit-trusted')

    def test_MUTATION_CHAIN_PREFIX_is_checked_by_check_tools(self):
        rows=self.row()
        rows['revisions'][0]['from_sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'invalid trusted size revision chain'):
            self.inspect(self.changed,rows,trusted_base='trusted')

    def test_MUTATION_CHAIN_TIP_is_checked_by_check_tools(self):
        with self.assertRaisesRegex(ValueError,'generated cmdlink differs'):
            self.inspect(b'other',self.row(),trusted_base='trusted')

    def test_MUTATION_UNRECORDED_SIZE_REVISION(self):
        with self.assertRaisesRegex(ValueError,'generated cmdlink differs'):self.inspect(self.changed)

    def test_MUTATION_SIZE_REVISION_ACCEPTS_DIFFERENT_BYTES(self):
        with self.assertRaisesRegex(ValueError,'generated cmdlink differs'):self.inspect(b'other',self.row())

    def test_MUTATION_SIZE_REVISION_REASON_OPTIONAL(self):
        rows=self.row();rows['revisions'][0]['reason']=' '
        with self.assertRaisesRegex(ValueError,'invalid trusted size revision chain'):self.inspect(self.changed,rows)

    def test_MUTATION_SIZE_REVISION_CHAIN_BREAK(self):
        rows=self.row();rows['revisions'][0]['from_sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'invalid trusted size revision chain'):self.inspect(self.changed,rows)

    def test_MUTATION_CANDIDATE_ROW_SELF_AUTHORIZES(self):
        with self.assertRaisesRegex(ValueError,'generated cmdlink differs'):
            self.inspect(self.changed,candidate_rows=self.row())

    def test_parent_row_link_break_refuses_chain(self):
        rows=self.row();second=dict(rows['revisions'][0],id='r2',from_sha256=self.digest(self.changed),parent_row=None)
        rows['revisions'].append(second)
        with self.assertRaisesRegex(ValueError,'invalid trusted size revision chain'):self.inspect(self.changed,rows)

    def test_accepted_head_cannot_skip_refused_middle_digest(self):
        rows=self.row();middle='b'*64
        second=dict(rows['revisions'][0],id='r2',from_sha256=middle,to_sha256=self.digest(b'head'),parent_row='r1')
        rows['revisions'].append(second)
        with self.assertRaisesRegex(ValueError,'invalid trusted size revision chain'):self.inspect(b'head',rows)

    def test_unknown_field_and_malformed_hash_refuse(self):
        rows=self.row();rows['revisions'][0]['extra']='ignored?'
        with self.assertRaisesRegex(ValueError,'malformed trusted size revision row'):self.inspect(self.changed,rows)
        rows=self.row();rows['revisions'][0]['to_sha256']='z'*64
        with self.assertRaisesRegex(ValueError,'invalid trusted size revision chain'):self.inspect(self.changed,rows)

    def test_later_row_requires_parent_row(self):
        rows=self.row();second=dict(rows['revisions'][0],id='r2',from_sha256=self.digest(self.changed),to_sha256=self.digest(b'next'))
        rows['revisions'].append(second)
        with self.assertRaisesRegex(ValueError,'invalid trusted size revision chain'):self.inspect(b'next',rows)

    def test_absent_at_base_means_no_revisions_and_changed_output_refuses(self):
        with self.assertRaisesRegex(ValueError,'generated cmdlink differs'):
            self.inspect(self.changed,path_state='absent',candidate_rows=self.row())

    def test_present_malformed_file_and_symlink_fail_closed(self):
        with self.assertRaisesRegex(ValueError,'malformed trusted size revisions'):
            self.inspect(self.changed,{'version':2,'revisions':[]},path_state='file')
        with self.assertRaisesRegex(ValueError,'not a regular file'):
            self.inspect(self.changed,self.row(),path_state='symlink')

    def test_trusted_tree_lookup_errors_propagate(self):
        with self.assertRaisesRegex(RuntimeError,'Git tree lookup failed'):
            self.inspect(self.changed,path_state='error')


if __name__=='__main__':unittest.main()
