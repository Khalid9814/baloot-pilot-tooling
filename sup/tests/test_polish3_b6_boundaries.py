"""B6 regressions through real consumers; all mutable resources are disposable."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT/'sup'
sys.path.insert(0, str(SUP))
from sup.tests import owner_fixture


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def run_cmd(self, args, **kw):
        return subprocess.run(args, cwd=self.root, text=True, capture_output=True, timeout=15, **kw)

    def git(self, *args):
        p = self.run_cmd(['/usr/bin/git', *args])
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def repo(self):
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')

    def commit(self, value):
        (self.root/'f.json').write_text(json.dumps(value))
        self.git('add', 'f.json'); self.git('commit', '-qm', 'fixture')
        return self.git('rev-parse', 'HEAD')

    def relocated(self, rel):
        return (ROOT/rel).read_text().replace('/home/khalid/work/baloot-autopilot3', str(self.root))


class GitObjects(Fixture):
    def wrapped(self, *args):
        return self.run_cmd([sys.executable, str(SUP/'pilot_git.py'), *args])

    def test_G049_replacement_cannot_hide_diff_or_forge_ancestry(self):
        self.repo(); base = self.commit({'v': 1}); head = self.commit({'v': 2})
        self.git('update-ref', 'refs/replace/'+head, base)
        self.assertEqual(self.wrapped('rev-parse', 'HEAD').stdout.strip(), head)
        self.assertEqual(self.wrapped('diff', '--name-only', base, head).stdout.strip(), 'f.json')
        # Replacement would remove the original head's parent.
        self.assertEqual(self.wrapped('merge-base', '--is-ancestor', base, head).returncode, 0)
        self.assertNotEqual(self.wrapped('merge-base', '--is-ancestor', head, base).returncode, 0)
        import pilot_git
        self.assertEqual(pilot_git.environment().get('GIT_NO_REPLACE_OBJECTS'), '1')
        previous = os.getcwd()
        try:
            os.chdir(self.root)
            with patch.object(pilot_git.os, 'execve') as execute:
                pilot_git.gh_command(['pr', 'view', '7'])
            self.assertEqual(execute.call_args.args[2]['GIT_NO_REPLACE_OBJECTS'], '1')
        finally:
            os.chdir(previous)

    def test_G049_shallow_and_graft_history_refuse_specific_metadata(self):
        self.repo(); head = self.commit({'v': 1})
        self.assertEqual(self.wrapped('rev-list', 'HEAD').returncode, 0)
        for rel in ('shallow', 'info/grafts'):
            with self.subTest(rel=rel):
                p = self.root/'.git'/rel; p.write_text(head+'\n')
                r = self.wrapped('rev-list', 'HEAD')
                self.assertEqual(r.returncode, 125, r.stderr)
                self.assertIn('history metadata', r.stderr)
                p.unlink()

    def test_G141_multiworktree_config_discriminator(self):
        self.repo(); self.commit({'v': 1})
        self.git('worktree', 'add', '-q', '--detach', str(self.root/'other'))
        # Test an object query: nested working directories are irrelevant here.
        self.assertEqual(self.wrapped('rev-parse', 'HEAD').returncode, 0)
        self.git('config', 'extensions.worktreeConfig', 'true')
        self.assertEqual(self.wrapped('rev-parse', 'HEAD').returncode, 0)
        self.git('config', '--worktree', 'alias.pwn', '!false')
        r = self.wrapped('rev-parse', 'HEAD')
        self.assertEqual(r.returncode, 125)
        self.assertIn('outside pilot allowlist: alias.pwn', r.stderr)


class ConflictRecovery(Fixture):
    def resolve(self, base, ours, theirs):
        self.repo(); self.commit(base); self.git('branch', 'side')
        self.commit(ours); self.git('checkout', '-q', 'side'); self.commit(theirs)
        r = self.run_cmd(['/usr/bin/git', 'merge', '--no-edit', 'main'])
        self.assertNotEqual(r.returncode, 0)
        script = f'source "{ROOT}/premerge.sh"; INTEGRATION_SCOPE=\'["f.json"]\'; resolve_structured_conflicts; git diff --name-only --diff-filter=U'
        return self.run_cmd(['bash', '-c', script])

    def test_G064_unknown_order_and_multiplicity_stay_conflicted(self):
        r = self.resolve({'steps':['a','b']}, {'steps':['b','a']}, {'steps':['a','b','c']})
        self.assertEqual(r.stdout.strip(), 'f.json', r.stderr)
        self.assertIn('<<<<<<<', (self.root/'f.json').read_text())

    def test_G064_object_only_independent_changes_still_resolve(self):
        r = self.resolve({'a':1,'b':1}, {'a':2,'b':1}, {'a':1,'b':2})
        self.assertEqual(r.stdout.strip(), '', r.stderr)
        self.assertEqual(json.loads((self.root/'f.json').read_text()), {'a':2,'b':2})


class ApprovalIdentity(Fixture):
    def test_G113_same_second_distinct_tuples_pass_duplicate_identity_refuses(self):
        stamp = '2026-11-12T01:00:00Z'; head = 'a'*40; diff = 'b'*64
        def line(pr):
            return f'- {stamp} OWNER chat GITHUB-APPROVAL pr=#{pr} head={head} diff={diff} Question: «Approve .github change #{pr} head={head[:12]} diff={diff[:12]}?» Answer verbatim: «نعم»\n'
        for extra, ok in ((line(7)+line(8), True), (line(7)+line(7), False)):
            env = dict(os.environ, **owner_fixture.write(self.root, extra))
            for pr in ((7,8) if ok else (7,)):
                r = self.run_cmd(['bash',str(SUP/'ledger-approval-check.sh'),str(pr),head,diff,stamp],env=env)
                self.assertEqual(r.returncode == 0, ok, r.stdout+r.stderr)
                if not ok: self.assertIn('exactly one', r.stderr)


class SplitAck(Fixture):
    def ack(self, continuation=5, split=False):
        state = self.root/'baloot-state'; state.mkdir(exist_ok=True)
        (state/'ALERTS.log').write_text('2026-11-12T01:00:00Z CRIT cycling-7 SPLIT rounds=10\n')
        (state/'ESCALATE-7').write_text('7 split-checkpoint rounds=10\n')
        (state/'fixcount-7').write_text('10\n')
        if split:
            # Establish ordering explicitly even on coarse-resolution filesystems.
            os.utime(state/'ESCALATE-7', (1, 1))
            (state/'split-7.md').write_text('# Split #7 rounds=10\nApproved split plan\n')
        else:
            from hashlib import sha256
            from shutil import copyfile
            (self.root/'sup').mkdir(exist_ok=True)
            for name in ('owner_continuation.py','continuation_record.py','pr_lifecycle.py','plan_owner.py','plan_records.py','plan_branches.py','owner-ledger-chain.py','owner_channel.py'):
                copyfile(SUP/name,self.root/'sup'/name)
            from sup.tests.c2_fixture_runtime import install
            install(self.root/'sup')
            incident=sha256(sha256((state/'ESCALATE-7').read_bytes()).hexdigest().encode()).hexdigest()
            question=f'Continue repairs for Khalid9814/baloot-platform #7 after checkpoint={continuation} for 1 additional rounds incident sha256={incident}?'
            env=owner_fixture.write(self.root,'- 2026-11-12T01:00:00Z OWNER chat CONTINUE-7 Question: «'+question+'» Answer verbatim: «yes»\n')
            env['BALOOT_OWNER_LEDGER']=env['LEDGER']
            (state/'owner-continue-7').write_text(json.dumps(dict(operation='continue',repo='Khalid9814/baloot-platform',pr=7,checkpoint=continuation,allowance=1,incident_sha256=incident,evidence_url='ledger:2026-11-12T01:00:00Z')))
            os.utime(state/'ESCALATE-7',(1,1))
        return self.run_cmd(['bash','-c',self.relocated('sup/ack.sh'),'ack','cycling-7','1','rounds=10 reviewed'],env=dict(os.environ,**(env if not split else {})))

    def test_G115_old_continuation_refuses_without_ack(self):
        r = self.ack(5)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertFalse((self.root/'baloot-state/ALERTS.ack').exists())

    def test_G115_current_continuation_and_split_allow(self):
        self.assertEqual(self.ack(10).returncode, 0)
        self.assertEqual(self.ack(split=True).returncode, 0)

    def test_G115_old_split_cannot_cover_new_checkpoint(self):
        state = self.root/'baloot-state'; state.mkdir()
        p = state/'split-7.md'; p.write_text('# Split #7 rounds=5\n')
        os.utime(p, (1,1))
        self.assertEqual(self.ack(5).returncode, 3)


class HostSdk(Fixture):
    def test_G137_custom_sdk_precedes_defaults_even_if_selected_sdk_fails(self):
        home = self.root/'home'; home.mkdir()
        custom = self.root/'custom'; default = home/'development/flutter'
        for sdk, result in ((custom, 0), (default, 0)):
            (sdk/'bin').mkdir(parents=True)
            (sdk/'bin/cache').mkdir()
            (sdk/'bin/cache/flutter.version.json').write_text('{"frameworkVersion":"3.44.1","channel":"stable"}')
            f = sdk/'bin/flutter'; f.write_text(f'#!/bin/bash\necho SDK-{sdk.name}\nexit {result}\n'); f.chmod(0o755)
        env = dict(os.environ, HOME=str(home), FLUTTER_ROOT=str(custom), BALOOT_BIN_DIR=str(self.root/'bin'))
        for broken in (False, True):
            # G137/lesson 354: broken selected record cannot fall back to default.
            record=custom/'bin/cache/flutter.version.json'
            record.write_text('invalid' if broken else '{"frameworkVersion":"3.44.1"}')
            (custom/'bin/flutter').write_text('#!/bin/bash\necho CUSTOM\nexit '+str(9 if broken else 0)+'\n')
            r = self.run_cmd(['bash',str(SUP/'host-deps.sh')], env=env)
            self.assertEqual(r.returncode, 0)
            self.assertIn('flutter '+('missing' if broken else 'present'), r.stdout)
            self.assertIn('# flutter path='+str(custom/'bin/flutter'), r.stdout)
        # Same resolver when only a supplied custom SDK exists.
        (default/'bin/flutter').unlink()
        (custom/'bin/cache/flutter.version.json').write_text('{"frameworkVersion":"3.44.1"}')
        (custom/'bin/flutter').write_text('#!/bin/bash\nexit 0\n')
        self.assertIn('flutter present', self.run_cmd(['bash',str(SUP/'host-deps.sh')],env=env).stdout)


class ChooserIsolation(unittest.TestCase):
    def test_G120_real_cli_test_supplies_fixture_state_and_durable_alert(self):
        from sup.tests.test_plan_selection import SliceOutput
        test = SliceOutput('test_unreadable_or_malformed_plan_cli')
        test.setUp(); self.addCleanup(test.doCleanups)
        run = subprocess.run
        def guarded(args, **kw):
            self.assertIn('--state', args)  # refuses unsafe baseline before launching it
            self.assertEqual(Path(args[args.index('--state')+1]), test.state)
            result = run(args, **kw)
            self.assertTrue((test.state/'plan-next-action.json').exists())
            self.assertEqual(json.loads((test.state/'plan-next-action.json').read_text())['severity'], 'CRIT')
            return result
        with patch('subprocess.run', side_effect=guarded):
            test.test_unreadable_or_malformed_plan_cli()
        # Prove the child audit hook actually refuses a future accidental
        # outside write, even when that write targets an otherwise writable /tmp.
        outside = test.root.parent / (test.root.name+'-outside-write')
        env = dict(os.environ, PLAN_TEST_WRITE_ROOT=str(test.root),
                   PYTHONPATH=str(test.root), PYTHONDONTWRITEBYTECODE='1')
        result = run([sys.executable, '-B', '-c',
                      'from pathlib import Path; Path('+repr(str(outside))+').write_text("unsafe")'],
                     env=env, capture_output=True, text=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('chooser test write outside fixture', result.stderr)
        self.assertFalse(outside.exists())


if __name__ == '__main__': unittest.main()
