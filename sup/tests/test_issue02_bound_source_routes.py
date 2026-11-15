"""Path-bound Owner transports retain their actual source routes in replay."""
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sup.tests import test_issue02_input_context as context_fixture
from agreement_producer_parts.input_context import bind
from agreement_producer_parts.source_routes import KEY
from plan_evidence import Provider
from plan_audit import Replay
from plan_owner import Owner
import agreement_inputs as ai
import agreement_sources as sources


class BoundSourceRoutes(unittest.TestCase):
    def fixture(self):
        f=context_fixture.CurrentInputContext();f.setUp();self.addCleanup(f.doCleanups)
        outside=tempfile.TemporaryDirectory();self.addCleanup(outside.cleanup)
        directory=Path(outside.name)
        paths={key:directory/name for key,name in
               [('ledger','owner.md'),('chain','chain.tsv'),('checkpoint','echo.json')]}
        for key,name in [('ledger','claude-ledger.md'),('chain','owner-answers.chain.tsv'),
                         ('checkpoint','owner-answers.chain.tsv.checkpoint.json')]:
            paths[key].write_bytes((f.f.root/name).read_bytes())
        env=patch.dict(os.environ,{'OWNER_CHAIN_CHECKPOINT':str(paths['checkpoint'])})
        env.start();self.addCleanup(env.stop)
        owner=Owner(f.f.plan,paths['ledger'].read_text,paths['chain'].read_text,state=f.e.state)
        return f,paths,owner

    def test_bound_external_paths_without_context_replay_with_no_live_reads(self):
        f,paths,owner=self.fixture()
        for name in ('claude-ledger.md','owner-answers.chain.tsv','owner-answers.chain.tsv.checkpoint.json'):
            (f.f.root/name).write_text('poisoned unused default')
        p=bind(Provider(f.f.plan,f.e.state,f.f.root,merged=[],open_prs=[]),f.f.root,owner=owner)
        expected=p.owner.block(ai.APPROVAL)
        routes=json.loads(p.inputs[KEY])
        for key,path in paths.items():
            self.assertEqual(routes[key],str(path))
            self.assertEqual(p.inputs[str(path)],path.read_bytes())
        self.assertEqual(set(routes),{'version','tasks','ledger','chain','checkpoint','plan','completions','artifact_context_reader'})
        self.assertFalse(routes['artifact_context_reader'])
        saved=dict(p.inputs,plan=f.f.raw,merged=b'[]',open=b'[]')
        for path in paths.values():path.unlink()
        with patch.object(sources,'read_regular',side_effect=AssertionError('live task read in replay')), \
             patch.object(Path,'read_text',side_effect=AssertionError('live text read in replay')), \
             patch.object(Path,'read_bytes',side_effect=AssertionError('live byte read in replay')):
            replay=Replay(SimpleNamespace(items=saved,read=lambda key:saved[key]),
                          dict(state=str(f.e.state),repo=str(f.f.root)))
            self.assertEqual(replay.owner.block(ai.APPROVAL),expected)

    def test_explicit_path_mismatch_cannot_replace_the_supplied_owner(self):
        f,paths,owner=self.fixture()
        other=f.f.root/'different-owner.md';other.write_text('different unapproved owner')
        p=bind(Provider(f.f.plan,f.e.state,f.f.root,merged=[],open_prs=[]),f.f.root,owner=owner,
               context=dict(ledger=other))
        with self.assertRaisesRegex(ValueError,'current owner source differs'):
            p.owner.block(ai.APPROVAL)
        self.assertEqual(json.loads(p.inputs[KEY])['ledger'],str(other))
        self.assertEqual(owner.ledger(),paths['ledger'].read_text())
