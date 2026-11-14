"""New sync regression tests; every shell runs in two disposable host roots."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from state_generation import exchange, install, revision, snapshot, pr_revision, escalation_revision, current_heads
from sync_result import publish
from sup.tests.test_audit8_b4_sync import SyncTests


def record(values):
    import hashlib
    files = {name: dict(data=base64.b64encode(raw).decode(), sha256=hashlib.sha256(raw).hexdigest())
             for name, raw in values.items()}
    return dict(version=1, files=files, revision=revision(files))


from sup.tests.support.remaining.sync_state import SyncStateMethods


class StateSync(SyncStateMethods, unittest.TestCase):
    _test_api = __import__('sys').modules[__name__]


from sup.tests.support.remaining.sync_evidence import SyncEvidenceMethods


class EvidenceCustodySync(SyncEvidenceMethods, unittest.TestCase):
    _test_api = __import__('sys').modules[__name__]
    head = '9347718352439ae2d86dd4fae95a492d9d0adee2'

    def fixture(self, root, owner='khalidWorks'):
        worker, central = root/'local/baloot-state', root/'remote/baloot-state'
        for state in (worker, central): state.mkdir(parents=True)
        (worker/'evidence-1726.md').write_bytes(b'worker edit since common baseline')
        (central/'evidence-1726.md').write_bytes(b'fresh primary evidence round 11')
        (central/'guidance-1727.md').write_bytes(b'unrelated release authority')
        claim = central/'claimlock-1726'; claim.mkdir()
        (claim/'holder').write_text(owner+' 123')
        identity = dict(pid=123, boot='fixture-boot', created=50)
        (claim/'identity.json').write_text(json.dumps(identity))
        (claim/'generation').write_text('a'*32)
        os.utime(claim/'generation', (100, 100))
        producing = central if owner == 'khalidWorks' else worker
        evidence = producing/'evidence-1726.md'
        run = producing.parent/'baloot-runs/prep6.k1kB'; run.mkdir(parents=True)
        (run/'gate-run.json').write_text(json.dumps(dict(head=self.head, complete=True)))
        import hashlib
        seal = dict(version=1, pr=1726, head=self.head, run='prep6.k1kB',
                    sha256=hashlib.sha256(evidence.read_bytes()).hexdigest())
        Path(str(evidence)+'.identity.json').write_text(json.dumps(seal))
        return worker, central

    def reconcile(self, worker, central, heads=None):
        local, remote = snapshot(worker, 'sknana'), snapshot(central, 'khalidWorks')
        # Both sides changed since the worker's received common baseline.
        previous = {'evidence-1726.md': '0'*64}
        return local, remote, exchange(local, remote, previous,
                                       {'1726': self.head} if heads is None else heads)


from sup.tests.support.remaining.sync_shell import SyncShellMethods


class ShellSync(SyncShellMethods, unittest.TestCase):
    _test_api = __import__('sys').modules[__name__]
    def fixture(self, d):
        root = Path(d); script = SyncTests().fixture(root)
        env = dict(os.environ, PATH=str(root/'bin')+':'+os.environ['PATH'],
                   LOCAL_WORK=str(root/'local'), REMOTE_WORK=str(root/'remote'))
        return root, script, env

    def exact_fixture(self, d):
        from code_generation import source_generation
        root, script, env = self.fixture(d)
        central = root/'remote/baloot-autopilot3/baloot-state'
        worker = root/'local/baloot-autopilot3/baloot-state'
        for name in ('evidence-7.md', 'guidance-7.md', 'owner-continue-7',
                     'github-ci-only-7', 'owner-approved-github-7', 'no-light-gate-codes'):
            (central/name).write_text('central authority')
            (worker/name).write_text('stale worker authority')
        (central/'owner-approved-github-7').unlink()
        (worker/'owner-scope-7').write_text('absent centrally')
        (worker/'owner-grants').mkdir()
        (worker/('owner-grants/continue-7-'+('a'*64)+'.json')).write_text('obsolete grant')
        (worker/'ESCALATE-7').write_text('host-local incident')
        (worker/'guidance-8.md').write_text('other PR')
        requested = pr_revision(snapshot(central), 7)
        generation = source_generation(root/'remote')['generation']
        return root, script, env, central, worker, requested, generation


from sup.tests.support.remaining.sync_unhold import SyncUnholdMethods


class UnholdSync(SyncUnholdMethods, unittest.TestCase):
    _test_api = __import__('sys').modules[__name__]


if __name__ == '__main__': unittest.main()
