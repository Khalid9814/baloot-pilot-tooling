"""SPLIT acknowledgements use one validated lifecycle snapshot."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from sup.tests import owner_fixture

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / 'sup'
sys.path.insert(0, str(SUP))


class AckSnapshot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / 'baloot-state'
        self.state.mkdir()
        self.sup = self.root / 'sup'
        self.sup.mkdir()
        shutil.copy2(SUP / 'ack.sh', self.sup / 'ack.sh')
        shutil.copy2(SUP / 'owner_continuation.py', self.sup)
        shutil.copy2(SUP / 'continuation_record.py', self.sup)
        shutil.copy2(SUP / 'pr_lifecycle.py', self.sup)
        shutil.copy2(SUP / 'plan_owner.py', self.sup)
        shutil.copy2(SUP / 'plan_records.py', self.sup)
        shutil.copy2(SUP / 'plan_branches.py', self.sup)
        shutil.copy2(SUP / 'owner-ledger-chain.py', self.sup)
        shutil.copy2(SUP / 'owner_channel.py', self.sup)
        shutil.copytree(SUP / 'repair_lifecycle', self.sup / 'repair_lifecycle')
        (self.state / 'ALERTS.log').write_text('2026-11-12T01:00:00Z CRIT cycling-7 SPLIT rounds=10\n')
        (self.state / 'ESCALATE-7').write_text('7 split-checkpoint rounds=10\n')

    def run_ack(self, env=None, trace=False):
        script = (self.sup / 'ack.sh').read_text().replace(
            '/home/khalid/work/baloot-autopilot3', str(self.root))
        path = self.sup / 'ack.sh'
        path.write_text(script)
        return subprocess.run(['bash'] + (['-x'] if trace else []) + [str(path), 'cycling-7', '1', 'rounds=10 reviewed'],
                              cwd=self.root, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1', **(env or {})),
                              text=True, capture_output=True, timeout=20)

    def current_grant(self, count=10):
        import hashlib
        from owner_continuation import question
        from repair_lifecycle.checkpoints import stop
        from pr_lifecycle import save
        (self.state / 'fixcount-7').write_text(f'{count}\n')
        row = dict(epoch=0, count=0, signature='', regate='', stopped=False, grant='')
        stop(self.state, 7, row, 'round-limit', hashlib.sha256(b'current split fixture').hexdigest())
        (self.state / 'ESCALATE-7').write_text(row['checkpoints'][0]['marker'])
        save(self.state / 'pr-lifecycle-7.json', row)
        incident = row['incident_sha256']
        text = question('Khalid9814/baloot-platform', 7, count, 2, incident)
        block = f'- 2026-11-12T01:00:00Z OWNER chat CONTINUE-7 Question: «{text}» Answer verbatim: «yes»'
        env = owner_fixture.write(self.root, block)
        env['BALOOT_OWNER_LEDGER'] = env['LEDGER']
        record = dict(operation='continue', repo='Khalid9814/baloot-platform', pr=7,
                      checkpoint=count, allowance=2, incident_sha256=incident,
                      evidence_url='ledger:2026-11-12T01:00:00Z')
        (self.state / 'owner-continue-7').write_text(json.dumps(record))
        return env, row

    def counting_shim(self):
        hook = self.root / 'counting-hook'
        hook.mkdir(exist_ok=True)
        (hook / 'sitecustomize.py').write_text('''
import json, os
from pathlib import Path
import pr_lifecycle
import repair_lifecycle.rounds as rounds
root=Path(os.environ['ACK_FIXTURE_ROOT']); log=root/'snapshot-counts'
def bump(key):
    row=json.loads(log.read_text()) if log.exists() else {'load':0,'count':0}
    row[key]+=1; log.write_text(json.dumps(row))
real_load=pr_lifecycle.load
def load(*a,**kw):
    bump('load'); return real_load(*a,**kw)
pr_lifecycle.load=load
real_count=rounds.current
def current(*a,**kw):
    bump('count'); return real_count(*a,**kw)
rounds.current=current
''')
        return dict(PYTHONPATH=os.pathsep.join((str(hook), str(self.sup))), ACK_FIXTURE_ROOT=str(self.root))

    def split_plan(self, count):
        checkpoint = self.state / 'ESCALATE-7'
        os.utime(checkpoint, (1, 1))
        (self.state / 'split-7.md').write_text(f'# Split #7 rounds={count}\nApproved split plan\n')

    def test_MUTATION_ACK_SECOND_ROUND_READ(self):
        (self.state / 'fixcount-7').write_text('5\n')
        self.split_plan(5)
        hook = self.root / 'hook'
        hook.mkdir()
        (hook / 'sitecustomize.py').write_text('''
import os
from pathlib import Path
import pr_lifecycle
import repair_lifecycle.records as records
root=Path(os.environ['ACK_FIXTURE_ROOT']); log=root/'load-count'
original_load=pr_lifecycle.load
def load(*a,**kw):
    n=int(log.read_text()) if log.exists() else 0; log.write_text(str(n+1))
    return original_load(*a,**kw)
pr_lifecycle.load=load
original_read=records.read
changed=False
def read(path,*a,**kw):
    global changed
    value=original_read(path,*a,**kw)
    if Path(path).name=='fixcount-7' and not changed:
        changed=True; (root/'baloot-state/fixcount-7').write_text('9\\n')
    return value
records.read=read
''')
        r = self.run_ack({'PYTHONPATH': os.pathsep.join((str(hook), str(self.sup))), 'ACK_FIXTURE_ROOT': str(self.root)})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.root / 'load-count').read_text(), '1')
        self.assertTrue((self.state / 'ALERTS.ack').exists())

    def test_MUTATION_ACK_UNCHECKED_ROUND_MARKER(self):
        (self.state / 'pr-lifecycle-7.json').write_text('{bad json')
        (self.state / 'fixcount-7').write_text('10\n')
        self.split_plan(10)
        r = self.run_ack()
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.state / 'ALERTS.ack').exists())
        # A valid ledger and matching plan make read-time change detection the
        # only reason this otherwise-resolvable acknowledgement must refuse.
        row = dict(epoch=0, count=0, signature='', regate='', stopped=False, grant='',
                   rounds=dict(schema='repair-rounds/v1', baseline=10, attempts=[], credits=[]))
        lifecycle = self.state / 'pr-lifecycle-7.json'
        lifecycle.write_text(json.dumps(row))
        self.split_plan(10)
        hook = self.root / 'changing-hook'
        hook.mkdir()
        (hook / 'sitecustomize.py').write_text('''
import os
from pathlib import Path
real=os.fstat; open_=os.open; target=Path(os.environ['ACK_LIFECYCLE']); paths={}; seen={}
def opened(path,*a,**kw):
    fd=open_(path,*a,**kw); paths[fd]=Path(path); return fd
def fstat(fd):
    if paths.get(fd)==target:
        seen[fd]=seen.get(fd,0)+1
        if seen[fd]==2: os.utime(target,None)
    return real(fd)
os.open=opened; os.fstat=fstat
''')
        r = self.run_ack({'PYTHONPATH': str(hook), 'ACK_LIFECYCLE': str(lifecycle)})
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.state / 'ALERTS.ack').exists())
        (self.state / 'pr-lifecycle-7.json').unlink()
        (self.state / 'fixcount-7').write_bytes(b'10\x00\n')
        r = self.run_ack()
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.state / 'ALERTS.ack').exists())

    def test_MUTATION_ACK_LEGACY_FALLBACK(self):
        row = dict(epoch=0, count=0, signature='', regate='', stopped=False, grant='', rounds={})
        (self.state / 'pr-lifecycle-7.json').write_text(json.dumps(row))
        (self.state / 'fixcount-7').write_text('10\n')
        self.split_plan(10)
        r = self.run_ack()
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertFalse((self.state / 'ALERTS.ack').exists())

    def test_current_owner_grant_reuses_one_preloaded_snapshot(self):
        env, _ = self.current_grant()
        env.update(self.counting_shim())
        r = self.run_ack(env, trace=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('resolved=1', r.stderr)
        self.assertEqual(json.loads((self.root / 'snapshot-counts').read_text()), {'load': 1, 'count': 1})
        self.assertTrue((self.state / 'ALERTS.ack').exists())

    def test_verify_grant_requires_row_and_current_as_a_pair_and_matching_count(self):
        from owner_continuation import verify_grant
        from pr_lifecycle import load
        from repair_lifecycle.rounds import current
        env, grant_row = self.current_grant()
        row = load(self.state, 7)
        count = current(self.state, 7, row)
        incident = grant_row['incident_sha256']
        with patch.dict(os.environ, env):
            with self.assertRaises(ValueError):
                verify_grant(self.state, 7, count, 5, incident, row=row)
            with self.assertRaises(ValueError):
                verify_grant(self.state, 7, count, 5, incident, current=count)
            with self.assertRaises(ValueError):
                verify_grant(self.state, 7, count, 5, incident, row=row, current=count + 1)

    def test_no_ledger_and_absent_counter_validates_zero_and_matching_plan_acks(self):
        self.split_plan(0)
        r = self.run_ack()
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_valid_current_ledger_count_resolves_matching_plan(self):
        row = dict(epoch=0, count=0, signature='', regate='', stopped=False, grant='',
                   rounds=dict(schema='repair-rounds/v1', baseline=6, attempts=[], credits=[]))
        (self.state / 'pr-lifecycle-7.json').write_text(json.dumps(row))
        self.split_plan(6)
        r = self.run_ack()
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_current_split_plan_uses_legacy_counter_and_stale_plan_refuses(self):
        (self.state / 'fixcount-7').write_text('4\n')
        self.split_plan(4)
        self.assertEqual(self.run_ack().returncode, 0)
        (self.state / 'ALERTS.ack').unlink()
        (self.state / 'split-7.md').write_text('# Split #7 rounds=3\n')
        self.assertEqual(self.run_ack().returncode, 3)
        self.assertFalse((self.state / 'ALERTS.ack').exists())


if __name__ == '__main__':
    unittest.main()
