"""ProducerTests: evidence methods; dependencies resolve through the public entry."""


class EvidenceMethods:
    def test_watchdog_dynamic_health_loader_reports_agreement_warn(self):
        self._test_api.ap.observe_wait(self.state, dict(result='PACKET_REQUEST', packet_requests=[dict(slice_id='S1',request='AGREEMENT')]), now=1000)
        code = """import importlib.util,json,types,sys
from pathlib import Path
spec=importlib.util.spec_from_file_location('health',HEALTH_PATH)
h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
h.S=str(STATE_PATH)
h.subprocess.run=lambda *a,**k:types.SimpleNamespace(stdout='python3 present',stderr='',returncode=0)
h.ledger_alerts=lambda:{}
h.lessons_alerts=lambda p:{}
h.plan_alerts=lambda p:{}
h.results_alerts=lambda *a:{}
h.nochange_alerts=lambda *a,**k:{}
alerts=h.check(2801)
assert "plan_scope" not in sys.modules, "health telemetry imported owner/scope authority"
print(json.dumps(alerts))
""".replace('HEALTH_PATH', repr(str(self._test_api.SUP/'health_invariants.py'))).replace('STATE_PATH', repr(str(self.state)))
        # -I reproduces a caller with no sup/ import path; -B prevents bytecode
        # writes even when Python ignores inherited PYTHON* environment values.
        result = self._test_api.subprocess.run([self._test_api.sys.executable, '-I', '-B', '-c', code], cwd=self.root,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._test_api.json.loads(result.stdout)['agreement-wait'][0], 'WARN')
