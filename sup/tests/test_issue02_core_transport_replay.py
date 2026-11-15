"""Core source transports replay captured bytes and reject unrecordable authority."""
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sup.tests import test_issue02_input_context as context_fixture
from agreement_producer_parts import input_context
from agreement_producer_parts.source_routes import KEY
from plan_audit import Replay
from plan_evidence import Provider
import agreement_sources as sources


class CoreTransportReplay(unittest.TestCase):
    def inputs(self):
        fixture=context_fixture.CurrentInputContext();fixture.setUp();self.addCleanup(fixture.doCleanups)
        return fixture

    def test_snapshot_routes_explicit_files_and_comment_without_running_adapter_in_replay(self):
        f=self.inputs();paths,checkpoint=f.explicit()
        context=dict(paths,comment_command_json='["fixture-comment"]')
        plan=dict(f.f.plan,_source_sha256=f.f.digest)
        p=input_context.bind(Provider(plan,f.e.state,f.f.root,merged=[],open_prs=[]),f.f.root,context=context)
        source='tasks:context.md'; body=b'context evidence only\n';(f.f.root/'context.md').write_bytes(body)
        from plan_records import sha
        with patch.object(input_context.subprocess,'run',side_effect=f.comment_adapter):
            expected=p.owner.block('ledger:2026-11-12T00:00:00Z')
            p.api('issues/comments/1');p.task_document(source,sha(body))
        saved=dict(p.inputs,plan=json.dumps(plan).encode(),merged=b'[]',open=b'[]')
        self.assertNotIn('fixture-comment', saved[KEY].decode())
        for path in (paths['ledger'],paths['chain'],checkpoint,f.f.root/'context.md'):path.unlink()
        snap=SimpleNamespace(items=saved,read=lambda key:saved[key])
        with patch.object(input_context.subprocess,'run',side_effect=AssertionError('adapter during replay')):
            replay=Replay(snap,dict(state=str(f.e.state),repo=str(f.f.root)))
            self.assertEqual(replay.owner.block('ledger:2026-11-12T00:00:00Z'),expected)
            self.assertEqual(replay.task_document(source,sha(body)),body)
            self.assertEqual(replay.api('issues/comments/1')['body'],f.e.artifacts[next(iter(f.e.artifacts))].decode())


    def test_unrecordable_owner_callback_requires_explicit_paths_without_replacing_it(self):
        f=self.inputs()
        from plan_owner import Owner
        old=f.e.owner
        supplied=Owner(f.f.plan,lambda:old.ledger(),lambda:old.chain(),expected_head=old.expected_head,state=f.e.state)
        with self.assertRaisesRegex(ValueError,'replayable current owner source path required'):
            input_context.bind(Provider(f.f.plan,f.e.state,f.f.root,merged=[],open_prs=[]),f.f.root,owner=supplied)
        p=input_context.bind(Provider(f.f.plan,f.e.state,f.f.root,merged=[],open_prs=[]),f.f.root,owner=supplied,
                             context=dict(ledger=f.f.root/'claude-ledger.md',chain=f.f.root/'owner-answers.chain.tsv'))
        self.assertEqual(p.owner.block('ledger:2026-11-12T00:00:00Z'),old.block('ledger:2026-11-12T00:00:00Z'))
        self.assertIn(str(f.f.root/'claude-ledger.md'),p.inputs)
