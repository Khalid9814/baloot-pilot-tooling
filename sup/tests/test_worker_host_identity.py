"""Static regression checks for worker systemd host identity."""
from pathlib import Path
import re
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'cmdlink-worker.sh'


def check_worker_host_identity(text):
    """Require sknana overrides for services copied in ap3-enable."""
    match = re.search(r'(?m)^\s*ap3-enable\)\s*$([\s\S]*?)(?=^\s*[a-z0-9-]+\)\s*$)', text)
    if match is None:
        raise AssertionError('ap3-enable case not found')
    case = match.group(1)

    copied = re.search(r'(?m)^\s*cp -f ([^\n]+)', case)
    if copied is None:
        raise AssertionError('ap3-enable cp -f line not found')
    units = re.findall(r'baloot-[A-Za-z0-9@._-]+\.service', copied.group(1))
    if not units:
        raise AssertionError('no copied service units found')

    writes = {}
    for line in case.splitlines():
        if 'printf' not in line:
            continue
        dest = re.search(r'>\s*"?\$U/(baloot-[^" ]+\.conf)', line)
        if dest:
            writes[dest.group(1)] = line

    for unit in units:
        dropin = (unit + '.d/live.conf' if unit == 'baloot-autopilot-prep@.service'
                  else unit + '.d/landed.conf' if unit == 'baloot-governor.service'
                  else None)
        if dropin is None:
            continue
        target = dropin
        line = writes.get(target)
        if line is None:
            raise AssertionError(f'{unit} has no drop-in written in ap3-enable')
        if 'Environment=BALOOT_HOST=sknana' not in line:
            raise AssertionError(f'{target} lacks the sknana host override')
        if 'BALOOT_HOST=khalidWorks' in line:
            raise AssertionError(f'{target} contains the central host identity')

    for target in ('baloot-autopilot-prep@.service.d/live.conf',
                   'baloot-governor.service.d/landed.conf'):
        if target not in writes:
            raise AssertionError(f'{target} is not written in ap3-enable')


class WorkerHostIdentity(unittest.TestCase):
    def test_ap3_enable_keeps_worker_host_identity(self):
        text = SCRIPT.read_text()
        check_worker_host_identity(text)
        with self.assertRaises(AssertionError):
            check_worker_host_identity(text.replace('sknana', 'khalidWorks'))


if __name__ == '__main__':
    unittest.main()
