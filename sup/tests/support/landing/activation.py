"""Landing: activation methods; dependencies resolve through the public entry."""


class ActivationMethods:
    def test_retained_notification_outbox_upgrades_raw_manager_command(self):
        from owner_requests import Requests,publish_question
        state=self.root/'state';state.mkdir();queue=Requests(state,100)
        with queue.transaction():
            queue.save(dict(active=dict(kind='MERGE-APPROVAL',pr=7,head='a'*40,
                requested=100,attempt=1),retired=[],ruleset_next=None))
        legacy='/home/khalid/work/baloot-autopilot3/sup/wake-supervisor.sh'
        with self._test_api.patch('owner_requests.time.time',return_value=100),self._test_api.patch('owner_requests.subprocess.run',return_value=self._test_api.subprocess.CompletedProcess([],0)) as dispatch:
            publish_question(self.root/'outbox','private question','private-key',
                             ['systemd-run','--user','--collect','--quiet','bash',legacy],state=state)
        argv=dispatch.call_args.args[0];index=argv.index('/usr/bin/python3')
        self.assertEqual(argv[index:index+4],['/usr/bin/python3','-B',
            '/home/khalid/work/baloot-autopilot3/sup/run-landed.py','sup/wake-supervisor.sh'])
        self.assertNotIn(legacy,argv)
        self.assertIn('--property=RuntimeMaxSec=25',argv)

    def test_launcher_opens_production_locks_and_logs_but_refuses_source_write(self):
        live=self.root/'live';live.symlink_to(self.deployment/'current/baloot-autopilot3')
        slot_line=next(line for line in self._test_api.read_prep((self._test_api.SUP.parent/'prep.sh')).splitlines()
                       if line.startswith('exec ') and '.prep-$SLOT.lock' in line)
        watchdog_lines=[line for line in (self._test_api.SUP.parent/'watchdog.sh').read_text().splitlines()
                        if self._test_api.re.match(r'\s*exec [89]>',line)]
        script='set -eu\nA=$LIVE; D=$LIVE; SLOT=23\n'+slot_line+'\nflock -n 9\nexec 9>&-\n'
        script+='\n'.join(watchdog_lines)+'\nexec 8>&-; exec 9>&-\n'
        script+='for name in '+ ' '.join(self._test_api.land.RUNTIME_FILES)+'; do printf runtime >> "$LIVE/$name"; done\n'
        script+='if printf unlanded > "$LIVE/prep.sh" 2>/dev/null; then exit 99; fi\n'
        (self.stage/'baloot-autopilot3/baloot.sh').write_text(script)
        (self.stage/'baloot-autopilot3/autoreview').mkdir()
        for name in ('baloot-state','baloot-runs'):(self.stage/'baloot-autopilot3'/name).mkdir()
        for name in self._test_api.land.RUNTIME_FILES:
            path=self.stage/'baloot-autopilot3'/name;path.parent.mkdir(parents=True,exist_ok=True);path.touch()
        self._test_api.land.activate(self.stage,self._test_api.receipt(self.stage),self.deployment,self.tree,self.base,self.base,sync_queue=self.sync)
        child=self._test_api.subprocess.run([self._test_api.sys.executable,str(self._test_api.SUP/'run-landed.py'),'--deployment',str(self.deployment),
                              '--tooling',str(self.tree/'.git'),'--live',str(live),'baloot.sh'],
                             env=dict(self._test_api.os.environ,LIVE=str(live)),capture_output=True,text=True,timeout=15)
        self.assertEqual(child.returncode,0,child.stderr)
        self.assertTrue((self.deployment/'runtime/.prep-23.lock').is_file())
        for name in self._test_api.land.RUNTIME_FILES:self.assertEqual((self.deployment/'runtime'/name).read_text(),'runtime')
        self.assertEqual((live/'prep.sh').read_text(),'old complete generation\n')

    def test_companion_runtime_bind_uses_original_held_lock_inode(self):
        import fcntl
        live=self.root/'live';live.symlink_to(self.deployment/'current/baloot-autopilot3')
        pilot=self.stage/'baloot-autopilot3'
        (pilot/'autoreview').mkdir()
        for name in ('baloot-state','baloot-runs'):(pilot/name).mkdir()
        for name in self._test_api.land.RUNTIME_FILES:
            path=pilot/name;path.parent.mkdir(parents=True,exist_ok=True);path.touch()
        lock=self.deployment/'bootstrap-companions/localci/.locks/port-5432.lock'
        lock.parent.mkdir(parents=True);lock.touch();inode=lock.stat().st_ino
        (pilot/'governor.py').write_text("""import os,fcntl
from pathlib import Path
p=Path(os.environ['PILOT_TEST_TOOLS_ROOT'])/'localci/.locks/port-5432.lock'
assert p.stat().st_ino==int(os.environ['LOCK_INODE'])
with p.open('a') as f:
 try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:pass
 else:raise AssertionError('held exclusion lost')
 f.write('runtime')
with (Path(os.environ['PILOT_TEST_TOOLS_ROOT'])/'sknana-tools/.cmdlink.sh.safe-edit.lock').open('a') as f:f.write('runtime')
""")
        with lock.open('rb') as held:
            fcntl.flock(held,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self._test_api.land.activate(self.stage,self._test_api.receipt(self.stage),self.deployment,self.tree,self.base,self.base,sync_queue=self.sync)
            child=self._test_api.subprocess.run([self._test_api.sys.executable,str(self._test_api.SUP/'run-landed.py'),'--deployment',str(self.deployment),
                                  '--tooling',str(self.tree/'.git'),'--live',str(live),'governor.py'],
                                 env=dict(self._test_api.os.environ,LOCK_INODE=str(inode)),capture_output=True,text=True,timeout=15)
            self.assertEqual(child.returncode,0,child.stderr)
            self.assertEqual(lock.read_text(),'runtime')

    def test_archive_refuses_a_held_lock_even_in_historical_evidence(self):
        import fcntl
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        path=tools/'devtools/held.bak';path.write_bytes(b'held')
        with path.open('rb') as held:
            fcntl.flock(held,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaisesRegex(ValueError,'held lock'):self._test_api.land.prepare_bootstrap(tools,True)
        self.assertEqual(path.read_bytes(),b'held')
        self.assertFalse((tools/'ap3-landed').exists())

    def test_relocation_never_overwrites_an_existing_archive_member(self):
        source=self.root/'source.bak';source.write_bytes(b'preserve source')
        target=self.root/'target';target.write_bytes(b'preserve target')
        with self.assertRaises(OSError):self._test_api.land.relocate(source,target)
        self.assertEqual(source.read_bytes(),b'preserve source')
        self.assertEqual(target.read_bytes(),b'preserve target')

    def test_running_service_keeps_old_pilot_and_companion_after_pointer_switch(self):
        live=self.root/'live';live.symlink_to(self.deployment/'current/baloot-autopilot3')
        aliases=self.root/'tools';aliases.mkdir()
        companion=aliases/'devtools';companion.symlink_to(self.deployment/'current/codex-tasks/devtools')
        ready=self.root/'ready';resume=self.root/'resume'
        script='''#!/bin/bash
set -eu
touch "$READY"
while [ ! -f "$RESUME" ]; do sleep .02; done
cat "$LIVE/prep.sh" "$TOOLS/helper.py"
'''
        (self.stage/'baloot-autopilot3/baloot.sh').write_text(script)
        (self.stage/'baloot-autopilot3/autoreview').mkdir()
        for name in ('baloot-state','baloot-runs'):(self.stage/'baloot-autopilot3'/name).mkdir()
        for name in self._test_api.land.RUNTIME_FILES:
            path=self.stage/'baloot-autopilot3'/name;path.parent.mkdir(parents=True,exist_ok=True);path.touch()
        self._test_api.land.activate(self.stage,self._test_api.receipt(self.stage),self.deployment,self.tree,self.base,self.base,sync_queue=self.sync,companion_aliases={'devtools':str(companion)})
        env=dict(self._test_api.os.environ,READY=str(ready),RESUME=str(resume),LIVE=str(live),TOOLS=str(companion))
        child=self._test_api.subprocess.Popen([self._test_api.sys.executable,str(self._test_api.SUP/'run-landed.py'),'--deployment',str(self.deployment),'--tooling',str(self.tree/'.git'),'--live',str(live),'baloot.sh'],env=env,stdout=self._test_api.subprocess.PIPE,stderr=self._test_api.subprocess.PIPE,text=True)
        self.addCleanup(lambda:child.kill() if child.poll() is None else None)
        deadline=self._test_api.time.monotonic()+10
        while not ready.exists() and child.poll() is None and self._test_api.time.monotonic()<deadline:self._test_api.time.sleep(.02)
        self.assertTrue(ready.exists(),child.communicate(timeout=1) if child.poll() is not None else 'launcher deadline')
        (self.tree/'source.py').write_text('next\n');self.commit();head=self.git('rev-parse','HEAD')
        (self.stage/'baloot-autopilot3/prep.sh').write_text('new pilot\n')
        (self.stage/'codex-tasks/devtools/helper.py').write_text('new helper\n')
        self._test_api.land.activate(self.stage,self._test_api.receipt(self.stage),self.deployment,self.tree,self.base,head,sync_queue=self.sync)
        resume.touch();stdout,stderr=child.communicate(timeout=10)
        self.assertEqual(child.returncode,0,stderr)
        self.assertEqual(stdout,'old complete generation\nold helper\n')
        self.assertEqual((companion/'helper.py').read_text(),'new helper\n')
