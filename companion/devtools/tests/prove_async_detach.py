"""Retain exact known-bad/fixed teardown runs without changing installed tooling."""
import hashlib
import json
import shutil
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'devtools'))
from tests.test_heavy_async_detach import HeavyAsyncDetachTests


def prove(evidence, old):
    results = []
    for mode in ('process_group', 'session'):
        name = f'test_running_survives_submitter_{mode}_teardown'
        test = HeavyAsyncDetachTests(name)
        test.setUp()
        record = {'test': name, 'exit': None, 'implementation': {}}
        try:
            for name in ('heavy.sh', 'devtools/heavy_run.py', 'devtools/heavy_slots.py'):
                source = evidence / 'known-bad' / name if old else ROOT / name
                record['implementation'][name] = hashlib.md5(source.read_bytes()).hexdigest()
                if old:
                    code = source.read_text().replace('LOCK_PREFIX="/tmp/baloot-heavy-"',
                                                       f'LOCK_PREFIX="{test.root}/lock-"')
                    code = code.replace('load = os.getloadavg()[0]', 'load = 1.0')
                    (test.root / name).write_text(code)
            try:
                getattr(test, test._testMethodName)()
                record['exit'] = 0
            except AssertionError:
                record.update(exit=1, failure=traceback.format_exc())
            record['evidence'] = test.evidence
            destination = evidence / (('red-' if old else 'green-') + mode)
            shutil.copytree(test.root, destination,
                            ignore=shutil.ignore_patterns('__pycache__', '*.fifo'))
            (destination / 'result.json').write_text(json.dumps(record, indent=2) + '\n')
            results.append(record)
        finally:
            test.doCleanups()
        print(json.dumps({'test': test._testMethodName, 'exit': record['exit'],
                          **test.evidence}), flush=True)
    if old:
        assert all(r['exit'] == 1 and r['evidence'].get('wait_exit') == 125 for r in results)
        print('RED PROVED: both submitter teardown modes lose the known-bad worker (wait=125).')
    else:
        assert all(r['exit'] == 0 and r['evidence'].get('wait_exit') == 0 for r in results)
        print('GREEN PROVED: both teardown modes retain completion, output and VALID receipts.')


if __name__ == '__main__':
    prove(Path(sys.argv[1]), sys.argv[2] == 'old')
