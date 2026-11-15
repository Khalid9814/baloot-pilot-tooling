"""Real missing-artifact classification and isolated watchdog severity consumer."""
import ast
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

from sup.tests import test_plan_enforcement as fixture
import packet_agreement as pa
import plan_agreement
from sup.plan_next_parts import action_report


class RealMissingAgreement(fixture.Base):
    def test_absent_verifier_is_an_unavailable_critical_cause(self):
        row=fixture.sl('S',1);self.packet(row)
        env=self.env();env.agreement=None
        report=fixture.PN.evaluate(dict(slices=[row],execution_policy=dict(packet_agreement=True)),[],env)
        self.assertEqual(report['packet_requests'][0]['reason_code'],'AGREEMENT_UNAVAILABLE')
        self.assertEqual(action_report.severity(report),'CRIT')
        self.assertNotIn('slice',report)

    def test_unavailable_verifier_is_critical_while_no_admission_occurs(self):
        row=fixture.sl('S',1);self.packet(row)
        plan=dict(slices=[row],execution_policy=dict(packet_agreement=True))
        for failure in (PermissionError('agreement evidence unreadable'),fixture.PN.Fatal('agreement observation unavailable')):
            with self.subTest(failure=type(failure).__name__):
                env=self.env()
                def unavailable(*args):raise failure
                env.agreement=unavailable
                report=fixture.PN.evaluate(plan,[],env)
                self.assertEqual(report['result'],'PACKET_REQUEST')
                self.assertEqual(report['packet_requests'][0]['reason_code'],'AGREEMENT_UNAVAILABLE')
                self.assertEqual(action_report.severity(report),'CRIT')
                self.assertNotIn('slice',report)

    def missing_report(self, directory, row, packet):
        provider=SimpleNamespace(inputs={},owner=SimpleNamespace(blocks=lambda: []),
            agreement_directory=lambda: directory.parent,file=lambda path: Path(path).read_bytes())
        env=self.env()
        env.agreement=lambda s,path,base: plan_agreement.check(provider,s,path,base)
        report=fixture.PN.evaluate(dict(slices=[row],execution_policy=dict(packet_agreement=True)),[],env)
        self.assertEqual(report['result'],'PACKET_REQUEST')
        request=report['packet_requests'][0]
        self.assertEqual(request['request'],'AGREEMENT')
        self.assertEqual(request['reason_code'],'AGREEMENT_MISSING')
        self.assertEqual(action_report.severity(report),'WARN')
        return report

    def test_sealed_replay_missing_actual_artifact_retains_stable_canonical_identity(self):
        row=fixture.sl('S',1);packet=self.packet(row)
        directory=self.root/'agreements/S';directory.mkdir(parents=True)
        first=self.missing_report(directory,row,packet)
        second=self.missing_report(directory,row,packet)
        for report in (first,second):
            self.assertEqual(report['packet_requests'][0]['source_artifact'],'S/agreement.md')
            self.assertIn('agreement-replay-',report['packet_requests'][0]['why'])
            self.assertNotIn('agreement-replay-',str(action_report.diagnostic_lines(report)))
        self.assertNotEqual(first['packet_requests'][0]['why'],second['packet_requests'][0]['why'])
        self.assertEqual(action_report.semantic_identity({},first),action_report.semantic_identity({},second))
        # Passing the actual scope precheck reaches the unmocked full packet
        # verifier, whose first missing file is now inputs.md, not agreement.md.
        (directory/'agreement.md').write_text('```json\n{}\n```\n')
        inputs_missing=self.missing_report(directory,row,packet)
        self.assertEqual(inputs_missing['packet_requests'][0]['source_artifact'],'S/inputs.md')
        self.assertNotEqual(action_report.semantic_identity({},first),action_report.semantic_identity({},inputs_missing))

    def test_missing_type_stays_valueerror_compatible_but_symlink_and_malformed_are_invalid(self):
        missing=self.root/'missing.md'
        with self.assertRaises(pa.MissingAgreementArtifact) as caught:pa.document(missing)
        self.assertIsInstance(caught.exception,ValueError)
        self.assertEqual(caught.exception.artifact,missing)
        for kind in ('malformed','dangling-link'):
            path=self.root/(kind+'.md')
            if kind=='malformed':path.write_text('not a metadata document')
            else:path.symlink_to(missing)
            with self.subTest(kind=kind),self.assertRaises(ValueError) as error:pa.document(path)
            self.assertNotIsInstance(error.exception,pa.MissingAgreementArtifact)


class WatchdogActionSeverity(unittest.TestCase):
    """Execute only the actual action-file consumer, never watchdog detectors.

    The consumer is currently an inline try block. AST extraction runs that
    exact production block with a temporary state path and inert dependencies;
    copying its implementation into a helper fixture would miss regressions.
    """
    @classmethod
    def setUpClass(cls):
        path=Path(__file__).resolve().parents[2]/'watchdog.py'
        tree=ast.parse(path.read_text(),filename=str(path))
        matches=[node for node in ast.walk(tree) if isinstance(node,ast.Try) and any(
            isinstance(stmt,ast.Assign) and any(isinstance(part,ast.Constant) and part.value=='plan-next-action.json'
                                                for part in ast.walk(stmt)) for stmt in node.body)]
        if len(matches)!=1:raise AssertionError('one actual watchdog action-file consumer required')
        cls.consumer=compile(ast.fix_missing_locations(ast.Module(body=[matches[0]],type_ignores=[])),str(path),'exec')

    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.state=Path(temporary.name)

    def consume(self, record):
        (self.state/'plan-next-action.json').write_text(json.dumps(record))
        namespace=dict(Path=Path,S=str(self.state),json=json,
            alerts={'unrelated-detector':('CRIT','preserve me')},outcomes={'watchdog-plan-action':'healthy'},
            current_source='watchdog-plan-action')
        exec(self.consumer,namespace)
        return namespace

    def test_warn_and_crit_are_consumed_without_promoting_expected_waits(self):
        for severity in ('WARN','CRIT'):
            with self.subTest(severity=severity):
                state=self.consume(dict(identity='a'*64,severity=severity,reason='source-backed next action'))
                self.assertEqual(state['alerts']['plan-next-action-'+'a'*12],(severity,'source-backed next action'))
                self.assertEqual(state['alerts']['unrelated-detector'],('CRIT','preserve me'))
                self.assertEqual(state['outcomes']['watchdog-plan-action'],'healthy')

    def test_legacy_severity_defaults_to_crit_and_invalid_severity_is_unknown(self):
        old=self.consume(dict(identity='b'*64,reason='historical action'))
        self.assertEqual(old['alerts']['plan-next-action-'+'b'*12],('CRIT','historical action'))
        bad=self.consume(dict(identity='c'*64,severity='INFO',reason='must not hide action'))
        self.assertEqual(bad['outcomes']['watchdog-plan-action'],'unknown')
        self.assertEqual(bad['alerts']['plan-next-action'][0],'WARN')
        self.assertNotIn('plan-next-action-'+'c'*12,bad['alerts'])
        self.assertEqual(bad['alerts']['unrelated-detector'],('CRIT','preserve me'))


if __name__=='__main__':unittest.main()
