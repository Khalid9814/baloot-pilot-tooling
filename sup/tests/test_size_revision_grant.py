"""A candidate cmdlink successor needs a matching grant in the trusted tree."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from sup.checks import size_guard
from sup.checks import size_inventory
from sup.checks.size_inventory import (
    _candidate_revisions,
    _successor_allowed,
    _trusted_grant,
    check_tools,
)


def assert_message(test, expected, callback, *args, **kwargs):
    with test.assertRaises(ValueError) as raised:
        callback(*args, **kwargs)
    test.assertEqual(str(raised.exception), expected)


class SizeRevisionGrant(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'candidate'
        self.tools = Path(self.temp.name) / 'tools'
        worker = self.root / 'sup/cmdlink-worker.sh'
        worker.parent.mkdir(parents=True)
        worker.write_bytes(b'worker')
        target = self.tools / 'sknana-tools/cmdlink.sh'
        target.parent.mkdir(parents=True)
        self.original = b'historical cmdlink\n'
        self.output = b'revised cmdlink\n'
        self.repository = Path(self.temp.name) / 'trusted'
        self.repository.mkdir()
        self.ident = 'successor-1'
        self.row = dict(
            id=self.ident, target='sknana-tools/cmdlink.sh',
            from_sha256=self.digest(self.original), to_sha256=self.digest(self.output),
            reason='Reviewed worker output change', parent_row=None,
        )
        self.candidate_rows = {'version': 1, 'revisions': [self.row]}
        self.revision_path = self.root / 'sup/checks/size-revisions.json'
        self.revision_path.parent.mkdir(parents=True)
        self.write_candidate(self.candidate_rows)
        self.grant = dict(
            version=1, parent_row=None, from_sha256=self.row['from_sha256'],
            target=self.row['target'], successor_id=self.ident,
            to_sha256=self.row['to_sha256'],
        )
        self.certificate = json.dumps({'parent_blob': 'a' * 40,
                                       'parent_sha256': self.digest(self.original)}).encode()
        self._git('init', '-q')
        revisions = self.repository / 'sup/checks/size-revisions.json'
        revisions.parent.mkdir(parents=True)
        revisions.write_text(json.dumps({'version': 1, 'revisions': []}))
        self._git('add', '-A')
        self._install_grant(self.grant)
        self.base = self._commit()
    @staticmethod
    def digest(raw):
        return hashlib.sha256(raw).hexdigest()
    def write_candidate(self, value):
        if isinstance(value, bytes):
            self.revision_path.write_bytes(value)
        else:
            self.revision_path.write_text(json.dumps(value))
    def _git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repository), *args])
    def _install_grant(self, grant, filename=None):
        path = self.repository / (filename or 'docs/rules/size-chain-grants/' + self.ident + '.json')
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(grant, bytes):
            path.write_bytes(grant)
        else:
            path.write_text(json.dumps(grant))
        self._git('add', '-A')
        return path
    def _commit(self):
        subprocess.run([
            'git', '-C', str(self.repository), '-c', 'user.name=Test',
            '-c', 'user.email=test@example.invalid', 'commit', '--allow-empty',
            '-qm', 'fixture',
        ], check=True)
        return self._git('rev-parse', 'HEAD').decode().strip()
    def inspect(self, output=None):
        target = self.tools / 'sknana-tools/cmdlink.sh'
        target.write_bytes(output or self.output)
        def git(root, *args):
            if args[:2] == ('cat-file', 'blob'):
                return self.original
            if args[0] == 'show' and args[1].endswith(':sup/cmdlink/extraction.json'):
                return self.certificate
            return subprocess.check_output(['git', '-C', str(root), *args])
        with patch('cmdlink.source.read_cmdlink', return_value=(output or self.output).decode()):
            return check_tools(
                self.root,
                self.tools,
                self.repository,
                self.base,
                git,
                size_guard.candidate_bytes,
                {},
                lambda raw: len(raw.splitlines()),
                262144,
                trusted_base=self.base,
            )
    def candidate_result(self, raw):
        self.write_candidate(raw)
        return _candidate_revisions(self.root, size_guard.candidate_bytes)
    def allowed(self, row=None, trusted_rows=None, trusted_head=None):
        candidate_rows = [] if row is False else [row or self.row]
        candidate = {'version': 1, 'revisions': candidate_rows}
        self.write_candidate(candidate)
        return self.check_candidate(trusted_rows, trusted_head)
    def check_candidate(self, trusted_rows=None, trusted_head=None):
        def git(root, *args):
            return self._git(*args)
        return _successor_allowed(
            self.root,
            self.repository,
            self.base,
            git,
            size_guard.candidate_bytes,
            self.output,
            self.digest(self.original),
            trusted_rows or [],
            trusted_head,
        )
    def install_nonempty_trusted_chain(self, successor=None, grant=None):
        middle = b'middle cmdlink\n'
        trusted = dict(
            self.row, id='trusted-1', to_sha256=self.digest(middle),
            reason='Reviewed first revision',
        )
        appended = dict(
            self.row, id='successor-2', from_sha256=trusted['to_sha256'],
            reason='Reviewed second revision', parent_row=trusted['id'],
        )
        if successor is not None:
            appended.update(successor)
        self.ident = appended['id']
        revisions = self.repository / 'sup/checks/size-revisions.json'
        revisions.write_text(json.dumps({'version': 1, 'revisions': [trusted]}))
        grant_data = {'version': 1, **{
            key: appended[key]
            for key in ('parent_row', 'from_sha256', 'target', 'id', 'to_sha256')
        }}
        grant_data['successor_id'] = grant_data.pop('id')
        if grant is not None:
            grant_data.update(grant)
        self._git('add', '-A')
        self._install_grant(grant_data)
        self.base = self._commit()
        self.write_candidate({'version': 1, 'revisions': [trusted, appended]})
        return trusted, appended
    def add_candidate_head_grant(self, trusted_grant):
        self.install_nonempty_trusted_chain(grant=trusted_grant)
        grant_path = self.repository / 'docs/rules/size-chain-grants/successor-2.json'
        if trusted_grant is None:
            grant_path.unlink()
            self._git('add', '-A')
            self.base = self._commit()
        forged = {
            'version': 1,
            'parent_row': 'trusted-1',
            'from_sha256': self.digest(b'middle cmdlink\n'),
            'target': 'sknana-tools/cmdlink.sh',
            'successor_id': 'successor-2',
            'to_sha256': self.digest(self.output),
        }
        grant_path.write_text(json.dumps(forged))
        self._git('add', '-A')
        return self._commit()
    def grant_allowed(self, git=None):
        callback = git or (lambda root, *args: self._git(*args))
        return _trusted_grant(self.repository, self.base, self.row, callback)

    def test_matching_trusted_grant_accepts_exact_successor(self):
        result = self.inspect()
        self.assertEqual(result['sha256'], self.digest(self.output))

    def test_candidate_digest_must_match_recomputed_output(self):
        assert_message(
            self,
            'candidate size revision successor does not bind generated cmdlink',
            self.inspect,
            b'other bytes\n',
        )

    def test_multiple_candidate_successors_refuse(self):
        self.candidate_rows['revisions'].append(dict(self.row, id='second'))
        self.candidate_rows['revisions'][0]['target'] = 'wrong'
        self.write_candidate(self.candidate_rows)
        assert_message(self, 'candidate size revision successor count invalid', self.inspect)

    def test_candidate_duplicate_key_refuses_before_schema(self):
        self.write_candidate(b'{"version":1,"version":2,"revisions":[]}')
        assert_message(self, 'duplicate JSON key: version', self.inspect)

    def test_candidate_successor_must_be_an_object(self):
        for row in (None, []):
            self.write_candidate({'version': 1, 'revisions': [row]})
            assert_message(self, 'invalid candidate size revision successor', self.check_candidate)

    def test_candidate_cap_boundaries(self):
        self.assertEqual(65536, size_inventory._REVISION_LIMIT)
        payload = json.dumps(self.candidate_rows).encode()
        self.write_candidate(payload + b' ' * (65536 - len(payload)))
        self.assertEqual(self.inspect()['sha256'], self.digest(self.output))
        self.write_candidate(b' ' * 65537)
        called = []
        assert_message(
            self,
            'candidate size revisions unavailable',
            _candidate_revisions,
            self.root, lambda root, name: called.append(name),
        )
        self.assertEqual(called, [])

    def test_candidate_symlink_and_directory_are_refused(self):
        for path_type in ('symlink', 'directory'):
            with self.subTest(path_type=path_type):
                self.revision_path.unlink()
                if path_type == 'symlink':
                    self.revision_path.symlink_to(self.revision_path.parent / 'missing')
                else:
                    self.revision_path.mkdir()
                assert_message(self, 'candidate size revisions unavailable', self.inspect)

    def test_candidate_fifo_is_refused_without_hang(self):
        self.revision_path.unlink()
        subprocess.run(['mkfifo', str(self.revision_path)], check=True)
        errors = []
        def run():
            try:
                self.inspect()
            except Exception as error:
                errors.append(error)
        thread = threading.Thread(target=run)
        thread.start()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertEqual(str(errors[0]), 'candidate size revisions unavailable')

    def test_candidate_read_error_is_unavailable(self):
        original = size_guard.candidate_bytes
        def fail(root, name):
            if name == 'sup/checks/size-revisions.json':
                raise OSError('persistent read failure')
            return original(root, name)
        assert_message(self, 'candidate size revisions unavailable', _candidate_revisions, self.root, fail)
        assert_message(
            self,
            'candidate size revisions unavailable',
            _candidate_revisions,
            self.root, lambda root, name: None,
        )

    def test_candidate_preflight_and_missing_helper_fail_closed(self):
        for error_type in (OSError, ValueError):
            with self.subTest(error_type=error_type.__name__):
                with patch.object(Path, 'lstat', side_effect=error_type('stat failure')):
                    assert_message(
                        self,
                        'candidate size revisions unavailable',
                        _candidate_revisions,
                        self.root, size_guard.candidate_bytes,
                    )
        with patch.dict(sys.modules, {'lesson_index': None}):
            assert_message(
                self,
                'malformed candidate size revisions',
                self.candidate_result,
                json.dumps(self.candidate_rows).encode(),
            )

    def test_candidate_length_is_rechecked_after_read(self):
        def grown(root, name):
            return b' ' * 65537
        assert_message(self, 'candidate size revisions unavailable', _candidate_revisions, self.root, grown)

    def test_candidate_decode_and_root_shapes(self):
        for raw in (
            b'[1]', b'null', b'{"version":2,"revisions":[]}',
            b'{"version":1,"revisions":[],"extra":1}',
            b'{"version":1,"revisions":"wrong"}', b'{"version":true,"revisions":[]}',
            b'{"version":"1","revisions":[]}',
        ):
            with self.subTest(raw=raw):
                self.write_candidate(raw)
                assert_message(
                    self,
                    'malformed candidate size revisions',
                    self.check_candidate,
                    trusted_rows=[self.row], trusted_head=self.row['to_sha256'],
                )
    def allowed_data(self, raw):
        self.write_candidate(raw)
        return _successor_allowed(
            self.root, self.repository, self.base, lambda root, *args: self._git(*args),
            size_guard.candidate_bytes, self.output, self.digest(self.original), [], None,
        )

    def test_candidate_encoding_refusals_and_valid_utf8(self):
        invalid = b'{"version":1,"revisions":[],"x":"\xff"}'
        assert_message(self, 'malformed candidate size revisions', self.candidate_result, invalid)
        valid = b'{"version":1,"revisions":[],"x":"ok"}'
        self.assertIsInstance(self.candidate_result(valid), dict)
        raw = json.dumps({'version': 1, 'revisions': []}).encode('utf-16')
        assert_message(self, 'malformed candidate size revisions', self.candidate_result, raw)

    def test_deep_json_is_refused_without_recursion_error(self):
        depth = 100000
        raw = b'{"version":1,"revisions":' + b'[' * depth + b']' * depth + b'}'
        self.write_candidate(raw)
        with patch.object(size_inventory, '_REVISION_LIMIT', len(raw)):
            assert_message(
                self,
                'malformed candidate size revisions',
                self.candidate_result,
                raw,
            )

    def test_deep_trusted_grant_is_refused_without_recursion_error(self):
        depth = 100000
        raw = (
            json.dumps(self.grant).encode()[:-1]
            + b',"deep":'
            + b'[' * depth
            + b'0'
            + b']' * depth
            + b'}'
        )
        self._install_grant(raw)
        self.base = self._commit()
        with patch.object(size_inventory, '_GRANT_LIMIT', len(raw)):
            assert_message(
                self,
                'generated cmdlink differs from trusted standalone exception',
                self.inspect,
            )

    def test_zero_appended_successors_do_not_authorize_new_output(self):
        self.write_candidate({'version': 1, 'revisions': []})
        self.assertFalse(self.allowed(row=False, trusted_rows=[], trusted_head=None))
        self.revision_path.unlink()
        self.assertFalse(self.check_candidate())

    def test_candidate_row_fields_are_validated_individually(self):
        cases = [
            ('id slash', dict(id='a/b')),
            ('id dotdot', dict(id='..')),
            ('id leading dot', dict(id='.hidden')),
            ('id empty', dict(id='')),
            ('id wrong type', dict(id=1)),
            ('target wrong type', dict(target=1)),
            ('target wrong value', dict(target='elsewhere')),
            ('invalid row with unbound digest', dict(target='wrong', to_sha256='0' * 64)),
            ('from wrong type', dict(from_sha256=1)),
            ('from wrong value', dict(from_sha256='0' * 64)),
            ('parent wrong type', dict(parent_row=1)),
            ('parent wrong value', dict(parent_row='wrong')),
            ('reason nonstring', dict(reason=1)),
            ('reason blank', dict(reason='  ')),
            ('digest wrong type', dict(to_sha256=1)),
            ('digest malformed', dict(to_sha256='z' * 64)),
            ('digest no-op', dict(to_sha256=self.row['from_sha256'])),
            ('extra field', {'extra': 'ignored'}),
            ('missing field', {'reason': None}),
        ]
        for label, changes in cases:
            with self.subTest(label=label):
                row = dict(self.row)
                row.update(changes)
                assert_message(self, 'invalid candidate size revision successor', self.allowed, row)

    def test_candidate_parent_and_duplicate_trusted_id_are_rejected(self):
        trusted = [dict(self.row, id=self.ident, to_sha256=self.digest(b'mid'))]
        cases = (
            dict(self.row, id=self.ident, from_sha256=trusted[-1]['to_sha256'],
                 parent_row=self.ident),
            dict(self.row, id='second', from_sha256=trusted[-1]['to_sha256'], parent_row=1),
            dict(self.row, id='second', from_sha256=trusted[-1]['to_sha256'],
                 parent_row='wrong'),
        )
        for appended in cases:
            with self.subTest(row=appended):
                self.write_candidate({'version': 1, 'revisions': trusted + [appended]})
                assert_message(
                    self,
                    'invalid candidate size revision successor',
                    self.check_candidate,
                    trusted_rows=trusted, trusted_head=trusted[-1]['to_sha256'],
                )

    def test_grant_fields_and_version_are_compared_exactly(self):
        for key, value in [
            ('parent_row', 'wrong'),
            ('from_sha256', '0' * 64),
            ('target', 'wrong'),
            ('successor_id', 'wrong'),
            ('to_sha256', '0' * 64),
            ('version', True),
            ('version', 2),
            ('extra', 'value'),
        ]:
            with self.subTest(key=key, value=value):
                grant = dict(self.grant)
                grant[key] = value
                self._install_grant(grant)
                self.base = self._commit()
                self.assertFalse(self.grant_allowed())
        missing = {key: value for key, value in self.grant.items() if key != 'target'}
        self._install_grant(missing)
        self.base = self._commit()
        self.assertFalse(self.grant_allowed())

    def test_grant_duplicate_key_and_utf16_are_rejected(self):
        duplicate = json.dumps(self.grant).encode().replace(
            b'"version": 1', b'"version": 1, "version": 1'
        )
        for raw in (duplicate, b'null'):
            self._install_grant(raw)
            self.base = self._commit()
            self.assertFalse(self.grant_allowed())

    def test_grant_size_boundaries(self):
        self.assertEqual(8192, size_inventory._GRANT_LIMIT)
        payload = json.dumps(self.grant).encode()
        path = self._install_grant(payload + b' ' * (8192 - len(payload)))
        self.base = self._commit()
        self.assertTrue(self.grant_allowed())
        path.write_bytes(payload + b' ' * (8193 - len(payload)))
        self._git('add', '-A')
        self.base = self._commit()
        self.assertFalse(self.grant_allowed())
        oversized = payload + b' ' * (8193 - len(payload))
        for declared_size, expected_reads in ((8193, 0), (1, 1)):
            seen = []
            def raced(root, *args):
                if args[:2] == ('cat-file', '-s'):
                    return str(declared_size).encode()
                if args[0] == 'show' and args[1].endswith('.json'):
                    seen.append(1)
                    return oversized
                return self._git(*args)
            self.assertFalse(self.grant_allowed(raced))
            self.assertEqual(len(seen), expected_reads)

    def test_grant_mode_validation(self):
        path = self._install_grant(self.grant)
        path.chmod(0o755)
        self._git('add', '-A')
        self.base = self._commit()
        self.assertTrue(self.grant_allowed())
        path = self.repository / 'docs/rules/size-chain-grants' / (self.ident + '.json')
        path.unlink()
        path.symlink_to('missing.json')
        self._git('add', '-A')
        self.base = self._commit()
        self.assertFalse(self.grant_allowed())

    def test_grant_tree_entries_must_have_one_exact_regular_path(self):
        path = 'docs/rules/size-chain-grants/' + self.ident + '.json'
        good = self._git('ls-tree', '-rz', self.base, '--', path).rstrip(b'\0')
        for entries in (
            good.replace(b'100644 blob', b'040000 tree'),
            good.replace(b'100644 blob', b'100600 blob'),
            good + b'\0' + good,
            good.replace(path.encode(), b'other.json'),
            good.replace(b' blob ', b' tree '),
        ):
            with self.subTest(entries=entries):
                def fake_git(root, *args):
                    if args[0] == 'ls-tree':
                        return entries
                    return self._git(*args)
                self.assertFalse(self.grant_allowed(fake_git))

    def test_candidate_duplicate_key_and_unavailable_precedence(self):
        self.write_candidate(b'{"version":1,"version":2}')
        def fail_read(root, name):
            raise OSError('persistent read failure')
        assert_message(self, 'candidate size revisions unavailable', _candidate_revisions, self.root, fail_read)

    def test_candidate_head_grant_cannot_replace_stale_trusted_grant(self):
        self.assertNotEqual(self.add_candidate_head_grant({'to_sha256': '1' * 64}), self.base)
        assert_message(self, 'generated cmdlink differs from trusted standalone exception', self.inspect)

    def test_candidate_head_only_grant_cannot_authorize_successor(self):
        self.assertNotEqual(self.add_candidate_head_grant(None), self.base)
        assert_message(self, 'generated cmdlink differs from trusted standalone exception', self.inspect)

    def test_absent_trusted_revisions_with_matching_grant_refuses_changed_output(self):
        trusted_revisions = self.repository / 'sup/checks/size-revisions.json'
        trusted_revisions.unlink()
        self._git('add', '-A')
        self.base = self._commit()
        assert_message(
            self,
            'generated cmdlink differs from trusted standalone exception',
            self.inspect,
        )

    def test_nonempty_trusted_chain_contract(self):
        trusted, appended = self.install_nonempty_trusted_chain()
        self.assertEqual(appended['from_sha256'], trusted['to_sha256'])
        self.assertEqual(self.digest(self.output), self.inspect()['sha256'])
        self.install_nonempty_trusted_chain(
            successor={'from_sha256': self.digest(self.original)},
        )
        assert_message(self, 'invalid candidate size revision successor', self.inspect)
        trusted, appended = self.install_nonempty_trusted_chain()
        trusted['reason'] = 'Candidate rewrote trusted history'
        self.write_candidate({'version': 1, 'revisions': [trusted, appended]})
        assert_message(self, 'candidate size revisions differ from trusted prefix', self.inspect)
        _, appended = self.install_nonempty_trusted_chain()
        self.write_candidate({'version': 1, 'revisions': [appended]})
        assert_message(self, 'candidate size revisions differ from trusted prefix', self.inspect)


if __name__ == '__main__':
    unittest.main()
