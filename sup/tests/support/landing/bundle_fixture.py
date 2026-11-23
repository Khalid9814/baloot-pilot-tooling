"""Populate a synthetic candidate with its declared companion bundle."""


def populate_bundle_fixture(root, source, members, copy2):
    for member in members:
        relative = member.removeprefix('codex-tasks/')
        target = root / member
        target.parent.mkdir(parents=True, exist_ok=True)
        copy2(source / relative, target)


def populate_landing_bundle(root, sup, source, members, copy2):
    assembly = root / 'baloot-autopilot3/sup/landing_parts/assembly.py'
    assembly.parent.mkdir(parents=True, exist_ok=True)
    copy2(sup / 'landing_parts/assembly.py', assembly)
    populate_bundle_fixture(root, source, members, copy2)


def populate_complete_landing_bundle(root, sup, source, required, members, copy2):
    for name in required:
        path = root / 'codex-tasks/devtools' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('')
    populate_landing_bundle(root, sup, source, members, copy2)
