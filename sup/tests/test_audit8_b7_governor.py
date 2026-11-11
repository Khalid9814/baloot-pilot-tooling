"""Governor regressions never execute the base script against production paths."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[2]
LIVE='/home/khalid/work/baloot-autopilot3'

class Governor(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='b7-gov-');self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.default=self.root/'production';self.fixture=self.root/'fixture'
    def script(self,default):
        f=self.root/'governor.py';f.write_text((ROOT/'governor.py').read_text().replace(LIVE,str(default)))
        return f
    def run_script(self,f,*args,**env):return subprocess.run(['python3',str(f),*map(str,args)],env=dict(os.environ,**env),capture_output=True,text=True,timeout=10)
    def test_F249_invalid_state_schema_recovers_conservatively(self):
        f=self.script(self.fixture);state=self.fixture/'baloot-state/watchdog';state.mkdir(parents=True)
        for invalid in [[],{'level':'orange'},{'level':'red','calm':'two'},
                        {'level':'green','calm':True,'since':1},
                        {'level':'green','calm':-1,'since':1},
                        {'level':'green','calm':0,'since':float('nan')},
                        {'level':'green','calm':0,'since':10**400}]:
            with self.subTest(state=invalid):
                (state/'gov.json').write_text(json.dumps(invalid))
                r=self.run_script(f,'--root',self.fixture)
                self.assertEqual(r.returncode,0,r.stderr)
                st=json.loads((state/'gov.json').read_text());self.assertEqual(st['level'],'red');self.assertIs(type(st['calm']),int)
                self.assertIn('invalid state',(self.fixture/'baloot-state/load-level').read_text())
    def test_F252_synthetic_metrics_require_explicit_isolated_root(self):
        f=self.script(self.default)
        r=self.run_script(f,BALOOT_GOV_TEST='cpu60=99,load1=30')
        self.assertNotEqual(r.returncode,0);self.assertFalse(self.default.exists(),'refusal must precede any output creation')
        r=self.run_script(f,'--root',self.fixture,BALOOT_GOV_TEST='cpu60=99,load1=30')
        self.assertEqual(r.returncode,0,r.stderr);self.assertFalse(self.default.exists())
        self.assertIn('LEVEL=red',(self.fixture/'baloot-state/load-level').read_text())
    def test_F252_import_is_pure_and_symlinked_live_output_is_refused(self):
        f=self.script(self.default)
        r=subprocess.run(['python3','-c','import runpy,sys;runpy.run_path(sys.argv[1],run_name="fixture_import")',str(f)],capture_output=True,text=True,timeout=10)
        self.assertEqual(r.returncode,0,r.stderr);self.assertFalse(self.default.exists(),'import may not write governor state')
        self.fixture.mkdir();self.default.mkdir(exist_ok=True);(self.default/'baloot-state').mkdir(exist_ok=True)
        (self.fixture/'baloot-state').symlink_to(self.default/'baloot-state',target_is_directory=True)
        r=self.run_script(f,'--root',self.fixture,BALOOT_GOV_TEST='cpu60=99')
        self.assertNotEqual(r.returncode,0);self.assertFalse((self.default/'baloot-state/load-level').exists())
    def test_F249_recovery_preserves_slots_and_three_tick_hysteresis(self):
        import runpy
        g=runpy.run_path(str(self.script(self.default)),run_name='fixture_import')
        calm=dict(cpu10=0,cpu60=0,mem60=0,io60=0,load1=0)
        st,reasons,changed,previous=g['decision'](calm,[],16,1000)
        self.assertEqual(st['level'],'red');self.assertEqual(st['calm'],1)
        self.assertGreater(g['LEVELS'][st['level']][0],0)
        st=g['decision'](calm,st,16,1060)[0];self.assertEqual(st['level'],'red')
        st=g['decision'](calm,st,16,1120)[0];self.assertEqual(st['level'],'yellow')
        st=g['decision'](dict(calm,cpu60=99),st,16,1180)[0];self.assertEqual(st['level'],'red')
        st=g['decision'](dict(calm,mem60=None),st,16,1240)[0];self.assertEqual(st['level'],'red')
