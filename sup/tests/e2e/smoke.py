#!/usr/bin/env python3
"""Bounded fixture-backed setup, validation and terminal receipt smoke."""
import importlib.util
from pathlib import Path
import signal
import sys


def main():
    tree = Path(sys.argv[1]).resolve()
    sys.path[:0] = [str(tree), str(tree/'sup'), str(tree/'sup/tests/e2e')]
    spec = importlib.util.spec_from_file_location('pilot_e2e_smoke_run', tree/'sup/tests/e2e/run.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    scenario = module.Scenario()
    def timeout(*_):
        raise TimeoutError('E2E smoke exceeded 60 seconds')

    signal.signal(signal.SIGALRM, timeout)
    signal.alarm(60)
    seams = (
        ('fixture-and-egress', scenario.foundation),
        ('plan-slice-plan-next', scenario.plan_next),
        ('plan-remedy', scenario.remedy),
        ('agreement-inputs', scenario.agreement_inputs),
        ('assent-finalization', scenario.assent),
        ('dry-run-receipt', scenario.receipt),
    )
    for name, action in seams:
        scenario.seam(name, action)
        assert scenario.rows[-1]['status'] == 'PASS', 'smoke seam failed: ' + name
    signal.alarm(0)
    if scenario.finish() != 0:
        raise AssertionError('fixture-backed smoke did not reach terminal acceptance')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
