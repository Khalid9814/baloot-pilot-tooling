"""Candidate-owned companions: import, evidence-only transition and no fallback."""
import collections
from sup.cmdlink.source import read_cmdlink
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'sup'))
import landing as land

FIXTURE=ROOT/'sup/tests/fixtures/ci0'


class Companion(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.tree=self.root/'candidate';self.tree.mkdir()
        self.git('init','-q')
        (self.tree/'rules').mkdir();(self.tree/'rules/standing-lessons.md').write_text('fixture\n')
        self.git('add','.')
        self.git('-c','user.name=fixture','-c','user.email=fixture@example.invalid',
                 '-c','commit.gpgsign=false','commit','-qm','fixture')
        self.git('update-ref','refs/heads/tooling',self.git('rev-parse','HEAD'))
        self.base=self.git('rev-parse','HEAD')
        self.tools=self.root/'source'
        for name in land.COMPANION_DIRS:(self.tools/name).mkdir(parents=True)
        for name in ('devtools/source.py','conductor/playbook.yaml','localci/data.json',
                     'sknana-tools/.hidden/config','heavy.sh'):
            p=self.tools/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('fixture bytes\n')
        (self.tools/'heavy.sh').chmod(0o755)

    def git(self,*args):return land.git(self.tree,*args)

    def candidate(self):
        shutil.copytree(self.tools,self.tree/'companion')
        manifest=dict(schema=1,files=land.companion_inventory(self.tools),
                      source_generation='a'*64,transition=dict(removed={},added={},changed={}))
        land.save(self.tree/'companion/manifest.json',manifest)
        return manifest

    def test_selection_equals_historical_copy_candidate_contract(self):
        # Independent expression of the pre-import classifier/copy contract.
        for name in ('devtools/keep.txt','devtools/.dot/input','devtools/node_modules/pkg/a.js',
                     'conductor/data.restore','localci/daemon.pid','localci/state.state.json',
                     'devtools/old.bak/a','devtools/__pycache__/x.pyc',
                     'sknana-tools/.cmdlink.sh.safe-edit.lock'):
            p=self.tools/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('fixture\n')
        # A dangling excluded archive must be pruned without opening its target.
        evidence=Path('conductor')/'evidence'
        (self.tools/evidence).symlink_to(self.root/'not-readable',target_is_directory=True)
        expected={}
        for directory in land.COMPANION_DIRS:
            for p in (self.tools/directory).rglob('*'):
                rel=p.relative_to(self.tools);inner=p.relative_to(self.tools/directory)
                if land.companion_class(rel) in ('archive','runtime'):continue
                if p.is_file() and not land.mutable_member(inner):
                    expected[rel.as_posix()]=dict(sha256=land.digest(p.read_bytes()),executable=bool(p.stat().st_mode & 0o111))
        expected['heavy.sh']=dict(sha256=land.digest((self.tools/'heavy.sh').read_bytes()),executable=True)
        self.assertEqual(land.companion_inventory(self.tools),expected)
        land.copy_candidate(self.tree,self.tools,self.root/'legacy')
        emitted=land.inventory(self.root/'legacy/codex-tasks')
        emitted={n:r for n,r in emitted.items() if land.companion_class(Path(n))!='runtime'}
        self.assertEqual(emitted,expected)
        self.assertFalse((self.root/'legacy/codex-tasks'/evidence).exists())
        # Mutable exclusions never weaken the old symlink rejection, even for
        # descendants that are not shipped.
        for name in ('conductor/daemon.pid','conductor/worker.lock/child'):
            p=self.tools/name;p.parent.mkdir(parents=True,exist_ok=True)
            p.symlink_to(self.root/'missing')
            with self.assertRaisesRegex(ValueError,'companion symlink'):land.companion_members(self.tools)
            p.unlink()

    def test_import_reproducible_using_sealed_metadata_without_archive_reads(self):
        files=land.companion_inventory(self.tools)
        removed={str(Path('conductor')/'evidence/old.json'):dict(sha256='b'*64,executable=False)}
        baseline={**files,**removed}
        manifest={'codex-tasks/'+n:r for n,r in baseline.items()}
        commit=self.git('rev-parse','HEAD');sha=land.digest(land.encoded(manifest))
        identity=land.digest(land.encoded(dict(commit=commit,manifest=sha)))
        deployment=self.root/'deployment';generation=deployment/'generations'/identity
        generation.mkdir(parents=True);shutil.move(self.tools,generation/'codex-tasks')
        self.tools=generation/'codex-tasks'
        land.save(generation/'generation.json',dict(generation='c'*64,commit=commit))
        (deployment/'receipts').mkdir()
        land.save(deployment/'receipts'/(identity+'.json'),dict(generation=identity,manifest=manifest,manifest_sha256=sha,commit=commit))
        adjudication=self.root/'screen-adjudication-ci0r2.md';adjudication.write_text('accepted fixture rows\n')
        accepted=json.loads((ROOT/'companion/manifest.json').read_text())['screening']['candidates']
        rows=self.root/'rows.json';rows.write_text(json.dumps(accepted))
        a=land.import_companions(self.tools,self.root/'a',adjudication,rows)
        b=land.import_companions(self.tools,self.root/'b',adjudication,rows)
        self.assertEqual(land.inventory(self.root/'a'),land.inventory(self.root/'b'))
        self.assertEqual(a,b);self.assertEqual(a['files'],files)
        self.assertEqual(a['source_generation'],identity)
        self.assertEqual(a['transition']['removed'],removed)
        self.assertEqual(len(a['screening']['candidates']),29)
        self.assertEqual(a['screening']['gitleaks'],[dict(path='localci/pg_provenance.py',line=16,rule='generic-api-key')])

    def test_real_import_equals_manifest_and_exact_live_evidence_only_diff(self):
        record=land.checked_companion(ROOT)
        self.assertEqual(record['files'],land.companion_inventory(ROOT/'companion'))
        overrides=set(land.COMPANION_OVERRIDES.values())
        baseline=json.loads((FIXTURE/'live-companion-inventory.json').read_text())
        baseline={n:r for n,r in baseline.items() if land.companion_class(Path(n))!='runtime'}
        imported={**record['files'],**record['transition']['removed']}
        self.assertEqual(baseline.keys(),imported.keys())
        self.assertEqual({n:r for n,r in baseline.items() if n not in overrides},
                         {n:r for n,r in imported.items() if n not in overrides})
        self.assertEqual(len(record['transition']['removed']),68)
        self.assertTrue(all(n.startswith(str(Path('conductor')/'evidence')+'/') for n in record['transition']['removed']))
        self.assertEqual((record['transition']['added'],record['transition']['changed']),({},{}))
        self.assertEqual(collections.Counter(n.split('/')[0] for n in record['files']),
                         {'devtools':98,'conductor':57,'localci':19,'sknana-tools':8,'heavy.sh':1})
        # Full candidate generation is identical via the legacy explicit-source
        # copier and the candidate-only validated entrypoint. Archived bytes are
        # never materialized: their sealed metadata above proves the exact diff.
        shutil.copytree(ROOT/'companion',self.tree/'companion')
        shutil.copytree(ROOT/'sup/cmdlink',self.tree/'sup/cmdlink')
        for source,target in land.COMPANION_OVERRIDES.items():
            out=self.tree/source;out.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/source,out)
            # Candidate overrides may evolve independently of the vendored copy.
            mirror=self.tree/'companion'/target
            out.write_bytes(out.read_bytes()+b'\n# candidate override fixture\n')
            out.chmod(stat.S_IMODE(mirror.stat().st_mode)^0o100)
            self.assertNotEqual(out.read_bytes(),mirror.read_bytes())
            self.assertNotEqual(stat.S_IMODE(out.stat().st_mode),stat.S_IMODE(mirror.stat().st_mode))
        land.copy_candidate(self.tree,ROOT/'companion',self.root/'old')
        land.assemble_candidate(self.tree,self.root/'new')
        self.assertEqual(land.inventory(self.root/'old'),land.inventory(self.root/'new'))
        actual=land.inventory(self.root/'new/codex-tasks')
        removed=record['transition']['removed']
        live=json.loads((FIXTURE/'live-companion-inventory.json').read_text())
        expected={**actual,**removed}
        # Exact membership in both directions, with byte/mode equality for
        # vendored members only. Override contents belong to the candidate.
        self.assertEqual(expected.keys(),live.keys())
        self.assertEqual({n:r for n,r in expected.items() if n not in overrides},
                         {n:r for n,r in live.items() if n not in overrides})
        for source,target in land.COMPANION_OVERRIDES.items():
            candidate=self.tree/source;assembled=self.root/'new/codex-tasks'/target
            expected_bytes=read_cmdlink(candidate).encode() if candidate.name=='cmdlink-worker.sh' else candidate.read_bytes()
            self.assertEqual(expected_bytes,assembled.read_bytes())
            self.assertTrue(assembled.read_bytes().endswith(b'# candidate override fixture\n'))
            self.assertEqual(stat.S_IMODE(candidate.stat().st_mode),stat.S_IMODE(assembled.stat().st_mode))

    def test_missing_modified_extra_mode_and_symlink_fail_closed(self):
        self.candidate();path=self.tree/'companion/devtools/source.py'
        original=path.read_bytes()
        mutations=('missing','modified','extra','mode','symlink','excluded')
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                if mutation=='missing':path.unlink()
                if mutation=='modified':path.write_bytes(original+b'edit')
                if mutation=='extra':(path.parent/'extra').touch()
                if mutation=='mode':path.chmod(0o755)
                if mutation=='symlink':path.unlink();path.symlink_to(self.tools/'devtools/source.py')
                if mutation=='excluded':(path.parent/'junk.bak').touch()
                with self.assertRaises((ValueError,OSError)):
                    land.assemble_candidate(self.tree,self.root/('bad-'+mutation))
                self.assertFalse((self.root/('bad-'+mutation)).exists())
                if path.is_symlink():path.unlink()
                path.write_bytes(original);path.chmod(0o644)
                (path.parent/'extra').unlink(missing_ok=True);(path.parent/'junk.bak').unlink(missing_ok=True)

    def test_no_live_fallback_or_external_cli_source(self):
        with patch.dict(os.environ,{'PILOT_TEST_TOOLS_ROOT':str(self.tools)}),patch.object(land,'copy_candidate') as copy:
            with self.assertRaises(OSError):land.assemble_candidate(self.tree,self.root/'assembly')
            copy.assert_not_called()
        self.candidate();self.git('add','.');self.git('-c','user.name=fixture','-c','user.email=fixture@example.invalid','-c','commit.gpgsign=false','commit','-qm','candidate fixture')
        with patch.object(land,'verify_active',return_value=self.root/'active'),patch.object(land,'qualify') as qualify, \
             patch.object(land,'expected_policy',return_value={}), \
             patch.object(land,'copy_candidate',side_effect=ValueError('stop at candidate-only copy')) as copy:
            rc=land.main([str(self.tree),'--dry-run','--tools-root',str(self.tools),
                          '--deployment',str(self.root/'deployment'),'--evidence',str(self.root/'logs')])
            self.assertEqual(rc,1);qualify.assert_not_called()
            self.assertEqual(copy.call_args.args[:2],(self.tree,self.tree/'companion'))
        # The legacy explicit-source seam must never select production input.
        with patch.object(land,'assemble_candidate',return_value='validated') as assemble, \
             patch.object(land,'_copy_candidate',side_effect=AssertionError('legacy seam used')):
            self.assertEqual(land.copy_candidate(self.tree,self.tree/'companion',self.root/'validated'),'validated')
            assemble.assert_called_once_with(self.tree,self.root/'validated')
        with patch.dict(os.environ,{'PILOT_TEST_TOOLS_ROOT':str(self.tools)}):
            land.assemble_candidate(self.tree,self.root/'candidate-only')
        self.assertEqual(land.companion_inventory(self.root/'candidate-only/codex-tasks'),land.companion_inventory(self.tools))

    def test_first_transition_precedes_any_qualification_execution(self):
        self.candidate();land.assemble_candidate(self.tree,self.root/'stage')
        with patch.object(land,'check_unit_launchers') as launch,patch.object(land,'check_companions') as smoke:
            with self.assertRaises(OSError):
                land.qualify(self.root/'stage',self.root/'logs',{},self.root/'wrong-generation',source_root=self.tree,trusted_base=self.base)
            launch.assert_not_called();smoke.assert_not_called()

    def transition_fixture(self):
        record=self.candidate();active=self.root/'deployment/generations'/('c'*64)
        active.mkdir(parents=True);shutil.copytree(self.tools,active/'codex-tasks')
        removed={str(Path('conductor')/'evidence/old'):dict(sha256='b'*64,executable=False)}
        record['transition']['removed']=removed
        land.save(self.tree/'companion/manifest.json',record)
        receipt=dict(manifest={'codex-tasks/'+n:r for n,r in {**record['files'],**removed}.items()})
        receipt_path=active.parent.parent/'receipts'/(active.name+'.json');receipt_path.parent.mkdir()
        land.save(receipt_path,receipt)
        return record,active,receipt_path

    def test_first_transition_accepts_identical_bytes_from_different_named_generation(self):
        record,active,_=self.transition_fixture()
        self.assertNotEqual(active.name,record['source_generation'])
        result=land.check_companion_transition(self.tree,active)
        self.assertEqual(result['observed_live_generation'],active.name)
        self.assertEqual(result['source_generation'],record['source_generation'])
        # Provenance never gates the transition.
        record['source_generation']='d'*64
        land.save(self.tree/'companion/manifest.json',record)
        land.check_companion_transition(self.tree,active)

    def test_first_transition_records_observed_generation_before_qualification(self):
        record,active,_=self.transition_fixture()
        land.assemble_candidate(self.tree,self.root/'stage')
        with patch.object(land,'check_unit_launchers',side_effect=ValueError('stop after transition')):
            with self.assertRaisesRegex(ValueError,'stop after transition'):
                land.qualify(self.root/'stage',self.root/'logs',{},active,source_root=self.tree,trusted_base=self.base)
        result=json.loads((self.root/'logs/companion-transition.json').read_text())
        self.assertEqual(result['observed_live_generation'],active.name)
        self.assertEqual(result['source_generation'],record['source_generation'])
        self.assertEqual(result['mode'],'reviewed-archive-removal')

    def test_first_transition_refuses_live_byte_mode_added_and_missing_members(self):
        record,active,receipt_path=self.transition_fixture()
        original_receipt=json.loads(receipt_path.read_text())
        path=active/'codex-tasks/devtools/source.py';original=path.read_bytes()
        for mutation in ('byte','mode','added','missing'):
            # Even a matching receipt for the changed live bytes must refuse.
            for reseal in (False,True):
                with self.subTest(mutation=mutation,reseal=reseal):
                    if mutation=='byte':path.write_bytes(bytes([original[0]^1])+original[1:])
                    if mutation=='mode':path.chmod(0o755)
                    if mutation=='added':(path.parent/'added.py').write_text('added\n')
                    if mutation=='missing':path.unlink()
                    if reseal:
                        baseline={**land.companion_inventory(active/'codex-tasks'),**record['transition']['removed']}
                        land.save(receipt_path,dict(manifest={'codex-tasks/'+n:r for n,r in baseline.items()}))
                    with self.assertRaisesRegex(ValueError,'differs beyond reviewed archive removal'):
                        land.check_companion_transition(self.tree,active)
                    path.write_bytes(original);path.chmod(0o644)
                    (path.parent/'added.py').unlink(missing_ok=True)
                    land.save(receipt_path,original_receipt)

    def test_first_transition_refuses_unreviewed_diff(self):
        record,active,receipt_path=self.transition_fixture()
        receipt=json.loads(receipt_path.read_text())
        for mutation in ('unreviewed-removal','added','changed','override','archive-hash','archive-missing','archive-added'):
            with self.subTest(mutation=mutation):
                changed=json.loads(json.dumps(record))
                if mutation=='unreviewed-removal':changed['transition']['removed']['devtools/other']=dict(sha256='d'*64,executable=False)
                if mutation in ('added','changed'):changed['transition'][mutation]={'devtools/other':{}}
                if mutation=='override':
                    p=self.tree/'sup/cmdlink-worker.sh';p.parent.mkdir(exist_ok=True);p.write_text('unexpected override')
                altered=json.loads(json.dumps(receipt))
                archived='codex-tasks/'+next(iter(record['transition']['removed']))
                if mutation=='archive-hash':altered['manifest'][archived]['sha256']='e'*64
                if mutation=='archive-missing':del altered['manifest'][archived]
                if mutation=='archive-added':altered['manifest'][archived+'-extra']=altered['manifest'][archived]
                land.save(receipt_path,altered)
                land.save(self.tree/'companion/manifest.json',changed)
                with self.assertRaises((ValueError,KeyError)):land.check_companion_transition(self.tree,active)
                (self.tree/'sup/cmdlink-worker.sh').unlink(missing_ok=True)
        # Later generations remain candidate-owned and need no live-byte import.
        land.save(self.tree/'companion/manifest.json',record)
        (active/'baloot-autopilot3/companion').mkdir(parents=True)
        (active/'baloot-autopilot3/companion/manifest.json').write_text('{}')
        land.check_companion_transition(self.tree,active)

    def assert_no_archived_evidence_consumers(self,root):
        # Read-only grep of pilot, companion source and tests. Metadata fixtures
        # list the intentional removals; production references may only classify
        # those names, never consume their contents.
        needle=str(Path('conductor')/'evidence')
        allowed={"'conductor/evidence')",
                 "removed={n:r for n,r in baseline.items() if n.startswith('conductor/evidence/')}",
                 "if (not removed or any(not n.startswith('conductor/evidence/') for n in removed) or"}
        # Build allowed text without this test introducing a consumer reference.
        hits=[];consumers=[]
        excluded={'companion/manifest.json','sup/tests/fixtures/ci0/live-companion-inventory.json',
                  Path(__file__).resolve().relative_to(ROOT).as_posix()}
        def failed(error):raise error
        for parent,dirs,files in os.walk(root,onerror=failed,followlinks=False):
            dirs[:]=[d for d in dirs if d not in ('.git','evidence','__pycache__')]
            for name in sorted(files):
                path=Path(parent)/name;relative=path.relative_to(root).as_posix()
                if relative in excluded or relative=='.git' or path.suffix=='.pyc':continue
                data=path.read_text(errors='replace')
                if relative.startswith('companion/') and name not in ('manifest.json','FILES.txt') and 'FILES.txt' in data:
                    consumers.append(relative)
                for number,text in enumerate(data.splitlines(),1):
                    if needle not in text:continue
                    # This unchanged historical filename inventory is data,
                    # not code. Nothing in companion source may consume it.
                    if relative=='companion/conductor/FILES.txt':
                        record=json.loads((root/'companion/manifest.json').read_text())
                        self.assertEqual(land.digest(path.read_bytes()),record['files']['conductor/FILES.txt']['sha256'])
                        continue
                    if relative in ('sup/landing.py','sup/landing_parts/inventory.py') and text.strip() in allowed:continue
                    hits.append(relative+':'+str(number))
        self.assertEqual(hits,[])
        self.assertEqual(consumers,[])

    def test_nothing_depends_on_archived_evidence(self):
        self.assert_no_archived_evidence_consumers(ROOT)

    def test_archive_search_ignores_planted_bytecode(self):
        reference=str(Path('conductor')/'evidence/old.json')
        for name in ('companion/__pycache__/consumer.py', 'companion/consumer.pyc'):
            path=self.tree/name;path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(b'\x00\xff'+reference.encode())
        self.assert_no_archived_evidence_consumers(self.tree)

    def test_archive_search_fails_on_planted_references(self):
        # Exercise the same assertion used on the real tree, without external tools.
        for reference in (str(Path('conductor')/'evidence/old.json'),'FILES.txt'):
            with self.subTest(reference=reference):
                path=self.tree/'companion/.hidden/consumer.py';path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text('open('+repr(reference)+')\n')
                with self.assertRaises(AssertionError):self.assert_no_archived_evidence_consumers(self.tree)
                path.unlink()
                self.assert_no_archived_evidence_consumers(self.tree)


if __name__=='__main__':unittest.main()
