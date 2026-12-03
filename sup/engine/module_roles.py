"""Resolve declared repository roles and refuse paths without a declaration.

New files under a declared directory inherit its role. New directories and
top-level files require an explicit row in modules.json.
"""

import json


ROLES = ("engine", "project", "vendor", "frozen")


class RoleError(ValueError):
    """Raised when role data or a requested path violates the inventory."""


def _loads(text, message):
    try:
        return json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise RoleError(message) from exc


def _safe_path(path):
    return (
        isinstance(path, str)
        and bool(path)
        and not path.startswith("/")
        and "//" not in path
        and all(part not in ("", ".", "..") for part in path.rstrip("/").split("/"))
    )


def load_roles(text):
    """Load and validate the versioned module role document."""
    document = _loads(text, "malformed module roles")
    if not isinstance(document, dict) or set(document) != {
        "version", "frozen_inventory", "rules"
    }:
        raise RoleError("malformed module roles")
    if type(document["version"]) is not int or document["version"] != 1:
        raise RoleError("malformed module roles")
    if document["frozen_inventory"] != (
        "sup/tests/runtime-entry-inventory.json"
    ) or not isinstance(document["rules"], list):
        raise RoleError("malformed module roles")
    rules = {}
    for row in document["rules"]:
        if not isinstance(row, dict) or set(row) != {"path", "role"}:
            raise RoleError("malformed module role rule")
        path = row["path"]
        role = row["role"]
        if not _safe_path(path):
            raise RoleError(f"unsafe rule path: {path}")
        if role not in ROLES:
            raise RoleError(f"unknown role: {role}")
        if path in rules:
            raise RoleError(f"duplicate rule path: {path}")
        rules[path] = role
    return {"frozen_inventory": document["frozen_inventory"], "rules": rules}


def frozen_paths(text):
    """Return paths explicitly frozen by the runtime entry inventory."""
    inventory = _loads(text, "malformed frozen inventory")
    if not isinstance(inventory, list):
        raise RoleError("malformed frozen inventory")
    paths = set()
    for row in inventory:
        if not isinstance(row, dict) or not _safe_path(row.get("path")):
            raise RoleError("malformed frozen inventory")
        paths.add(row["path"])
    return paths


def classify(path, rules, frozen):
    """Return the role for path using frozen, exact, then longest-prefix rules."""
    if path in frozen:
        return "frozen"
    if path in rules:
        return rules[path]
    prefixes = [key for key in rules if key.endswith("/") and path.startswith(key)]
    if prefixes:
        return rules[max(prefixes, key=len)]
    raise RoleError(f"unclassified path: {path}")
