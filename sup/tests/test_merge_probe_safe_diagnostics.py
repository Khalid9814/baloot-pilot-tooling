"""Hosted failures expose controlled locations without exporting private data."""
import json
from pathlib import Path
import tempfile
import unittest
from sup.tests.merge_probe_diagnostics import archive


class SafeProbeDiagnostics(unittest.TestCase):
    def test_only_safe_types_locations_and_event_counts_survive_projection(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);run=root/'.merge-probe-runs'/('a'*64);run.mkdir(parents=True)
            secret='NEVER-EXPORT-OWNER-INPUT'
            failure=dict(type='ValueError',message=secret,frames=[dict(file='/private/'+secret+'/module.py',
                function='execute',line=91,locals={'private':secret})])
            (run/'execution.json').write_text(json.dumps(dict(status='refused',failure=failure,
                inputs={'private':secret},events=[dict(kind='completion',private=secret),dict(kind=secret)])))
            (run/'stdout.txt').write_text(secret)
            (run/'transport.jsonl').write_text('\n'.join(json.dumps(value) for value in (
                dict(kind='refused-io',event='open',path=secret),dict(kind=secret,event=secret))))
            result=archive(root)
            self.assertEqual(result,[dict(execution_status='refused',events={'completion':1},
                transport_events={'refused-io':1},refused_io_events={'open':1},
                **{'execution.json':dict(type='ValueError',frames=[dict(file='module.py',function='execute',line=91)])})])
            self.assertNotIn(secret,json.dumps(result))

    def test_symlinks_oversized_or_uncontrolled_diagnostics_do_not_export_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);run=root/'.merge-probe-runs'/('b'*64);run.mkdir(parents=True)
            secret='DO-NOT-EXPORT-PRIVATE'
            outside=root/'private';outside.write_text(json.dumps(dict(type=secret)))
            (run/'failure.json').symlink_to(outside)
            (run/'worker-failure.json').write_bytes(b'x'*(1024*1024+1))
            (run/'execution.json').write_text(json.dumps(dict(status=secret,failure=dict(type=secret))))
            result=archive(root)
            self.assertEqual(result,[dict(execution_status='invalid',events={})])
            self.assertNotIn(secret,json.dumps(result))
