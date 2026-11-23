"""Bundle closure and pre-activation refusal coverage for cmdlink tooling."""

import ast, hashlib, importlib, io, json, os, shlex
from pathlib import Path
from unittest.mock import patch
import subprocess, sys, tarfile, tempfile, unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import code_generation
from sup.landing_parts.assembly import TOOLING_CLOSURE, check_companion_bundle
from sup.tests import test_audit8_b4_sync
from sup.cmdlink.source import read_cmdlink

EXPECTED_CLOSURE = tuple(
    "codex-tasks/" + name
    for name in (
        "devtools/common.py devtools/flutter_machine.py devtools/gate.py "
        "devtools/gate_dart_inputs.py devtools/gate_dart_refs.dart devtools/gate_failures.py "
        "devtools/gate_flutter_outputs.py devtools/gate_import_refs.cjs devtools/gate_run_manifest.py "
        "devtools/gate_slots.py devtools/gate_slot_run.py devtools/gate_speed.py "
        "devtools/gate_test_inputs.py devtools/gate_workflow_inputs.py devtools/gate_workflow_refs.cjs "
        "devtools/mainsync.py devtools/overlap-claim-paths.json devtools/overlap-released-paths.json "
        "devtools/overlap-retired-claims.json devtools/overlap-stacks.json "
        "devtools/overlap_claim_paths.py devtools/overlap_retirements.py devtools/overlapcheck.py "
        "devtools/post_packet.py devtools/resource_lifetime.py devtools/workflow_classification.py "
        "devtools/workflow_composites.py devtools/wt.py conductor/common.py conductor/tracker.py"
    ).split()
)


class DependencyClosureFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.script = test_audit8_b4_sync.SyncTests().fixture(self.base)
        self.remote = self.base / "remote"
        self.local = self.base / "local"
        self.code = (
            read_cmdlink(test_audit8_b4_sync.SOURCE).split("AP3_SYNC_PY=$(cat <<'PY'\n", 1)[1].split("\nPY\n)", 1)[0]
        )
        self.archive = self.base / "bundle.tar"

    def python(self, *args, **kwargs):
        return subprocess.run([sys.executable, "-B", *args], capture_output=True, text=True, timeout=90, **kwargs)

    def reject(self, result, message):
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(message, result.stderr)

    def pack(self, dispatched=False, launcher=None):
        with self.archive.open("wb") as out:
            env = test_audit8_b4_sync.SyncTests().trusted_env(self.base)
            args = [sys.executable, "-B", "-c", self.code, "pack", str(self.remote)]
            if dispatched:
                if launcher is None:
                    env.pop("AP3_TRUSTED_LAUNCHER", None)
                else:
                    env["AP3_TRUSTED_LAUNCHER"] = str(launcher)
                args = [sys.executable, "-B", str(self.remote / "baloot-autopilot3/sup/sync_dispatch.py"),
                        shlex.join(["python3", "-c", self.code, "pack", str(self.remote)])]
            return subprocess.run(
                args,
                stdout=out,
                stderr=subprocess.PIPE,
                timeout=90,
                env=env,
            )

    def install(self):
        return self.python(
            "-c",
            self.code,
            "install",
            str(self.local),
            str(self.archive),
            env=test_audit8_b4_sync.SyncTests().trusted_env(self.base),
        )

    def preflight(self, **options):
        home = Path(os.environ.get("PILOT_TEST_HOST_HOME", Path.home())).resolve()
        inputs = dict(
            PILOT_CODEX_INSTALL=os.environ.get(
                "PILOT_CODEX_INSTALL", str(home / ".npm-global/lib/node_modules/@openai/codex")
            ),
            PILOT_TEST_HOST_HOME=str(home),
            PILOT_TEST_HOST_CONFIG=os.environ.get("PILOT_TEST_HOST_CONFIG", str(home / ".config")),
        )
        return check_companion_bundle(
            self.remote,
            isolation_inputs=inputs,
            trusted_launcher=test_audit8_b4_sync.SOURCE.parent / "test-isolated.sh",
            **options
        )

    def edit_archive(self, change):
        with tarfile.open(self.archive) as source:
            data = {item.name: source.extractfile(item).read() for item in source if item.isfile()}
        manifest = json.loads(data["manifest.json"])
        change(data, manifest)
        data["manifest.json"] = json.dumps(manifest, sort_keys=True).encode()
        with tarfile.open(self.archive, "w") as output:
            for name, content in data.items():
                info = tarfile.TarInfo(name)
                info.size = len(content)
                output.addfile(info, io.BytesIO(content))

    def rewrite_archive(self, *, remove=None, replace=None):
        def change(data, manifest):
            if remove:
                manifest.pop(remove)
                data.pop(remove)
            if replace:
                name, content = replace
                data[name] = content
                manifest[name]["sha256"] = hashlib.sha256(content).hexdigest()

        self.edit_archive(change)

    def set_archive_type(self, name, kind):
        self.edit_archive(lambda _data, manifest: manifest[name].update(type=kind))

    def rewrite_manifest(self, mutate):
        self.edit_archive(lambda _data, manifest: mutate(manifest))

    def interpreter_wrapper(self, name, preflight):
        wrapper = self.remote / "baloot-autopilot3/sup" / name
        wrapper.parent.mkdir(parents=True, exist_ok=True)
        wrapper.write_text(
            "#!"
            + sys.executable
            + "\nimport sys\nargs=sys.argv[1:]\n"
            + 'if args[:2] == ["-B", "-c"]:\n'
            + preflight
            + ' code, *tail=args[2:]\n sys.argv=["-c", *tail]\n'
            + ' exec(compile(code, "<candidate-preflight>", "exec"), {"__name__":"__main__"})\n'
        )
        wrapper.chmod(0o755)
        return wrapper
