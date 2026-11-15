"""Hosted runtime run aliases retain physical custody; no blanket link bypass."""
import json
import os
import shutil
import unittest
from unittest.mock import patch
from sup.tests import test_prep_journal as fixture

journal = fixture.journal


class RunAliasIntegration(unittest.TestCase):
    setUp = fixture.PrepJournal.setUp
    writable = fixture.PrepJournal.writable

    def make_runs(self, pilot):
        # Production bootstrap places aliases at live/baloot-{state,runs};
        # run-landed pins their code parent and binds the same runtime objects.
        runtime = self.root/'deployment/runtime';runtime.mkdir(parents=True)
        (runtime/'runs').mkdir()
        (pilot/'baloot-state').rename(runtime/'state')
        (pilot/'baloot-state').symlink_to(runtime/'state', target_is_directory=True)
        (pilot/'baloot-runs').symlink_to(runtime/'runs', target_is_directory=True)

    def test_actual_clone_select_and_repair_prompt_with_both_runtime_aliases(self):
        # Invoke the unchanged actual-consumer assertion body, including the
        # tampered-view rejection before prompt creation. No copied shell model.
        fixture.PrepJournal.test_actual_clone_select_task_and_repair_prompt_use_same_verified_capture(self)
        runs=list((self.root/'deployment/runtime/runs').iterdir());self.assertEqual(len(runs),1)
        manifest=next((runs[0]/'supervisor-journal').glob('*/capture.json'))
        binding=json.loads(manifest.read_bytes())['run']
        self.assertEqual(binding['actual'],str(runs[0]))
        self.assertEqual(binding['run']['inode'],runs[0].stat().st_ino)


class RunCustody(unittest.TestCase):
    setUp = fixture.PrepJournal.setUp
    writable = fixture.PrepJournal.writable

    def selected(self):
        root=self.root/'physical-runs';root.mkdir()
        alias=self.root/'runtime-alias';alias.symlink_to(root, target_is_directory=True)
        work=alias/'prep1.selected';(work/'repo/.autopilot').mkdir(parents=True)
        self.source.write_bytes(b'2026-11-15 #7 retained source\n')
        return work,alias,root

    def test_physical_run_binding_survives_normal_directory_content_changes(self):
        work,_,root=self.selected();token=journal.capture(self.state,work,7)
        record=json.loads((work/'supervisor-journal'/token.split(':')[0]/'capture.json').read_bytes())
        (work/'unrelated-pilot-log').write_text('normal run activity')
        self.assertIn(b'retained source',journal.render(work,token))
        self.assertEqual(record['run']['actual'],str(root/work.name))
        self.assertEqual(record['run']['run']['uid'],os.getuid())

    def test_byte_identical_foreign_run_cannot_reuse_original_capture_token(self):
        work,alias,root=self.selected();token=journal.capture(self.state,work,7)
        foreign=self.root/'foreign-runs';foreign.mkdir()
        shutil.copytree(root/work.name,foreign/work.name)
        alias.unlink();alias.symlink_to(foreign,target_is_directory=True)
        with self.assertRaisesRegex(ValueError,'capture binding'):journal.render(work,token)
        self.assertTrue((root/work.name/'supervisor-journal').exists())

    def test_byte_identical_replaced_descendants_cannot_reuse_capture_token(self):
        work,_,_=self.selected();token=journal.capture(self.state,work,7)
        for name in ('repo/.autopilot','repo'):
            with self.subTest(name=name):
                target=work/name;retained=work/('retained-'+target.name)
                target.rename(retained);shutil.copytree(retained,target)
                with self.assertRaisesRegex(ValueError,'capture binding'):journal.render(work,token)
                self.writable();shutil.rmtree(target);retained.rename(target)

    def test_run_leaf_and_descendant_links_are_refused_without_foreign_writes(self):
        for name in ('run','repo','autopilot','custody'):
            with self.subTest(name=name):
                base=self.root/name;base.mkdir();work=base/'work';(work/'repo/.autopilot').mkdir(parents=True)
                foreign=base/'foreign';foreign.mkdir()
                if name=='run':
                    shutil.rmtree(work);work.symlink_to(foreign,target_is_directory=True)
                elif name=='repo':
                    shutil.rmtree(work/'repo');(work/'repo').symlink_to(foreign,target_is_directory=True)
                elif name=='autopilot':
                    (work/'repo/.autopilot').rmdir();(work/'repo/.autopilot').symlink_to(foreign,target_is_directory=True)
                else:(work/'supervisor-journal').symlink_to(foreign,target_is_directory=True)
                with self.assertRaises((OSError,ValueError)):journal.capture(self.state,work,7)
                self.assertEqual(list(foreign.iterdir()),[])

    def test_alias_swap_during_source_capture_refuses_without_publishing_view(self):
        work,alias,root=self.selected();foreign=self.root/'foreign';(foreign/work.name/'repo/.autopilot').mkdir(parents=True)
        original=journal.source_capture
        def moved(*args):
            result=original(*args);alias.unlink();alias.symlink_to(foreign,target_is_directory=True);return result
        with patch.object(journal,'source_capture',side_effect=moved),self.assertRaisesRegex(ValueError,'alias changed'):
            journal.capture(self.state,work,7)
        for selected in (root/work.name,foreign/work.name):
            self.assertFalse((selected/'supervisor-journal').exists())
            self.assertFalse((selected/'repo/.autopilot/supervisor-journal.md').exists())

    def test_physical_run_swap_during_publication_never_writes_replacement(self):
        work,_,root=self.selected();physical=root/work.name;retained=root/'retained';original=journal.durable_at;changed=[]
        def moved(parent,name,raw):
            original(parent,name,raw)
            if not changed:
                changed.append(True);physical.rename(retained);(physical/'repo/.autopilot').mkdir(parents=True)
        with patch.object(journal,'durable_at',side_effect=moved),self.assertRaisesRegex(ValueError,'custody changed'):
            journal.capture(self.state,work,7)
        self.assertTrue(changed);self.assertEqual(list((physical/'repo/.autopilot').iterdir()),[])
        self.assertFalse((physical/'supervisor-journal').exists())
        self.assertTrue((retained/'supervisor-journal').exists())

    def test_run_swap_after_last_render_read_refuses_context_return(self):
        work,alias,root=self.selected();token=journal.capture(self.state,work,7)
        foreign=self.root/'foreign';foreign.mkdir();shutil.copytree(root/work.name,foreign/work.name)
        original=journal.read_regular;changed=[]
        def moved(path,*args,**kwargs):
            raw=original(path,*args,**kwargs)
            if path.name=='supervisor-journal.md' and not changed:
                changed.append(True);alias.unlink();alias.symlink_to(foreign,target_is_directory=True)
            return raw
        with patch.object(journal,'read_regular',side_effect=moved),self.assertRaisesRegex(ValueError,'alias changed'):
            journal.render(work,token)
        self.assertTrue(changed)

    def test_capture_directory_and_artifact_leaf_links_never_follow_foreign_bytes(self):
        work,_,_=self.selected();token=journal.capture(self.state,work,7);base=work/'supervisor-journal'/token.split(':')[0]
        foreign=self.root/'foreign';shutil.copytree(base,foreign)
        base.parent.chmod(0o700);base.rename(base.with_name('retained'))
        base.symlink_to(foreign,target_is_directory=True)
        with self.assertRaises((OSError,ValueError)):journal.render(work,token)
        base.unlink();base.with_name('retained').rename(base);base.chmod(0o700)
        raw=base/'JOURNAL.raw';raw.unlink();raw.symlink_to(foreign/'JOURNAL.raw')
        with self.assertRaises((OSError,ValueError)):journal.render(work,token)
        self.assertEqual((foreign/'JOURNAL.raw').read_bytes(),self.source.read_bytes())

    def test_foreign_uid_run_is_refused_before_source_inspection(self):
        work,_,root=self.selected();physical=root/work.name;original=journal.os.fstat
        def observed(fd):
            result=original(fd)
            if os.readlink('/proc/self/fd/'+str(fd))==str(physical):
                fields=list(result);fields[4]=os.getuid()+1;return os.stat_result(fields)
            return result
        with patch.object(journal.os,'fstat',side_effect=observed),patch.object(journal,'source_capture') as source,\
                self.assertRaisesRegex(ValueError,'unowned journal run'):
            journal.capture(self.state,work,7)
        source.assert_not_called();self.assertFalse((physical/'supervisor-journal').exists())


if __name__=='__main__':unittest.main()
