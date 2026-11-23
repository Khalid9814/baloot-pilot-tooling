from sup.tests.support.p0_43_dependency_closure import *
from sup.tests.test_p0_43_dependency_closure_install import DependencyClosure as DependencyClosureInstall


class DependencyClosure(DependencyClosureFixture):
    def test_shared_central_preflight_accepts_complete_candidate(self):
        self.assertEqual(TOOLING_CLOSURE, EXPECTED_CLOSURE)
        self.preflight()

    def test_named_preflight_refusals(self):
        # MUTATION_EMPTY_TOOLING_CLOSURE_CHECK: empty candidates must fail explicitly.
        with self.assertRaisesRegex(ValueError, "^tooling dependency closure empty$"):
            check_companion_bundle(self.remote, members=(), already_isolated=True)
        missing = self.base / "missing-trusted-launcher"
        for options, reason in (
            (dict(trusted_launcher=missing), "tooling trusted isolated launcher unavailable"),
            ({}, "tooling isolated launcher inputs unavailable"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, "^" + reason + "$"):
                check_companion_bundle(self.remote, **options)
        env = test_audit8_b4_sync.SyncTests().trusted_env(self.base)
        env.pop("AP3_TRUSTED_LAUNCHER", None)
        with self.archive.open("wb") as out:
            result = subprocess.run(
                [sys.executable, "-B", "-c", self.code, "pack", str(self.remote)],
                stdout=out,
                stderr=subprocess.PIPE,
                text=True,
                timeout=90,
                env=env,
            )
        self.reject(result, "tooling trusted isolated launcher unavailable")

    def test_dispatch_pack_uses_only_the_pinned_generation_launcher(self):
        launcher = self.remote / "baloot-autopilot3/sup/test-isolated.sh"
        for supplied in (None, self.base / "caller-selected-launcher"):
            result = self.pack(True, supplied)
            self.assertEqual((result.returncode, tarfile.is_tarfile(self.archive)), (0, True), result.stderr)
        launcher.unlink()
        self.reject(self.pack(True), b"tooling trusted isolated launcher unavailable")

    def test_MUTATION_CANDIDATE_LAUNCHER_MUST_NOT_RUN_ON_HOST(self):
        self.assertEqual(self.pack().returncode, 0)
        launcher = self.remote / "baloot-autopilot3/sup/test-isolated.sh"
        gate = self.remote / "codex-tasks/devtools/gate.py"
        original_launcher = launcher.read_bytes()
        original_gate = gate.read_bytes()
        marker = self.base / "candidate-launcher-ran-on-host"
        hostile_launcher = ("#!/bin/sh\ntouch " + str(marker) + "\nexit 0\n").encode()
        hostile_gate = b'raise RuntimeError("isolated candidate gate checked")\n'
        try:
            launcher.write_bytes(hostile_launcher)
            gate.write_bytes(hostile_gate)
            with self.assertRaisesRegex(ValueError, "tooling import/API contract failed"):
                self.preflight()
            self.assertFalse(marker.exists())
            packed = self.pack()
            self.reject(packed, b"isolated tooling import/API preflight failed")
            self.assertFalse(marker.exists())
            launcher.write_bytes(original_launcher)
            gate.write_bytes(original_gate)
            self.assertEqual(self.pack().returncode, 0)
            self.rewrite_archive(replace=("baloot-autopilot3/sup/test-isolated.sh", hostile_launcher))
            self.rewrite_archive(replace=("codex-tasks/devtools/gate.py", hostile_gate))
            rejected = self.install()
            self.reject(rejected, "isolated tooling import/API preflight failed")
            self.assertFalse(marker.exists())
        finally:
            launcher.write_bytes(original_launcher)
            gate.write_bytes(original_gate)

    def test_MUTATION_CANDIDATE_NETWORK_FILTER_MUST_NOT_RUN(self):
        candidate = self.remote / "baloot-autopilot3/sup/test-network-filter.py"
        gate = self.remote / "codex-tasks/devtools/gate.py"
        original_filter = candidate.read_bytes()
        original_gate = gate.read_bytes()
        marker = self.base / "candidate-filter-ran"
        candidate.write_text("from pathlib import Path\nPath(" + repr(str(marker)) + ").touch()\nraise SystemExit(0)\n")
        try:
            self.assertEqual(self.pack().returncode, 0)
            gate.write_text('raise RuntimeError("trusted filter must execute checks")\n')
            self.reject(self.pack(), b"isolated tooling import/API preflight failed")
            self.assertFalse(marker.exists())
            gate.write_bytes(original_gate)
            self.assertEqual(self.pack().returncode, 0)
            self.assertFalse(marker.exists())
            self.assertEqual(self.install().returncode, 0)
            self.assertFalse(marker.exists())
        finally:
            candidate.write_bytes(original_filter)
            gate.write_bytes(original_gate)

    def test_pack_install_run_with_inherited_isolation_context(self):
        if Path("/run/pilot-test-isolation.json").exists():
            self.assertTrue(os.environ.get("PILOT_TEST_CONTEXT"))
        self.assertEqual(self.pack().returncode, 0)
        self.assertEqual(self.install().returncode, 0)

    def test_pack_install_read_closure_without_host_execution(self):
        path = self.remote / "baloot-autopilot3/sup/landing_parts/assembly.py"
        original = path.read_bytes()
        marker = Path.home() / (".hostile-assembly-" + self.base.name)
        path.write_bytes(
            b"from pathlib import Path\nPath.home().joinpath("
            + repr(marker.name).encode()
            + b').write_text("unsafe")\n'
            + original
        )
        try:
            # MUTATION_EXEC_MODULE: restoring host exec_module must create marker and fail this test.
            for result in (self.pack(), self.install()):
                self.assertEqual(result.returncode, 0)
                self.assertFalse(marker.exists())
        finally:
            path.write_bytes(original)
            marker.unlink() if marker.exists() else None

    def test_preflight_names_invalid_closure_declarations(self):
        path = self.remote / "baloot-autopilot3/sup/landing_parts/assembly.py"
        original = path.read_bytes()
        cases = (
            (b"x = 1\n", "missing"),
            (b"TOOLING_CLOSURE = tuple()\n", "invalid"),
            (b"TOOLING_CLOSURE = (1,)\n", "invalid"),
            (b'TOOLING_CLOSURE = ("same", "same")\n', "duplicated"),
            (b"TOOLING_CLOSURE = ()\n", "empty"),
            (b"TOOLING_CLOSURE = ()\nTOOLING_CLOSURE = ()\n", "duplicated"),
        )
        try:
            for source, reason in cases:
                with self.subTest(reason=reason):
                    path.write_bytes(source)
                    self.reject(self.pack(), ("tooling dependency closure declaration " + reason).encode())
        finally:
            path.write_bytes(original)

    def test_pack_and_install_isolate_hostile_gate(self):
        path = self.remote / "codex-tasks/devtools/gate.py"
        original = path.read_bytes()
        marker = Path(__file__).resolve().parents[2] / ".hostile-gate-probe"
        hostile = b"from pathlib import Path\nPath(" + repr(str(marker)).encode() + b').write_text("unsafe")\n'
        path.write_bytes(hostile)
        try:
            with self.assertRaisesRegex(ValueError, "tooling import/API contract failed"):
                self.preflight()
            self.assertFalse(marker.exists())
            packed = self.pack()
            self.reject(packed, b"isolated tooling import/API preflight failed")
            self.assertFalse(marker.exists())
            path.write_bytes(original)
            self.assertEqual(self.pack().returncode, 0)
            self.rewrite_archive(replace=("codex-tasks/devtools/gate.py", hostile))
            snapshot = lambda: {
                p.relative_to(self.local).as_posix(): p.read_bytes()
                for p in self.local.rglob("*")
                if p.is_file() and p.name != ".ap3-install.lock"
            }
            before = snapshot()
            rejected = self.install()
            self.reject(rejected, "isolated tooling import/API preflight failed")
            self.assertFalse(marker.exists())
            self.assertEqual(before, snapshot())
        finally:
            path.write_bytes(original)
            marker.unlink() if marker.exists() else None

    def test_overlapcheck_child_preflight_is_required(self):
        path = self.remote / "codex-tasks/devtools/overlapcheck.py"
        original = path.read_bytes()
        path.write_bytes(original + b"\nfrom common import __missing_overlapcheck_only__\n")
        try:
            with self.assertRaisesRegex(ValueError, "tooling import/API contract failed"):
                self.preflight()
        finally:
            path.write_bytes(original)

    def test_candidate_modules_cannot_be_imported_from_live_tree(self):
        for name, module, source in (
            ("gate", "gate", "LIVE_TREE_GATE = True\n"),
            ("overlapcheck", "overlapcheck", "LIVE_OVERLAP = True\n"),
        ):
            with self.subTest(module=module):
                live = self.base / name
                live.mkdir()
                (live / (module + ".py")).write_text(source)
                wrapper = self.interpreter_wrapper(
                    "python-with-" + name, " sys.path.insert(0, " + repr(str(live)) + ")\n import " + module + "\n"
                )
                self.addCleanup(wrapper.unlink)
                # Injecting a live module must fail the candidate-origin check.
                with patch.object(sys, "executable", str(wrapper)), self.assertRaisesRegex(
                    ValueError, "tooling import/API contract failed"
                ):
                    self.preflight()

    def test_external_dependency_unavailable_refuses_in_child(self):
        wrapper = self.interpreter_wrapper(
            "python-without-yaml", ' if args[-1] in ("yaml", "jsonschema"): sys.exit(1)\n'
        )
        self.addCleanup(wrapper.unlink)
        # MUTATION_EXTERNAL_DEPENDENCY: child interpreter cannot resolve yaml.
        with patch.object(sys, "_base_executable", str(wrapper)), self.assertRaisesRegex(
            ValueError, "^tooling external dependency unavailable: yaml$"
        ):
            self.preflight()
