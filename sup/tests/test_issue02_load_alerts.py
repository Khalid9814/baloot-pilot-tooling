"""Actual watchdog load consumer keeps pressure telemetry independent."""
import ast
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


class LoadAlertConsumer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path=Path(__file__).resolve().parents[2]/'watchdog.py'
        tree=ast.parse(path.read_bytes(),filename=str(path))
        matches=[node for node in ast.walk(tree) if isinstance(node,ast.Try) and any(
            isinstance(stmt,ast.Expr) and isinstance(stmt.value,ast.Call) and
            isinstance(stmt.value.func,ast.Name) and stmt.value.func.id=='checkpoint' and
            len(stmt.value.args)==1 and isinstance(stmt.value.args[0],ast.Constant) and
            stmt.value.args[0].value==11 for stmt in node.body)]
        if len(matches)!=1:raise AssertionError('one actual watchdog load detector required')
        cls.consumer=compile(ast.fix_missing_locations(ast.Module(body=matches,type_ignores=[])),str(path),'exec')

    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.state=Path(temporary.name)
        (self.state/'plan-remedy-deferred.json').write_text(json.dumps({'S:AGREEMENT':100}))
        (self.state/'plan-remedy-pressure.json').write_text(json.dumps({
            'S:AGREEMENT':dict(remedy='AGREEMENT',allowed=False,starvation_seconds=3600)}))

    def snapshot(self,level='red',since=1):
        slots,workers={'red':(2,2),'green':(5,4)}[level]
        (self.state/'load-level').write_text(f'LEVEL={level}\nSLOTS={slots}\nVITEST_WORKERS={workers}\n'
            f'UPDATED=10000\nSINCE={since}\nGENERATION={"a"*32}\nREASON=fixture {level}\n')

    def consume(self):
        completed=[]
        def failed(name,error):raise AssertionError((name,str(error)))
        namespace=dict(S=str(self.state),now=datetime.fromtimestamp(10000,timezone.utc),
            alerts={'other-detector':('CRIT','preserve independent alert')},checkpoint=lambda n:None,
            detector_failed=failed,detector_completed=completed.append,
            DetectorDeadline=type('DetectorDeadline',(BaseException,),{}))
        exec(self.consumer,namespace)
        self.assertEqual(completed,['watchdog-detector-11'])
        self.assertEqual(namespace['alerts']['other-detector'],('CRIT','preserve independent alert'))
        return namespace['alerts']

    def test_starvation_and_sustained_red_are_reported_together_at_both_severities(self):
        for since,severity in ((1,'CRIT'),(8500,'WARN')):
            with self.subTest(since=since):
                self.snapshot(since=since);alerts=self.consume()
                self.assertEqual(alerts['load-red'][0],severity)
                self.assertEqual(alerts['remedy-starvation'][0],'WARN')
                self.assertNotIn('governor-observation',alerts)

    def test_corrupt_pressure_telemetry_cannot_suppress_independent_red_load(self):
        self.snapshot()
        path=self.state/'plan-remedy-pressure.json';raw=json.dumps({'S:AGREEMENT':[]});path.write_text(raw)
        alerts=self.consume()
        self.assertEqual(alerts['load-red'][0],'CRIT')
        self.assertEqual(alerts['remedy-pressure-observation'][0],'WARN')
        self.assertEqual(path.read_text(),raw)

    def test_missing_governor_is_unknown_and_valid_green_has_no_red_alert(self):
        alerts=self.consume()
        self.assertEqual(alerts['governor-observation'][0],'WARN')
        self.assertNotIn('load-red',alerts)
        self.snapshot('green');alerts=self.consume()
        self.assertNotIn('governor-observation',alerts)
        self.assertNotIn('load-red',alerts)
