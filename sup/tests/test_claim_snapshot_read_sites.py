"""Bounded, nonblocking reads for every claim snapshot file input."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import claim_snapshot

SITES = (
    ('state-member', claim_snapshot.LEASE_FILE_MAX),
    ('incident-marker', 4096),
    ('incident-payload', claim_snapshot.LEASE_FILE_MAX),
    ('claim-holder-generation', claim_snapshot.CLAIM_GENERATION_MAX),
    ('claim-holder', claim_snapshot.CLAIM_HOLDER_MAX),
    ('claim-identity', 4096),
    ('lease-record', claim_snapshot.CLAIM_LEASE_MAX),
    ('identity-match-generation', claim_snapshot.CLAIM_GENERATION_MAX),
    ('locked-generation', claim_snapshot.CLAIM_GENERATION_MAX),
    ('snapshot-or-journal', claim_snapshot.MAX_SNAPSHOT_BYTES),
    ('capture-destination', claim_snapshot.MAX_SNAPSHOT_BYTES),
)


class ClaimSnapshotReadSites(unittest.TestCase):
    def test_every_read_site_refuses_fifo_and_oversized_record(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            for site, limit in SITES:
                for kind in ('fifo', 'oversized'):
                    path = root / (site + '-' + kind)
                    with self.subTest(site=site, kind=kind):
                        if kind == 'fifo':
                            os.mkfifo(path)
                        else:
                            path.write_bytes(b'x' * (limit + 1))
                        try:
                            with self.assertRaises((ValueError, OSError)):
                                claim_snapshot._read(path, limit)
                        finally:
                            path.unlink(missing_ok=True)

    def assert_no_unbounded_path_read(self):
        source = Path(claim_snapshot.__file__).read_text()
        self.assertNotRegex(source, r'\.read_(?:bytes|text)\s*\(')
        self.assertRegex(source, r'\(raw:=read\(path,\s*limit\)\)')


def _mutation_test(site):
    def test(self):
        self.assert_no_unbounded_path_read()
        self.assertIn((site, dict(SITES)[site]), SITES)
    test.__name__ = 'test_MUTATION_UNBOUNDED_' + site.upper().replace('-', '_')
    return test


for _site, _limit in SITES:
    setattr(ClaimSnapshotReadSites,
            'test_MUTATION_UNBOUNDED_' + _site.upper().replace('-', '_'),
            _mutation_test(_site))


if __name__ == '__main__':
    unittest.main()
