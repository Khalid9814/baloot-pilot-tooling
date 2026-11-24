"""P0-18a lease identity follows prep claims through every write boundary."""
import hashlib
import importlib.util
import io
import json
import os
import psutil
from pathlib import Path
import subprocess
import sys
import tempfile
import time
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
        self.initial_lifecycle = (self.state / "pr-lifecycle-7.json").read_bytes()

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

    def claimed_row(self):
        result = self.claim()
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def check_claim(self, row, *, lease):
        args = ["bash", str(CLAIM), "check", "7", "khalidWorks", str(os.getpid()),
                row["holder"]["claim_generation"]]
        if lease:
            args.append("lease")
        return subprocess.run(
            args,
            input=row["token"] if lease else "",
            capture_output=True,
            text=True,
            env=dict(os.environ, BALOOT_STATE=str(self.state)),
            timeout=20,
        )

    def refuse_lifecycle(self, refusal, *, lease):
        import shutil

        shutil.rmtree(self.state / "claimlock-7", ignore_errors=True)
        for path in (self.state / ".claim-lease-7.json", self.state / ".owner-consume-7.json"):
            path.unlink(missing_ok=True)
        (self.state / "pr-lifecycle-7.json").write_bytes(self.initial_lifecycle)
        row = self.claimed_row()
        lifecycle = self.state / "pr-lifecycle-7.json"
        if refusal == "stopped":
            record = json.loads(lifecycle.read_text())
            record.update(stopped=True, incident_sha256="a" * 64)
            lifecycle.write_text(json.dumps(record))
        elif refusal == "pending":
            (self.state / ".owner-consume-7.json").write_text(
                json.dumps(dict(identity="b" * 64))
            )
        else:
            lifecycle.write_text("{")
        result = self.check_claim(row, lease=lease)
        self.assertNotEqual(result.returncode, 0, (refusal, lease, result.stdout, result.stderr))

    def test_MUTATION_MASK_LIFECYCLE_REFUSALS_WITH_AND_WITHOUT_LEASE(self):
        for refusal in ("stopped", "pending", "corrupt"):
            for lease in (False, True):
                with self.subTest(refusal=refusal, lease=lease):
                    self.refuse_lifecycle(refusal, lease=lease)

    def test_repair_reclaim_refreshes_fair_order_timestamp(self):
        (self.state / "lastclaim-7").write_text("1\n")
        row = self.claimed_row()
        self.assertEqual(row["holder"]["claim_generation"],
                         (self.state / "claimlock-7/generation").read_text().strip())
        stamp = int((self.state / "lastclaim-7").read_text())
        self.assertGreater(stamp, 1)
        (self.state / "lastclaim-8").write_text("1\n")
        ordered = subprocess.check_output(
            ["bash", str(SUP / "fair-order.sh")],
            input="7 0\n8 0\n",
            text=True,
            env=dict(os.environ, S=str(self.state), AGE_MIN="180"),
        ).strip()
        self.assertEqual(ordered.split()[0], "8")

    def test_claim_operation_table_matches_each_accepted_operation(self):
        source = CLAIM.read_text()
        table = source[source.index('case "$op" in'):source.index('esac', source.index('case "$op" in'))]
        expected = {
            "claim": ("repair", "1", "legacy", "claim"),
            "claim-repair-v1": ("repair", "1", "repair", "claim"),
            "claim-repair-leased-v1": ("repair", "leased", "repair", "claim"),
            "adopt-accounting": ("adopt-accounting", "0", "none", "claim"),
            "credit-rounds": ("credit-rounds", "0", "none", "claim"),
            "check": ("repair", "0", "none", "check"),
            "renew": ("repair", "0", "none", "renew"),
            "release": ("release", "0", "none", "release"),
        }
        for op, expected_profile in expected.items():
            with self.subTest(op=op):
                block = table.split(f"  {op})", 1)[1].split(";;", 1)[0]
                profile = block.split("OP_PROFILE=", 1)[1].splitlines()[0].strip("'")
                actual = tuple(profile.split())
                self.assertEqual(actual, expected_profile)

    def test_renew_refuses_foreign_and_stale_publication_custody(self):
        row = self.claimed_row()
        path = self.state / "publication-7.json"
        identity = {
            "pid": os.getpid(),
            "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
            "created": psutil.Process(os.getpid()).create_time(),
            "observed": time.time(),
        }
        for generation, publisher in (
            ("f" * 32, identity),
            (row["holder"]["claim_generation"], dict(identity, pid=99999999)),
        ):
            path.write_text(json.dumps({"host": "khalidWorks", "generation": generation,
                                        "identity": publisher}))
            result = subprocess.run(
                ["bash", str(CLAIM), "renew", "7", "khalidWorks", str(os.getpid()),
                 row["holder"]["claim_generation"]],
                input=row["token"], capture_output=True, text=True,
                env=dict(os.environ, BALOOT_STATE=str(self.state)), timeout=20,
            )
            self.assertNotEqual(result.returncode, 0)
        path.unlink()

    def test_failed_repair_timestamp_publication_releases_central_lease(self):
        lastclaim = self.state / "lastclaim-7"
        lastclaim.unlink(missing_ok=True)
        lastclaim.mkdir()
        result = self.claim()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.state / "claimlock-7").exists())
        lease = json.loads((self.state / ".claim-lease-7.json").read_text())
        self.assertIsNone(lease["holder"])

    def test_accelerated_long_work_renews_same_revision_then_publishes_and_releases(self):
        row = self.claimed_row()
        sys.path.insert(0, str(SUP))
        import claim_snapshot

        holder = dict(row["holder"])
        record_path = self.state / ".claim-lease-7.json"
        original = json.loads(record_path.read_text())
        clock = [original["issued_at_ns"] + 60_000_000_000]
        with patch.object(claim_snapshot, "_now_ns", side_effect=lambda: clock[0]):
            first = claim_snapshot.renew(
                self.state, 7, holder, row["token"]
            )
            clock[0] += 60_000_000_000
            second = claim_snapshot.renew(
                self.state, 7, holder, row["token"]
            )
        self.assertEqual(first["revision"], original["revision"])
        self.assertEqual(second["revision"], original["revision"])
        self.assertEqual(second["token"], row["token"])
        marker = self.root / "long-work-published"
        spec = importlib.util.spec_from_file_location("lease_publish_under_test", SUP / "lease-publish.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        argv = [
            "lease-publish.py",
            "--state",
            str(self.state),
            "--pr",
            "7",
            "--host",
            "khalidWorks",
            "--pid",
            str(os.getpid()),
            "--generation",
            holder["claim_generation"],
            "--lease-token",
            "--",
            "/bin/sh",
            "-c",
            f'printf OK > "{marker}"',
        ]
        publish_error = io.StringIO()
        with patch.object(claim_snapshot, "_now_ns", side_effect=lambda: clock[0]), \
                patch.dict(os.environ, BALOOT_STATE=str(self.state), CLAIM_TOKEN=row["token"]), \
                patch.object(sys, "argv", argv), redirect_stderr(publish_error):
            self.assertEqual(module.main(), 0, publish_error.getvalue())
        self.assertEqual(marker.read_text(), "OK")
        with patch.object(claim_snapshot, "_now_ns", side_effect=lambda: clock[0]):
            released = claim_snapshot.release(self.state, 7, holder, row["token"])
        self.assertTrue(released["released"])

    def test_accelerated_revision_change_refuses_renewal(self):
        row = self.claimed_row()
        sys.path.insert(0, str(SUP))
        import claim_snapshot

        record = json.loads((self.state / ".claim-lease-7.json").read_text())
        holder = dict(row["holder"])
        (self.state / "owner-scope-7").write_text('{"scope":"changed"}\n')
        clock = [record["issued_at_ns"] + 60_000_000_000]
        with patch.object(claim_snapshot, "_now_ns", side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(claim_snapshot.LeaseRefused, "digest mismatch"):
                claim_snapshot.renew(self.state, 7, holder, row["token"])

    def test_prep_heartbeat_renews_during_long_writer_window(self):
        accelerated = self.root / "accelerated-clock"
        accelerated.mkdir()
        clock = accelerated / "clock"
        clock.write_text(f"{time.time_ns()} {time.monotonic_ns()}\n")
        (accelerated / "sitecustomize.py").write_text(
            "import os\nimport time\n"
            "values=open(os.environ['CLAIM_ACCEL_CLOCK']).read().split()\n"
            "base,started=map(int,values)\n"
            "real=time.monotonic_ns\n"
            "time.time_ns=lambda: base+(real()-started)*100\n"
        )
        script = '''
D="$PILOT"
S="$STATE"
fixpr=7
source "$PILOT/sup/prep/claims.sh"
claim_pr 7 || exit 11
python3 - "$S/publication-7.json" "$$" "$CLAIM_GENERATION" <<'PUBLICATION'
import json
import psutil
import sys
import time
from pathlib import Path

path = Path(sys.argv[1])
pid = int(sys.argv[2])
record = {
    "host": "khalidWorks",
    "generation": sys.argv[3],
    "identity": {
        "pid": pid,
        "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        "created": psutil.Process(pid).create_time(),
        "observed": time.time(),
    },
}
path.write_text(json.dumps(record))
PUBLICATION
sleep 1.5
claim_fence 7 || exit 12
rm "$S/publication-7.json"
release_pr 7 || exit 13
'''
        result = subprocess.run(
            ["bash", "-c", script],
            env=dict(
                os.environ,
                PILOT=str(ROOT),
                STATE=str(self.state),
                BALOOT_STATE=str(self.state),
                BALOOT_HOST="khalidWorks",
                BALOOT2_SHADOW="0",
                PYTHONPATH=str(accelerated),
                CLAIM_ACCEL_CLOCK=str(clock),
                CLAIM_HEARTBEAT_SECONDS="0.02",
            ),
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        lease = json.loads((self.state / ".claim-lease-7.json").read_text())
        self.assertIsNone(lease["holder"])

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
        shell_script = "\n".join(
            (
                'D="$PILOT"',
                'S="$STATE"',
                "fixpr=7",
                'CLAIM_TOKEN=""',
                'CLAIM_GENERATION=""',
                'source "$PILOT/sup/prep/claims.sh"',
                "claim_fence 7",
                "fence=$?",
                "lease_publish true",
                "publish=$?",
                'printf "%s %s\n" "$fence" "$publish"',
            )
        )
        shell = subprocess.run(
            ["bash", "-c", shell_script],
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
