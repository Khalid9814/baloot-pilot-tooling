import json,os,socket,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))

class Runtime(unittest.TestCase):
    def test_G086_repair_ack_credit_share_incident_bound_json_verifier(self):
        from owner_continuation import verify_grant
        from sup.tests import owner_fixture
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);(state/'fixcount-7').write_text('5')
            incident='a'*64
            question='Continue repairs for Khalid9814/baloot-platform #7 after checkpoint=5 for 2 additional rounds incident sha256='+incident+'?'
            env=owner_fixture.write(state,'- 2026-11-12T00:00:00Z OWNER chat CONTINUE-7 Question: «'+question+'» Answer verbatim: «نعم»\n');env['BALOOT_OWNER_LEDGER']=env['LEDGER']
            grant=dict(operation='continue',repo='Khalid9814/baloot-platform',pr=7,checkpoint=5,allowance=2,incident_sha256=incident,evidence_url='ledger:2026-11-12T00:00:00Z')
            (state/'owner-continue-7').write_text(json.dumps(grant))
            with patch.dict(os.environ,env):
                identity,ceiling=verify_grant(state,7,5,5,incident)
                self.assertEqual(ceiling,7);self.assertEqual(len(identity),64)
                with self.assertRaises(ValueError):verify_grant(state,7,5,5,'b'*64)
                (state/'owner-continue-7').write_text('7')
                with self.assertRaises(ValueError):verify_grant(state,7,5,5,incident)

    def test_G093_terminal_task_holds_exact_packet_and_only_validated_revision_releases(self):
        from task_terminal import hold,problem,release_revision
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);raw=b'TASK_CODE: T\nEXPECTED_FILES: x.py\n'
            hold(state,raw,'terminal-no-task','incident-1')
            self.assertTrue(problem(state,raw));self.assertFalse(problem(state,b'TASK_CODE: OTHER\n'))
            revised=raw+b'OBJECTIVE: revised\n'
            self.assertTrue(problem(state,revised))
            with self.assertRaises(ValueError):release_revision(state,revised,lambda _:False)
            release_revision(state,revised,lambda _:True)
            self.assertFalse(problem(state,revised));self.assertTrue(problem(state,raw))

    def test_G093_central_terminal_custody_survives_reconciliation_and_retry_envelopes(self):
        from task_custody import reserve,update,reconcile
        from task_terminal import problem,release_revision
        from packet_retry import envelope
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);raw=b'# PRIORITY TASK\nTASK_CODE: TASK\nEXPECTED_FILES: x.py\n'
            lease=reserve(state,raw.decode(),'khalidWorks',os.getpid())
            update(state,'TASK',lease['generation'],phase='terminal-held',incident='captured incident')
            with patch('task_custody.dead',return_value=True):self.assertFalse(reconcile(state,'TASK',lambda _:False))
            with self.assertRaises(ValueError):reserve(state,raw.decode(),'khalidWorks',os.getpid())
            retry=envelope(state,raw+b'REQUEUED: 1\n',raw)
            self.assertTrue(problem(state,retry))
            with self.assertRaises(ValueError):release_revision(state,retry,lambda _:True)
            revised=raw+b'OBJECTIVE: newly validated revision\n';release_revision(state,revised,lambda _:True)
            new=reserve(state,revised.decode(),'khalidWorks',os.getpid());self.assertNotEqual(new['generation'],lease['generation'])

    def test_G093_chained_owner_resolution_can_resume_same_packet_and_revocation_retires_it(self):
        from task_terminal import hold,problem,resolve_owner,resolution_authority,digest
        from task_custody import reserve,update
        from sup.tests import owner_fixture
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);raw=b'TASK_CODE: T\nEXPECTED_FILES: x.py\n'
            lease=reserve(state,raw.decode(),'khalidWorks',os.getpid());update(state,'T',lease['generation'],phase='terminal-held',incident='retained')
            row=json.loads((state/'task-terminal/T.json').read_text())
            _,subject,question=resolution_authority(state,raw,row['holds'][digest(raw)])
            extra='- 2026-11-12T00:00:00Z OWNER chat '+subject+' Question: «'+question+'» Answer verbatim: «yes»\n'
            env=owner_fixture.write(state,extra);env['BALOOT_OWNER_LEDGER']=env['LEDGER']
            with patch.dict(os.environ,env):
                resolve_owner(state,raw,'ledger:2026-11-12T00:00:00Z');self.assertIsNone(problem(state,raw))
                new=reserve(state,raw.decode(),'khalidWorks',os.getpid());self.assertNotEqual(new['generation'],lease['generation'])
                owner_fixture.write(state,extra+'- 2026-11-12T00:01:00Z OWNER chat '+subject+' Question: «'+question+'» Answer verbatim: «no»\n')
                self.assertTrue(problem(state,raw))

    def test_G107_relative_exec_uses_traced_cwd_and_symlink_resolution(self):
        from isolation_audit import access_events
        from isolation_policy import surface
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);cfg=dict(cwd='/task',home='/home/u',codex_home='/run/private',ro=[],login=[],dependency_trees=[],profile='task');cfg.update(surface(cfg));cfg.update(executable_objects={'/task/tool':{'path':'/task/tool'}},executable_objects_unchanged=True)
            (p/'trace.1').write_text('1.0 chdir("/task") = 0\n1.1 execve("./tool", ["./tool"], []) = 0\n1.2 +++ exited with 0 +++\n')
            events,complete=access_events(p,cfg,'shadow');self.assertTrue(complete);self.assertEqual(events[-1]['path'],'/task/tool');self.assertFalse(events[-1]['would_deny'])
            (p/'trace.1').write_text('1.0 chdir("/outside") = 0\n1.1 execve("./tool", ["./tool"], []) = 0\n1.2 +++ exited with 0 +++\n')
            events,complete=access_events(p,cfg,'shadow');self.assertTrue(events[-1]['would_deny'])
            # exec via an explicitly annotated descriptor resolves to the object,
            # not the spelling of a symlink provided in argv.
            (p/'trace.1').write_text('1.0 execveat(3</outside/tool>, "", [], [], AT_EMPTY_PATH) = 0\n1.2 +++ exited with 0 +++\n')
            events,_=access_events(p,cfg,'shadow');self.assertTrue(events[-1]['would_deny'])

    def test_G108_dependency_copy_has_private_inodes_and_cleanup(self):
        from isolation_flows import private_dependencies
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);repo=p/'repo';dep=repo/'node_modules';dep.mkdir(parents=True);cache=p/'cache';cache.write_text('shared');os.link(cache,dep/'module.js')
            cfg=dict(cwd=str(repo),dependency_trees=[str(dep)])
            with private_dependencies(cfg,p/'private') as mounts:
                target=Path(mounts[0]['source'])/'module.js';self.assertNotEqual(cache.stat().st_ino,target.stat().st_ino)
                target.write_text('private');self.assertEqual(cache.read_text(),'shared')
                (target.parent/'generated').write_text('Prisma')
            self.assertFalse((p/'private').exists())

    def test_G108_preinstalled_npm_ci_and_generated_client_use_private_mount(self):
        from isolation_flows import private_dependencies
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);repo=root/'repo';repo.mkdir();dep=repo/'node_modules';dep.mkdir()
            cache=root/'shared-cache';cache.write_text('shared immutable bytes');os.link(cache,dep/'cached.js')
            (repo/'package.json').write_text(json.dumps(dict(name='fixture',version='1.0.0',scripts={'db:generate':'node generate.js'})))
            (repo/'package-lock.json').write_text(json.dumps(dict(name='fixture',version='1.0.0',lockfileVersion=3,packages={'':{'name':'fixture','version':'1.0.0'}})))
            (repo/'generate.js').write_text('const fs=require("fs");fs.mkdirSync("node_modules/.prisma/client",{recursive:true});fs.writeFileSync("node_modules/.prisma/client/index.js","generated client");')
            with private_dependencies(dict(cwd=str(repo),dependency_trees=[str(dep)]),root/'private') as mounts:
                clone=mounts[0]['source']
                argv=['bwrap','--ro-bind','/','/','--bind',str(repo),str(repo),'--bind',str(root/'private'),str(root/'private'),
                    '--bind',clone,str(dep),'--chdir',str(repo),'--setenv','NPM_CONFIG_CACHE',str(repo/'.npm'),
                    '--','bash','-eu','-c','npm ci --offline --ignore-scripts --no-audit --no-fund && npm run db:generate']
                r=subprocess.run(argv,capture_output=True,text=True,timeout=30)
                self.assertEqual(r.returncode,0,r.stdout+r.stderr)
                self.assertEqual((Path(clone)/'.prisma/client/index.js').read_text(),'generated client')
                self.assertEqual(cache.read_text(),'shared immutable bytes');self.assertTrue((dep/'cached.js').exists())
                denied=subprocess.run(['bwrap','--ro-bind','/','/','--bind',str(repo),str(repo),'--bind',clone,str(dep),'--','bash','-c','printf corrupt > "$1"','_',str(cache)],capture_output=True,text=True)
                self.assertNotEqual(denied.returncode,0);self.assertEqual(cache.read_text(),'shared immutable bytes')

    def test_G109_only_owned_disposable_db_socket_and_explicit_env_are_granted(self):
        from isolation_flows import database_capability
        with tempfile.TemporaryDirectory() as d:
            w=Path(d);repo=w/'repo';repo.mkdir();pg=w/'pgsocket';pg.mkdir();(pg/'.s.PGSQL.5544').touch()
            record=dict(version=1,workspace=str(w),directory=str(pg),database='baloot_tmp_prep1',port=5544,owner_uid=os.getuid())
            (w/'disposable-db.json').write_text(json.dumps(record))
            import stat
            original=Path.stat
            def observed(path,*a,**kw):
                value=original(path,*a,**kw)
                if path.name=='.s.PGSQL.5544':return type('Stat',(),dict(st_mode=stat.S_IFSOCK,st_uid=os.getuid()))()
                return value
            with patch.dict(os.environ, {'DATABASE_URL':'postgresql://baloot_ci:baloot_ci@127.0.0.1:5544/baloot_tmp_prep1?schema=public','BALOOT_LOCAL_PG_PORT':'5544'}):
                with patch.object(Path,'stat',observed):cap=database_capability(w,repo)
            self.assertEqual(cap['environment']['BALOOT_REAL_DB_TESTS'],'1');self.assertIn('host=',cap['environment']['DATABASE_URL'])
            self.assertEqual(cap['environment']['BALOOT_DISPOSABLE_DATABASE'],'1')
            from isolation_audit import access_events
            trace=w/'trace.1';trace.write_text('1.0 connect(3, {sa_family=AF_UNIX, sun_path='+json.dumps(str(pg/'.s.PGSQL.5544'))+'}, 110) = 0\n1.2 +++ exited with 0 +++\n')
            events,complete=access_events(w,dict(cwd=str(repo),database_capability=cap),'shadow')
            self.assertTrue(complete);self.assertFalse(events[0]['would_deny'])
            trace.write_text('1.0 connect(3, {sa_family=AF_UNIX, sun_path="/outside/.s.PGSQL.5432"}, 110) = 0\n1.2 +++ exited with 0 +++\n')
            events,_=access_events(w,dict(cwd=str(repo),database_capability=cap),'shadow');self.assertTrue(events[0]['would_deny'])
            record['directory']='/outside';(w/'disposable-db.json').write_text(json.dumps(record))
            with self.assertRaises(ValueError):database_capability(w,repo)

if __name__=='__main__':unittest.main()
