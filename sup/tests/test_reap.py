#!/usr/bin/env python3
"""Tests for DAILY-POLISH P3/P4 sup/reap.py with synthetic process tables and temp dirs. Run: python3 -m unittest sup/tests/test_reap.py"""
import importlib.util, os, subprocess, tempfile, time, unittest, sys
from pathlib import Path
from unittest.mock import patch

SUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0,SUP)
_s = importlib.util.spec_from_file_location("reap", os.path.join(SUP, "reap.py")); reap = importlib.util.module_from_spec(_s); sys.modules['reap'] = reap; _s.loader.exec_module(reap)
UNIT = "/user.slice/user-1000.slice/user@1000.service/app.slice/app-baloot\\x2dautopilot\\x2dprep.slice/baloot-autopilot-prep@7.service"
AQAR = "/user.slice/user-1000.slice/user@1000.service/app.slice/app-aqar\\x2dautopilot\\x2dprep.slice/aqar-autopilot-prep@2.service"
OLD = 3 * 24 * 3600


def age(path, secs):
    t = time.time() - secs
    for root, dirs, files in os.walk(path):
        for n in dirs + files:
            os.utime(os.path.join(root, n), (t, t), follow_symlinks=False)
    os.utime(path, (t, t))


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); d = self.d = self.t.name
        self.runs = f"{d}/baloot-runs"; os.makedirs(self.runs)
        reap.A=d
        # F256: synthetic process tables need synthetic complete FD observations.
        fd_patch=patch.object(reap,'fds',return_value=[]);fd_patch.start();self.addCleanup(fd_patch.stop)
        reap.RUNS, reap.LOG, reap.CLOG = self.runs, f"{d}/log.txt", f"{d}/clean.log"

    def tearDown(self):
        self.t.cleanup()

    def run_dir(self, name, secs):
        p = f"{self.runs}/{name}"; os.makedirs(f"{p}/repo/x"); open(f"{p}/task.md", "w").close(); age(p, secs); return p


class Disk(Base):
    def current_file(self, value="next"):
        state = Path(self.d) / "baloot-state"
        state.mkdir(exist_ok=True)
        marker = state / "current"
        marker.write_text(value)
        return marker

    def test_unreadable_current_refuses_dry_run(self):
        candidate = self.run_dir("prep1.readerr", OLD)
        marker = self.current_file()
        real_open = open

        def failing_open(path, *args, **kwargs):
            if path == str(marker):
                raise PermissionError("private detail")
            return real_open(path, *args, **kwargs)

        with patch("builtins.open", side_effect=failing_open), patch.object(reap, "say") as say:
            removed, _ = reap.disk(True, ps=[], runs=self.runs, repo=f"{self.d}/none")
        self.assertEqual(removed, [])
        self.assertTrue(os.path.exists(candidate))
        say.assert_called_once_with("disk cleanup deferred: current path unreadable", True)

    def test_unreadable_current_refuses_real_cleanup(self):
        candidate = self.run_dir("prep1.readerr", OLD)
        marker = self.current_file()
        real_open = open

        def failing_open(path, *args, **kwargs):
            if path == str(marker):
                raise PermissionError("private detail")
            return real_open(path, *args, **kwargs)

        with patch("builtins.open", side_effect=failing_open), patch.object(reap, "say") as say:
            removed, _ = reap.disk(False, ps=[], runs=self.runs, repo=f"{self.d}/none")
        self.assertEqual(removed, [])
        self.assertTrue(os.path.exists(candidate))
        say.assert_called_once_with("disk cleanup deferred: current path unreadable", False)

    def test_invalid_utf8_current_refuses_dry_run(self):
        candidate = self.run_dir("prep1.readerr", OLD)
        marker = self.current_file()
        marker.write_bytes(bytes((255,)))
        with patch.object(reap, "say") as say:
            removed, _ = reap.disk(True, ps=[], runs=self.runs, repo=f"{self.d}/none")
        self.assertEqual(removed, [])
        self.assertTrue(os.path.exists(candidate))
        say.assert_called_once_with("disk cleanup deferred: current path unreadable", True)

    def test_inner_current_oserror_refuses_real_cleanup(self):
        candidate = self.run_dir("prep1.readerr", OLD)
        marker = self.current_file()
        real_read_text = Path.read_text

        def failing_read(path, *args, **kwargs):
            if path == marker:
                raise PermissionError("private detail")
            return real_read_text(path, *args, **kwargs)

        with patch.object(Path, "read_text", failing_read), patch.object(reap, "say") as say:
            removed, _ = reap.disk(False, ps=[], runs=self.runs, repo=f"{self.d}/none")
        self.assertEqual(removed, [])
        self.assertTrue(os.path.exists(candidate))
        say.assert_called_once_with("disk cleanup deferred: current path unreadable", False)

    def test_inner_current_decode_failure_refuses_real_cleanup(self):
        candidate = self.run_dir("prep1.readerr", OLD)
        marker = self.current_file()
        real_read_text = Path.read_text

        def failing_read(path, *args, **kwargs):
            if path == marker:
                raise UnicodeDecodeError("utf-8", bytes((255,)), 0, 1, "invalid")
            return real_read_text(path, *args, **kwargs)

        with patch.object(Path, "read_text", failing_read), patch.object(reap, "say") as say:
            removed, _ = reap.disk(False, ps=[], runs=self.runs, repo=f"{self.d}/none")
        self.assertEqual(removed, [])
        self.assertTrue(os.path.exists(candidate))
        say.assert_called_once_with("disk cleanup deferred: current path unreadable", False)

    def test_unreadable_current_reports_once_per_candidate(self):
        first = self.run_dir("prep1.readerr", OLD)
        second = self.run_dir("prep2.readerr", OLD)
        marker = self.current_file()
        real_open = open

        def failing_open(path, *args, **kwargs):
            if path == str(marker):
                raise PermissionError("private detail")
            return real_open(path, *args, **kwargs)

        with patch("builtins.open", side_effect=failing_open), patch.object(reap, "say") as say:
            removed, _ = reap.disk(True, ps=[], runs=self.runs, repo=f"{self.d}/none")
        self.assertEqual(removed, [])
        self.assertEqual(say.call_count, 2)
        self.assertTrue(os.path.exists(first) and os.path.exists(second))

    def test_missing_current_marker_preserves_cleanup_behavior(self):
        candidate = self.run_dir("prep1.no-marker", OLD)
        removed, _ = reap.disk(True, ps=[], runs=self.runs, repo=f"{self.d}/none")
        self.assertEqual(removed, [candidate])

    def test_missing_current_marker_preserves_real_cleanup(self):
        candidate = self.run_dir("prep1.no-marker-real", OLD)
        with patch.object(reap, "procs", return_value=[]):
            removed, _ = reap.disk(False, ps=[], runs=self.runs, repo=f"{self.d}/none")
        self.assertEqual(removed, [candidate])
        self.assertFalse(os.path.exists(candidate))

    def test_readable_empty_markers_preserve_cleanup_behavior(self):
        for value in ("", "   \n", "one"):
            with self.subTest(value=value):
                candidate = self.run_dir("prep1.empty-" + str(len(value)), OLD)
                self.current_file(value)
                removed, _ = reap.disk(True, ps=[], runs=self.runs, repo=f"{self.d}/none")
                self.assertIn(candidate, removed)

    def test_empty_current_marker_preserves_real_cleanup(self):
        candidate = self.run_dir("prep1.empty-real", OLD)
        self.current_file("")
        with patch.object(reap, "procs", return_value=[]):
            removed, _ = reap.disk(False, ps=[], runs=self.runs, repo=f"{self.d}/none")
        self.assertEqual(removed, [candidate])
        self.assertFalse(os.path.exists(candidate))

    def test_bom_current_marker_still_parses_second_token(self):
        candidate = self.run_dir("prep1.current", OLD)
        self.current_file("\ufeffnext " + candidate)
        with patch.object(reap, "say") as say:
            removed, _ = reap.disk(True, ps=[], runs=self.runs, repo=f"{self.d}/none")
        self.assertEqual(removed, [])
        say.assert_not_called()

    def test_removes_only_idle_unused_run_dirs(self):
        old, new, used, base = self.run_dir("prep1.aaaa", OLD), self.run_dir("prep1.bbbb", 3600), self.run_dir("prep2.cccc", OLD), self.run_dir("main-baseline", OLD)
        ps = [(1, f"{used}/repo", ["node", "x"], UNIT, 0)]
        with patch.object(reap,'procs',return_value=ps):
            removed, _ = reap.disk(False, ps=ps, runs=self.runs, repo=f"{self.d}/none")
        self.assertEqual(removed, [old])
        self.assertFalse(os.path.exists(old)); self.assertTrue(os.path.exists(new) and os.path.exists(used) and os.path.exists(base))
        self.assertIn(f"removed run dir {old}", open(reap.CLOG).read()); self.assertIn("disk cleanup: removed 1 run dir", open(reap.LOG).read())

    def test_fresh_file_inside_keeps_dir(self):
        p = self.run_dir("prep3.dddd", OLD); open(f"{p}/new.log", "w").close()
        self.assertEqual(reap.disk(False, ps=[], runs=self.runs, repo=f"{self.d}/none")[0], [])

    def test_argv_reference_keeps_dir(self):
        p = self.run_dir("prep3.eeee", OLD)
        self.assertEqual(reap.disk(False, ps=[(1, "/", ["bash", f"{p}/task.md"], "", 0)], runs=self.runs, repo=f"{self.d}/none")[0], [])

    def test_unreadable_same_namespace_process_defers_and_persists_threshold(self):
        state=os.path.join(self.d,'state');os.mkdir(state)
        with patch.object(reap,'proven_foreign_unreachable',return_value=False),patch.object(reap,'say') as say:
            # --dry-run changes nothing, including the durable counter.
            reap.disk(True,now=0,runs=self.runs,repo=f'{self.d}/none',ps=[(123,None,[],'',0)],state=state)
            self.assertFalse(os.path.exists(os.path.join(state,'reaper-defer.json')))
            for tick in (1,2,3):
                reap.disk(False,now=tick,runs=self.runs,repo=f'{self.d}/none',
                          ps=[(123,None,[],'',0)],state=state)
        row=__import__('json').loads(open(os.path.join(state,'reaper-defer.json')).read())
        self.assertEqual(row['total'],3);self.assertEqual(row['consecutive'],3)
        self.assertEqual(row['threshold_alert']['count'],3)
        self.assertIn('ALERT repeated global cleanup defer threshold reached',say.call_args.args[0])

    def test_proven_foreign_namespace_is_skipped_but_unknown_local_is_held(self):
        process=[(123,None,[],'',0)]
        with patch.object(reap,'proven_foreign_unreachable',return_value=True):
            refs=reap.used_paths(process,self.runs)
            self.assertEqual(refs,set())
            self.assertFalse(refs.blocks_foreign_target(self.runs+'/old-run'))
            self.assertTrue(refs.blocks_foreign_target(self.d+'/tmp-worktree'))
            self.assertTrue(refs.blocks_foreign_target('/dev/shm/gate-tmp-old'))
        with patch.object(reap,'proven_foreign_unreachable',return_value=False):
            with self.assertRaisesRegex(PermissionError,'reference inventory unreadable'):
                reap.used_paths(process,self.runs)

    def test_ancestor_bind_mount_aliasing_runs_blocks_foreign_waiver(self):
        host=Path(self.d)/'homefs';runs=host/'baloot-runs';runs.mkdir(parents=True)
        namespace=Path(self.d)/'namespace-root';alias=namespace/'host';alias.mkdir(parents=True)
        alias.rmdir();alias.symlink_to(host,target_is_directory=True)
        host_mountinfo=f'1 0 8:2 /khalid/work/baloot-autopilot3 {host} rw - ext4 /dev/sdb rw'
        self.assertEqual(reap.mount_coordinate(str(runs),host_mountinfo),
                         '/khalid/work/baloot-autopilot3/baloot-runs')
        self.assertTrue(reap.mount_exposes_runs('/khalid/work/baloot-autopilot3','/host',
                         str(runs),namespace,host_mountinfo))
        self.assertFalse(reap.mount_exposes_runs('/other','/host',str(runs),namespace,host_mountinfo))
        self.assertTrue(reap.mount_exposes_runs('/khalid/work/baloot-autopilot3/baloot-runs/prep1.old',
                         '/work',str(runs),namespace,host_mountinfo))

    def test_retained_ancestor_directory_fd_blocks_foreign_waiver(self):
        host=Path(self.d)/'hostfs';runs=host/'baloot-runs';runs.mkdir(parents=True)
        unrelated=Path(self.d)/'unrelated';unrelated.mkdir()
        ancestors=reap.run_ancestor_identities(runs)
        self.assertTrue(reap.directory_fd_exposes_runs(host,'/elsewhere',runs,ancestors))
        self.assertTrue(reap.directory_fd_exposes_runs('/','/elsewhere',runs,ancestors))
        self.assertTrue(reap.directory_fd_exposes_runs(runs/'old-run',str(runs/'old-run'),runs,ancestors))
        self.assertFalse(reap.directory_fd_exposes_runs(unrelated,str(unrelated),runs,ancestors))

    def test_retained_ancestor_cwd_blocks_foreign_waiver(self):
        host=Path(self.d)/'homefs';runs=host/'baloot-runs';runs.mkdir(parents=True)
        unrelated=Path(self.d)/'unrelated';unrelated.mkdir()
        ancestors=reap.run_ancestor_identities(runs)
        self.assertTrue(reap.directory_identity_exposes_runs(os.stat(host),runs,ancestors))
        self.assertTrue(reap.directory_identity_exposes_runs(os.stat(runs.parent.parent),runs,ancestors))
        self.assertFalse(reap.directory_identity_exposes_runs(os.stat(unrelated),runs,ancestors))

    def test_unconfined_sibling_directory_blocks_foreign_waiver(self):
        host=Path(self.d)/'siblingfs';runs=host/'baloot-runs';runs.mkdir(parents=True)
        jail=Path(self.d)/'jail';inside=jail/'work';inside.mkdir(parents=True)
        sibling=Path(self.d)/'sibling';sibling.mkdir()
        ancestors=reap.run_ancestor_identities(runs);root=os.path.realpath(jail)
        # A sibling outside the chroot can reach RUNS through '..'.
        self.assertTrue(reap.directory_fd_exposes_runs(sibling,str(sibling),runs,ancestors,root))
        self.assertTrue(reap.directory_identity_exposes_runs(os.stat(sibling),runs,ancestors,str(sibling),root))
        self.assertTrue(reap.directory_identity_exposes_runs(os.stat(sibling),runs,ancestors,'socket:[1]',root))
        # A directory proven inside the process root keeps the waiver possible.
        self.assertFalse(reap.directory_fd_exposes_runs(inside,os.path.realpath(inside),runs,ancestors,root))
        self.assertFalse(reap.directory_identity_exposes_runs(os.stat(inside),runs,ancestors,os.path.realpath(inside),root))

    def test_foreign_run_waiver_does_not_authorize_temporary_sweep(self):
        import resource_lifetime
        root=os.path.join(self.d,'tmp');os.mkdir(root)
        target=Path(root)/'gate-tmp-old';target.mkdir()
        (target/'.resource-owner.json').write_text(__import__('json').dumps(
            dict(version=1,path=str(target.absolute()),uid=os.getuid())))
        process=[(123,None,[],'',0)]
        with patch.dict(sys.modules,{'reap':reap}),\
             patch.object(reap,'procs',return_value=process),\
             patch.object(reap,'proven_foreign_unreachable',return_value=True):
            resource_lifetime.sweep([Path(root)],age=0)
        self.assertTrue(target.is_dir())

    def test_dry_run_changes_nothing(self):
        p = self.run_dir("prep1.ffff", OLD)
        self.assertEqual(reap.disk(True, ps=[], runs=self.runs, repo=f"{self.d}/none")[0], [p])
        self.assertTrue(os.path.exists(p)); self.assertFalse(os.path.exists(reap.LOG))

    def test_tmp_worktrees_idle_unlocked_only(self):
        repo = f"{self.d}/repo"; env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        g = lambda *a: subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True, env=env)
        os.makedirs(repo); g("init", "-q"); open(f"{repo}/f", "w").close(); g("add", "f"); g("commit", "-qm", "x")
        idle, locked, fresh = f"{self.d}/wt-idle", f"{self.d}/wt-locked", f"{self.d}/wt-fresh"
        for w in (idle, locked, fresh):
            g("worktree", "add", "-q", "--detach", w)
        g("worktree", "lock", locked)
        age(idle, OLD); age(locked, OLD)
        with patch.object(reap,'procs',return_value=[]):
            _, wts = reap.disk(False, ps=[], runs=self.runs, repo=repo)
        self.assertEqual(wts, [idle]); self.assertFalse(os.path.exists(idle)); self.assertTrue(os.path.exists(locked) and os.path.exists(fresh))


class Orphans(Base):
    def go(self, ps, state=(True, 0.0)):
        killed = []
        # F257: exercise the real pidfd path with a stable synthetic identity.
        with patch.object(reap.os,'pidfd_open',side_effect=lambda pid:pid+1000), patch.object(reap.os,'close'), patch.object(reap,'process_identity',side_effect=lambda pid:next(p for p in ps if p[0]==pid)):
            res = reap.orphans(False, now=time.time(), ps=ps, unit_state=lambda u: state, kill=lambda fd, s:killed.append(fd-1000))
        self.assertEqual(res, killed)
        return killed

    def test_runner_classification(self):
        for argv, want in ((["node", "--test", "a.test.mjs"], True), (["/usr/bin/node", "--test-concurrency=0", "x"], True),
                           (["node", "/x/.npm-global/bin/codex", "exec", "-m", "m"], True), (["codex", "exec"], True),
                           (["/x/codex-linux-x64/vendor/codex", "exec", "--json"], True), (["node", "node_modules/.bin/vitest", "run"], True),
                           (["node", "server.js"], False), (["codex", "login"], False), (["bash", "prep.sh"], False)):
            self.assertEqual(reap.is_runner(argv), want, argv)

    def test_active_unit_same_run_kept(self):
        cwd = self.run_dir("prep7.aaaa", 0)
        start = time.time() - 7 * 3600
        boot = time.time() - time.monotonic()
        self.assertEqual(self.go([(10, cwd, ["node", "--test", "a"], UNIT, start)], state=(True, start - 100 - boot)), [])

    def test_unit_restarted_after_process_killed(self):
        cwd = self.run_dir("prep7.bbbb", 0); start = time.time() - 7 * 3600; boot = time.time() - time.monotonic()
        self.assertEqual(self.go([(11, cwd, ["node", "--test", "a"], UNIT, start)], state=(True, start + 3600 - boot)), [11])
        self.assertIn("termination requested for PID 11", open(reap.LOG).read())

    def test_inactive_unit_killed(self):
        cwd = self.run_dir("prep7.cccc", 0)
        self.assertEqual(self.go([(12, cwd, ["codex", "exec"], UNIT, time.time() - 7 * 3600)], state=(False, 0.0)), [12])

    def test_deleted_cwd_killed(self):
        self.assertEqual(self.go([(13, f"{self.runs}/prep1.gone/repo (deleted)", ["node", "--test", "a"], UNIT, time.time() - 7 * 3600)]), [13])

    def test_young_and_non_pilot_never_killed(self):
        cwd = self.run_dir("prep7.dddd", 0)
        ps = [(14, cwd, ["node", "--test"], UNIT, time.time() - 3600),                         # younger than 6 h
              (15, "/home/khalid/work/aqar-autopilot/aqar-runs/p/repo (deleted)", ["codex", "exec"], AQAR, 0),   # Aqar
              (16, "/tmp", ["node", "--test"], "/user.slice/session-1.scope", 0),                # not started by the pilot
              (17, cwd, ["node", "server.js"], UNIT, 0)]                                          # not a runner
        self.assertEqual(self.go(ps, state=(False, 0.0)), [])

    def test_outside_unit_needs_a_live_pilot_driver(self):
        cwd = self.run_dir("prep2.eeee", 0); old = time.time() - 7 * 3600
        runner = (20, f"{cwd}/repo", ["node", "--test", "a"], "/user.slice/run-x.scope", old)
        # F259: cwd alone cannot prove ownership of a manual outside-unit runner.
        self.assertEqual(self.go([runner]), [])
        driver = (21, "/", ["bash", "/x/prep.sh", f"{cwd}/task.md"], UNIT, old)
        if os.path.exists(reap.LOG):os.remove(reap.LOG)
        self.assertEqual(self.go([runner, driver]), [])

    def test_dry_run_kills_nothing(self):
        killed = []
        cwd = self.run_dir("prep7.ffff", 0)
        reap.orphans(True, now=time.time(), ps=[(30, cwd, ["codex", "exec"], UNIT, 0)], unit_state=lambda u: (False, 0.0), kill=lambda p, s: killed.append(p))
        self.assertEqual(killed, [])


if __name__ == "__main__":
    unittest.main()
