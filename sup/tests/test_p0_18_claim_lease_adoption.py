"""P0-18a lease identity follows prep claims through every write boundary."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

from sup.tests import gate_checkpoint_fixture

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / "sup"
CLAIM = SUP / "claim.sh"


class ClaimLeaseAdoption(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        gate_checkpoint_fixture.checkpoint_setup(self.root, pr=7)
        self.state = self.root / "state"
        self.adopt()

    def adopt(self):
        sys.path.insert(0, str(SUP))
        from repair_lifecycle.records import legacy_inventory

        request = dict(
            schema="repair-maintenance/v1",
            operation="adopt",
            repo="Khalid9814/baloot-platform",
            pr=7,
            reason="Private P0-18 fixture baseline",
            sources={"fixture": hashlib.sha256(b"private baseline").hexdigest()},
            inventory=legacy_inventory(self.state, 7),
            baseline=0,
            unknown=False,
        )
        raw = (json.dumps(request, sort_keys=True) + "\n").encode()
        proof = self.state / "adoption.json"
        proof.write_bytes(raw)
        result = subprocess.run(
            [
                sys.executable,
                str(SUP / "pr_lifecycle.py"),
                "--maintenance",
                str(self.state),
                "7",
                "adopt",
                str(proof),
                hashlib.sha256(raw).hexdigest(),
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        sys.path.insert(0, str(SUP))
        import decision_inventory
        from pr_lifecycle import save

        save(self.state / "decision-inventory.json", decision_inventory.snapshot_locked(self.state))

    def claim(self):
        return subprocess.run(
            ["bash", str(CLAIM), "claim-repair-leased-v1", "7", "khalidWorks", str(os.getpid())],
            env=dict(os.environ, BALOOT_STATE=str(self.state), BALOOT2_SHADOW="0"),
            capture_output=True,
            text=True,
            timeout=20,
        )

    def test_MUTATION_SKIP_LEASE_ACQUIRE(self):
        result = self.claim()
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads(result.stdout)
        self.assertRegex(row["token"], r"^[0-9a-f]{32}$")
        self.assertEqual(row["holder"]["claim_generation"],
                         (self.state / "claimlock-7/generation").read_text().strip())
        self.assertTrue((self.state / ".claim-lease-7.json").is_file())

    def test_MUTATION_SKIP_FENCE_VALIDATION(self):
        result = self.claim()
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads(result.stdout)
        scope = self.state / "owner-scope-7"
        scope.write_text('{"scope":"changed after claim"}\n')
        fenced = subprocess.run(
            ["bash", str(CLAIM), "check", "7", "khalidWorks", str(os.getpid()),
             row["holder"]["claim_generation"], "lease"],
            input=row["token"],
            capture_output=True,
            text=True,
            env=dict(os.environ, BALOOT_STATE=str(self.state)),
            timeout=20,
        )
        self.assertNotEqual(fenced.returncode, 0)
        self.assertIn("lease digest mismatch", fenced.stderr)

    def test_MUTATION_EMPTY_TOKEN(self):
        result = self.claim()
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads(result.stdout)
        missing = subprocess.run(
            ["bash", str(CLAIM), "check", "7", "khalidWorks", str(os.getpid()),
             row["holder"]["claim_generation"], "lease"],
            input="",
            capture_output=True,
            text=True,
            env=dict(os.environ, BALOOT_STATE=str(self.state)),
            timeout=20,
        )
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("wrong holder", missing.stderr)
        shell = subprocess.run(
            [
                "bash",
                "-c",
                'D="$PILOT"; S="$STATE"; fixpr=7; CLAIM_TOKEN=""; CLAIM_GENERATION=""; '
                'source "$PILOT/sup/prep/claims.sh"; '
                'claim_fence 7; fence=$?; lease_publish true; publish=$?; '
                'printf "%s %s\\n" "$fence" "$publish"',
            ],
            env=dict(os.environ, PILOT=str(ROOT), STATE=str(self.state), CLAIM_TOKEN="", CLAIM_GENERATION=""),
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(shell.returncode, 0, shell.stderr)
        self.assertEqual(shell.stdout.strip(), "1 1")
        claims = (SUP / "prep/claims.sh").read_text()
        self.assertGreaterEqual(claims.count('[ -n "${CLAIM_TOKEN:-}" ] || return 1'), 3)

    def test_MUTATION_SKIP_ADOPT_REFRESH(self):
        source = (SUP / "prep/select-work.sh").read_text()
        self.assertIn('if [ -n "$adopt" ] && [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then', source)
        self.assertIn('if ! refresh_claim_state "$adopt"; then', source)

    def test_MUTATION_SKIP_PUBLISH_VALIDATE(self):
        result = self.claim()
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads(result.stdout)
        marker = self.root / "writer-marker"
        sys.path.insert(0, str(SUP))
        import decision_inventory

        decision_inventory.publish_current(
            self.state,
            lambda: (self.state / "packet-amendment-7.json").write_text('{"amendment":"after fence"}\n'),
        )
        publish = subprocess.run(
            [
                sys.executable,
                "-B",
                str(SUP / "lease-publish.py"),
                "--state",
                str(self.state),
                "--pr",
                "7",
                "--host",
                "khalidWorks",
                "--pid",
                str(os.getpid()),
                "--generation",
                row["holder"]["claim_generation"],
                "--lease-token",
                "--",
                "/bin/sh",
                "-c",
                f'printf GO > "{marker}"',
            ],
            env=dict(os.environ, BALOOT_STATE=str(self.state), CLAIM_TOKEN=row["token"]),
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertNotEqual(publish.returncode, 0)
        self.assertIn("lease digest mismatch", publish.stderr)
        self.assertFalse(marker.exists())

    def test_MUTATION_NESTED_PUBLIC_LOCK(self):
        result = self.claim()
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads(result.stdout)
        marker = self.root / "publication-marker"
        publish = subprocess.run(
            [
                sys.executable,
                "-B",
                str(SUP / "lease-publish.py"),
                "--state",
                str(self.state),
                "--pr",
                "7",
                "--host",
                "khalidWorks",
                "--pid",
                str(os.getpid()),
                "--generation",
                row["holder"]["claim_generation"],
                "--lease-token",
                "--",
                "/bin/sh",
                "-c",
                f'printf GO > "{marker}"',
            ],
            env=dict(os.environ, BALOOT_STATE=str(self.state), CLAIM_TOKEN=row["token"]),
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(publish.returncode, 0, publish.stderr)
        self.assertEqual(marker.read_text(), "GO")

    def test_remote_incident_is_retained_across_reacquisition(self):
        first = self.claim()
        self.assertEqual(first.returncode, 0, first.stderr)
        initial = json.loads(first.stdout)
        before = json.loads((self.state / ".claim-lease-7.json").read_bytes())
        marker = self.state / "ESCALATE-task-task-incident-fixture"
        incident = self.state / "task-incident-fixture"
        incident.mkdir()
        payload = incident / "retained.bin"
        payload.write_bytes(b"remote retained bytes")
        marker.write_text("incident pr=7\n")
        release = subprocess.run(
            ["bash", str(CLAIM), "release", "7", "khalidWorks", str(os.getpid()),
             initial["holder"]["claim_generation"], "lease"],
            input=initial["token"],
            capture_output=True,
            text=True,
            env=dict(os.environ, BALOOT_STATE=str(self.state)),
            timeout=20,
        )
        self.assertEqual(release.returncode, 0, release.stderr)
        second = self.claim()
        self.assertEqual(second.returncode, 0, second.stderr)
        json.loads(second.stdout)
        updated = json.loads((self.state / ".claim-lease-7.json").read_bytes())
        self.assertEqual(updated["revision"], before["revision"] + 1)
        self.assertNotEqual(updated["digest"], before["digest"])
        self.assertEqual(payload.read_bytes(), b"remote retained bytes")

    def test_MUTATION_CLAIM_CHECK_CLI_LOCK(self):
        holder = dict(host="khalidWorks", pid=os.getpid(), boot_id="boot", start_time=1.0,
                      claim_generation="a" * 32)
        request = json.dumps(dict(holder=holder, token="b" * 32)).encode()
        mutex = self.state / ".claimlock.mutex"
        with mutex.open("a") as stream:
            import fcntl

            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            from claim_lease_cli import dispatch

            stderr = io.StringIO()
            with patch("claim_lease_cli.LOCK_TIMEOUT", 0), \
                    patch("sys.stdin", io.TextIOWrapper(io.BytesIO(request))), \
                    redirect_stderr(stderr):
                result = dispatch(["validate", str(self.state), "7"])
        self.assertEqual(result, 1)
        self.assertEqual(stderr.getvalue().strip(), "claim mutex busy")
        claim_source = CLAIM.read_text()
        self.assertIn("claim_snapshot.validate_locked(state,pr,holder", claim_source)
        self.assertNotIn("claim_lease_cli.dispatch", claim_source)

    def test_MUTATION_SKIP_RECEIPT_SHAPE_CHECK(self):
        sys.path.insert(0, str(SUP))
        from claim_lease_cli import _request

        for raw in (b"[]", b"{", b"{\"holder\":[]}", b"{" + b"[" * 1100):
            with self.subTest(raw=raw[:16]):
                with self.assertRaisesRegex(ValueError, "lease request invalid"):
                    _request(raw, "validate")

    def test_MUTATION_INTERIM_CALLER_ORACLE(self):
        expected = {
            "sup/claim.sh",
            "sup/cloud_review/claims.sh",
            "sup/cloud_review/publication.sh",
            "sup/lease-publish.py",
            "sup/prep/claims.sh",
            "sup/repair_lifecycle/creation.py",
            "sup/repair_lifecycle/maintenance.py",
        }
        self.assertEqual(runtime_consumers(ROOT), expected)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "sup").mkdir()
            (root / "sup/new_writer.py").write_text("subprocess.run(['bash', 'claim.sh', 'credit-rounds'])\n")
            self.assertNotEqual(runtime_consumers(root), expected)


def runtime_consumers(root):
    root = Path(root)
    exclusions = (
        "history/",
        ".diff",
        ".md",
        "rules/",
        "sup/task_close/source_profile.py",
        "sup/test-gpush.sh",
        "sup/tests/",
        "__pycache__/",
    )
    if (root / ".git").exists():
        names = subprocess.check_output(
            ["git", "-C", str(root), "ls-files", "-z"], text=False
        ).decode().split("\0")
    else:
        names = [path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()]
    found = set()
    operations = ("claim-repair-v1", "adopt-accounting", "credit-rounds")
    for name in names:
        if not name or any(value in name for value in exclusions):
            continue
        path = root / name
        try:
            source = path.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        if (
            "lease-publish.py" in source
            or ("claim.sh" in source and any(value in source for value in operations))
            or "lease_publish(" in source
            or "claim_fence(" in source
        ):
            found.add(name)
    return found


if __name__ == "__main__":
    unittest.main()
