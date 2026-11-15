"""Exact comment metadata is required even when the expected body hash matches."""
import copy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sup.tests import test_issue02_input_context as context_fixture
from agreement_producer_parts import input_context
from plan_evidence import Provider
from plan_records import sha
import agreement_sources as sources


class ArtifactEnvelopes(unittest.TestCase):
    source='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-1'
    body='{"kind":"source-context","value":"same exact bytes"}'

    def row(self):
        return dict(id=1,html_url=self.source,updated_at='2026-11-12T00:00:00Z',user=dict(login='fixture'),
                    issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527',body=self.body)

    def invalid(self):
        missing=self.row();missing.pop('id')
        other=self.row();other.update(id=2,html_url=self.source.replace('comment-1','comment-2'))
        wrong_url=self.row();wrong_url['html_url']=other['html_url']
        no_stamp=self.row();no_stamp.pop('updated_at')
        no_user=self.row();no_user['user']={}
        return [missing,other,wrong_url,no_stamp,no_user]

    def test_exact_envelope_passes_and_same_body_wrong_identity_refuses(self):
        expected=sha(self.body.encode())
        self.assertEqual(sources.artifact_source(self.source,None,lambda n:self.row()),self.body)
        for row in self.invalid():
            with self.subTest(row=row):
                self.assertEqual(sha(row['body'].encode()),expected)
                with self.assertRaises(ValueError):
                    sources.artifact_source(self.source,None,lambda n:row)
        wrong_issue=self.row();wrong_issue.update(issue_url=wrong_issue['issue_url'].replace('1527','929'),
                                                 html_url=self.source.replace('1527','929'))
        with self.assertRaises(ValueError):sources.artifact_source(self.source,None,lambda n:wrong_issue)

    def test_adapter_refuses_bad_metadata_before_recording_cited_body(self):
        f=context_fixture.CurrentInputContext();f.setUp();self.addCleanup(f.doCleanups)
        for row in self.invalid():
            with self.subTest(row=row):
                p=input_context.bind(Provider(f.f.plan,f.e.state,f.f.root,merged=[],open_prs=[]),f.f.root,
                                     context=dict(comment_command_json='["fixture-comment"]'))
                result=SimpleNamespace(stdout=json.dumps(row),returncode=0,stderr='')
                with patch.object(input_context.subprocess,'run',return_value=result),self.assertRaises(ValueError):
                    p.read(self.source)
                self.assertNotIn('github:issues/comments/1',p.inputs)
        p=input_context.bind(Provider(f.f.plan,f.e.state,f.f.root,merged=[],open_prs=[]),f.f.root,
                             context=dict(comment_command_json='["fixture-comment"]'))
        raw=json.dumps(self.row())
        with patch.object(input_context.subprocess,'run',return_value=SimpleNamespace(stdout=raw,returncode=0,stderr='')):
            self.assertEqual(p.read(self.source),self.body.encode())
        self.assertEqual(p.inputs['github:issues/comments/1'],raw.encode())
