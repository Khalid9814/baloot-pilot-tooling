"""Worker distribution stays standalone and byte-identical after source splitting."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from sup.checks.size_inventory import size_revision_head
from sup.cmdlink.source import read_cmdlink

ROOT=Path(os.environ.get('PILOT_TREE',Path(__file__).resolve().parents[2])).resolve()


class CmdlinkExtraction(unittest.TestCase):
    def wrapped_include(self, payload):
        pin=hashlib.sha256(payload).hexdigest()
        include='\n'.join((
            '# BEGIN cmdlink sync payload',
            '_cmdlink_payload="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/cmdlink/sync-payload.sh"',
            '  _cmdlink_payload_hash=$(sha256sum "$_cmdlink_payload" | cut -d\' \' -f1)',
            '  [ "$_cmdlink_payload_hash" = \\',
            '    "' + pin + '" ] || {',
            "    echo 'cmdlink payload identity mismatch' >&2",
            '    exit 1',
            '  }',
            '. "$_cmdlink_payload"',
            'unset _cmdlink_payload',
            '# END cmdlink sync payload',
            '',
        ))
        return pin, include

    def write_include_fixture(self, directory, include, payload):
        command_directory = directory / 'cmdlink'
        command_directory.mkdir(parents=True)
        (command_directory / 'sync-payload.sh').write_bytes(payload)
        entry = directory / 'cmdlink-worker.sh'
        entry.write_text('worker prefix\n' + include + 'worker suffix\n')
        return entry

    def assert_bundle_is_trusted(self, bundle, record, candidate_root):
        output_sha = hashlib.sha256(bundle).hexdigest()
        if output_sha == record['parent_sha256']:
            return
        repository = candidate_root if (candidate_root / '.git').exists() else None
        if repository is None:
            source = os.environ.get('PILOT_SIZE_GIT_ROOT')
            if source:
                repository = Path(source).resolve()
        if repository is None or not repository.is_dir():
            self.fail(
                'changed cmdlink bundle requires a Git repository; '
                'none is available from ROOT or PILOT_SIZE_GIT_ROOT'
            )
        git_dir = subprocess.run(
            ['git', 'rev-parse', '--git-dir'],
            cwd=repository,
            capture_output=True,
            text=True,
        )
        if git_dir.returncode:
            self.fail('changed cmdlink bundle requires a Git repository at ROOT or PILOT_SIZE_GIT_ROOT')
        base = os.environ.get('TRUSTED_PR_BASE')
        if not base:
            merge_base = subprocess.run(
                ['git', 'merge-base', 'origin/main', 'HEAD'],
                cwd=repository,
                capture_output=True,
                text=True,
            )
            if merge_base.returncode == 0:
                base = merge_base.stdout.strip()
        if not base:
            self.fail('changed cmdlink bundle requires TRUSTED_PR_BASE or an origin/main merge-base')
        try:
            tree_entry = subprocess.run(
                ['git', 'ls-tree', '-z', base, '--', 'sup/checks/size-revisions.json'],
                cwd=repository,
                check=True,
                capture_output=True,
            ).stdout
            head = None
            candidate_head = None
            if tree_entry:
                metadata, name = tree_entry.rstrip(b'\0').split(b'\t', 1)
                mode, kind, _blob = metadata.decode().split()
                self.assertEqual(name.decode(), 'sup/checks/size-revisions.json')
                self.assertIn((mode, kind), {('100644', 'blob'), ('100755', 'blob')})
                revisions = subprocess.run(
                    ['git', 'show', base + ':sup/checks/size-revisions.json'],
                    cwd=repository,
                    check=True,
                    capture_output=True,
                ).stdout
                trusted_rows = json.loads(revisions)['revisions']
                head = size_revision_head(revisions, record['parent_sha256'])
                candidate_path = candidate_root / 'sup/checks/size-revisions.json'
                candidate_rows = (
                    json.loads(candidate_path.read_bytes())['revisions']
                    if candidate_path.is_file()
                    else trusted_rows
                )
                if candidate_rows[:len(trusted_rows)] != trusted_rows:
                    raise ValueError('candidate cmdlink revision chain does not extend trusted base')
                if candidate_path.is_file():
                    if len(candidate_rows) == len(trusted_rows):
                        if head != output_sha:
                            raise ValueError('identical cmdlink revision chain does not authorize output')
                    elif (
                        len(candidate_rows) != len(trusted_rows) + 1
                        or candidate_rows[-1]['to_sha256'] != output_sha
                    ):
                        raise ValueError('candidate cmdlink revision chain must contain its exact successor seal')
                candidate_head = size_revision_head(
                    json.dumps({'version': 1, 'revisions': candidate_rows}).encode(),
                    record['parent_sha256'],
                )
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
            self.fail('could not validate cmdlink revision chain at trusted base ' + base + ': ' + str(error))
        self.assertIn(
            output_sha,
            {record['parent_sha256'], head, candidate_head},
            'changed cmdlink bundle is absent from the trusted-base revision chain',
        )

    def test_current_bundle_reconstructs_original_worker_bytes(self):
        record=json.loads((ROOT/'sup/cmdlink/extraction.json').read_bytes())
        entry=ROOT/'sup/cmdlink-worker.sh'
        self.assertEqual(hashlib.sha256(entry.read_bytes()).hexdigest(),record['entry_sha256'])
        bundle=read_cmdlink(entry).encode()
        self.assert_bundle_is_trusted(bundle,record,ROOT)
        self.assertNotIn(b'# BEGIN cmdlink sync payload',bundle)

    def test_git_free_copy_accepts_historical_bundle_without_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            candidate=Path(tmp)/'candidate';(candidate/'sup').mkdir(parents=True)
            bundle=b'fixture historical cmdlink worker\n'
            record_path=candidate/'sup/cmdlink-extraction.json'
            record_path.write_text(json.dumps({'parent_sha256':hashlib.sha256(bundle).hexdigest()}))
            record=json.loads(record_path.read_bytes())
            with patch.dict(os.environ,{'PILOT_SIZE_GIT_ROOT':'','TRUSTED_PR_BASE':''}):
                self.assert_bundle_is_trusted(bundle,record,candidate)

    def test_changed_bundle_without_trusted_base_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            repository=Path(tmp)/'source';repository.mkdir()
            subprocess.run(['git','init','-q'],cwd=repository,check=True)
            subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                            'commit','--allow-empty','-qm','fixture'],cwd=repository,check=True)
            record={'parent_sha256':hashlib.sha256(b'historical').hexdigest()}
            with patch.dict(os.environ,{'PILOT_SIZE_GIT_ROOT':str(repository),'TRUSTED_PR_BASE':''}):
                with self.assertRaisesRegex(AssertionError,'requires TRUSTED_PR_BASE or an origin/main merge-base'):
                    self.assert_bundle_is_trusted(b'changed',record,Path(tmp)/'git-free-candidate')

    def trusted_revision_fixture(self, tmp):
        repository=Path(tmp)/'source'
        revisions=repository/'sup/checks/size-revisions.json'
        revisions.parent.mkdir(parents=True)
        parent_sha=hashlib.sha256(b'historical').hexdigest()
        first_sha=hashlib.sha256(b'changed').hexdigest()
        tip_sha=hashlib.sha256(b'tip').hexdigest()
        rows=[
            dict(id='r1',target='sknana-tools/cmdlink.sh',from_sha256=parent_sha,
                 to_sha256=first_sha,reason='Reviewed worker output update',parent_row=None),
            dict(id='r2',target='sknana-tools/cmdlink.sh',from_sha256=first_sha,
                 to_sha256=tip_sha,reason='Reviewed worker output update',parent_row='r1'),
        ]
        revisions.write_text(json.dumps({'version':1,'revisions':rows}))
        subprocess.run(['git','init','-q'],cwd=repository,check=True)
        subprocess.run(['git','add','sup/checks/size-revisions.json'],cwd=repository,check=True)
        subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                        'commit','-qm','trusted revision fixture'],cwd=repository,check=True)
        base=subprocess.run(['git','rev-parse','HEAD'],cwd=repository,check=True,
                            capture_output=True,text=True).stdout.strip()
        candidate=Path(tmp)/'candidate'
        candidate_revisions=candidate/'sup/checks/size-revisions.json'
        candidate_revisions.parent.mkdir(parents=True)
        return repository,base,candidate,candidate_revisions,parent_sha,rows,tip_sha

    def test_trusted_base_chain_accepts_exact_authorized_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            repository,base,candidate,path,parent_sha,rows,tip_sha=self.trusted_revision_fixture(tmp)
            successor=b'successor'
            successor_row=dict(rows[-1],id='r3',from_sha256=tip_sha,
                               to_sha256=hashlib.sha256(successor).hexdigest(),parent_row='r2')
            cases=((b'tip',rows),(successor,rows+[successor_row]))
            with patch.dict(os.environ,{'PILOT_SIZE_GIT_ROOT':str(repository),'TRUSTED_PR_BASE':base}):
                for bundle,chain in cases:
                    with self.subTest(bundle=bundle):
                        path.write_text(json.dumps({'version':1,'revisions':chain}))
                        self.assert_bundle_is_trusted(bundle,{'parent_sha256':parent_sha},candidate)

    def test_changed_bundle_with_trusted_base_chain_head_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            repository=Path(tmp)/'source'
            revisions=repository/'sup/checks/size-revisions.json'
            revisions.parent.mkdir(parents=True)
            original=b'historical'
            changed=b'changed'
            parent_sha=hashlib.sha256(original).hexdigest()
            changed_sha=hashlib.sha256(changed).hexdigest()
            row=dict(id='r1',target='sknana-tools/cmdlink.sh',from_sha256=parent_sha,
                     to_sha256=changed_sha,reason='Reviewed worker output update',parent_row=None)
            revisions.write_text(json.dumps({'version':1,'revisions':[row]}))
            subprocess.run(['git','init','-q'],cwd=repository,check=True)
            subprocess.run(['git','add','sup/checks/size-revisions.json'],cwd=repository,check=True)
            subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                            'commit','-qm','trusted revision fixture'],cwd=repository,check=True)
            base=subprocess.run(['git','rev-parse','HEAD'],cwd=repository,check=True,
                                capture_output=True,text=True).stdout.strip()
            with patch.dict(os.environ,{'PILOT_SIZE_GIT_ROOT':str(repository),'TRUSTED_PR_BASE':base}):
                self.assert_bundle_is_trusted(changed,{'parent_sha256':parent_sha},Path(tmp)/'candidate')

    def test_changed_bundle_absent_from_trusted_base_chain_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            repository=Path(tmp)/'source'
            revisions=repository/'sup/checks/size-revisions.json'
            revisions.parent.mkdir(parents=True)
            original=b'historical'
            changed=b'changed'
            unrecorded=b'unrecorded'
            parent_sha=hashlib.sha256(original).hexdigest()
            changed_sha=hashlib.sha256(changed).hexdigest()
            row=dict(id='r1',target='sknana-tools/cmdlink.sh',from_sha256=parent_sha,
                     to_sha256=changed_sha,reason='Reviewed worker output update',parent_row=None)
            revisions.write_text(json.dumps({'version':1,'revisions':[row]}))
            subprocess.run(['git','init','-q'],cwd=repository,check=True)
            subprocess.run(['git','add','sup/checks/size-revisions.json'],cwd=repository,check=True)
            subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                            'commit','-qm','trusted revision fixture'],cwd=repository,check=True)
            base=subprocess.run(['git','rev-parse','HEAD'],cwd=repository,check=True,
                                capture_output=True,text=True).stdout.strip()
            with patch.dict(os.environ,{'PILOT_SIZE_GIT_ROOT':str(repository),'TRUSTED_PR_BASE':base}):
                with self.assertRaisesRegex(
                    AssertionError,'absent from the trusted-base revision chain'
                ):
                    self.assert_bundle_is_trusted(unrecorded,{'parent_sha256':parent_sha},
                                                  Path(tmp)/'candidate')

    def test_missing_or_changed_declared_payload_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            entry=root/'cmdlink-worker.sh'
            shutil.copy2(ROOT/'sup/cmdlink-worker.sh',entry)
            with self.assertRaises(FileNotFoundError):
                read_cmdlink(entry)
            shutil.copytree(ROOT/'sup/cmdlink',root/'cmdlink')
            payload=root/'cmdlink/sync-payload.sh'
            payload.write_text(payload.read_text()+'# changed\n')
            with self.assertRaisesRegex(ValueError,'digest or wiring'):
                read_cmdlink(entry)

    def test_assembled_worker_needs_no_local_module_for_transport(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'cmdlink.sh'
            expected=read_cmdlink(ROOT/'sup/cmdlink-worker.sh')
            path.write_text(expected)
            self.assertEqual(read_cmdlink(path),expected)

    def test_candidate_revision_chain_refusals(self):
        with tempfile.TemporaryDirectory() as tmp:
            repository,base,candidate,path,parent_sha,rows,tip_sha=self.trusted_revision_fixture(tmp)
            extra=dict(rows[-1],id='r3',from_sha256=tip_sha,
                       to_sha256=hashlib.sha256(b'extra').hexdigest(),parent_row='r2')
            two_extra=dict(extra,id='r4',from_sha256=extra['to_sha256'],
                           to_sha256=hashlib.sha256(b'extra two').hexdigest(),parent_row='r3')
            rewritten=[dict(rows[0],reason='rewritten prefix'),rows[1]]
            cases=(
                ('shortened chain',rows[:1],b'changed'),
                ('reordered rows',list(reversed(rows)),b'tip'),
                ('rewritten prefix row',rewritten,b'tip'),
                ('two successor rows',rows+[extra,two_extra],b'extra two'),
                ('wrong tip',rows+[extra],b'tip'),
                ('identical chain with mismatched output',rows,b'changed'),
                ('output absent from trusted chain',rows,b'unrecorded'),
            )
            with patch.dict(os.environ,{'PILOT_SIZE_GIT_ROOT':str(repository),'TRUSTED_PR_BASE':base}):
                for label,chain,bundle in cases:
                    with self.subTest(case=label):
                        path.write_text(json.dumps({'version':1,'revisions':chain}))
                        with self.assertRaises(AssertionError):
                            self.assert_bundle_is_trusted(bundle,{'parent_sha256':parent_sha},candidate)

    def test_wrapped_and_legacy_include_stanzas_are_accepted(self):
        wrapped_payload=b'wrapped payload\n'
        _pin,wrapped=self.wrapped_include(wrapped_payload)
        legacy_payload=b'legacy payload\n'
        pin=hashlib.sha256(legacy_payload).hexdigest()
        legacy=(
            '# BEGIN cmdlink sync payload\n'
            '_cmdlink_payload="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/cmdlink/sync-payload.sh"\n'
            '[ "$(sha256sum "$_cmdlink_payload" | cut -d\' \' -f1)" = "'
            + pin
            + '" ] || { echo \'cmdlink payload identity mismatch\' >&2; exit 1; }\n'
            '. "$_cmdlink_payload"\nunset _cmdlink_payload\n'
            '# END cmdlink sync payload\n'
        )
        for payload,include in ((wrapped_payload,wrapped),(legacy_payload,legacy)):
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as tmp:
                    entry=self.write_include_fixture(Path(tmp),include,payload)
                    assembled=read_cmdlink(entry).encode()
                    self.assertEqual(assembled,b'worker prefix\n'+payload+b'worker suffix\n')

    def test_malformed_include_stanzas_are_refused(self):
        payload = b'payload\n'
        pin, include = self.wrapped_include(payload)
        malformed = (
            (include.replace(pin, '0' * 64), 'cmdlink closure digest or wiring mismatch'),
            (include.replace('exit 1\n', 'exit 1 unexpected\n'),
             'cmdlink closure digest or wiring mismatch'),
            include.replace(
                '# BEGIN cmdlink sync payload\n',
                '# BEGIN cmdlink sync payload extra\n',
            ),
            (include + '# BEGIN cmdlink sync payload\n', 'ambiguous cmdlink closure'),
            ('# END cmdlink sync payload\n' + include, 'ambiguous cmdlink closure'),
            (include.replace('# END cmdlink sync payload\n',
                             '# END cmdlink sync payload\n# END cmdlink sync payload\n'),
             'ambiguous cmdlink closure'),
        )
        malformed = tuple(
            (stanza, 'ambiguous cmdlink closure' if index == 2 else
             'cmdlink closure digest or wiring mismatch')
            if isinstance(stanza, str) else stanza
            for index, stanza in enumerate(malformed)
        )
        with tempfile.TemporaryDirectory() as tmp:
            for index, (stanza, message) in enumerate(malformed):
                with self.subTest(index=index):
                    fixture_directory = Path(tmp) / str(index)
                    fixture_directory.mkdir()
                    entry = self.write_include_fixture(
                        fixture_directory,
                        stanza,
                        payload,
                    )
                    with self.assertRaisesRegex(ValueError, message):
                        read_cmdlink(entry)
