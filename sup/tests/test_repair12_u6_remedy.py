"""Chooser -> remedy exits, including retained packet and semantic refusals."""
import ast
import hashlib
import json
from pathlib import Path
import unittest

from sup.tests import test_plan_remedy as fixture
from sup.tests.test_plan_enforcement import PN
from sup.tests.test_packet_dryrun_verdict import finding, response, RULE
from sup.tests.packet_receipt_fixture import write_receipt
import packet_dryrun_verdict

R = fixture.R


class Protocol(unittest.TestCase):
    def harness(self):
        f = fixture.RemedyTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        return f

    def choose(self, f, state='EXISTING', *, missing=False, stale=False,
               malformed=False, mismatch=False, agreement=False, receipt=False):
        s = f.slices[0]
        s['packet_state'] = state
        if malformed:
            s['packet_state'] = 'INVALID'
        path = f.a.state/'plan-packets/X1.md'
        path.parent.mkdir(exist_ok=True)
        if not missing:
            raw = R.administrative_packet(b'APPROACH: retained agent prose\n', s, f.scope)
            path.write_bytes(raw + ('MEASURED_BASE: '+f.base+'\n').encode())
            if mismatch:
                path.write_bytes(path.read_bytes().replace(b'OBJECTIVE: Approved objective 1', b'OBJECTIVE: old'))
            if receipt:
                write_receipt(f.a.state, path, hashlib.sha256(path.read_bytes()).hexdigest())
        env = PN.Env(f.a.state, [], [], lambda _: False, lambda _: 21 if stale else 0,
                     lambda p: hashlib.sha256(p.read_bytes()).hexdigest(), lambda *_: (0, 'RESULT: CLEAR'))
        plan = dict(slices=[s], execution_policy=dict(packet_agreement=agreement))
        f.report = PN.evaluate(plan, [], env)
        self.assertEqual(f.report['result'], 'PACKET_REQUEST')
        return path, f.report['packet_requests'][0]['request']

    def wait(self, f):
        paths = list((f.a.state/'plan-remedy-waits').glob('*.json'))
        self.assertEqual(len(paths), 1)
        row = json.loads(paths[0].read_text())
        self.assertEqual(row['owner'], 'supervisor')
        self.assertEqual(row['status'], 'WAITING_SUPERVISOR')
        self.assertEqual(row['next_state'], 'RERUN_CHOOSER')
        self.assertTrue(row['completion_criteria'])
        self.assertEqual(row['effective_slice_sha256'], R.digest(f.slices[0]))
        self.assertEqual(row['request_sha256'], R.digest(f.report['packet_requests'][0]))
        return paths[0], row

    def stable_wait(self, f):
        path, row = self.wait(f)
        before = (path.read_bytes(), path.stat().st_mtime_ns)
        self.assertEqual(f.run_tick(), 0)
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)
        return row

    def test_every_chooser_request_has_an_executed_transition_or_bound_wait(self):
        # Real chooser emissions, including all six audit fixtures (gap below).
        scenarios = [
            ('WRITE', dict(state='TO_WRITE', missing=True)),
            ('MATERIALIZE', dict(missing=True)),
            ('REMEASURE', dict(stale=True)),
            ('PLAN_FIX', dict(malformed=True)),
            ('WRITE', dict(state='TO_WRITE', mismatch=True)),
            ('REWRITE', dict(mismatch=True)),
            ('DRY_RUN', {}),
            ('AMEND', dict(state='EXISTING_NEEDS_AMEND', receipt=True)),
            ('AGREEMENT', dict(agreement=True, receipt=True)),
        ]
        emitted = set()
        for expected, options in scenarios:
            with self.subTest(expected=expected, options=options):
                f = self.harness()
                try:
                    packet, request = self.choose(f, **options)
                    self.assertEqual(request, expected)
                    emitted.add(request)
                    spec = R.REQUEST_STATES[request]
                    self.assertTrue(spec.transition or (spec.completion_criteria and spec.next_state))
                    before = packet.read_bytes() if packet.exists() else None
                    f.evidence()
                    self.assertEqual(f.run_tick(), 0)
                    if not f.child.called:
                        row = self.stable_wait(f)
                        self.assertEqual(row['packet_sha256'], hashlib.sha256(before).hexdigest() if before else None)
                        self.assertEqual(packet.read_bytes() if packet.exists() else None, before)
                    else:
                        self.assertIn(f.child.call_args.args[0][1],
                                      [str(f.a.root/'sup/packet-dryrun.sh'), str(f.a.root/'sup/agreement-producer.py')])
                finally:
                    f.doCleanups()
        # Exercise the newly declared source request through the actual chooser
        # and reserved remedy while retaining all prior protocol assertions.
        from sup.tests.test_scope_request_pipeline import ScopeRequestPipeline
        scoped=ScopeRequestPipeline();scoped.setUp();self.addCleanup(scoped.doCleanups)
        scoped.packet.write_bytes(b'partial original retained')
        report=scoped.choose();request=report['packet_requests'][0]['request']
        self.assertEqual(request,'SCOPE_MEASUREMENT');emitted.add(request)
        rc,child=scoped.tick(report);self.assertEqual(rc,1);child.assert_called_once()
        self.assertEqual(child.call_args.args[0][1],str(scoped.a.root/'sup/plan-scope.py'))
        self.assertEqual(scoped.packet.read_bytes(),b'partial original retained')
        self.assertEqual(emitted, set(R.REQUEST_STATES))
        # The chooser cannot create an undeclared state or bypass the algebra.
        self.assertIs(PN.packet_request, R.packet_request)
        from sup.checks.function_extraction import verify
        root=Path(PN.__file__).resolve().parents[1]
        verify(root,'sup/plan-next.py','sup/plan_next_parts/extraction.json')
        source = ast.parse((root/'sup/plan_next_parts/selection.py').read_text())
        packet_check = next(n for n in ast.walk(source) if isinstance(n, ast.FunctionDef) and n.name == 'packet_check')
        for node in ast.walk(packet_check):
            if isinstance(node, ast.Call) and any(k.arg == 'request' for k in node.keywords):
                self.assertIsInstance(node.func, ast.Subscript)
                self.assertIsInstance(node.func.value, ast.Name)
                self.assertEqual(node.func.value.id, '_module_context')
                self.assertEqual(node.func.slice.value, 'packet_request')
        with self.assertRaises(KeyError):
            R.packet_request('UNDECLARED')

    def test_unknown_request_is_one_bound_owner_task(self):
        f = self.harness(); packet = f.request('UNKNOWN')
        before = packet.read_bytes()
        self.assertEqual(f.run_tick(), 0)
        row = self.stable_wait(f)
        self.assertEqual(row['request'], 'UNKNOWN')
        self.assertEqual(row['packet_sha256'], hashlib.sha256(before).hexdigest())
        f.child.assert_not_called()

    def test_rewrite_terminal_paths_have_deduplicated_bound_exits(self):
        for raw, reason in [(b'OBJECTIVE: old\nambiguous prose\nAPPROACH: kept\n', 'ambiguous multiline'),
                            (None, 'no pilot-derived field changes')]:
            with self.subTest(reason=reason):
                f = self.harness()
                if raw is None:
                    raw = R.administrative_packet(b'APPROACH: kept\n', f.slices[0], f.scope)
                packet = f.request('REWRITE', raw=raw)
                self.assertEqual(f.run_tick(), 0)
                row = self.stable_wait(f)
                self.assertIn(reason, row['reason'])
                self.assertEqual(row['packet_sha256'], hashlib.sha256(raw).hexdigest())
                self.assertEqual(row['binding']['base'], f.base)
                self.assertEqual(packet.read_bytes(), raw)
                f.child.assert_not_called()

    def test_valid_out_of_scope_rule_gap_becomes_one_wait_without_rerun(self):
        f = self.harness(); packet, request = self.choose(f)
        self.assertEqual(request, 'DRY_RUN')
        f.a.repo.mkdir()
        (f.a.repo/'AGENTS.md').write_text('# Rules\n'+RULE+'\n')
        gap = finding()
        classified = packet_dryrun_verdict.classify(response(gap), packet.read_text(), f.a.repo)
        self.assertEqual(classified['verdict'], 'SCOPE_GAPS')
        self.assertEqual(classified['gaps'], [gap])
        # Real classifier refusal; typed report/base/completeness persistence is
        # deliberately not fabricated here. That producer change is off-list.
        f.child.return_value = 2 if classified['gaps'] else 0
        original = packet.read_bytes()
        self.assertEqual(f.run_tick(), 2)
        row = self.stable_wait(f)
        self.assertEqual(row['binding']['status'], 'semantic-refusal')
        self.assertEqual(row['binding']['rc'], 2)
        self.assertIn('canonical owner authority', row['completion_criteria'])
        f.child.assert_called_once()
        self.assertEqual(packet.read_bytes(), original)
        self.assertFalse((f.a.state/'packet-ok').exists())
        # A tooling change does not silently retry or multiply this owner task.
        (f.a.root/'sup/isolate.py').write_text('# changed tooling\n')
        self.assertEqual(f.run_tick(), 0)
        self.stable_wait(f)
        self.assertEqual(self.wait(f)[1], row)
        f.child.assert_called_once()

    def test_wait_rebinds_when_packet_changes(self):
        f = self.harness(); packet = f.request('UNKNOWN')
        f.run_tick(); _, old = self.wait(f)
        packet.write_bytes(packet.read_bytes()+b'new revision\n')
        f.run_tick(); _, new = self.wait(f)
        self.assertNotEqual(old['wait_id'], new['wait_id'])
        self.assertNotEqual(old['packet_sha256'], new['packet_sha256'])


if __name__ == '__main__':
    unittest.main()
