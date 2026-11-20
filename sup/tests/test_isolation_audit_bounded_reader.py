import ast, os
from contextlib import nullcontext as _nullcontext
from pathlib import Path
import hashlib, json
import shutil, subprocess, sys, tempfile, unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from isolation_audit import (ARTIFACT_LIMITS, access_events, artifact_limit, bwrap_setup_records,
                             process_coverage, read_artifact, seal, sha, _trace_mutations,
                             trace_complete, verify, verify_commands)
import isolation_audit
from isolation_policy import digest
from isolate_parts.scope_contract import ANSWER_LIMIT
from sup.tests.retained_isolation_fixture import retained


class BoundedAuditReaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name); self.dirfd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)

    def tearDown(self):
        os.close(self.dirfd)
        self.tmp.cleanup()

    def test_regular_file_accepted(self):
        (self.root / 'member').write_bytes(b'ok')
        self.assertEqual(read_artifact(self.dirfd, 'member', 2), b'ok')

    def test_exact_cap_is_accepted(self):
        (self.root / 'member').write_bytes(b'abcd')
        self.assertEqual(read_artifact(self.dirfd, 'member', 4), b'abcd')

    def test_cap_plus_one_refuses(self):
        (self.root / 'member').write_bytes(b'abcde')
        with self.assertRaises(ValueError):
            read_artifact(self.dirfd, 'member', 4)

    def test_symlink_member_refuses(self):
        (self.root / 'source').write_bytes(b'ok')
        (self.root / 'member').symlink_to('source')
        with self.assertRaises(OSError):
            read_artifact(self.dirfd, 'member', 2)

    def test_nonregular_member_refuses(self):
        (self.root / 'member').mkdir()
        with self.assertRaises(ValueError):
            read_artifact(self.dirfd, 'member', 1 << 60)

    def test_fifo_member_refuses(self):
        os.mkfifo(self.root / 'member')
        with self.assertRaises(ValueError):
            read_artifact(self.dirfd, 'member', 10)

    def test_missing_member_refuses(self):
        with self.assertRaises(FileNotFoundError):
            read_artifact(self.dirfd, 'missing', 10)

    def test_each_declared_artifact_name_maps_to_its_own_cap(self):
        for name, cap in ARTIFACT_LIMITS.items():
            self.assertEqual(artifact_limit(name), cap)
        self.assertEqual(artifact_limit('trace.123'), artifact_limit('probe.trace'))
        self.assertEqual(artifact_limit('answer.rejected.md'), ANSWER_LIMIT)

    def test_unknown_member_kind_refuses(self):
        with self.assertRaises(ValueError):
            artifact_limit('unknown.bin')

    def test_name_validation_refuses_nonmember_names(self):
        for name in ('/', '.', '..', 'sub/member'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                read_artifact(self.dirfd, name, 10)

    def test_sha_uses_bounded_reader_for_oversize_and_symlink_members(self):
        oversized = self.root / 'answer.sha256'
        with oversized.open('wb') as stream:
            stream.truncate(ARTIFACT_LIMITS['answer.sha256'] + 1)
        with self.assertRaisesRegex(ValueError, 'exceeds byte limit'):
            sha(oversized)
        oversized.unlink()
        (self.root / 'source').write_bytes(b'ok')
        oversized.symlink_to('source')
        with self.assertRaises(OSError):
            sha(oversized)

    def test_verify_uses_bounded_reader_for_receipt(self):
        receipt = self.root / 'receipt.json'
        with receipt.open('wb') as stream:
            stream.truncate(ARTIFACT_LIMITS['receipt.json'] + 1)
        with self.assertRaisesRegex(ValueError, 'exceeds byte limit'):
            verify(self.root)

    def test_trace_complete_uses_bounded_reader(self):
        trace = self.root / 'trace.123'
        with trace.open('wb') as stream:
            stream.truncate(artifact_limit(trace.name) + 1)
        with self.assertRaisesRegex(ValueError, 'exceeds byte limit'):
            trace_complete(trace)

    def test_access_events_uses_bounded_reader_for_trace(self):
        trace = self.root / 'trace.123'
        with trace.open('wb') as stream:
            stream.truncate(artifact_limit(trace.name) + 1)
        with patch('isolation_audit.trace_complete', return_value=True), \
                patch('isolation_audit.process_coverage', return_value=True):
            with self.assertRaisesRegex(ValueError, 'exceeds byte limit'):
                access_events(self.root, {}, 'prove')

    def test_mutations_scan_uses_bounded_reader_without_events_scan(self):
        trace = self.root / 'trace.123'
        with trace.open('wb') as stream:
            stream.truncate(artifact_limit(trace.name) + 1)
        with self.assertRaisesRegex(ValueError, 'exceeds byte limit'):
            _trace_mutations([trace])

    @staticmethod
    def make_valid(evidence):
        config = json.loads((evidence / 'config.json').read_text())
        receipt = json.loads((evidence / 'receipt.json').read_text())
        events, complete = access_events(evidence, config, receipt['mode'])
        (evidence / 'access.json').write_text(json.dumps(events, indent=2) + '\n')
        receipt.update(launcher_complete=True, exit_code=0, reason=None,
                       config_hash=digest(config),
                       files={p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in evidence.iterdir() if p.is_file() and p.name != 'receipt.json'})
        (evidence / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')

    @staticmethod
    def bypass_member_hashes(evidence):
        files = json.loads((evidence / 'receipt.json').read_text())['files']
        return patch('isolation_audit.sha', side_effect=lambda path: files.get(Path(path).name, 'sealed'))

    def test_public_readers_reject_symlinked_evidence_members(self):
        target = self.root / 'outside'
        cases = ('process_coverage', 'bwrap_setup_records', 'proof', 'access_start',
                 'access_mutations', 'access_events', 'config.json', 'access.json',
                 'commands.json', 'proxy.jsonl')
        with retained('setup') as evidence:
            self.make_valid(evidence)
            config = json.loads((evidence / 'config.json').read_text())
            for name in cases:
                with self.subTest(name=name):
                    proof = name == 'proof'
                    if name in ('process_coverage', 'bwrap_setup_records') or name.startswith('access_'):
                        member = next(evidence.glob('trace.*'))
                    elif proof:
                        member = evidence / 'executable-objects.json'
                        member.write_text('{"version":1,"unchanged":[]}')
                    else:
                        member = evidence / name
                    original = member.read_bytes()
                    if name == 'process_coverage':
                        operation = lambda: process_coverage([member])
                    elif name == 'bwrap_setup_records':
                        operation = lambda: bwrap_setup_records([member])
                    elif proof:
                        operation = lambda: access_events(evidence, config, 'shadow')
                    elif name.startswith('access_'):
                        operation = lambda: self.access_events_without_prior_trace_reads(
                            evidence, member, 'prove' if name == 'access_start' else 'shadow',
                            later=name != 'access_start')
                    elif name == 'commands.json':
                        operation = lambda: verify_commands(member)
                    else:
                        operation = lambda: verify(evidence)
                    target.write_bytes(original)
                    if name == 'access_start':
                        target.write_text('1.000 +++ exited with 0 +++\n')
                    member.unlink(); member.symlink_to(target)
                    try:
                        check = self.assertRaises(OSError)
                        with (self.bypass_member_hashes(evidence) if name in
                              ('config.json', 'access.json', 'commands.json', 'proxy.jsonl') else _nullcontext()):
                            with check:
                                operation()
                    finally:
                        target.unlink(); member.unlink()
                        if not proof:
                            member.write_bytes(original)

    @staticmethod
    def access_events_without_prior_trace_reads(evidence, member, mode, later=False):
        original = isolation_audit._read_path
        config = json.loads((evidence / 'config.json').read_text())
        with patch('isolation_audit.trace_complete', return_value=True), \
                patch('isolation_audit.process_coverage', return_value=True), \
                patch('isolation_audit.bwrap_setup_records', return_value=set()), \
                patch('executable_evidence.cwd_evidence', return_value={}):
            if later:
                calls = 0
                def read(path):
                    nonlocal calls
                    calls += 1
                    return member.resolve().read_bytes() if calls == 1 else original(path)
                with patch('isolation_audit._read_path', side_effect=read):
                    return access_events(evidence, config, mode)
            with patch('isolation_audit._read_path', side_effect=OSError('symlinked trace rejected')):
                return access_events(evidence, config, mode)

    def test_verify_rejects_over_cap_config_access_commands_and_proxy_reads(self):
        with retained('setup') as evidence:
            self.make_valid(evidence)
            for name in ('config.json', 'commands.json', 'proxy.jsonl'):
                with self.subTest(name=name):
                    member = evidence / name
                    original = member.read_bytes()
                    if name == 'proxy.jsonl':
                        end = original.rfind(b'}')
                        padded = original[:end] + b' ' * (artifact_limit(name) + 1 - len(original)) + original[end:]
                    else:
                        padded = original + b' ' * (artifact_limit(name) + 1 - len(original))
                    member.write_bytes(padded)
                    with self.bypass_member_hashes(evidence):
                        with self.assertRaisesRegex(ValueError, 'exceeds byte limit'):
                            verify(evidence)
                    member.write_bytes(original)

    def test_seal_accepts_each_newly_declared_producer_name(self):
        names = (
            'answer.rejected.md', 'analysis-rejected.bin',
            'analysis-rejection.json', 'probe.failure',
            'shadow-incomplete.txt', 'shadow-trace-capped.txt',
            'shadow.done.tmp',
        )
        for name in names:
            with self.subTest(name=name):
                (self.root / name).write_bytes(b'x')
        receipt = seal(self.root, {}, 'run', 'enforce', 1, False)
        self.assertEqual(set(receipt['files']), set(names))

    def test_seal_records_over_cap_symlink_and_unknown_members_and_verify_refuses(self):
        trace = self.root / 'trace.1'
        with trace.open('wb') as stream:
            stream.truncate(artifact_limit(trace.name) + 1)
        (self.root / 'source').write_bytes(b'secret')
        (self.root / 'owner').symlink_to('source')
        (self.root / 'owner.json').mkdir()
        (self.root / 'unknown.member').write_bytes(b'secret')
        receipt = seal(self.root, {}, 'run', 'enforce', 0, True)
        by_name = {row['name']: row for row in receipt['refusals']}
        self.assertEqual(by_name['trace.1'], dict(name='trace.1', reason='over_cap',
                                                  observed_st_size=artifact_limit('trace.1') + 1))
        self.assertEqual(by_name['owner'], dict(name='owner', reason='symlink'))
        self.assertNotIn('owner.json', by_name)
        self.assertEqual(by_name['unknown.member'], dict(name='unknown.member', reason='unknown_name'))
        self.assertNotIn('trace.1', receipt['files'])
        self.assertNotIn('owner', receipt['files'])
        self.assertNotIn('owner.json', receipt['files'])
        self.assertNotIn('unknown.member', receipt['files'])
        self.assertTrue((self.root / 'receipt.json').is_file())
        with self.assertRaisesRegex(ValueError, 'receipt contains refused members'):
            verify(self.root)

    def test_verify_rejects_refusal_entry_even_when_all_hashed_members_are_valid(self):
        with retained('setup') as evidence:
            self.make_valid(evidence)
            receipt_path = evidence / 'receipt.json'
            receipt = json.loads(receipt_path.read_text())
            receipt['refusals'] = [dict(name='trace.unknown', reason='over_cap', observed_st_size=1)]
            receipt_path.write_text(json.dumps(receipt, indent=2) + '\n')
            with self.assertRaisesRegex(ValueError, 'receipt contains refused members'):
                verify(evidence)

    def test_private_dependencies_directory_is_skipped_and_bad_kinds_refuse(self):
        evidence = self.root; private = evidence / 'private-dependencies'; private.mkdir(); (private / 'secret').write_text('secret')
        config = {}; config_hash = digest(config); (evidence / 'config.json').write_text('{}')
        (evidence / 'access.json').write_text('[]')
        commands = dict(version=1, agent_failed=False, commands=[dict(exit_code=0, status='completed')])
        (evidence / 'commands.json').write_text(json.dumps(commands))
        rows = (dict(event='start', seq=1, run_id='run', config_hash=config_hash),
                dict(event='complete', seq=2, run_id='run', config_hash=config_hash, ok=True))
        (evidence / 'proxy.jsonl').write_text('\n'.join(map(json.dumps, rows)) + '\n')
        receipt = seal(evidence, config, 'run', 'enforce', 0, True)
        self.assertNotIn('private-dependencies', receipt['files'])
        self.assertEqual(receipt['refusals'], [])
        with patch('isolation_audit.access_events', return_value=([], True)):
            verify(evidence)
        for kind in ('symlink', 'file', 'fifo'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); member = root / 'private-dependencies'
                if kind == 'symlink': member.symlink_to(root, target_is_directory=True)
                elif kind == 'fifo': os.mkfifo(member)
                else: member.write_text('not a directory')
                refusal = seal(root, {}, 'run', 'enforce', 0, True)['refusals']
                self.assertEqual(refusal[0]['name'], 'private-dependencies')
                expected = {'symlink': 'symlink', 'fifo': 'non_regular', 'file': 'unknown_name'}[kind]
                self.assertEqual(refusal[0]['reason'], expected)

    def test_oversized_answer_rejected_markdown_is_a_refusal_entry(self):
        member = self.root / 'answer.rejected.md'
        with member.open('wb') as stream:
            stream.truncate(ANSWER_LIMIT + 1)
        receipt = seal(self.root, {}, 'run', 'enforce', 1, False, 'answer too large')
        self.assertEqual(receipt['refusals'], [dict(name='answer.rejected.md', reason='over_cap',
                                                     observed_st_size=ANSWER_LIMIT + 1)])
        self.assertNotIn('answer.rejected.md', receipt['files'])

    def test_every_literal_evidence_write_name_has_a_limit(self):
        source_root = Path(__file__).resolve().parents[1]
        producer_files = [source_root / 'isolate.py', *sorted((source_root / 'isolate_parts').glob('*.py'))]
        names = set()
        for producer in producer_files:
            names.update(self.evidence_write_names(producer.read_text()))
        missing = sorted(names - set(ARTIFACT_LIMITS))
        self.assertFalse(missing, f'evidence producer names lack ARTIFACT_LIMITS: {missing}')

    @staticmethod
    def evidence_write_names(source):
        tree = ast.parse(source)
        aliases = set()

        def evidence_path(node):
            if isinstance(node, ast.Name):
                return node.id in {'evidence', 'directory'} | aliases
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
                return evidence_path(node.left) or evidence_path(node.right)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'Path':
                return any(evidence_path(arg) for arg in node.args)
            return False

        for _ in range(len(tree.body) + 1):
            before = len(aliases)
            for node in ast.walk(tree):
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    value = node.value
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    if evidence_path(value):
                        aliases.update(t.id for t in targets if isinstance(t, ast.Name))
            if len(aliases) == before:
                break
        names = set()

        def literals(node):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield node.value
            for child in ast.iter_child_nodes(node):
                yield from literals(child)

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            function = node.func
            method = function.attr if isinstance(function, ast.Attribute) else ''
            is_os_open = (method == 'open' and isinstance(function.value, ast.Name) and
                          function.value.id == 'os')
            is_builtin_open = isinstance(function, ast.Name) and function.id == 'open'
            is_write_helper = isinstance(function, ast.Name) and function.id == 'write'
            candidates = ([node.args[0]] if (is_os_open or is_builtin_open or is_write_helper) and node.args
                          else [function.value] if method in {'open', 'write_text', 'write_bytes'} else [])
            for candidate in candidates:
                if evidence_path(candidate):
                    names.update(literal for literal in literals(candidate)
                                 if literal not in {'.', '..', 'trace.', 'probe.trace'} and '/' not in literal)
        return names

    def test_inventory_finder_catches_dotless_and_descriptor_open_writes(self):
        plants = (
            ("(evidence / 'manifest').write_text('x')", 'manifest'),
            ("os.open(directory / 'receipt', os.O_WRONLY | os.O_CREAT)", 'receipt'),
            ("open(Path(evidence) / 'stamp', 'w')", 'stamp'),
        )
        for statement, name in plants:
            with self.subTest(name=name):
                names = self.evidence_write_names('from pathlib import Path\nimport os\n' + statement)
                self.assertIn(name, names)
                self.assertIn(name, names - set(ARTIFACT_LIMITS),
                              'a fake producer without an ARTIFACT_LIMITS entry must make the inventory fail')

    def test_directory_fd_reader_uses_named_member(self):
        (self.root / 'member').write_bytes(b'directory-bound')
        moved = self.root.with_name(self.root.name + '-moved')
        self.root.rename(moved)
        self.root.mkdir()
        (self.root / 'member').write_bytes(b'path-reopened')
        self.assertEqual(read_artifact(self.dirfd, 'member', 20), b'directory-bound')
        shutil.rmtree(moved)

    def test_valid_retained_setup_cli_verifies(self):
        with retained('setup') as evidence:
            config = json.loads((evidence / 'config.json').read_text())
            receipt = json.loads((evidence / 'receipt.json').read_text())
            events, complete = access_events(evidence, config, receipt['mode'])
            self.assertTrue(complete)
            (evidence / 'access.json').write_text(json.dumps(events, indent=2) + '\n')
            receipt.update(launcher_complete=True, exit_code=0, reason=None,
                           config_hash=digest(config),
                           files={path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                                  for path in evidence.iterdir()
                                  if path.is_file() and path.name != 'receipt.json'})
            (evidence / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', BALoot='')
            result = subprocess.run(
                [sys.executable, '-B', str(Path(__file__).resolve().parents[1] / 'isolate.py'), '--verify', str(evidence)],
                env=env, capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
