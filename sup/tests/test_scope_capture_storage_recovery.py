"""Hosted failed retention recaptures the original full proof without a new model."""
import errno
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
import isolation_audit
from scope_production import storage,proofs
from sup.tests import scope_contract_fixture as fixture
from sup.tests.scope_proof_records_fixture import sealed


class ScopeCaptureStorageRecovery(unittest.TestCase):
    def test_full_proof_is_reconsumed_after_partial_storage_failure_without_model(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        provider=fixture.Provider(Path(temporary.name))
        raw,directory,_=sealed(provider,'discover',dict(base=fixture.BASE,objective='Synthetic retention recovery'),dict(inspect=['docs/source.md']))
        originals={p.name:p.read_bytes() for p in directory.iterdir()}
        fsync=os.fsync;failed=[];verify=isolation_audit.verify
        def fail_once(fd):
            if not failed and stat.S_ISREG(os.fstat(fd).st_mode):
                failed.append(True);raise OSError(errno.ENOSPC,'injected retention failure')
            return fsync(fd)
        with patch('isolate_parts.scope_runner.invoke',side_effect=AssertionError('retention must not invoke a model')) as model,\
                patch.object(isolation_audit,'verify',wraps=verify) as full:
            with patch.object(storage.os,'fsync',side_effect=fail_once),self.assertRaises(OSError):
                proofs.capture(provider.state,directory,raw)
            self.assertEqual(failed,[True])
            self.assertEqual(list((provider.state/'plan-scope-proof-files').iterdir()),[])
            self.assertEqual({p.name:p.read_bytes() for p in directory.iterdir()},originals)
            reference=proofs.capture(provider.state,directory,raw)
            reply=proofs.consume(provider,reference,raw=raw,base=fixture.BASE,stage='discover')
            self.assertEqual(reply['answer'],dict(inspect=['docs/source.md']))
            self.assertEqual(full.call_count,3);model.assert_not_called()
        self.assertEqual({p.name:p.read_bytes() for p in directory.iterdir()},originals)
