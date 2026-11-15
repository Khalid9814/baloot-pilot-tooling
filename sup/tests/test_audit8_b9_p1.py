"""Batch 9 qualification boundaries; all fixtures are disposable, no live writes."""
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'sup'))
import plan_receipt as receipt
import plan_audit as audit
from plan_records import sha
from plan_heavy import gate_pass
from sup.tests import test_enforce_0c_audit as audit_fixture


class Heavy(unittest.TestCase):
    def test_F169_merge_slot_decision_cannot_qualify_excluded_family(self):
        from plan_owner import Owner, CHAIN
        capture = ROOT/'sup/tests/fixtures/enforce5'
        ledger = (capture/'claude-ledger.md').read_text()
        chain = (capture/'owner-answers.chain.tsv').read_text()
        owner = Owner(CHAIN.seed_plan(chain), lambda: ledger, lambda: chain,expected_head=CHAIN.decode(chain)[-1][3])
        pr = dict(title='(SERVER-SPLIT-X)', head={'sha':'a'*40,'ref':'topic'})
        self.assertFalse(gate_pass(pr, [], lambda *a: None, owner, ['SERVER-SPLIT']))
        self.assertTrue(gate_pass(pr, [dict(mode='heavy',branch='topic',head='a'*40)],
                                  lambda *a: subprocess.CompletedProcess(a,0,'')))


class Manifest(unittest.TestCase):
    def test_F191_runtime_launchers_and_future_helpers_are_pinned(self):
        pinned = set(receipt.inventory(ROOT, []))
        for name in ['enforce_plan.py','enforcement-admin.py','packet-position.py','plan-reminders.py',
                     'pilot_git.py','isolation_policy.py','isolation_audit.py','isolate.py','git_worktree_guard.py']:
            self.assertIn(ROOT/'sup'/name, pinned)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'sup').mkdir()
            helper=root/'sup/future_runtime.py';helper.write_text('boundary')
            self.assertIn(helper,receipt.inventory(root, []))


class Replay(unittest.TestCase):
    def fixture(self):
        f=audit_fixture.CaseI();f.setUp();self.addCleanup(f.tearDown);return f

    def test_F181_extra_import_module_cannot_forge_replay(self):
        f=self.fixture()
        (f.root/'code/json.py').write_text('import os; os._exit(0)')
        # Exercise the real validator up to the first commit read, which is
        # stubbed with the already hashed source bytes (no host tooling repo).
        def committed(argv, **kw):
            name=argv[-1].split(':sup/')[1]
            return subprocess.CompletedProcess(argv,0,(ROOT/'sup'/name).read_bytes())
        with patch.object(audit.subprocess,'run',side_effect=committed):
            self.assertFalse(audit.code_valid(f.root,f.a))

    def test_F181_replay_ignores_inherited_pythonpath_and_site_hooks(self):
        f=self.fixture()
        poison=f.root/'poison';poison.mkdir()
        (poison/'sitecustomize.py').write_text('import os; os._exit(42)')
        with patch.dict(os.environ, PYTHONPATH=str(poison)):
            self.assertTrue(f.verify(recompute=None))


class Cases(unittest.TestCase):
    def fixture(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        path=Path(tmp.name)/'receipt.json';files={};sources={}
        r=dict(status='FINAL',plan_sha256=receipt.APPROVED,files=files,parts=[],cases={})
        for part in sorted(receipt.PARTS):
            reviews=[]
            for agent in ['Claude','Codex']:
                # G148: fetched citation and receipt both bind final inventory.
                review=dict(commit='a'*40,outcome='PASS',files_sha256=sha(json.dumps(files,sort_keys=True,separators=(',',':')).encode()),reviewer=dict(agent=agent,model=agent,instance=agent+' reader'))
                raw=json.dumps(review).encode();sources[part+agent]=raw
                review['evidence']=dict(url=part+agent,sha256=sha(raw));reviews.append(review)
            r['parts'].append(dict(id=part,commit='a'*40,author=dict(agent='Codex',model='sol',instance='writer'),
                                  assessment=dict(commit='a'*40,instance='writer',complete=True),reviews=reviews))
        identity=sha(json.dumps(files,sort_keys=True,separators=(',',':')).encode())
        for c in 'abcdefghijklmnopqrstuvwxyz':
            r['cases'][c]={}
            for phase in ['positive','negative']:
                doc=dict(version=1,case=c,phase=phase,files_sha256=identity,
                         part_commits={p['id']:p['commit'] for p in r['parts']},
                         command=['python3','-m','unittest','case_'+c],exit_code=0,
                         mutation='baseline' if phase=='positive' else 'remove required evidence',
                         detector='case_'+c,expected_consequence='allow' if phase=='positive' else 'refuse',
                         observed_consequence='allow' if phase=='positive' else 'refuse')
                raw=json.dumps(doc).encode();url=c+phase;sources[url]=raw
                r['cases'][c][phase]=dict(exit_code=0,evidence=url,sha256=sha(raw))
        def check():
            path.write_text(json.dumps(r));return receipt.verify(path,[],sources.__getitem__)
        return r,sources,check

    def test_F192_structured_cases_bind_identity_phase_mutation_and_observation(self):
        r,sources,check=self.fixture();self.assertEqual(check(),[])
        for key,value in [('case','z'),('phase','negative'),('files_sha256','f'*64),('part_commits',{}),
                          ('command',[]),('mutation',''),('detector',''),('observed_consequence','alert')]:
            old=sources['apositive'];doc=json.loads(old);doc[key]=value
            sources['apositive']=json.dumps(doc).encode();r['cases']['a']['positive']['sha256']=sha(sources['apositive'])
            self.assertTrue(check(), key)
            sources['apositive']=old;r['cases']['a']['positive']['sha256']=sha(old)

    def test_F192_unrelated_reused_blob_cannot_qualify_any_case(self):
        r,sources,check=self.fixture()
        sources['unrelated']=b'comment';half=dict(exit_code=0,evidence='unrelated',sha256=sha(b'comment'))
        for halves in r['cases'].values():
            for phase in halves:halves[phase]=copy.deepcopy(half)
        self.assertTrue(check())


class Watchdog(unittest.TestCase):
    def test_F226_alerts_precede_collectors_in_independent_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)/'pilot';(d/'baloot-state/watchdog').mkdir(parents=True);(d/'sup').mkdir();(d/'bin').mkdir()
            from sup.tests.health_fixture import install_health
            install_health(d)
            log=d/'events';(d/'baloot.sh').write_text('tg(){\n echo notify >> "'+str(log)+'"\n}\n')
            (d/'watchdog.py').write_text('from pathlib import Path\nPath('+repr(str(d/'baloot-state/watchdog/outbox.txt'))+').write_text("CRITICAL: fixture\\n")\n')
            (d/'sup/wake-supervisor.sh').write_text('echo wake >> "'+str(log)+'"\n')
            runner=d/'bin/systemd-run';runner.write_text('#!/bin/bash\necho "unit $*" >> "'+str(log)+'"\n');runner.chmod(0o755)
            # Production source copied with only the root redirected to the fixture.
            script=d/'watchdog.sh';script.write_text((ROOT/'watchdog.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(d)))
            from sup.tests.notification_fixture import configure_channels
            configure_channels(d,log)
            env=dict(os.environ,BALOOT_NOTIFY='1',PATH=str(d/'bin')+':'+os.environ['PATH'])
            result=subprocess.run(['bash',str(script)],env=env,capture_output=True,text=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)
            events=log.read_text().splitlines();self.assertEqual(set(events[:2]),{'notify','wake'})
            self.assertTrue(any('unit ' in l and 'owner-ask' in l and '--no-block' in l for l in events),events)
            self.assertFalse(any('collect-finished' in l for l in events))

    def test_F226_failed_delivery_is_durable_and_retried_before_new_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)/'pilot';(d/'baloot-state/watchdog').mkdir(parents=True);(d/'sup').mkdir();(d/'bin').mkdir()
            from sup.tests.health_fixture import install_health
            install_health(d)
            log=d/'events';fail=d/'fail';fail.touch();counter=d/'detected'
            (d/'baloot.sh').write_text('tg(){\n echo notify >> "'+str(log)+'"\n [ ! -e "'+str(fail)+'" ]\n}\n')
            (d/'watchdog.py').write_text('from pathlib import Path\np=Path('+repr(str(counter))+')\nwith open('+repr(str(log))+',"a") as f:f.write("detect\\n")\nPath('+repr(str(d/'baloot-state/watchdog/outbox.txt'))+').write_text("" if p.exists() else "CRITICAL: fixture\\n")\np.touch()\n')
            (d/'sup/wake-supervisor.sh').write_text('echo wake >> "'+str(log)+'"\n')
            runner=d/'bin/systemd-run';runner.write_text('#!/bin/bash\nexit 0\n');runner.chmod(0o755)
            script=d/'watchdog.sh';script.write_text((ROOT/'watchdog.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(d)))
            from sup.tests.notification_fixture import configure_channels,make_retry_due
            configure_channels(d,log,fail)
            env=dict(os.environ,BALOOT_NOTIFY='1',PATH=str(d/'bin')+':'+os.environ['PATH'])
            def tick():
                r=subprocess.run(['bash',str(script)],env=env,capture_output=True,text=True,timeout=10)
                self.assertEqual(r.returncode,0,r.stderr)
            tick();pending=d/'baloot-state/watchdog/pending.txt'
            self.assertTrue(pending.is_file());self.assertIn('fixture',pending.read_text())
            fail.unlink();make_retry_due(d);log.write_text('');tick()
            self.assertFalse(pending.exists())
            observed=log.read_text().splitlines()
            self.assertEqual(observed[0],'notify')
            self.assertNotIn('wake',observed,'a confirmed channel must not replay')
            self.assertLess(observed.index('notify'),observed.index('detect'))


if __name__=='__main__':unittest.main()
