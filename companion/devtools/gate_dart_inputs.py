"""Fail-closed affected Dart lane, independent of the Node/Vitest selectors."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from pathlib import Path

from flutter_machine import parse_flutter_machine_output
from wt import ToolError, read_flutter_pin


def pinned_flutter(repo: Path) -> tuple[Path, dict[str, str]]:
    version, _ = read_flutter_pin(repo)
    override = os.environ.get("FLUTTER_ROOT")
    candidates = ([Path(override).expanduser()] if override else [
        Path.home() / "sdk" / f"flutter-{version}",
        Path.home() / "development" / "flutter",
        Path.home() / "sdk" / "flutter",
    ])
    sdk = next((path.resolve() for path in candidates if (path / "bin/flutter").is_file()), None)
    if sdk is None:
        raise ValueError(f"pinned Flutter {version} SDK missing; checked {candidates}")
    env = {"FLUTTER_ROOT": str(sdk), "PATH": str(sdk / "bin") + os.pathsep + os.environ.get("PATH", "")}
    result = subprocess.run([str(sdk / "bin/flutter"), "--version", "--machine"],
                            cwd=repo, env=os.environ | env, text=True, capture_output=True, check=False)
    if result.returncode:
        raise ValueError(f"Flutter SDK version command exit {result.returncode}: {result.stdout}{result.stderr}")
    machine = parse_flutter_machine_output(result.stdout + result.stderr)
    if machine["frameworkVersion"] != version:
        raise ValueError(f"Flutter SDK version {machine['frameworkVersion']} differs from repository pin {version}")
    dart_version = (sdk / "bin/cache/dart-sdk/version").read_text(encoding="utf-8").strip()
    if dart_version != machine["dartSdkVersion"]:
        raise ValueError(f"Dart SDK version {dart_version} differs from Flutter's {machine['dartSdkVersion']}")
    return sdk, env


def dart_test_specs(repo: Path, changed: list[str]) -> list[dict]:
    """Select changed tests plus mirrors and AST-confirmed importing tests.

    Each changed lib file must have coverage. Missing tools, unsupported paths,
    deleted inputs, invalid syntax and empty selection all remain required errors.
    """
    names = sorted({name for name in changed if Path(name).suffix == ".dart"})
    if not names:
        return []
    try:
        return select_dart_specs(repo, names)
    except (OSError, ValueError, RuntimeError, ToolError, subprocess.SubprocessError) as exc:
        detail = f"Dart affected lane: {exc}"
        return [{"label": "affected Dart tests", "display": f"REQUIRED LANE UNAVAILABLE: {detail}",
                 "unavailable": detail}]


def select_dart_specs(repo: Path, names: list[str]) -> list[dict]:
    mobile = (repo / "apps/mobile").resolve()
    lib, tests = mobile / "lib", mobile / "test"
    sources: set[Path] = set()
    selected: set[Path] = set()
    changed_paths: set[Path] = set()
    for name in names:
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"unsupported Dart path: {name}")
        path = (repo / relative).resolve()
        if not path.is_relative_to(mobile):
            raise ValueError(f"Dart path outside apps/mobile: {name}")
        if not path.is_file():
            raise ValueError(f"changed Dart file missing: {name}")
        changed_paths.add(path)
        if path.is_relative_to(lib):
            sources.add(path)
        elif path.is_relative_to(tests) and path.name.endswith("_test.dart"):
            selected.add(path)
        else:
            raise ValueError(f"unsupported Dart input (expected lib or *_test.dart): {name}")

    sdk, env = pinned_flutter(repo)
    package_config = mobile / ".dart_tool/package_config.json"
    if not package_config.is_file():
        raise ValueError(f"mobile dependencies unresolved: missing {package_config}")
    sdk_packages = sdk / "packages/flutter_tools/.dart_tool/package_config.json"
    if not sdk_packages.is_file():
        raise ValueError(f"SDK analyzer package configuration missing: {sdk_packages}")
    candidates = sorted(tests.rglob("*_test.dart")) if sources else sorted(selected)
    for test in candidates:
        if not test.resolve().is_relative_to(tests):
            raise ValueError(f"Dart test outside mobile test directory: {test}")
    request = {"mobile": str(mobile), "tests": [str(test) for test in candidates]}
    helper = Path(__file__).with_name("gate_dart_refs.dart")
    result = subprocess.run([str(sdk / "bin/cache/dart-sdk/bin/dart"), f"--packages={sdk_packages}", str(helper)],
                            input=json.dumps(request), env=os.environ | env,
                            text=True, capture_output=True, check=False)
    if result.returncode:
        raise ValueError(f"Dart import/SDK validation exit {result.returncode}: {result.stdout}{result.stderr}")
    imports = json.loads(result.stdout)
    for source in sorted(sources):
        mirror = (tests / source.relative_to(lib)).with_name(source.stem + "_test.dart")
        matching = {test.resolve() for test in candidates if test == mirror or
                    source in {Path(path).resolve() for path in imports[str(test)]}}
        if not matching:
            raise ValueError(f"no affected Dart tests for {source.relative_to(mobile)}; refusing to pass without tests")
        selected.update(matching)
    if not selected:
        raise ValueError("no affected Dart tests were selected; refusing to pass without tests")

    specs = []
    for label, command, paths in [("analyze", "analyze", changed_paths), ("tests", "test", selected)]:
        argv = [str(sdk / "bin/flutter"), command, "--no-pub",
                *[path.relative_to(mobile).as_posix() for path in sorted(paths)]]
        specs.append({"label": f"affected Dart {label}", "display": shlex.join(argv),
                      "argv": argv, "cwd": mobile, "env": env})
    return specs
