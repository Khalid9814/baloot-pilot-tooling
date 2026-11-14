"""Landing: archives methods; dependencies resolve through the public entry."""


class ArchivesMethods:
    def test_archive_inventory_streams_file_hash(self):
        path=self.root/'large.bak';raw=b'archive\x00bytes'*200000
        path.write_bytes(raw)
        with self._test_api.patch.object(self._test_api.Path,'read_bytes',side_effect=AssertionError('whole-file read')):
            row=self._test_api.land.archive_inventory(path)['.']
        self.assertEqual(row,dict(type='file',mode=path.stat().st_mode & 0o7777,
                                  bytes=len(raw),sha256=self._test_api.land.digest(raw)))

    def test_archive_dry_run_apply_idempotence_hashes_and_runtime_inodes(self):
        import fcntl
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        evidence=tools/self._test_api.land.ARCHIVE_TREES[0];evidence.mkdir()
        (evidence/'run.log').write_bytes(b'log\x00bytes')
        (evidence/'replay.py').write_text('historical code')
        (tools/'devtools/a.bak-1').write_bytes(b'old')
        for name,kind in self._test_api.land.COMPANION_RUNTIME.items():
            path=tools/name;path.parent.mkdir(parents=True,exist_ok=True)
            if kind=='directory':path.mkdir();path=path/'port-5432.lock'
            path.touch()
        lock=tools/'localci/.locks/port-5432.lock'
        with lock.open('rb') as held:
            fcntl.flock(held,fcntl.LOCK_EX|fcntl.LOCK_NB);inode=lock.stat().st_ino
            before=self._test_api.land.inventory(tools)
            plan=self._test_api.land.prepare_bootstrap(tools)
            self.assertEqual(plan['files'],3);self.assertEqual(plan['bytes'],len(b'log\x00bytesoldhistorical code'))
            self.assertEqual(self._test_api.land.inventory(tools),before)
            self.assertFalse((tools/'ap3-landed').exists())
            applied=self._test_api.land.prepare_bootstrap(tools,True)
            manifest=self._test_api.json.loads((self._test_api.Path(applied['archive'])/'manifest.json').read_text())
            for item in manifest['items']:
                self.assertEqual(self._test_api.land.archive_inventory(self._test_api.Path(applied['archive'])/'members'/item['path']),item['members'])
                self.assertFalse((tools/item['path']).exists())
            self.assertEqual(self._test_api.land.prepare_bootstrap(tools,True)['relocations'],0)
            self.assertEqual(lock.stat().st_ino,inode)
            # Parent exchange retains the actual held inode as runtime custody.
            self.deployment.mkdir();(self.deployment/'current').symlink_to(self.stage)
            self._test_api.land.finish_bootstrap(self.deployment,live,{n:str(tools/n) for n in self._test_api.land.ALIAS_DIRS})
            self.assertEqual((self.deployment/'bootstrap-companions/localci/.locks/port-5432.lock').stat().st_ino,inode)
            with (self.deployment/'bootstrap-companions/localci/.locks/port-5432.lock').open('rb') as contender:
                with self.assertRaises(BlockingIOError):fcntl.flock(contender,fcntl.LOCK_EX|fcntl.LOCK_NB)

    def test_archive_resume_after_interruption_and_refuse_changed_or_symlink(self):
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        (tools/'devtools/one.bak').write_bytes(b'one')
        (tools/'devtools/two.bak').write_bytes(b'two')
        rename=self._test_api.land.relocate;calls=[]
        def interrupted(*args):
            calls.append(args)
            if len(calls)==2:raise OSError('injected interruption')
            return rename(*args)
        with self._test_api.patch.object(self._test_api.land,'relocate',side_effect=interrupted):
            with self.assertRaisesRegex(OSError,'injected'):self._test_api.land.prepare_bootstrap(tools,True)
        result=self._test_api.land.prepare_bootstrap(tools)
        self.assertEqual(result['files'],2)
        self._test_api.land.prepare_bootstrap(tools,True)
        self.assertEqual(self._test_api.land.prepare_bootstrap(tools)['files'],0)
        (tools/'devtools/unsafe.bak').symlink_to(self.tree/'source.py')
        with self.assertRaisesRegex(ValueError,'symlink'):self._test_api.land.prepare_bootstrap(tools,True)

    def test_hidden_code_dependencies_are_qualified_and_archives_are_explicit(self):
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        (self.tree/'rules').mkdir();(self.tree/'rules/standing-lessons.md').write_text('rules')
        for name in ('devtools/.hidden/config.json','devtools/node_modules/pkg/index.js',
                     'sknana-tools/.settings'):
            path=tools/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('code bytes')
        archive=tools/self._test_api.land.ARCHIVE_TREES[0];archive.mkdir();(archive/'old.py').write_text('historical')
        with self.assertRaises(self._test_api.land.Prerequisites):self.bootstrap_check(fixture)
        dest=self.root/'assembly';self._test_api.land.copy_candidate(self.tree,tools,dest)
        for name in ('devtools/.hidden/config.json','devtools/node_modules/pkg/index.js','sknana-tools/.settings'):
            self.assertEqual((dest/'codex-tasks'/name).read_text(),'code bytes')
        self.assertFalse((dest/'codex-tasks'/self._test_api.land.ARCHIVE_TREES[0]).exists())

    def test_bootstrap_checks_runtime_types_and_companion_mounts(self):
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        (tools/'localci/.locks').write_text('wrong type')
        with self.assertRaisesRegex(ValueError,'runtime-type'):self.bootstrap_check(fixture)
        (tools/'localci/.locks').unlink()
        with self._test_api.patch.object(self._test_api.land.os.path,'ismount',side_effect=lambda p:p==tools/'devtools'):
            with self.assertRaisesRegex(ValueError,'companion-device'):self.bootstrap_check(fixture)

    def test_bootstrap_preflights_runtime_device_mount_and_symlink(self):
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        state=live/'baloot-state';state.mkdir()
        original=self._test_api.Path.stat
        def foreign(path,*args,**kwargs):
            row=original(path,*args,**kwargs)
            if path==state:
                values=list(row);values[2]=row.st_dev+1
                return self._test_api.os.stat_result(values)
            return row
        with self._test_api.patch.object(self._test_api.Path,'stat',foreign):
            with self.assertRaisesRegex(ValueError,'crosses filesystem'):self.bootstrap_check(fixture)
        with self._test_api.patch.object(self._test_api.land.os.path,'ismount',side_effect=lambda path:path==state):
            with self.assertRaisesRegex(ValueError,'mounted'):self.bootstrap_check(fixture)
        state.rmdir();state.symlink_to(self.root/'foreign-state')
        with self.assertRaisesRegex(ValueError,'runtime symlink'):self.bootstrap_check(fixture)
        self.assertFalse(live.is_symlink());self.assertFalse(self.deployment.exists())
