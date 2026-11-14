#!/usr/bin/env python3
"""Read Flutter's machine-version JSON even when startup text surrounds it."""

import json
import sys
from typing import Any


def parse_flutter_machine_output(output: str) -> dict[str, Any]:
    """Return the first Flutter version object embedded in command output."""
    decoder = json.JSONDecoder()
    start = 0
    while (start := output.find("{", start)) != -1:
        try:
            value, _ = decoder.raw_decode(output, start)
        except json.JSONDecodeError:
            start += 1
            continue
        if (
            isinstance(value, dict)
            and isinstance(value.get("frameworkVersion"), str)
            and isinstance(value.get("dartSdkVersion"), str)
        ):
            return value
        start += 1
    raise ValueError("Flutter --version --machine output contained no version JSON object")


def main() -> int:
    try:
        version = parse_flutter_machine_output(sys.stdin.read())
    except ValueError as error:
        print(f"flutter_machine.py: {error}", file=sys.stderr)
        return 1
    print(version["frameworkVersion"])
    print(version["dartSdkVersion"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
