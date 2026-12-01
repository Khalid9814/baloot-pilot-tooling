import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from sup.tests import test_ci_mutate as shared

class MutateHardeningTests(unittest.TestCase):
    setUp = shared.MutateTests.setUp
    tearDown = shared.MutateTests.tearDown
    invoke = shared.MutateTests.invoke
    config = shared.MutateTests.config
    def test_tree_reader_stops_at_limit_plus_one(self):
        from sup.ci import mutate
        path = self.root / 'sup/ci/subject.py'
        path.write_bytes(b'12345')
        reads = []
        original = os.read
        def counted(descriptor, amount):
            data = original(descriptor, amount)
            reads.append(len(data))
            return data
        with patch.object(mutate.os, 'read', side_effect=counted):
            self.assertEqual(mutate.open_tracked(self.root, 'sup/ci/subject.py', 5)[0], b'12345')
            path.write_bytes(b'x' * 65536)
            reads.clear()
            with self.assertRaises(mutate.Refusal):
                mutate.open_tracked(self.root, 'sup/ci/subject.py', 4)
        self.assertEqual(sum(reads), 5)
        os.mkfifo(self.root / 'sup/ci/fifo.py')
        self.assertRaises(OSError, mutate.open_tracked, self.root, 'sup/ci/fifo.py')
    def test_tree_resource_limit_boundaries(self):
        from sup.ci import mutate
        paths = ('sup/ci/subject.py', 'sup/ci/extra.py')
        (self.root / paths[0]).write_bytes(b'123')
        (self.root / paths[1]).write_bytes(b'456')
        index = dict.fromkeys(paths, '100644')
        with patch.object(mutate, 'MAX_TREE_BYTES', 5):
            with self.assertRaises(mutate.Refusal):
                mutate.read_snapshot(self.root, index)
        with patch.object(mutate, 'MAX_TREE_FILES', 1):
            with self.assertRaises(mutate.Refusal):
                mutate.read_snapshot(self.root, index)
    def test_snapshot_is_shared_by_baseline_and_mutant_copies(self):
        from sup.ci import mutate
        dependency = self.root / 'sup/ci/dependency.py'
        dependency.write_text("VALUE = 'dependency-before'\n")
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        index = mutate.tracked_index(self.root)
        snapshot = mutate.read_snapshot(self.root, index)
        (self.root / 'sup/ci/subject.py').write_text("VALUE = 'edited-after-snapshot'\n")
        dependency.write_text("VALUE = 'dependency-after'\n")
        expected = b"VALUE = 'dependency-before'\n"
        observed = []
        def child(tree, modules, timeout, run_root):
            observed.append((tree / 'sup/ci/dependency.py').read_bytes())
            return (0 if len(observed) == 1 else 1), (b'', b'')
        with patch.object(mutate, 'child', side_effect=child):
            self.assertEqual(mutate.baseline(self.root, [], index, 1, self.base, snapshot), 0)
            mutation = ('CHANGE', 'sup/ci/subject.py', 'before', 'after', expected, 0o644, None)
            mutate.run_one(self.root, [], mutation, 1, self.base, snapshot, index)
        self.assertEqual(observed, [expected, expected])
    def test_detached_pipe_holder_is_bounded_by_run_deadline(self):
        marker = self.base / 'detached-pid'
        source = self.root / 'sup/tests/test_probe.py'
        source.write_text(
            'import subprocess, unittest\n'
            'from sup.ci import subject\n'
            'class Probe(unittest.TestCase):\n'
            '    def test_value(self):\n'
            '        if subject.VALUE == "after":\n'
            '            print("finished")\n'
            '            child = subprocess.Popen(["sleep", "60"], start_new_session=True)\n'
            f'            open({str(marker)!r}, "w").write(str(child.pid))\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        try:
            result = self.invoke(args=('--timeout', '2'), timeout=6)
        finally:
            if marker.exists():
                try:
                    os.kill(int(marker.read_text()), signal.SIGKILL)
                except ProcessLookupError:
                    pass
        self.assertEqual((result.returncode, result.stderr), (1, b''))
    def test_sigterm_during_worker_prevents_mutant_launch(self):
        delayed = self.base / 'worker-delayed'
        launched = self.base / 'mutant-launched'
        runner = self.root / 'sup/ci/mutate.py'
        source = runner.read_text()
        anchor = '        error = write_mutant(destination, mutation)\n'
        insertion = f'        Path({str(delayed)!r}).touch()\n        time.sleep(2)\n'
        runner.write_text(source.replace(anchor, anchor + insertion, 1))
        probe = self.root / 'sup/tests/test_probe.py'
        probe.write_text(
            'import unittest\n'
            'from sup.ci import subject\n'
            'class Probe(unittest.TestCase):\n'
            '    def test_value(self):\n'
            f'        if subject.VALUE == "after": open({str(launched)!r}, "w").close()\n')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        config = self.base / 'config.json'
        config.write_text('{"mutations":[{"id":"CHANGE","path":"sup/ci/subject.py",'
                          '"old":"before","new":"after"}],'
                          '"tests":["sup.tests.test_probe"]}')
        process = subprocess.Popen(
            [sys.executable, '-B', str(runner), str(config)], cwd=self.root,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        deadline = time.monotonic() + 5
        while not delayed.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(delayed.exists())
        os.kill(process.pid, signal.SIGTERM)
        _, stderr = process.communicate(timeout=5)
        self.assertEqual(process.returncode, 3)
        self.assertFalse(launched.exists())
    def test_sigterm_during_main_baseline_launch_kills_child(self):
        self.input.write_text(json.dumps(self.config()))
        cases = ((signal.SIGTERM, 'SIGTERM', 0), (signal.SIGINT, 'SIGINT', 0), (signal.SIGINT, 'reader-race', 1))
        for signum, name, reader_race in cases:
            with self.subTest(signal=name):
                if reader_race:
                    source = (self.root / 'sup/ci/mutate.py').read_text().replace(
                        '        for reader in readers:\n            reader.start()',
                        '        for reader in readers:\n            reader.start()\n'
                        '            if reader is readers[0]: os.kill(os.getpid(), signal.SIGINT)')
                    (self.root / 'sup/ci/mutate.py').write_text(source)
                script = (
                    'import os, signal, sys\n'
                    'from signal import SIGINT as I, SIGTERM as T, getsignal as G\n'
                    'from sup.ci import mutate\n'
                    'original = mutate.subprocess.Popen\ndef launch(*args, **kwargs):\n'
                    '    if args[0][1:4] == ["-B", "-m", "unittest"]:\n'
                    '        process = original(["sleep", "6"], **kwargs)\n'
                    f'        open({str(self.base / "baseline-child-pid")!r}, "w").write(str(process.pid))\n'
                    f'        if not {reader_race!r}: os.kill(os.getpid(), {signum})\n'
                    '        return process\n    return original(*args, **kwargs)\n'
                    'mutate.subprocess.Popen=launch\n'
                    'old=(G(I), G(T))\n'
                    'code=mutate.main([sys.argv[1]])\nassert (G(I), G(T)) == old\n'
                    'raise SystemExit(code)\n')
                started = time.monotonic()
                result = subprocess.run([sys.executable, '-B', '-c', script, str(self.input)],
                                        cwd=self.root, capture_output=True, timeout=10)
                self.assertEqual((result.returncode, time.monotonic() - started < 4), (3, True))
                self.assertEqual(result.stderr, b'mutate: baseline failed; no mutant verdicts are valid\n')
                child_pid = int((self.base / 'baseline-child-pid').read_text())
                try:
                    os.kill(child_pid, 0)
                except ProcessLookupError:
                    continue
                os.killpg(child_pid, signal.SIGKILL)
                self.fail(name + ' left the baseline child alive')
    def test_child_registration_is_atomic_with_cancellation(self):
        from sup.ci import mutate
        source = (self.root / 'sup/ci/mutate.py').read_text()
        handler = source.split('        def terminate(signum, frame):', 1)[1].split(
            '        CANCELLED.clear()', 1)[0]
        self.assertIn('            with CHILD_LOCK:', handler)
        started = threading.Event()
        release = threading.Event()
        cancelling = threading.Event()
        killed = threading.Event()
        joined = []
        original_join = threading.Thread.join
        class FakeProcess:
            pid = 4321
            stdout = io.BytesIO()
            stderr = io.BytesIO()
            def wait(self, timeout=None):
                if not killed.wait(2):
                    raise AssertionError('cancellation missed the registered process')
                return 0
        def launch(*args, **kwargs):
            started.set()
            if not release.wait(2):
                raise AssertionError('test did not release process launch')
            return FakeProcess()
        mutate.CANCELLED.clear()
        mutate.ACTIVE_CHILDREN.clear()
        self.addCleanup(mutate.CANCELLED.clear)
        self.addCleanup(mutate.ACTIVE_CHILDREN.clear)
        def observe_join(reader, *args, **kwargs):
            if threading.current_thread().name == 'child-worker':
                joined.append(bool(mutate.ACTIVE_CHILDREN))
            return original_join(reader, *args, **kwargs)
        with tempfile.TemporaryDirectory() as run_root:
            with patch.object(mutate.subprocess, 'Popen', side_effect=launch), \
                    patch.object(mutate.os, 'killpg', side_effect=lambda *args: killed.set()), \
                    patch.object(threading.Thread, 'join', new=observe_join):
                worker = threading.Thread(
                    target=mutate.child,
                    args=(self.root, ['sup.tests.test_probe'], 2, Path(run_root)),
                    name='child-worker')
                worker.start()
                self.assertTrue(started.wait(1))
                def cancel():
                    mutate.CANCELLED.set()
                    cancelling.set()
                    with mutate.CHILD_LOCK:
                        for process in tuple(mutate.ACTIVE_CHILDREN):
                            mutate.os.killpg(process.pid, signal.SIGKILL)
                stopper = threading.Thread(target=cancel)
                stopper.start()
                self.assertTrue(cancelling.wait(1))
                release.set()
                worker.join(3)
                stopper.join(3)
                self.assertFalse(worker.is_alive())
                self.assertFalse(stopper.is_alive())
                self.assertTrue(killed.is_set())
                self.assertEqual(joined, [True, True])
        mutate.CANCELLED.set()
        with patch.object(mutate, 'copy_tree') as copy:
            with self.assertRaises(mutate.ChildTerminated):
                mutate.run_one(self.root, [], (), 1, self.base, [], {})
            copy.assert_not_called()
        mutate.CANCELLED.clear()
