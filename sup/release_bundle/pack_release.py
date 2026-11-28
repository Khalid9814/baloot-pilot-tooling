"""Build a bounded release archive from one retained source capture."""

import argparse
# LIBRARY_ADMISSION: release archive framing | tarfile | tarfile.open, TarInfo |
# Python 3.12 tarfile documentation checked 2026-11-28 | sup/release_bundle/pack_release.py
# LIBRARY_ADMISSION: archive member buffer | io | io.BytesIO |
# Python 3.12 io documentation checked 2026-11-28 | sup/release_bundle/pack_release.py
# LIBRARY_ADMISSION: exact CLI grammar | argparse | ArgumentParser, overridden error(),
# add_subparsers(required=True), add_argument, parse_args |
# Python 3.12 argparse documentation checked 2026-11-28 | sup/release_bundle/pack_release.py
# LIBRARY_ADMISSION: authority JSON serialization | json | json.dumps |
# Python 3.12 json documentation checked 2026-11-28 | sup/release_bundle/pack_release.py
# LIBRARY_ADMISSION: source capture | repo:sup/code_generation.py#capture_source_payload |
# capture_source_payload | main cde1e50d, sup/code_generation.py:267-335, checked 2026-11-28 |
# sup/release_bundle/pack_release.py
# LIBRARY_ADMISSION: captured identity and wire entries | repo:sup/code_generation.py#SourcePayload |
# identity, wire_entries | main cde1e50d, sup/code_generation.py:251-264, checked 2026-11-28 |
# sup/release_bundle/pack_release.py, sup/sync_result.py
# LIBRARY_ADMISSION: lesson snapshot lock | repo:sup/lesson_index.py#archive_snapshot |
# archive_snapshot | main cde1e50d, sup/lesson_index.py:338-353, checked 2026-11-28 |
# sup/release_bundle/pack_release.py
# LIBRARY_ADMISSION: exact token validation | re | re.fullmatch |
# Python 3.12 re documentation checked 2026-11-28 | sup/release_bundle/pack_release.py, sup/sync_dispatch.py
# LIBRARY_ADMISSION: release path handling | pathlib | pathlib.Path |
# Python 3.12 pathlib documentation checked 2026-11-28 | sup/release_bundle/pack_release.py
# LIBRARY_ADMISSION: binary archive output and import path | sys | sys.stdout.buffer, sys.path |
# Python 3.12 sys documentation checked 2026-11-28 | sup/release_bundle/pack_release.py
import io
import json
import os
from pathlib import Path
import re
import sys
import tarfile
import hashlib

MAX_RELEASE_BYTES = 512 * 1024 * 1024
MAX_RELEASE_MEMBER_BYTES = 256 * 1024 * 1024
REQUIRED = (
    'baloot-autopilot3/prep.sh',
    'codex-tasks/devtools/gate.py',
    'codex-tasks/devtools/gate_dart_refs.dart',
    'codex-tasks/heavy.sh',
    'baloot-autopilot3/rules/standing-lessons.md',
    'baloot-autopilot3/rules/standing-lessons.index.json',
    'baloot-autopilot3/rules/lessons-core.json',
    'baloot-autopilot3/rules/lessons-routing.json',
)


def parser():
    class Arguments(argparse.ArgumentParser):
        def error(self, message):
            raise ValueError('invalid pack-release arguments')

    result = Arguments(add_help=False)
    commands = result.add_subparsers(required=True, parser_class=Arguments)
    command = commands.add_parser('pack-release', add_help=False)
    command.add_argument('root')
    command.add_argument('pr', type=_argument_token(r'[1-9][0-9]*'))
    command.add_argument('revision', type=_argument_token(r'[0-9a-f]{64}'))
    command.add_argument('generation', type=_argument_token(r'[0-9a-f]{64}'))
    return result


def _argument_token(pattern):
    def validate(value):
        if not re.fullmatch(pattern, value):
            raise argparse.ArgumentTypeError('invalid token')
        return value

    return validate


def _validate_tokens(args):
    if (not re.fullmatch(r'[1-9][0-9]*', args.pr) or
            not re.fullmatch(r'[0-9a-f]{64}', args.revision) or
            not re.fullmatch(r'[0-9a-f]{64}', args.generation)):
        raise ValueError('invalid pack-release arguments')


def _capture(root):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from code_generation import capture_source_payload

    pilot = root / 'baloot-autopilot3'
    landed = pilot.is_symlink() or bool(os.environ.get('AP3_LANDED_GENERATION'))
    if landed:
        try:
            return capture_source_payload(root)
        except FileNotFoundError as error:
            raise ValueError('captured code payload unavailable') from error
        except ValueError as error:
            raise ValueError('captured code payload unavailable') from error

    from lesson_index import FILES, archive_snapshot, unique_object, validate_generation

    from lessons.recovery import JournalRefusal, recover_pending

    try:
        recover_pending(pilot / 'rules', root / 'codex-tasks/sknana-cmd')
    except JournalRefusal:
        pending = pilot / 'rules/.standing-lessons.pending'
        if not (pending.is_symlink() and not pending.exists()):
            raise

    try:
        with archive_snapshot(pilot / 'rules'):
            try:
                payload = capture_source_payload(root)
            except FileNotFoundError as error:
                raise ValueError('captured code payload unavailable') from error
            except ValueError as error:
                raise ValueError('captured code payload unavailable') from error
            contents = payload.contents
            lesson_names = ['baloot-autopilot3/rules/' + name for name in
                            ('standing-lessons.md', *FILES)]
            if any(name not in contents or payload.types[name] != 'file'
                   for name in lesson_names):
                raise ValueError('incomplete manifest: missing regular lesson member')
            text, *metadata = [contents[name].decode('utf-8') for name in lesson_names]
            validate_generation(
                text,
                *(json.loads(raw, object_pairs_hook=unique_object) for raw in metadata),
            )
            if not all(name in contents for name in REQUIRED):
                raise ValueError('incomplete manifest: missing required runtime member')
            return payload
    except FileNotFoundError as error:
        raise ValueError('captured code payload unavailable') from error
    except ValueError as error:
        if str(error) == 'captured code payload unavailable':
            raise
        if 'source inventory root unavailable' in str(error):
            raise ValueError('captured code payload unavailable') from error
        raise


def _inner_archive(payload):
    entries = payload.wire_entries()
    for row in entries.values():
        row['source_commit'] = payload.commit
    if not all(name in entries for name in REQUIRED):
        raise ValueError('incomplete manifest: missing required runtime member')
    manifest = json.dumps(entries, sort_keys=True).encode()
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w') as archive:
        members = [('manifest.json', manifest), *payload.contents.items()]
        for name, raw in members:
            item = tarfile.TarInfo(name)
            item.size = len(raw)
            archive.addfile(item, io.BytesIO(raw))
    return output.getvalue()


def build(root, pr, revision, generation):
    args = argparse.Namespace(pr=pr, revision=revision, generation=generation)
    _validate_tokens(args)
    root = Path(root)
    payload = _capture(root)
    captured = payload.identity()
    if captured != generation:
        raise ValueError(
            'captured code generation mismatch: requested=' + generation +
            ' captured=' + captured
        )
    code_archive = _inner_archive(payload)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from sync_result import export_exact

    state = root / 'baloot-autopilot3/baloot-state'
    authority = export_exact(
        state, pr, revision, generation, captured_payload=payload
    )
    authority_bytes = json.dumps(authority, sort_keys=True).encode()
    if max(len(code_archive), len(authority_bytes)) > MAX_RELEASE_MEMBER_BYTES:
        raise ValueError('release archive exceeds size limit')
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w') as archive:
        for name, raw in (('code.tar', code_archive), ('authority.json', authority_bytes)):
            item = tarfile.TarInfo(name)
            item.size = len(raw)
            archive.addfile(item, io.BytesIO(raw))
    result = output.getvalue()
    if len(result) > MAX_RELEASE_BYTES:
        raise ValueError('release archive exceeds size limit')
    return result


def main(argv=None):
    args = parser().parse_args(argv)
    _validate_tokens(args)
    data = build(args.root, args.pr, args.revision, args.generation)
    sys.stdout.buffer.write(data)


if __name__ == '__main__':
    main()
