"""Unsealed support for complete synthetic landing companion bundles."""


def populate_bundle_fixture(root, source, members, copy2):
    for member in members:
        relative = member.removeprefix('codex-tasks/')
        target = root / member
        target.parent.mkdir(parents=True, exist_ok=True)
        copy2(source / relative, target)
