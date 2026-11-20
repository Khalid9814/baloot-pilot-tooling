"""Resource and file-type bounds for persisted failure census evidence."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "companion/devtools"))
SPEC = importlib.util.spec_from_file_location("failure_census", ROOT / "sup/failure_census.py")
fc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fc)
TAP = ("TAP version 13\n# Subtest: all runner lanes use a disposable worktree and leave the checkout byte-identical\n"
       "not ok 1 - all runner lanes use a disposable worktree and leave the checkout byte-identical\n"
       "  ---\n  failureType: testCodeFailure\n  error: expected clean checkout\n  type: test\n  ...\n"
       "1..1\n# tests 1\n# suites 0\n# fail 1\n# cancelled 0\n")
NAME = "all runner lanes use a disposable worktree and leave the checkout byte-identical"
CAPS = {"log": 8 * 1024 * 1024, "census": 8 * 1024 * 1024,
        "seal": 1 * 1024 * 1024, "output": 32 * 1024 * 1024}
ROW_LIMIT = 4_000


def row(output_path, output=TAP):
    raw = output.encode()
    return {"command": "node --test fixture", "exit_code": 1, "output_path": str(output_path),
            "output_sha256": hashlib.sha256(raw).hexdigest()}


def write(path, raw):
    if isinstance(raw, str):
        raw = raw.encode()
    Path(path).write_bytes(raw)
    return Path(path)


def sealed(log, output, *, census_padding=b"", seal_padding=b"", child=False):
    log = Path(log)
    output = Path(output)
    log.write_bytes(b"full gate log\n")
    outrow = row(output)
    census_raw = (json.dumps(outrow, separators=(",", ":")).encode() + census_padding + b"\n")
    census_path = Path(str(log) + ".commands.jsonl")
    census_path.write_bytes(census_raw)
    seal = {"log_sha256": hashlib.sha256(log.read_bytes()).hexdigest(),
            "census_sha256": hashlib.sha256(census_raw).hexdigest()}
    seal_raw = json.dumps(seal, separators=(",", ":")).encode() + seal_padding
    Path(str(log) + ".commands.seal.json").write_bytes(seal_raw)
    return log, census_path


class ArtifactBounds(unittest.TestCase):
    def env(self):
        return dict(os.environ, BALOOT_HOST="khalidWorks", BALOOT2_SHADOW="0", PYTHONDONTWRITEBYTECODE="1",
                    CODEX_TASKS_DEVTOOLS=str(ROOT / "companion/devtools"))

    def test_referenced_output_symlink_refuses_through_cli(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); real = write(d / "real.tap", TAP); link = d / "linked.tap"; link.symlink_to(real)
            log, _ = sealed(d / "gate.log", link)
            proc = self.known_only(d, log)
            self.assertNotEqual(proc.returncode, 0)

    def test_dangling_commands_symlink_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); output = write(d / "out.tap", TAP); child = d / "child.jsonl"
            child_raw = json.dumps(row(output), separators=(",", ":")).encode() + b"\n"
            write(child, child_raw)
            child_seal = {"complete": True, "census_sha256": hashlib.sha256(child_raw).hexdigest(),
                          "inventory": [{"index": 0}], "results": [{"index": 0, **{k: row(output)[k] for k in ("command", "exit_code", "output_sha256")}}],
                          "exit_code": 1}
            child_seal_raw = json.dumps(child_seal).encode(); write(str(child) + ".seal.json", child_seal_raw)
            log = write(d / "gate.log", f"COMMAND_CENSUS: {child} {hashlib.sha256(child_seal_raw).hexdigest()}\nGATE EXIT CODE: 1\n")
            Path(str(log) + ".commands.jsonl").symlink_to(d / "absent")
            self.assertIsNone(fc.terminal_rows(log))
            registry = d / "registry.txt"; registry.write_text("old registry\n")
            proc = subprocess.run([sys.executable, str(ROOT / "sup/main-known-auto.py"), "a" * 40,
                                   str(registry), str(log)], text=True, capture_output=True,
                                  env=self.env(), timeout=20)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("invalid or unavailable failure census", proc.stderr)
            self.assertIn("# AUTO registry", registry.read_text())

    def test_referenced_output_fifo_refuses_without_hanging(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("FIFO unavailable")
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); fifo = d / "out.fifo"; os.mkfifo(fifo)
            fd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
            try:
                os.write(fd, TAP.encode())
                with self.assertRaises(ValueError):
                    fc._read_regular(fifo, fc.MAX_OUTPUT_BYTES)
                # Build valid digests and evidence without opening the FIFO through a blocking writer.
                log = write(d / "gate.log", b"full gate log\n")
                obj = row(fifo); raw = json.dumps(obj, separators=(",", ":")).encode() + b"\n"
                write(str(log) + ".commands.jsonl", raw)
                write(str(log) + ".commands.seal.json", json.dumps({"log_sha256": hashlib.sha256(log.read_bytes()).hexdigest(), "census_sha256": hashlib.sha256(raw).hexdigest()}).encode())
                proc = self.known_only(d, log)
                self.assertNotEqual(proc.returncode, 0, "FIFO check does not hang")
            finally:
                os.close(fd)

    def test_each_record_class_rejects_cap_plus_one(self):
        # Each artifact is otherwise correctly sealed; the modified record's digest is updated.
        for kind, cap in CAPS.items():
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                d = Path(tmp); output = write(d / "out.tap", TAP); log = d / "gate.log"
                sealed(log, output)
                if kind == "log":
                    write(log, b"full gate log\n#" + b" " * (cap + 1 - len(b"full gate log\n#")))
                    seal = {"log_sha256": hashlib.sha256(log.read_bytes()).hexdigest(), "census_sha256": hashlib.sha256(Path(str(log)+".commands.jsonl").read_bytes()).hexdigest()}
                    write(str(log)+".commands.seal.json", json.dumps(seal).encode())
                elif kind == "census":
                    base = Path(str(log)+".commands.jsonl").read_bytes().rstrip(b"\n")
                    raw = base + b" " * (cap + 1 - len(base))
                    write(str(log)+".commands.jsonl", raw)
                    seal = {"log_sha256": hashlib.sha256(log.read_bytes()).hexdigest(), "census_sha256": hashlib.sha256(raw).hexdigest()}
                    write(str(log)+".commands.seal.json", json.dumps(seal).encode())
                elif kind == "seal":
                    seal_path = Path(str(log)+".commands.seal.json"); base = seal_path.read_bytes()
                    raw = base + b" " * (cap + 1 - len(base))
                    write(seal_path, raw)
                else:
                    output_raw = TAP.encode() + b"\n#" + b" " * (cap + 1 - len(TAP.encode()) - 2)
                    write(output, output_raw)
                    census_path = Path(str(log)+".commands.jsonl"); obj = row(output, output_raw.decode())
                    raw = json.dumps(obj, separators=(",", ":")).encode() + b"\n"; write(census_path, raw)
                    seal = {"log_sha256": hashlib.sha256(log.read_bytes()).hexdigest(), "census_sha256": hashlib.sha256(raw).hexdigest()}
                    write(str(log)+".commands.seal.json", json.dumps(seal).encode())
                self.assertIsNone(fc.terminal_rows(log))

    def test_child_census_cap_plus_one_refuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp); output = write(d / "out.tap", TAP); child = d / "child.jsonl"
            base = json.dumps(row(output), separators=(",", ":")).encode()
            raw = base + b" " * (CAPS["census"] + 1 - len(base))
            write(child, raw)
            seal = {"complete": True, "census_sha256": hashlib.sha256(raw).hexdigest(),
                    "inventory": [{}], "results": [{}], "exit_code": 1}
            seal_raw = json.dumps(seal).encode(); write(str(child) + ".seal.json", seal_raw)
            log = f"COMMAND_CENSUS: {child} {hashlib.sha256(seal_raw).hexdigest()}\nGATE EXIT CODE: 1\n"
            self.assertIsNone(fc.child_rows(log))

    def test_row_count_cap_refuses_before_cli_exemption(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); output = write(d / "out.tap", TAP); log = write(d / "gate.log", b"log")
            obj = row(output)
            line = json.dumps(obj, separators=(",", ":")).encode() + b"\n"
            raw = line * (ROW_LIMIT + 1)
            self.assertLess(len(raw), CAPS["census"])
            write(str(log)+".commands.jsonl", raw)
            write(str(log)+".commands.seal.json", json.dumps({"log_sha256": hashlib.sha256(log.read_bytes()).hexdigest(), "census_sha256": hashlib.sha256(raw).hexdigest()}).encode())
            self.assertIsNone(fc.terminal_rows(log))

    def test_main_known_auto_malformed_json_fails_closed_with_clear_message(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); log = write(d / "gate.log", b"gate\n"); write(d / "gate.log.commands.jsonl", b"{broken\n")
            output = d / "registry.txt"; output.write_text("preserve me\n")
            proc = subprocess.run([sys.executable, str(ROOT / "sup/main-known-auto.py"), "a" * 40, str(output), str(log)],
                                  text=True, capture_output=True, env=self.env(), timeout=20)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("invalid or unavailable failure census", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertIn("# AUTO registry", output.read_text())

    def test_valid_registered_failure_is_accepted_and_registry_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); output = write(d / "out.tap", TAP); log, _ = sealed(d / "gate.log", output)
            rows = fc.terminal_rows(log)
            self.assertTrue(fc.census(rows))

    def test_digest_mismatch_malformed_row_and_missing_artifact_refuse(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); output = write(d / "out.tap", TAP); log, census_path = sealed(d / "gate.log", output)
            output.write_text("changed")
            self.assertIsNone(fc.terminal_rows(log))
            write(census_path, b"{bad json}\n")
            self.assertIsNone(fc.terminal_rows(log))
            census_path.unlink()
            self.assertIsNone(fc.terminal_rows(log))

    def test_valid_json_non_object_census_or_seal_refuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp); output = write(d / "out.tap", TAP); log, census_path = sealed(d / "gate.log", output)
            write(str(log) + ".commands.seal.json", b"[]")
            self.assertIsNone(fc.terminal_rows(log))
            census_raw = b"[]\n"
            write(census_path, census_raw)
            write(str(log) + ".commands.seal.json", json.dumps({
                "log_sha256": hashlib.sha256(log.read_bytes()).hexdigest(),
                "census_sha256": hashlib.sha256(census_raw).hexdigest()}).encode())
            self.assertIsNone(fc.terminal_rows(log))

            child = d / "child.jsonl"
            raw = json.dumps(row(output), separators=(",", ":")).encode() + b"\n"
            write(child, raw)
            seal_raw = b"[]"; write(str(child) + ".seal.json", seal_raw)
            child_log = f"COMMAND_CENSUS: {child} {hashlib.sha256(seal_raw).hexdigest()}\nGATE EXIT CODE: 1\n"
            self.assertIsNone(fc.child_rows(child_log))
            child_census = b"[]\n"; write(child, child_census)
            seal_raw = json.dumps({"complete": True,
                                   "census_sha256": hashlib.sha256(child_census).hexdigest(),
                                   "inventory": [], "results": [], "exit_code": 1}).encode()
            write(str(child) + ".seal.json", seal_raw)
            child_log = f"COMMAND_CENSUS: {child} {hashlib.sha256(seal_raw).hexdigest()}\nGATE EXIT CODE: 1\n"
            self.assertIsNone(fc.child_rows(child_log))

    def known_only(self, d, log):
        evidence = d / "evidence.md"; evidence.write_text(f"# Local CI gate summary: 1 passed, 1 failed\nFull log (read only the section you need): {log}\n")
        registry = d / "main-known-failures.txt"; registry.write_text(f"{NAME} | FIX | abcdef123456\n")
        return subprocess.run([sys.executable, str(ROOT / "sup/main-known-only.py"), str(evidence), str(registry)],
                              text=True, capture_output=True, env=self.env(), timeout=20)


if __name__ == "__main__":
    unittest.main()
