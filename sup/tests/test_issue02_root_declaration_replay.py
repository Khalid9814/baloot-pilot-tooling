"""Original adopted-row declarations use the selected captured root transport."""
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import agreement_sources as sources
import agreement_producer as producer


class RootDeclarationReplay(unittest.TestCase):
    def test_cited_task_document_uses_captured_root_without_any_default_read(self):
        body=b'Captured primary context only.\n'
        digest=hashlib.sha256(body).hexdigest()
        row=dict(source='tasks:context.md',sha256=digest)
        root=json.dumps(dict(version='v53',slices=[dict(objective='adopted objective',
            source_refs=[row])])).encode()
        root_sha=hashlib.sha256(root).hexdigest()
        calls=[]
        def reader(source,pin):
            calls.append((source,pin))
            return {'tasks:context.md':body,'tasks:'+sources.V53_FILE:root}[source]
        with patch.object(sources,'V53_SHA256',root_sha),patch.object(sources,'read_regular',side_effect=AssertionError('live default read')),\
             patch.object(Path,'read_bytes',side_effect=AssertionError('live Path read')),\
             patch.object(Path,'read_text',side_effect=AssertionError('live Path read')):
            self.assertEqual(sources.validate_row('primary_evidence',row,'adopted objective',reader),body)
        self.assertEqual(calls,[('tasks:context.md',digest),('tasks:'+sources.V53_FILE,root_sha)])

    def test_missing_or_tampered_captured_root_never_falls_back_to_live_plan(self):
        body=b'context';row=dict(source='tasks:context.md',sha256=hashlib.sha256(body).hexdigest())
        for value in (None,b'changed root'):
            with self.subTest(value=value):
                def reader(source,pin):
                    if source=='tasks:context.md':return body
                    if value is None:raise KeyError(source)
                    return value
                with patch.object(sources,'read_regular',side_effect=AssertionError('live fallback')):
                    with self.assertRaises(ValueError):sources.validate_row('primary_evidence',row,'adopted objective',reader)

    def test_explicit_objective_reference_needs_no_extra_root_read(self):
        body=b'context';row=dict(source='tasks:context.md',sha256=hashlib.sha256(body).hexdigest())
        def reader(source,pin):
            self.assertEqual(source,row['source'])
            return body
        with patch.object(sources,'read_regular',side_effect=AssertionError('live fallback')):
            self.assertEqual(sources.validate_row('primary_evidence',row,'Read tasks:context.md as context',reader),body)

    def test_adopted_root_pin_cannot_be_replaced_by_new_document_and_manifest_hash(self):
        old=hashlib.sha256(b'original context').hexdigest();body=b'changed context'
        row=dict(source='tasks:context.md',sha256=hashlib.sha256(body).hexdigest())
        root=json.dumps(dict(version='v53',slices=[dict(objective='adopted objective',
            source_refs=[dict(source=row['source'],sha256=old)])])).encode()
        def reader(source,pin):return body if source==row['source'] else root
        with patch.object(sources,'V53_SHA256',hashlib.sha256(root).hexdigest()),\
             patch.object(sources,'read_regular',side_effect=AssertionError('live fallback')):
            with self.assertRaises(ValueError):sources.validate_row('primary_evidence',row,'adopted objective',reader)

    def test_build_inputs_enforces_slice_pin_even_for_explicit_objective_reference(self):
        body=b'original context';digest=hashlib.sha256(body).hexdigest()
        row=dict(source='tasks:context.md',sha256=digest)
        slice_=dict(slice_id='S',objective='Read tasks:context.md as context',source_refs=[row])
        evidence=dict(owner_instructions=[dict(source='ledger:fixture',verbatim='owner intent')],
            primary_evidence=[row],scope_constraints=[sources.issue_constraint()],open_questions=[])
        actual=producer.build_inputs(slice_,evidence,'a'*40,lambda source:'owner intent',lambda source,pin:body)
        self.assertEqual(actual['objective_intent'],slice_['objective'])
        changed=dict(evidence,primary_evidence=[dict(row,sha256=hashlib.sha256(b'changed').hexdigest())])
        with self.assertRaisesRegex(ValueError,'approved slice pin'):
            producer.build_inputs(slice_,changed,'a'*40,lambda source:'owner intent',lambda source,pin:b'changed')
