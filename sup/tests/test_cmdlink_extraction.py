"""Worker distribution stays standalone and byte-identical after source splitting."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from sup.cmdlink.source import read_cmdlink
from sup.checks.size_inventory import size_revision_head
import os

ROOT=Path(__file__).resolve().parents[2]


class CmdlinkExtraction(unittest.TestCase):
    def test_current_bundle_reconstructs_original_worker_bytes(self):
        record=json.loads((ROOT/'sup/cmdlink/extraction.json').read_bytes())
        entry=ROOT/'sup/cmdlink-worker.sh'
        self.assertEqual(hashlib.sha256(entry.read_bytes()).hexdigest(),record['entry_sha256'])
        bundle=read_cmdlink(entry).encode()
        base=os.environ.get('TRUSTED_PR_BASE','HEAD')
        revisions=subprocess.run(['git','show',base+':sup/checks/size-revisions.json'],
            cwd=ROOT,check=True,capture_output=True).stdout
        self.assertIn(hashlib.sha256(bundle).hexdigest(),
                      {record['parent_sha256'],size_revision_head(revisions,record['parent_sha256'])})
        self.assertNotIn(b'# BEGIN cmdlink sync payload',bundle)

    def test_missing_or_changed_declared_payload_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);entry=root/'cmdlink-worker.sh'
            shutil.copy2(ROOT/'sup/cmdlink-worker.sh',entry)
            with self.assertRaises(FileNotFoundError):read_cmdlink(entry)
            shutil.copytree(ROOT/'sup/cmdlink',root/'cmdlink')
            payload=root/'cmdlink/sync-payload.sh'
            payload.write_text(payload.read_text()+'# changed\n')
            with self.assertRaisesRegex(ValueError,'digest or wiring'):read_cmdlink(entry)

    def test_assembled_worker_needs_no_local_module_for_transport(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'cmdlink.sh';expected=read_cmdlink(ROOT/'sup/cmdlink-worker.sh')
            path.write_text(expected)
            self.assertEqual(read_cmdlink(path),expected)
