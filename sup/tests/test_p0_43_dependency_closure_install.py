from sup.tests.support.p0_43_dependency_closure import *


class DependencyClosure(DependencyClosureFixture):
    def test_check_companions_wires_shared_bundle_preflight(self):
        from unittest.mock import Mock, patch

        context = dict(
            REQUIRED=(),
            COMPANION_DIRS=("devtools", "conductor"),
            ast=ast,
            importlib=importlib,
            subprocess=Mock(run=Mock(return_value=Mock(returncode=0, stdout="", stderr=""))),
            os=os,
            isolated_host_inputs=lambda: {},
            Path=Path,
            __file__=str(Path(__file__).resolve().parents[1] / "landing.py"),
        )
        # MUTATION_CHECK_COMPANIONS_UNWIRED: this call must reach the shared preflight.
        with patch(
            "sup.landing_parts.assembly.check_companion_bundle", side_effect=ValueError("wired preflight reached")
        ) as preflight:
            with self.assertRaisesRegex(ValueError, "wired preflight reached"):
                from sup.landing_parts.assembly import check_companions

                check_companions(context, self.remote, None)
        preflight.assert_called_once_with(
            self.remote,
            members=TOOLING_CLOSURE,
            isolation_inputs={},
            trusted_launcher=Path(__file__).resolve().parents[1] / "test-isolated.sh",
        )
        path = self.remote / "baloot-autopilot3/sup/landing_parts/assembly.py"
        original = path.read_bytes()
        try:
            path.write_bytes(b"TOOLING_CLOSURE = (\n")
            with self.assertRaisesRegex(ValueError, "^tooling dependency closure syntax invalid$"):
                check_companions(dict(ast=ast), self.remote, None)
            path.write_bytes(original)
            with patch.object(ast, "parse", side_effect=RecursionError), self.assertRaisesRegex(
                ValueError, "^tooling dependency closure syntax invalid$"
            ):
                check_companions(dict(ast=ast), self.remote, None)
            cases = (
                (b"x=1\n", "missing"),
                (b"TOOLING_CLOSURE=tuple()\n", "invalid"),
                (b"TOOLING_CLOSURE=()\n", "empty"),
                (b"TOOLING_CLOSURE=()\nTOOLING_CLOSURE=()\n", "duplicated"),
            )
            for source, reason in cases:
                with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, "declaration " + reason):
                    path.write_bytes(source)
                    check_companions(context, self.remote, None)
        finally:
            path.write_bytes(original)

    def test_companion_bundle_rejects_symlink_and_nonregular_members(self):
        relative = "codex-tasks/devtools/gate.py"
        path = self.remote / relative
        original = path.read_bytes()
        other = self.remote / "codex-tasks/devtools/gate.py.target"
        other.write_bytes(original)
        for shape, reason in (("symlink", "invalid type: " + relative), ("directory", "missing: " + relative)):
            with self.subTest(shape=shape):
                path.unlink()
                path.symlink_to(other) if shape == "symlink" else path.mkdir()
                try:
                    with self.assertRaisesRegex(ValueError, "tooling dependency closure " + reason):
                        self.preflight()
                finally:
                    path.unlink() if path.is_symlink() else path.rmdir()
                    path.write_bytes(original)

    def test_pack_and_install_reject_invalid_manifest_types(self):
        self.assertEqual(self.pack().returncode, 0)
        for name in ("baloot-autopilot3/sup/landing_parts/assembly.py", "codex-tasks/devtools/gate.py"):
            for kind, refusal in (
                ("symlink", "tooling dependency closure invalid type: " + name),
                ("directory", "unsafe manifest member"),
            ):
                with self.subTest(member=name, kind=kind):
                    self.assertEqual(self.pack().returncode, 0)
                    self.set_archive_type(name, kind)
                    self.reject(self.install(), refusal)
    def test_candidate_assembly_without_closure_has_named_refusal(self):
        self.assertEqual(self.pack().returncode, 0)
        name = "baloot-autopilot3/sup/landing_parts/assembly.py"
        with tarfile.open(self.archive) as source:
            assembly = source.extractfile(name).read().replace(b"TOOLING_CLOSURE =", b"UNDECLARED_CLOSURE =", 1)
        self.rewrite_archive(replace=(name, assembly))
        self.reject(self.install(), "tooling dependency closure declaration missing")

    def test_pack_and_install_refuse_each_missing_dependency(self):
        for relative in EXPECTED_CLOSURE:
            with self.subTest(member=relative):
                source = self.remote / relative
                original = source.read_bytes()
                source.unlink()
                try:
                    packed = self.pack()
                    message = ("tooling dependency closure missing: " + relative).encode()
                    self.reject(packed, message)
                    source.write_bytes(original)
                    self.assertEqual(self.pack().returncode, 0)
                    self.rewrite_archive(remove=relative)
                    self.reject(self.install(), message.decode())
                finally:
                    source.write_bytes(original) if not source.exists() else None

    def test_pack_and_install_refuse_incompatible_gate_speed_before_activation(self):
        source = self.remote / "codex-tasks/devtools/gate_speed.py"
        original = source.read_bytes()
        prior_generation = code_generation.materialize(
            self.local, {"baloot-autopilot3/sup/prior-generation.py": b'VALUE = "old bundle"\n'}, "a" * 40
        )
        pointer = self.local / "codex-tasks/.ap3-current.json"
        prior_pointer = pointer.read_bytes()
        before = {p.relative_to(self.local).as_posix(): p.read_bytes() for p in self.local.rglob("*") if p.is_file()}
        mutations = (
            ("client_or_docs_only", original.replace(b"client_or_docs_only", b"client_docs_only")),
            (
                "area_skip",
                original.replace(
                    b"def area_skip(specs: list, changed: list, selection_error)", b"def area_skip(specs, changed)"
                ),
            ),
            (
                "preexisting_on_main",
                original.replace(
                    b"def preexisting_on_main(baseline: dict, spec, exit_code, base_sha=None, failures=None)",
                    b"def preexisting_on_main(baseline, spec, exit_code)",
                ),
            ),
        )
        for api, changed in mutations:
            with self.subTest(api=api):
                source.write_bytes(changed)
                packed = self.pack()
                self.reject(packed, ("tooling API contract failed: gate_speed." + api).encode())
                source.write_bytes(original)
                self.assertEqual(self.pack().returncode, 0)
                self.rewrite_archive(replace=("codex-tasks/devtools/gate_speed.py", changed))
                rejected = self.install()
                self.reject(rejected, "tooling API contract failed: gate_speed." + api)
                self.assertEqual(
                    before,
                    {
                        p.relative_to(self.local).as_posix(): p.read_bytes()
                        for p in self.local.rglob("*")
                        if p.is_file() and p.name != ".ap3-install.lock"
                    },
                )
                self.assertEqual(pointer.read_bytes(), prior_pointer)
                self.assertEqual(code_generation.pinned(self.local), prior_generation)

if __name__ == "__main__":
    unittest.main()
