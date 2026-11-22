"""The live-generation size transition is bound to one custody checked base."""
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import os
import subprocess

from sup.checks.size_guard import (ANCHOR, BOOTSTRAP_BASE, LANDING_TRANSITION_BASE,
                                   TEXT_MIGRATION_ANCHOR, base_inventory)
from sup.checks.size_inventory import vendor_seal
from sup.checks import size_inventory
from sup.checks.text_size_policy import validate_text_debt
from sup.checks import size_guard
from sup.checks.size_guard import check

ORDINARY_POLICY_BASE = 'ef4660bfbbd0f0b09eb668503924f6cf913af56a'
ORDINARY_BASE_WITHOUT_REVISION = 'c297204c84b8b7049fb01a7ff1f2dd85d47f4175'
HISTORICAL_CANDIDATE = '73bc3f61b3c0dc5a195e51d6b8a07d55c13e6ca2'
EXPECTED_ORIGINAL_WORKER = 'd91e71b8fa61f811bd85e0284c0ca3073a158fa780c31750df271727dcaceb7d'


class LandingSizeMigration(unittest.TestCase):
    def candidate_at(self, repository, revision):
        from tempfile import TemporaryDirectory
        import io, tarfile
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup);candidate=Path(temp.name)/'candidate';candidate.mkdir()
        with tarfile.open(fileobj=io.BytesIO(subprocess.run(['git','-C',str(repository),'archive',revision],check=True,capture_output=True).stdout)) as bundle:
            bundle.extractall(candidate)
        self.assertFalse((candidate/'.git').exists());return candidate

    def assembled_tools(self, root):
        from tempfile import TemporaryDirectory
        import shutil
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        destination = Path(temp.name)/'assembled'
        tools = destination/'codex-tasks'
        tools.mkdir(parents=True)

        # This is the byte-level input consumed by check_tools().  Build it
        # directly so the assembled pilot can be a Git-free candidate tree.
        manifest = json.loads((root/'companion/manifest.json').read_bytes())
        for name in manifest['files']:
            source = root/'companion'/name
            target = tools/name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)

        overrides = {
            'sup/cmdlink-worker.sh': 'sknana-tools/cmdlink.sh',
            'sup/tests/companion_gate_speed.py': 'devtools/gate_speed.py',
        }
        for source_name, target_name in overrides.items():
            source = root/source_name
            if not source.is_file():
                continue
            target = tools/target_name
            target.parent.mkdir(parents=True, exist_ok=True)
            if target_name == 'sknana-tools/cmdlink.sh':
                from cmdlink.source import read_cmdlink
                target.write_bytes(read_cmdlink(source).encode())
                shutil.copystat(source, target)
            else:
                shutil.copy2(source, target)
        return tools

    def simulated_squash(self, source, candidate_source):
        import shutil
        from tempfile import TemporaryDirectory
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup);repo=Path(temp.name)/'git';repo.mkdir()
        git=lambda *args,**kw:subprocess.run(['git','-C',str(repo),*args],check=True,**kw)
        git('init','-q')
        objects=subprocess.run(['git','-C',str(source),'rev-parse','--git-path','objects'],check=True,capture_output=True,text=True).stdout.strip()
        (repo/'.git/objects/info/alternates').write_text(str((source/objects).resolve())+'\n')
        git('update-ref','refs/heads/main',ORDINARY_POLICY_BASE);git('symbolic-ref','HEAD','refs/heads/main')
        git('read-tree',ORDINARY_POLICY_BASE);git('checkout-index','-a','-f')
        revisions=repo/'sup/checks/size-revisions.json';data=json.loads((candidate_source/'sup/checks/size-revisions.json').read_bytes())
        from sup.cmdlink.source import read_cmdlink
        output=hashlib.sha256(read_cmdlink(candidate_source/'sup/cmdlink-worker.sh').encode()).hexdigest()
        if not any(row.get('id')=='issue-392-cmdlink-isolated-preflight' for row in data['revisions']):
            data['revisions'].append(dict(id='issue-392-cmdlink-isolated-preflight',target='sknana-tools/cmdlink.sh',
                from_sha256='86be3aa7a636bcea80d1c8a03e4c58353e5d0c32c5c7e4109a197bf3cd29e5da',
                to_sha256=output,reason='Seal the final cmdlink output at #398.',
                parent_row='issue-389-cmdlink-bundle-preflight'))
        revisions.write_text(json.dumps(data,indent=2)+'\n')
        git('add','sup/checks/size-revisions.json');git('-c','user.name=fixture','-c','user.email=fixture@local','commit','-qm','#398 seal')
        base=git('rev-parse','HEAD',capture_output=True,text=True).stdout.strip()
        base_revisions=json.loads(revisions.read_bytes())
        listing=candidate_source if (candidate_source/'.git').exists() else source
        names=set(filter(None,subprocess.run(['git','-C',str(listing),'ls-files','-z'],check=True,capture_output=True).stdout.split(b'\0')))
        for raw in names:
            name=raw.decode();src=candidate_source/name;dst=repo/name;dst.parent.mkdir(parents=True,exist_ok=True)
            if src.is_symlink():dst.unlink(missing_ok=True);dst.symlink_to(os.readlink(src))
            elif src.is_file():shutil.copy2(src,dst)
        candidate_revisions=json.loads((candidate_source/'sup/checks/size-revisions.json').read_bytes())
        preserved=[row for row in base_revisions['revisions']
                   if row.get('id')=='issue-392-cmdlink-isolated-preflight']
        if preserved and not any(row.get('id')=='issue-392-cmdlink-isolated-preflight'
                                 for row in candidate_revisions['revisions']):
            candidate_revisions['revisions'].extend(preserved)
            (repo/'sup/checks/size-revisions.json').write_text(json.dumps(candidate_revisions,indent=2)+'\n')
        for raw in filter(None,git('ls-files','-z',capture_output=True).stdout.split(b'\0')):
            if raw not in names:(repo/raw.decode()).unlink()
        git('add','-A');git('-c','user.name=fixture','-c','user.email=fixture@local','commit','--allow-empty','-qm','#392 squash')
        candidate=self.candidate_at(repo,'HEAD')
        return repo,candidate,base

    def test_worker_certificate_uses_pinned_origin_only_at_transition_base(self):
        root = Path(__file__).resolve().parents[2]
        repository = Path(os.environ.get('PILOT_SIZE_GIT_ROOT', root))
        candidate = self.candidate_at(repository, HISTORICAL_CANDIDATE)
        tools = self.assembled_tools(candidate)
        original = size_guard.git
        calls = []
        def record_git(repo, *args):
            calls.append(args)
            return original(repo, *args)
        with patch('sup.checks.size_guard.git', side_effect=record_git):
            errors, report = check(candidate, LANDING_TRANSITION_BASE, migration=True,
                              git_root=repository, tools_root=tools)
        self.assertEqual(errors, [])
        certificate_path = 'sup/cmdlink/extraction.json'
        pinned = '4610ffbe380e3b986b96721abce8f3f30c0216f9:'+certificate_path
        self.assertIn(('show', pinned), calls)
        generated = next(row for row in report if row.get('generated'))
        self.assertEqual(generated['sha256'], EXPECTED_ORIGINAL_WORKER)

        other_base = ORDINARY_POLICY_BASE
        calls.clear()
        with patch('sup.checks.size_guard.git', side_effect=record_git):
            errors, report = check(candidate, other_base, git_root=repository, tools_root=tools)
        self.assertEqual(errors, [])
        self.assertIn(('show', other_base+':'+certificate_path), calls)
        self.assertNotIn(('show', pinned), calls)
        generated = next(row for row in report if row.get('generated'))
        self.assertEqual(generated['sha256'], EXPECTED_ORIGINAL_WORKER)

    def test_MUTATION_TRANSITION_BASE_TRUSTS_ENV(self):
        root = Path(__file__).resolve().parents[2]
        source=Path(os.environ.get('PILOT_SIZE_GIT_ROOT',root))
        repository,candidate,base=self.simulated_squash(source,root)
        tools = self.assembled_tools(candidate)
        revisions=json.loads((candidate/'sup/checks/size-revisions.json').read_bytes())
        self.assertEqual(sum(row.get('id')=='issue-392-cmdlink-isolated-preflight'
                             for row in revisions['revisions']),1)
        self.assertEqual(subprocess.check_output(['git','-C',str(repository),'rev-parse','HEAD^'],text=True).strip(),base)
        self.assertEqual(subprocess.check_output(['git','-C',str(repository),'rev-parse',base+'^'],text=True).strip(),ORDINARY_POLICY_BASE)

        def inspect(trusted_base):
            sealed = vendor_seal(candidate, repository, trusted_base, size_guard.git,
                                 size_guard.candidate_bytes,
                                 transition_base=LANDING_TRANSITION_BASE)
            return size_inventory.check_tools(
                candidate, tools, repository, trusted_base, size_guard.git,
                size_guard.candidate_bytes, sealed, size_guard.count,
                size_guard.BYTE_LIMIT, transition_base=LANDING_TRANSITION_BASE)

        # Build a second trusted commit from this fixture's base by removing
        # its final generated-output revision. The candidate output is accepted
        # only by the fixture base that contains the matching digest row.
        raw=subprocess.check_output(['git','-C',str(repository),'show',base+':sup/checks/size-revisions.json'])
        base_rows=json.loads(raw)
        self.assertTrue(base_rows['revisions'])
        removed=base_rows['revisions'].pop()
        self.assertEqual(removed['to_sha256'],hashlib.sha256(
            __import__('cmdlink.source',fromlist=['read_cmdlink']).read_cmdlink(
                candidate/'sup/cmdlink-worker.sh').encode()).hexdigest())
        no_row=self.commit_with_size_revisions(repository,base,base_rows)
        with patch.dict(os.environ, {'TRUSTED_PR_BASE': no_row}):
            with self.assertRaisesRegex(ValueError,'generated cmdlink differs'):inspect(no_row)
        with patch.dict(os.environ, {'TRUSTED_PR_BASE': no_row}):
            generated=inspect(base)
        self.assertEqual(generated['sha256'],removed['to_sha256'])
        # The caller's explicit trusted base remains authoritative even when
        # the environment names the opposite fixture commit.
        errors,_=check(candidate,base,git_root=repository,tools_root=tools)
        self.assertEqual(errors,[])
        with patch.dict(os.environ, {'TRUSTED_PR_BASE': base}):
            sealed=vendor_seal(candidate,repository,no_row,size_guard.git,
                size_guard.candidate_bytes,transition_base=LANDING_TRANSITION_BASE)
            with self.assertRaisesRegex(ValueError,'generated cmdlink differs'):
                size_inventory.check_tools(candidate,tools,repository,no_row,size_guard.git,
                    size_guard.candidate_bytes,sealed,size_guard.count,size_guard.BYTE_LIMIT,
                    transition_base=LANDING_TRANSITION_BASE)

    def commit_with_size_revisions(self,repository,parent,data):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as temp:
            index=Path(temp)/'index'
            env=dict(os.environ,GIT_INDEX_FILE=str(index))
            def git(*args,**kwargs):
                return subprocess.run(['git','-C',str(repository),*args],env=env,
                    check=True,capture_output=True,**kwargs)
            git('read-tree',parent)
            blob=subprocess.run(['git','-C',str(repository),'hash-object','-w','--stdin'],
                input=(json.dumps(data,indent=2)+'\n').encode(),check=True,capture_output=True).stdout.decode().strip()
            git('update-index','--add','--cacheinfo','100644',blob,'sup/checks/size-revisions.json')
            tree=git('write-tree').stdout.decode().strip()
            commit=subprocess.run(['git','-C',str(repository),'commit-tree',tree,'-p',parent],
                input=b'fixture without final cmdlink revision\n',check=True,capture_output=True,
                env=dict(os.environ,GIT_AUTHOR_NAME='fixture',GIT_AUTHOR_EMAIL='fixture@local',
                         GIT_COMMITTER_NAME='fixture',GIT_COMMITTER_EMAIL='fixture@local')).stdout.decode().strip()
        return commit

    def test_worker_certificate_rejects_wrong_pinned_digest(self):
        root = Path(__file__).resolve().parents[2]
        repository = Path(os.environ.get('PILOT_SIZE_GIT_ROOT', root))
        tools = self.assembled_tools(root)
        sealed = vendor_seal(root, repository, LANDING_TRANSITION_BASE,
                             size_guard.git, size_guard.candidate_bytes,
                             transition_base=LANDING_TRANSITION_BASE)
        with patch.object(size_inventory, 'WORKER_CERTIFICATE_SHA256', '0'*64):
            with self.assertRaisesRegex(ValueError, 'worker certificate provenance bytes changed'):
                size_inventory.check_tools(root, tools, repository, LANDING_TRANSITION_BASE,
                    size_guard.git, size_guard.candidate_bytes, sealed, size_guard.count,
                    size_guard.BYTE_LIMIT, transition_base=LANDING_TRANSITION_BASE)

    def test_environment_does_not_enable_migration_in_check(self):
        root = Path(__file__).resolve().parents[2]
        repository = Path(os.environ.get('PILOT_SIZE_GIT_ROOT', root))
        with patch.dict(os.environ, {'PILOT_SIZE_BOOTSTRAP_MIGRATION': '1'}):
            with self.assertRaisesRegex(ValueError, 'requires --migration'):
                check(root, LANDING_TRANSITION_BASE, migration=False, git_root=repository)

    def test_check_calls_vendor_seal_with_transition_base(self):
        root = Path(__file__).resolve().parents[2]
        repository = Path(os.environ.get('PILOT_SIZE_GIT_ROOT', root))
        with patch('sup.checks.size_guard.vendor_seal', wraps=vendor_seal) as seal:
            check(root, LANDING_TRANSITION_BASE, migration=True, git_root=repository)
        seal.assert_called_once()
        self.assertEqual(seal.call_args.kwargs['transition_base'], LANDING_TRANSITION_BASE)

    def test_check_rejects_skipped_vendor_seal_result(self):
        root = Path(__file__).resolve().parents[2]
        repository = Path(os.environ.get('PILOT_SIZE_GIT_ROOT', root))
        with patch('sup.checks.size_guard.vendor_seal', return_value=None):
            errors, _ = check(root, LANDING_TRANSITION_BASE, migration=True, git_root=repository)
        self.assertTrue(any('unsealed vendor member' in error for error in errors), errors)

    def test_trusted_qualification_overwrites_inherited_migration_flag(self):
        from sup.tests.test_landing import Landing, report, land
        repository = Path(os.environ.get('PILOT_SIZE_GIT_ROOT', Path(__file__).resolve().parents[2]))
        fixture = Landing(); fixture.setUp()
        try:
            stage, source = fixture.stage, fixture.tree
            for base, expected, inherited in (
                (LANDING_TRANSITION_BASE, '1', '0'),
                (ORDINARY_POLICY_BASE, '0', '1'),
            ):
                evidence = fixture.root/('evidence-'+expected)
                observed = []
                report_path = evidence/'private/e2e-report.json'
                def execute(command, **kwargs):
                    observed.append(kwargs['env']['PILOT_SIZE_BOOTSTRAP_MIGRATION'])
                    if 'e2e/run.sh' in str(command):
                        report_path.parent.mkdir(parents=True, exist_ok=True)
                        report_path.write_text(json.dumps(report(stage)))
                    return subprocess.CompletedProcess(command, 0)
                with patch.dict(os.environ, {'PILOT_SIZE_BOOTSTRAP_MIGRATION': inherited}), \
                     patch.object(land, 'check_companions'), \
                     patch.object(land.subprocess, 'run', side_effect=execute):
                    land.qualify(stage, evidence, {}, source_root=source, trusted_base=base)
                self.assertEqual(observed, [expected, expected])
        finally:
            fixture.cleanup()

    def test_only_exact_transition_base_may_migrate(self):
        root = Path(__file__).resolve().parents[2]
        repository = Path(os.environ.get('PILOT_SIZE_GIT_ROOT', root))
        inventory = base_inventory(repository, TEXT_MIGRATION_ANCHOR)
        raw = (root/'sup/checks/other-text-debt.json').read_bytes()
        rows = json.loads(raw)['exceptions']
        prior = {name: value for name, value in inventory.items()}
        candidate = dict(version=2, byte_limit=262144, exceptions=rows)
        self.assertEqual(len(validate_text_debt(candidate, prior, None,
                                                migration_inventory=inventory)), len(rows))
        for index, field in enumerate(('path', 'base_blob', 'count', 'bytes', 'sha256')):
            changed = [dict(row) for row in rows]
            row = changed[index % len(changed)]
            row[field] = 'wrong' if isinstance(row[field], str) else row[field] + 1
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_text_debt(dict(candidate, exceptions=changed), prior, None,
                                   migration_inventory=inventory)
        transition_errors, _ = check(root, LANDING_TRANSITION_BASE, migration=True,
                                     git_root=repository)
        self.assertEqual(transition_errors, [])
        with self.assertRaisesRegex(ValueError, 'text debt not frozen against trusted base'):
            check(root, BOOTSTRAP_BASE, migration=True, git_root=repository)
        with self.assertRaisesRegex(ValueError, 'restricted'):
            check(root, ORDINARY_POLICY_BASE, migration=True,
                  git_root=repository)

    def test_vendor_manifest_origin_is_exact_and_members_remain_sealed(self):
        origin = 'c58ef4f0e47e44b8aa11c710df8706de70923bfb'
        payload = b'vendor\n'
        expected = dict(sha256=hashlib.sha256(payload).hexdigest(), executable=True)
        manifest = json.dumps(dict(schema=1, files={'vendor.sh': expected}),
                              separators=(',', ':')).encode()
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as temp:
            root = Path(temp); (root/'companion').mkdir()
            (root/'companion/manifest.json').write_bytes(manifest)
            member=root/'companion/vendor.sh'; member.write_bytes(payload); member.chmod(0o755)
            def git(_repo, *args):
                if args[0] == 'show' and args[1] == origin+':companion/manifest.json': return manifest
                raise ValueError('unexpected manifest provenance')
            self.assertEqual(vendor_seal(root, root, LANDING_TRANSITION_BASE, git,
                                         lambda _root, name: (root/name).read_bytes(),
                                         transition_base=LANDING_TRANSITION_BASE), {'vendor.sh': expected})
            with self.assertRaises(ValueError):
                vendor_seal(root, root, ORDINARY_POLICY_BASE, git,
                            lambda _root, name: (root/name).read_bytes(),
                            transition_base=LANDING_TRANSITION_BASE)
            member.write_bytes(b'changed\n')
            with self.assertRaisesRegex(ValueError, 'sealed vendor member'):
                vendor_seal(root, root, LANDING_TRANSITION_BASE, git,
                            lambda _root, name: (root/name).read_bytes(),
                            transition_base=LANDING_TRANSITION_BASE)


if __name__ == '__main__':
    unittest.main()
