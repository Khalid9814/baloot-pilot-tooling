import unittest
from pathlib import Path
from unittest.mock import patch
from lane_runtime import _resolve_expressions
from lane_workflow import LaneError

class RunnerR3Tests(unittest.TestCase):
    def test_a_nested_namespace_command(self):
        from lane_netns import namespace_command
        cmd=namespace_command(['python3','runner'],1000,1000)
        self.assertEqual(cmd[:3], ['unshare','-rn','bash'])
        self.assertIn('ip link set lo up',cmd[4])
        self.assertIn('--map-user=1000',cmd[4])
        self.assertEqual(cmd[-2:],['python3','runner'])

    def test_b_unsigned_manifest_rejected(self):
        from pg_provenance import validate_manifest
        with self.assertRaises(LaneError):
            validate_manifest({'version':'18.6-1.pgdg24.04+2'},'18.6-1.pgdg24.04+2')

    def test_c_main_expansion(self):
        self.assertEqual(_resolve_expressions('${{ github.ref }}',{},Path('/tmp'),Path('/tmp'),'a'*40,event_ref='refs/heads/main'),'refs/heads/main')

    def test_c_candidate_guard_rejects(self):
        import subprocess
        ref=_resolve_expressions('${{ github.ref }}',{},Path('/tmp'),Path('/tmp'),'a'*40,event_ref='refs/claude/lr195-candidate')
        self.assertNotEqual(subprocess.run(['bash','-c','[[ "$1" == refs/heads/main ]]','guard',ref]).returncode,0)

    def test_c_unknown_raises(self):
        with self.assertRaises(LaneError):
            _resolve_expressions('${{ github.ref }}',{},Path('/nonexistent'),Path('/tmp'),'a'*40)

class FailClosedTests(unittest.TestCase):
    def test_a_unavailable_namespace_preserves_owner_reason(self):
        import lane_netns
        with patch.object(lane_netns,'probe',return_value='uid_map denied'):
            result=lane_netns.run(None,Path('/fixture'),'a'*40,Path('/heavy'),False,'PG16 pid 283')
        self.assertEqual(result['status'],'NOT_RUN')
        self.assertEqual(result['reason'],'host 5432 owned by PG16 pid 283; private netns unavailable: uid_map denied')

    def test_b_wrong_source_key_or_version_rejected(self):
        import pg_provenance as p
        for source,key,version in [('pgdg',p.PG_KEY,'2.9-1'),('ubuntu','0'*40,'2.5-1build1'),('ubuntu',p.UBUNTU_KEY,'2.9-1')]:
            entries=[dict(package=n,source='pgdg',key_fingerprint=p.PG_KEY,version='18.6-1.pgdg24.04+2',deb='/missing') for n in ['postgresql-18','postgresql-client-18','libpq5']]
            entries.insert(0,dict(package='liburing2',source=source,key_fingerprint=key,version=version))
            manifest=dict(schema='localci-pg-provenance/v1',version='18.6-1.pgdg24.04+2',packages=entries)
            with self.subTest(source=source,key=key,version=version),self.assertRaisesRegex(LaneError,'source/version/key'):
                p.validate_manifest(manifest,'18.6-1.pgdg24.04+2')

    def test_b_signature_failure_and_network_failure_reject(self):
        import pg_provenance as p
        import tempfile,subprocess
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(p,'fetch',side_effect=OSError('network unavailable')),self.assertRaises(OSError):
                p.signed_index('https://fixture','noble',Path('/key'),p.UBUNTU_KEY,Path(directory))
            with patch.object(p,'fetch',return_value=b'unsigned'),patch.object(p.subprocess,'run',return_value=subprocess.CompletedProcess([],1,'','bad signature')),self.assertRaisesRegex(LaneError,'verification failed'):
                p.signed_index('https://fixture','noble',Path('/key'),p.UBUNTU_KEY,Path(directory))

    def test_c_ref_bound_to_actual_git_commit(self):
        import tempfile,subprocess
        from lane_context import event_ref,git
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            subprocess.run(['git','init','-b','main',str(root)],check=True,capture_output=True)
            subprocess.run(['git','-C',str(root),'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','--allow-empty','-m','fixture'],check=True,capture_output=True)
            head=git(root,'rev-parse','HEAD')
            self.assertEqual(event_ref(root,head),'refs/heads/main')
            self.assertEqual(event_ref(root,head,'refs/heads/main'),'refs/heads/main')
            subprocess.run(['git','-C',str(root),'checkout','--detach'],check=True,capture_output=True)
            with self.assertRaises(LaneError): event_ref(root,head)
            subprocess.run(['git','-C',str(root),'update-ref','refs/claude/candidate',head],check=True)
            self.assertEqual(event_ref(root,head),'refs/claude/candidate')
            with self.assertRaises(LaneError): event_ref(root,'b'*40,'refs/heads/main')

class ProvenanceBinaryTests(unittest.TestCase):
    def test_b_resolved_tool_must_stay_under_root_and_report_pin(self):
        import tempfile,subprocess
        import pg_provenance as p
        import pgcluster
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'root';root.mkdir()
            binary=root/'tool';binary.write_text('fixture')
            outside=Path(directory)/'outside';outside.write_text('fixture')
            pin='18.6-1.pgdg24.04+2'
            for path,version,passes in [(binary,'PostgreSQL 18.6 (Ubuntu '+pin+')',True),(outside,pin,False),(binary,'18.5',False)]:
                with self.subTest(path=path,version=version),patch.object(pgcluster,'find_pg_tool',return_value=str(path)),patch.object(p.subprocess,'run',return_value=subprocess.CompletedProcess([],0,version,'')):
                    if passes: self.assertEqual(p.validate_tools(root,pin),pin)
                    else:
                        with self.assertRaises(LaneError):p.validate_tools(root,pin)

    def test_b_manifest_accepts_only_complete_pinned_deb_set(self):
        import pg_provenance as p
        import tempfile,copy
        pin='18.6-1.pgdg24.04+2'
        with tempfile.TemporaryDirectory() as directory:
            deb=Path(directory)/'fixture.deb';deb.write_bytes(b'fixture')
            entries=[]
            for name in ['postgresql-18','postgresql-client-18','libpq5','liburing2']:
                source='ubuntu' if name=='liburing2' else 'pgdg'
                entries.append(dict(package=name,version='2.5-1build1' if source=='ubuntu' else pin,
                                    source=source,key_fingerprint=p.SOURCES[source][2],size=7,sha256=p.digest(b'fixture'),deb=str(deb)))
            manifest=dict(schema='localci-pg-provenance/v1',version=pin,packages=entries)
            self.assertEqual(p.validate_manifest(manifest,pin),manifest)
            for field,value in [('sha256','0'*64),('size',8),('version','18.5'),('key_fingerprint','0'*40),('source','ubuntu')]:
                mutation=copy.deepcopy(manifest);mutation['packages'][0][field]=value
                with self.subTest(field=field),self.assertRaises(LaneError):p.validate_manifest(mutation,pin)
            with self.assertRaises(LaneError):p.validate_manifest(manifest,'18.5')

class FailureReportingTests(unittest.TestCase):
    def test_workflow_failure_stays_red_in_receipt(self):
        import tempfile,json
        from lane_runtime import _exec_plan
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);plan=root/'plan.json';metadata=root/'result.json'
            plan.write_text(json.dumps(dict(temp_dir=directory,worktree=directory,head='a'*40,port=55432,
                 timeout_minutes=1,workflow_env={},job_env={},event_ref='refs/claude/candidate',
                 steps=[dict(name='Known failing workflow check',run='exit 7',cwd=directory)])))
            with patch('lane_admission.require_admission'):
                self.assertEqual(_exec_plan(plan,metadata),7)
            result=json.loads(metadata.read_text())
            self.assertEqual(result['exit_code'],7)
            self.assertEqual(result['steps'][0]['status'],'FAIL')

class SignedIndexTests(unittest.TestCase):
    def test_b_signed_index_chain_accepts_digest_and_rejects_mutations(self):
        import pg_provenance as p
        import tempfile,gzip,subprocess
        packed=gzip.compress(b'Package: liburing2\nVersion: 2.5-1build1\nArchitecture: amd64\n\n')
        for suite,sha,passes in [('noble',p.digest(packed),True),('other',p.digest(packed),False),('noble','0'*64,False)]:
            with tempfile.TemporaryDirectory() as directory:
                root=Path(directory)
                def verify(*args,**kwargs):
                    (root/'Release').write_text(f'Codename: {suite}\nSHA256:\n {sha} {len(packed)} main/binary-amd64/Packages.gz\n')
                    return subprocess.CompletedProcess([],0,'[GNUPG:] VALIDSIG '+p.UBUNTU_KEY+' extra','')
                with self.subTest(suite=suite,sha=sha),patch.object(p,'fetch',side_effect=[b'signed',packed]),patch.object(p.subprocess,'run',side_effect=verify):
                    if passes:
                        result=p.signed_index('https://fixture','noble',Path('/key'),p.UBUNTU_KEY,root)
                        self.assertEqual(result[0]['Version'],'2.5-1build1')
                    else:
                        with self.assertRaises(LaneError):p.signed_index('https://fixture','noble',Path('/key'),p.UBUNTU_KEY,root)

    def test_b_missing_manifest_fails_closed(self):
        from pg_provenance import activate
        import tempfile
        with tempfile.TemporaryDirectory() as directory,self.assertRaises(LaneError):
            activate('18.6-1.pgdg24.04+2',Path(directory)/'missing.json')

class RootBehaviorTests(unittest.TestCase):
    def test_a_occupied_host_delegates_whole_lane(self):
        import lane_execute as execute
        from lane_workflow import Job,Lane,Workflow
        import types
        from unittest.mock import Mock
        job=Job('fixture','fixture',1,{},None,[],required_pg_major=18)
        lane=Lane('fixture',Workflow(Path('fixture.yml'),{},{},{'fixture':job}),job,[],{},True,[])
        result=dict(status='PASS',exit_code=0,namespace_proof={'fixture':'whole-lane'})
        run=Mock(return_value=result)
        import tempfile, subprocess
        with tempfile.TemporaryDirectory() as directory, patch('lane_admission.require_admission'), patch.object(execute,'_port_is_free',return_value=False), \
             patch.object(execute,'_port_owner',return_value='PG16 pid 283'), \
             patch('lane_netns.probe',return_value=None), patch('lane_netns.run',run), \
             patch('pgcluster.missing_pg_tools',return_value=[]), \
             patch.object(execute,'_installed_postgres_package_version',return_value='18.6-fixture'), \
             patch('lane_install_policy.install',return_value=dict(exit_code=0,packages=[])), \
             patch.object(execute.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'a'*40+'\n','')):
            self.assertIs(execute._run_lane(lane,Path(directory),'a'*40,Path('/heavy'),False),result)
        self.assertEqual(run.call_count,1)
        self.assertEqual(run.call_args.args[-1],'PG16 pid 283')

    def test_b_verified_extraction_satisfies_pin_without_dpkg(self):
        import lane_execute as execute
        from lane_workflow import Step
        import types
        from unittest.mock import Mock
        pin='18.6-1.pgdg24.04+2';activate=Mock(return_value=pin)
        step=Step('Install pinned PostgreSQL',run='apt-get install postgresql-18='+pin)
        with patch.object(execute,'_installed_postgres_package_version',return_value='unavailable'),patch.dict('sys.modules',{'pg_provenance':types.SimpleNamespace(activate=activate)}):
            execute._check_manual_postgres_provisioning(step)
        activate.assert_called_once_with(pin)

class LifecycleR6Tests(unittest.TestCase):
    def test_n1_parent_fd_denial_does_not_reenter_admission(self):
        import tempfile, subprocess, json
        import lane_execute as e
        from lane_workflow import Job, Lane, Workflow
        from unittest.mock import Mock
        job=Job('fixture','fixture',1,{},None,[],required_pg_major=18)
        lane=Lane('fixture',Workflow(Path('fixture.yml'),{},{},{}),job,[],{})
        manager=Mock()
        manager._psql_query.return_value='postgres\n'
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); (root/'worktree').mkdir()
            (root/'install.json').write_text(json.dumps(dict(exit_code=0,packages=[])))
            with patch('lane_admission.require_admission'), \
                 patch.object(e.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'a'*40+'\n','')), \
                 patch.object(e,'_workflow_steps',return_value=[]), \
                 patch.object(e,'_run_through_heavy',side_effect=PermissionError('inherited token rejected: /proc/parent/fd/3')):
                result=e._run_in_lane_worktree(root,'a'*40,lane,root,Path('/heavy'),False,55432,manager,'postgres')
            self.assertEqual(result['exit_code'],0)

    def test_p4_admission_and_zero_step_failures_are_runner(self):
        import lane_execute as e
        for code, steps in [(75,[{'exit_code':75}]),(76,[]),(2,[])]:
            with self.subTest(code=code):
                self.assertEqual(e._failure_classification(code,steps),'RUNNER')

    def test_n2_actual_worktree_installed_before_namespace(self):
        import lane_execute as e
        from lane_workflow import Job,Lane,Workflow
        import tempfile,subprocess
        from unittest.mock import Mock
        job=Job('fixture','fixture',1,{},None,[],required_pg_major=16)
        lane=Lane('fixture',Workflow(Path('fixture.yml'),{},{},{}),job,[],{},True,[])
        seen=[]
        def install(root, log):
            seen.append(('install',root)); return dict(exit_code=0,packages=[],log_path=str(log))
        def enter(*args):
            seen.append(('namespace',args[1])); return dict(status='PASS',exit_code=0)
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(e,'_port_is_free',return_value=False), patch.object(e,'_port_owner',return_value='PG16 pid 283'), \
             patch('lane_netns.probe',return_value=None),patch('lane_netns.run',side_effect=enter), \
             patch('pgcluster.missing_pg_tools',return_value=[]), \
             patch('lane_admission.require_admission'), patch('lane_install_policy.install',side_effect=install), \
             patch.object(e.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'a'*40+'\n','')):
            source=Path(directory)
            e._run_lane(lane,source,'a'*40,Path('/heavy'),False)
        self.assertEqual([s[0] for s in seen],['install','namespace'])
        self.assertNotEqual(seen[0][1],source)
        self.assertEqual(seen[0][1],seen[1][1])

class ReportR6Tests(unittest.TestCase):
    def test_admission_exit_is_classified_by_lane_report(self):
        import tempfile,json
        import lane_execute as e
        from lane_workflow import Job,Lane,Workflow
        from unittest.mock import Mock
        lane=Lane('fixture',Workflow(Path('fixture.yml'),{},{},{}),Job('j','j',1,{},None,[]),[],{})
        manager=Mock();manager._psql_query.return_value='postgres\n'
        for code in [75,76,2]:
            with self.subTest(code=code),tempfile.TemporaryDirectory() as directory:
                root=Path(directory);(root/'install.json').write_text(json.dumps(dict(exit_code=0,packages=[])))
                with patch('lane_admission.require_admission'),patch.object(e,'_workflow_steps',return_value=[]),patch.object(e,'_exec_plan',return_value=code):
                    receipt=e._run_in_lane_worktree(root,'a'*40,lane,root,Path('/heavy'),False,55432,manager,'postgres')
                self.assertEqual(receipt['classification'],'RUNNER')
                self.assertEqual(receipt['status'],'FAIL')
