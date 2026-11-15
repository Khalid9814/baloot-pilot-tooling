"""Hosted final admission waits spend no model budget; genuine unknowns persist."""
import json
import subprocess
import unittest
from unittest.mock import patch
from scope_production import admission,phases
from scope_production.adapters import Models
from sup.tests import test_scope_live_freshness as support
from sup.tests.scope_proof_records_fixture import sealed


class ScopePhasePressureAccounting(unittest.TestCase):
    fixture=support.ScopeLiveFreshness.fixture
    subject=support.ScopeLiveFreshness.subject

    def observation(self,f,level):
        slots,workers=(5,4) if level=='green' else (2,2)
        (f.root/'load-level').write_text(f'LEVEL={level}\nSLOTS={slots}\nVITEST_WORKERS={workers}\nUPDATED={self.now}\nSINCE=1\nGENERATION='+('a'*32)+'\nREASON=fixture\n')

    def exercise(self,unknown):
        f=self.fixture();subject=self.subject(f);self.now=1000
        (f.root/'isolation-mode').write_text('enforce\n')
        directory=f.root/'phase-pressure';directory.mkdir()
        lock=(directory/'.lock').open('a');self.addCleanup(lock.close)
        def answer(raw,**kwargs):
            envelope=json.loads(raw)
            _,evidence,cfg=sealed(f.p,envelope['stage'],envelope['request'],dict(inspect=['docs/source.md']),
                agent='Codex',instance='pressure-discovery',raw=raw)
            target=f.root/'isolation'/cfg['run_id'];target.parent.mkdir(exist_ok=True);evidence.rename(target)
            return dict(isolation=dict(run_id=cfg['run_id']))
        with patch.dict('os.environ',BALOOT_HOST='khalidWorks'),patch('time.time',side_effect=lambda:self.now),\
                admission.lease(f.root,f.row['slice_id']) as fd,patch('isolate_parts.scope_runner.invoke',side_effect=answer) as boundary:
            effect=Models(state=f.root,provider=f.p,reservation_fd=fd,admission_root=f.root)
            def run():return phases.phase(directory,'discover','Codex',subject,effect,lock.fileno(),clock=lambda:self.now)
            def ledger():return json.loads((directory/'discover-attempts.json').read_bytes())
            if unknown:
                self.observation(f,'green');boundary.side_effect=subprocess.TimeoutExpired('owned boundary',1)
                with self.assertRaises(phases.UnknownOutcome):run()
                self.assertEqual([r['status'] for r in ledger()['attempts']],['unknown'])
                self.now+=61;boundary.side_effect=answer
            original=effect.prepare
            def change_after_prepare(*args):
                value=original(*args);self.observation(f,'red');return value
            with patch.object(effect,'prepare',side_effect=change_after_prepare):
                for _ in range(2):
                    self.observation(f,'green')
                    with self.assertRaises(phases.Deferred):run()
                    self.assertEqual(boundary.call_count,int(unknown))
                    self.assertEqual([r['status'] for r in ledger()['attempts']],['unknown'] if unknown else [])
                    self.now+=1
            waits=list((directory/'admission-waits').glob('*.json'))
            self.assertEqual(len(waits),2)
            self.assertTrue(all(json.loads(p.read_bytes())['kind']=='SCOPE_PHASE_ADMISSION_WAIT' for p in waits))
            self.observation(f,'green');result=run()
            self.assertEqual(result['answer'],dict(inspect=['docs/source.md']))
            self.assertEqual(boundary.call_count,1+int(unknown))
            self.assertEqual([r['status'] for r in ledger()['attempts']],(['unknown'] if unknown else [])+['confirmed'])
            self.assertEqual([r['attempt'] for r in ledger()['attempts']],list(range(1,2+int(unknown))))

    def test_two_proven_preinvoke_pressure_waits_then_green_launch_once(self):self.exercise(False)
    def test_pressure_waits_never_remove_or_reset_an_earlier_unknown_invocation(self):self.exercise(True)

    def test_generic_deferred_from_inside_invoke_is_counted_unknown(self):
        f=self.fixture();self.now=1000;subject=self.subject(f)
        (f.root/'isolation-mode').write_text('enforce\n');directory=f.root/'inside-invoke';directory.mkdir()
        with patch.dict('os.environ',BALOOT_HOST='khalidWorks'),patch('time.time',side_effect=lambda:self.now),\
                admission.lease(f.root,f.row['slice_id']) as fd,\
                patch('isolate_parts.scope_runner.invoke',side_effect=phases.Deferred('ambiguous backend error')) as boundary:
            self.observation(f,'green');effect=Models(state=f.root,provider=f.p,reservation_fd=fd,admission_root=f.root)
            with self.assertRaises(phases.UnknownOutcome):phases.phase(directory,'discover','Codex',subject,effect,fd)
            boundary.assert_called_once()
            ledger=json.loads((directory/'discover-attempts.json').read_bytes())
            self.assertEqual([r['status'] for r in ledger['attempts']],['unknown'])
            self.assertFalse((directory/'admission-waits').exists())
