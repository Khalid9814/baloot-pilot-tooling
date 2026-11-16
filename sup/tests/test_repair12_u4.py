"""Recovery regressions use production Producer, remedy tick and prep functions."""
from sup.tests.support.prep_source import read_prep
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sup.tests import test_agreement_producer as pf
from sup.tests import test_plan_remedy as rf
from sup.tests.test_polish3_b1_prep import function
import agreement_producer as ap
import packet_agreement as pa
import task_custody as custody


class Finalization(unittest.TestCase):
    setUp = pf.ProducerTests.setUp
    launch = pf.ProducerTests.launch
    review = pf.ProducerTests.review
    publish = pf.ProducerTests.publish
    produce = pf.ProducerTests.produce

    def test_restart_after_each_fixed_output_reuses_positions_and_assents(self):
        for name in ('proposed-packet.md','codex-assent.md','claude-assent.md','packet.md','comparison.md','agreement.md'):
            with self.subTest(output=name):
                # Independent fixture per boundary, real debate/check/finalizer.
                self.setUp()
                real = ap.fixed_text
                def interrupt(path, text):
                    real(path, text)
                    if Path(path).name == name: raise SystemExit('simulated process death')
                with patch.object(ap, 'fixed_text', side_effect=interrupt):
                    with self.assertRaises(SystemExit): self.produce()
                last=json.loads((self.agreements/'.rounds/S1/last.json').read_text())
                directory=Path(last['directory'])
                before={p.name:p.read_bytes() for p in directory.glob('*assent.md')}
                # External transport is idempotent once it has a durable comment.
                def publish(d, metadata):
                    if not (d/'agreement.md').exists(): self.publish(d,metadata)
                    else:
                        meta,_=pa.document(d/'agreement.md')
                        n=int(meta['posted_comment_url'].rsplit('-',1)[1])
                        self.posted[n]=dict(issue_url=ap.ISSUE_URL,body=(d/'agreement.md').read_text())
                self.p.publish=publish
                result=self.produce(retry=True)
                self.assertEqual(result['status'],'agreed',result)
                self.assertEqual(len(self.launched),2)
                self.assertEqual(self.reviewed,['Codex','Claude'])
                self.assertEqual(before,{n:(directory/n).read_bytes() for n in before})
                self.p.validate(self.agreements/'S1',self.slice,self.p.packet_path(self.slice))

    def test_dryrun_and_installed_packet_failure_resume_same_generation(self):
        self.p.dry_run=lambda p: (_ for _ in ()).throw(OSError('transient dry-run'))
        first=self.produce();self.assertEqual(first['status'],'failed')
        self.p.dry_run=lambda p:None
        original=self.p.publish
        self.p.publish=lambda d,m: original(d,m) if not (d/'agreement.md').exists() else None
        replace=ap.os.replace
        def fail_install(src,dest):
            if Path(dest)==self.p.packet_path(self.slice):raise OSError('install interrupted')
            replace(src,dest)
        with patch.object(ap.os,'replace',side_effect=fail_install):
            second=self.produce(retry=True)
        self.assertEqual(second['status'],'failed',second)
        result=self.produce(retry=True)
        self.assertEqual(result['status'],'agreed',result)
        self.assertEqual(result['directory'],first['directory'])
        self.assertEqual(self.reviewed,['Codex','Claude']);self.assertEqual(len(self.posted),1)

    def test_death_after_installed_packet_finishes_completion_bookkeeping(self):
        replace=ap.os.replace
        def die_after_install(src,dest):
            replace(src,dest)
            if Path(dest)==self.p.packet_path(self.slice):raise SystemExit('installed before death')
        with patch.object(ap.os,'replace',side_effect=die_after_install):
            with self.assertRaises(SystemExit):self.produce()
        result=self.produce(retry=True)
        self.assertEqual(result['status'],'agreed',result)
        self.assertEqual(json.loads((self.agreements/'.rounds/S1/last.json').read_text())['status'],'agreed')
        self.assertEqual(json.loads((self.agreements/'S1/status.json').read_text())['status'],'agreed')
        self.assertEqual(len(self.launched),2);self.assertEqual(len(self.posted),1)

    def test_saved_assent_tamper_refuses_without_new_models(self):
        self.p.dry_run=lambda p: (_ for _ in ()).throw(OSError('temporary'))
        first=self.produce();d=Path(first['directory'])
        meta,_=pa.document(d/'codex-assent.md');meta['packet_sha256']='0'*64
        (d/'codex-assent.md').unlink();ap.write_doc(d/'codex-assent.md',meta)
        result=self.produce(retry=True)
        self.assertEqual(result['status'],'escalated',result)
        self.assertEqual(self.reviewed,['Codex','Claude']);self.assertEqual(len(self.launched),2)


class Publication(unittest.TestCase):
    def test_lost_post_and_patch_responses_reconcile_one_comment(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);rows=[];calls=[];fail={'POST','PATCH'}
            def request(args):
                method=args[args.index('--method')+1] if '--method' in args else 'GET'
                calls.append(method)
                if method=='GET':
                    return json.dumps([rows] if '--paginate' in args else rows[0])
                if method=='POST':
                    rows.append(dict(id=1,issue_url=ap.ISSUE_URL,html_url=ap.COMMENT_URL+'1',body=args[-1][5:]))
                else:rows[0]['body']=json.loads(Path(args[-1]).read_text())['body']
                if method in fail:
                    fail.remove(method);raise OSError('response lost')
                return json.dumps(rows[0])
            for _ in range(2):
                with self.assertRaises(OSError):ap.publish_github(d,dict(slice_id='S1'),request)
            ap.publish_github(d,dict(slice_id='S1'),request)
            ap.publish_github(d,dict(slice_id='S1'),request)
            self.assertEqual(calls.count('POST'),1);self.assertEqual(calls.count('PATCH'),1)
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]['body'],(d/'agreement.md').read_text())

    def test_legacy_retained_allocation_and_agreement_resume_without_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);metadata=dict(slice_id='S1')
            row=dict(id=1,issue_url=ap.ISSUE_URL,html_url=ap.COMMENT_URL+'1',body='Agreement publication pending validation; no assent receipt yet.')
            ap.atomic_json(d/'publication.json',row)
            ap.write_doc(d/'agreement.md',dict(metadata,posted_comment_url=row['html_url']))
            original=(d/'agreement.md').read_bytes()
            def request(args):
                self.assertNotIn('POST',args)
                if 'PATCH' in args:row['body']=json.loads(Path(args[-1]).read_text())['body']
                return json.dumps(row)
            ap.publish_github(d,metadata,request)
            ap.publish_github(d,metadata,request)
            self.assertEqual(original,(d/'agreement.md').read_bytes())
            self.assertEqual(row['body'],original.decode())


class Retry(unittest.TestCase):
    setUp=rf.RemedyTests.setUp
    request=rf.RemedyTests.request
    run_tick=rf.RemedyTests.run_tick
    evidence=rf.RemedyTests.evidence
    previous=rf.RemedyTests.previous

    def test_transient_dryrun_backoff_budget_and_repaired_helper(self):
        self.request('DRY_RUN');self.child.return_value=1
        with patch.object(rf.R.time,'time',return_value=1000):self.assertEqual(self.run_tick(),1)
        with patch.object(rf.R.time,'time',return_value=1010):self.assertEqual(self.run_tick(),0)
        with patch.object(rf.R.time,'time',return_value=1061):self.assertEqual(self.run_tick(),1)
        with patch.object(rf.R.time,'time',return_value=1182):self.assertEqual(self.run_tick(),1)
        alerts=list(self.a.state.glob('ESCALATE-remedy-*.json'))
        self.assertEqual(len(alerts),1)
        self.assertIn('retry budget exhausted',json.loads(alerts[0].read_text())['reason'])
        with patch.object(rf.R.time,'time',return_value=9999):self.assertEqual(self.run_tick(),0)
        (self.a.root/'sup/packet-dryrun.sh').write_text('# repaired dependency\n')
        self.assertEqual(self.run_tick(),1);self.assertEqual(self.child.call_count,4)

    def test_unrelated_ledger_does_not_reopen_success_or_failure(self):
        self.request('AGREEMENT');self.evidence();self.previous('failed','old')
        self.child.return_value=1;self.assertEqual(self.run_tick(),1)
        self.a.ledger.write_text('unrelated owner answer');self.a.chain.write_text('unrelated chain')
        self.assertEqual(self.run_tick(),0);self.child.assert_called_once()

    def test_abandoned_running_reconciles_under_reservation_after_backoff(self):
        self.request('DRY_RUN');self.child.return_value=1
        with patch.object(rf.R.time,'time',return_value=1000):self.run_tick()
        for p in (self.a.state/'plan-remedy-attempts').glob('*.json'):
            r=json.loads(p.read_text());r['status']='running';r.pop('finished');p.write_text(json.dumps(r))
        self.child.return_value=0
        with patch.object(rf.R.time,'time',return_value=1061):self.assertEqual(self.run_tick(),0)
        self.assertEqual(self.child.call_count,2)

    def test_unknown_and_ineligible_amend_do_not_abort_later_requests(self):
        self.request('UNKNOWN');self.request('AMEND',2);self.request('DRY_RUN',3)
        self.assertEqual(self.run_tick(),0)
        self.child.assert_called_once()
        self.assertEqual(self.child.call_args.args[4],'X3')


class TraceSyntax(unittest.TestCase):
    def test_deleted_marker_must_be_adjacent(self):
        from isolation_strace import open_result
        self.assertIsNone(open_result('1.0 openat(AT_FDCWD, "/x", O_RDONLY) = 3</x> (deleted)'))
        self.assertEqual(open_result('1.0 openat(AT_FDCWD, "/x", O_RDONLY) = 3</x>(deleted)'),(3,'/x'))


class InitialPublication(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.state=self.root/'baloot-state'
        self.run=self.root/'baloot-runs/prep1.test';self.repo=self.run/'repo'
        self.state.mkdir();(self.repo/'.autopilot').mkdir(parents=True)
        (self.state/'fixture-plan.json').write_text(json.dumps(dict(slices=[dict(slice_id='S1',order=1,kind='PR')])))
        self.git('init','-q');self.git('config','user.name','Test');self.git('config','user.email','test@example.invalid')
        (self.repo/'.git/info/exclude').write_text('.autopilot/\n')
        (self.repo/'x').write_text('old');self.git('add','x');self.git('commit','-qm','base');self.git('branch','-m','codex/s1')
        self.base=self.git('rev-parse','HEAD')
        self.git('update-ref','refs/remotes/origin/main','HEAD');self.git('branch','main')
        subprocess.run(['git','clone','-q','--bare',str(self.repo),str(self.root/'origin.git')],check=True)
        self.git('remote','add','origin',str(self.root/'origin.git'))
        packet='TASK_CODE: S1\nMEASURED_BASE: '+self.base+'\n';(self.repo/'.autopilot/task-packet.md').write_text(packet)
        from plan_next_parts import pr_binding
        digest=pr_binding.digest(packet.encode())
        agreement=dict(packet_sha256=digest,agreement_sha256='b'*64,inputs_sha256='c'*64,
                       agreement_url='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-123')
        self.admitted=pr_binding.admission(dict(slice_id='S1',packet_hash=digest,agreement=agreement),packet.encode())
        pr_binding.atomic(pr_binding.receipt_path(self.state,'S1'),pr_binding.encode(self.admitted))
        (self.repo/'.autopilot/pr-title.txt').write_text('fix: (S1) work')
        (self.repo/'.autopilot/pr-body.md').write_text('(S1) body')
        from sup.tests.task_close_fixture import prepare_initial_fixture
        prepare_initial_fixture(self)
        self.lease=custody.reserve_task(self.state,packet,'khalidWorks',os.getpid())
        custody.update(self.state,'S1',self.lease['generation'],run=str(self.run),branch='codex/s1',phase='branching')
        self.values={k:'' for k in custody.INITIAL_FIELDS}
        self.values.update(W=str(self.run),SLOT='1',PLAN_NEXT='S1',TASK_BASE_BRANCH='main',TASK_WORK_BRANCH='codex/s1',TASK_LEASE_RECORD=json.dumps(self.lease))
        self.job=custody.initial_save(self.state,self.values)
        (self.repo/'x').write_text('implemented')
        from sup.tests import repair_creation_fixture
        provider_env=repair_creation_fixture.install(self.root,self.state,repo=self.repo,run=self.run)
        from sup.tests.task_close_fixture import install_initial_transport
        provider_env=install_initial_transport(self.root,provider_env)
        self.env=dict(os.environ,S=str(self.state),D=str(Path(__file__).resolve().parents[2]),
                      W=str(self.run),R='Khalid9814/baloot-platform',BALOOT_STATE=str(self.state),BALOOT_HOST='khalidWorks',BALOOT2_SHADOW='0',**provider_env)
        self.prelude='''
PRIO_FILE="";PRIO_LABEL="";TASK_START_HEAD="";url="";newpr=""
log(){ echo "$*" >&2; }; sleep(){ :; }; author_selfcheck(){ :; }; setup_tree(){ :; }
prep_gate_and_fix(){ touch "$W/gate.log"; echo gate >> "$W/executors"; [ "$FAULT" != gate ]; }
gpush(){ [ "$FAULT" != push ]; }; commit_repair(){ return 1; }
codex_run(){ echo codex >> "$W/executors"; }
mark_prepared(){ :; }; tg(){ :; }; gate_failed(){ :; }; la_put(){ :; }
task_release(){ :; }
task_lease(){
 [ "$1:$FAULT" != initial-done:after-comment ] || return 1
 local op=$1 context=""
 case "$op" in reserve|update|initial-save|initial-next|initial-start|initial-result|initial-hold|initial-done) op="$op-task-v1" ;; esac
 [ -z "${TASK_LEASE_RECORD:-}" ] || context=$(printf '%s' "$TASK_LEASE_RECORD" | command python3 -c 'import json,sys;r=json.load(sys.stdin);print(json.dumps(dict(task_code=r["task_code"],generation=r["generation"],host=r["host"],identity={k:r["identity"][k] for k in ("pid","boot","created")})))') || return 1
 TASK_CUSTODY_CONTEXT="$context" TASK_RECOVERY_PID="$$" command python3 -c 'import os,runpy,sys,time; time.time=lambda:float(os.environ["FIXTURE_NOW"]); sys.argv=sys.argv[1:]; sys.path.insert(0,os.path.dirname(sys.argv[0])); runpy.run_path(sys.argv[0],run_name="__main__")' "$D/sup/task_custody.py" "$op" "$S" "${@:2}"
}
python3(){
 if [[ "$1" = */ensure-plan-token.py && "${2:-}" != --agreement-dispatch ]]; then
   command python3 "$@" --plan "$S/fixture-plan.json" --state "$S" --repo "$W/repo" --completions "$S/no-completions"
 elif [[ "$1" = */pr_lifecycle.py && "${2:-}" = --create && "$FAULT" = create ]]; then
   command python3 "$@" > "$W/actual-create-response" || return
   return 1 # caller loses a successful central reply; its durable receipt stays
 else command python3 "$@"; fi
}
git(){ if [ "$1" = fetch ]; then return 0; fi; command git "$@"; }
gh(){
 if [ "$1" = api ]; then
   if [ -e "$W/comment" ]; then command python3 -c 'import json,sys;print(json.dumps([[dict(body=open(sys.argv[1]).read())]]))' "$W/comment"; else echo '[[]]'; fi
 elif [ "$2" = list ]; then
   [ "$FAULT" != create ] || return 0 # force known-receipt wrapper retry; never another POST
   [ ! -e "$W/created" ] || echo https://github.com/Khalid9814/baloot-platform/pull/7
 elif [ "$2" = create ]; then
   command gh "$@" # production wrapper alone owns actual create
 elif [ "$2" = view ]; then
   local state=OPEN; [ "$FAULT" != closed ] || state=CLOSED
   command python3 -c 'import json,sys;from pathlib import Path;p=Path(sys.argv[3]);print(json.dumps(dict(number=7,headRefOid=sys.argv[1],headRefName="codex/s1",baseRefName="main",state=sys.argv[2],body=p.read_text() if p.exists() else "(S1) existing remote prose")))' "$(git rev-parse HEAD)" "$state" "$W/remote-body"
 elif [ "$2" = edit ]; then
   while [ "$#" -gt 0 ]; do
     if [ "$1" = --body-file ]; then shift; cp "$1" "$W/remote-body"; echo edited >> "$W/body-edits"; return 0; fi; shift
   done
   return 1
 elif [ "$2" = comment ]; then
   cp "${@: -1}" "$W/comment"; echo post >> "$W/comment-posts"
   [ "$FAULT" != comment ] # lost response, durable comment already exists
 fi
}
'''
        self.functions='\n'.join(function(n) for n in ('task_effect','task_fence','lease_publish','claim_fence',
            'task_bind_locks','repair_create_pr','repair_creation_ready','initial_pr_matches','la_publish','initial_publish'))
        # Keep the real release body; its task_lease transport above retains the
        # deterministic clock and fault adapter while still invoking the CLI.
        release=(Path(__file__).resolve().parents[2]/'sup/prep/packet-reservation.sh').read_text()
        self.functions+='\ntask_release() {'+release.split('task_release() {',1)[1].split('\n}',1)[0]+'\n}'

    def git(self,*args):
        return subprocess.check_output(['git','-C',str(self.repo),*args],text=True).strip()

    def row(self):return json.loads(self.job.read_text())

    def shell(self,script,now=1000,fault='none'):
        from sup.tests.task_close_fixture import initial_command
        return initial_command(self,script,now,fault)

    def publish(self,now=1000,fault='none'):
        import shlex
        # Fresh shell, projected ONLY from the retained job, including LA fields.
        row=self.row();projection='\n'.join(k+'='+shlex.quote(v) for k,v in row['values'].items())
        return self.shell(projection+'\nINITIAL_JOB='+shlex.quote(str(self.job))+'\ninitial_publish\n',now,fault)

    def adopt_existing(self):
        from sup.tests import repair_credit_fixture
        repair_credit_fixture.install(self.root)
        repair_credit_fixture.adopt(self.root,0)
        from repair_lifecycle.creation import ready
        self.assertTrue(ready(self.state,7))

    def test_actual_parent_creation_then_first_repair_uses_fresh_accounting(self):
        from sup.tests.repair_creation_fixture import parent_first_repair
        parent_first_repair(self)

    def test_prep_publication_failure_restart_and_lost_response(self):
        # Every external failure uses the full production publisher and CLI.
        for fault in ('gate','push','create'):
            with self.subTest(fault=fault):
                result=self.publish(1000,fault);self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
                row=self.row();self.assertEqual(row['status'],'pending');self.assertEqual(row['attempt'],1)
                self.assertIn(fault.split('-')[0],row['last_error'].lower())
                # Bind only the successful actual create. A gate/push failure
                # has no PR origin and cannot fabricate then undo a binding.
                if fault=='create':custody.update(self.state,'S1',self.lease['generation'],phase='bound',pr=7)
                self.assertTrue(custody.protects(self.state,self.run))
                if fault!='create':
                    # The earlier failed gate/push created no PR; resume the
                    # retained task's real unbound custody before actual create.
                    custody.update(self.state,'S1',self.lease['generation'],phase='branching',pr=None)
                result=self.publish(1061);self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertEqual(self.row()['status'],'bound');self.assertTrue((self.run/'locks-bound').exists())
                from plan_next_parts import pr_binding
                binding=json.loads((self.state/'plan-pr-agreements/7.json').read_text())
                self.assertEqual(binding['admission'],self.admitted)
                pr_binding.verify_body((self.run/'remote-body').read_text(),self.admitted)
                self.assertFalse((self.state/'ESCALATE-initial-S1.json').exists())
                self.assertFalse(custody.protects(self.state,self.run))
                self.assertEqual(self.git('rev-list','--count','HEAD'),'2')
                # A separate job generation/fixture for the next fault.
                if fault!='create':self.setUp()

    def test_existing_remote_missing_provenance_is_repaired_without_local_prose(self):
        from plan_next_parts import pr_binding
        self.adopt_existing()
        (self.run/'created').touch()
        remote='(S1) remote author changed this prose.\n'
        (self.run/'remote-body').write_text(remote)
        (self.repo/'.autopilot/pr-body.md').write_text('(S1) independently regenerated local draft')
        result=self.publish();self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        actual=(self.run/'remote-body').read_text()
        self.assertTrue(actual.startswith(remote));self.assertNotIn('regenerated local draft',actual)
        pr_binding.verify_body(actual,self.admitted)
        self.assertEqual((self.run/'body-edits').read_text().splitlines(),['edited'])
        self.assertEqual(json.loads((self.state/'plan-pr-agreements/7.json').read_text())['admission'],self.admitted)
        self.assertEqual(self.row()['status'],'bound')

    def test_existing_remote_wrong_task_block_is_not_overwritten_or_bound(self):
        from plan_next_parts import pr_binding
        self.adopt_existing()
        (self.run/'created').touch()
        remote='(S1) original remote prose\n'+pr_binding.provenance({**self.admitted,'slice_id':'S2'})
        (self.run/'remote-body').write_text(remote)
        result=self.publish();self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('PR body admission provenance differs',result.stderr)
        self.assertEqual((self.run/'remote-body').read_text(),remote)
        self.assertFalse((self.run/'body-edits').exists())
        self.assertFalse((self.state/'plan-pr-agreements/7.json').exists())
        self.assertFalse((self.run/'locks-bound').exists())
        self.assertEqual(self.row()['status'],'pending')

    def test_recovery_after_binding_retains_initial_head_and_records_author_repair(self):
        first=self.publish(1000,'after-comment')
        self.assertNotEqual(first.returncode,0,first.stdout+first.stderr)
        self.assertEqual(self.row()['status'],'pending')
        target=self.state/'plan-pr-agreements/7.json'
        retained=target.read_bytes();initial=json.loads(retained)
        (self.repo/'x').write_text('further author repair')
        second=self.publish(1061)
        self.assertEqual(second.returncode,0,second.stdout+second.stderr)
        head=self.git('rev-parse','HEAD');self.assertNotEqual(head,initial['head'])
        self.assertEqual(target.read_bytes(),retained)
        observed=self.state/'plan-pr-agreement-observations/7'/(head+'.json')
        self.assertEqual(json.loads(observed.read_bytes())['admission'],self.admitted)
        self.assertEqual(self.row()['status'],'bound')

    def test_retry_cap_backoff_and_nonzero_gate_through_production(self):
        for fault in ('gate','push','commit','create'):
            with self.subTest(fault=fault):
                if fault=='commit':
                    hook=self.repo/'.git/hooks/pre-commit';hook.write_text('#!/bin/sh\nexit 1\n');hook.chmod(0o755)
                first=self.publish(1000,fault);self.assertNotEqual(first.returncode,0,first.stdout+first.stderr)
                self.assertEqual(self.row()['attempt'],1)
                before=(self.run/'executors').read_bytes()
                for now in (1001,1059):self.assertNotEqual(self.publish(now,fault).returncode,0)
                self.assertEqual((self.run/'executors').read_bytes(),before)
                self.assertEqual(self.row()['attempt'],1)
                self.assertNotEqual(self.publish(1060,fault).returncode,0)
                self.assertEqual(self.row()['attempt'],2)
                self.assertNotEqual(self.publish(1179,fault).returncode,0)
                self.assertEqual(self.row()['attempt'],2)
                self.assertNotEqual(self.publish(1180,fault).returncode,0)
                row=self.row();self.assertEqual((row['attempt'],row['status']),(3,'terminal-held'))
                alert=json.loads((self.state/'ESCALATE-initial-S1.json').read_text())
                self.assertEqual(alert['task_code'],'S1');self.assertIn('exhausted',alert['reason'])
                self.assertIn(fault,row['last_error'].lower())
                before=(self.run/'executors').read_bytes()
                self.assertNotEqual(self.publish(9999,fault).returncode,0)
                self.assertEqual((self.run/'executors').read_bytes(),before)
                self.assertEqual(self.row()['attempt'],3)
                self.assertTrue(custody.protects(self.state,self.run))
                self.assertEqual(len(list(self.state.glob('gate-blocked-slot*'))),3 if fault=='gate' else 0)
                if fault!='create':self.setUp()

    def test_corrupt_and_missing_fields_isolated_by_real_pending_cli(self):
        root=self.job.parent
        for name,raw in [('00-broken','{bad'),('01-values','{}'),('02-slot',json.dumps(dict(status='pending',values={})))]:
            (root/(name+'.json')).write_text(raw)
        (root/'03-directory.json').mkdir()
        (root/'04-symlink.json').symlink_to(self.repo/'x')
        result=self.shell('task_lease initial-pending 1\n')
        self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(result.stdout.strip(),'1')
        for name in ('00-broken','01-values','02-slot'):
            held=json.loads((root/(name+'.json')).read_text());self.assertEqual(held['status'],'terminal-held')
            alert=json.loads((self.state/('ESCALATE-initial-'+name+'.json')).read_text())
            self.assertIn('invalid initial publication record',alert['reason']);self.assertIn('quarantined',held)
            self.assertIn('run cleanup is disabled by this corrupt job',alert['reason'])
        self.assertTrue(custody.protects(self.state,self.root/'unrelated-run'))
        for name in ('03-directory','04-symlink'):
            alert=json.loads((self.state/('ESCALATE-initial-'+name+'.json')).read_text())
            self.assertIn('run cleanup is disabled by this corrupt job',alert['reason'])
        self.assertEqual((self.repo/'x').read_text(),'implemented')
        self.assertEqual(self.row()['status'],'pending')
        result=self.publish();self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        # Held jobs neither count as pending nor prevent normal dispatch.
        result=self.shell('task_lease initial-pending 1\n');self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.strip(),'')

    def test_recovery_fetch_failure_consumes_attempt_then_resumes_after_backoff(self):
        origin=self.root/'origin.git'
        self.git('remote','set-url','origin',str(self.root/'offline.git'))
        with patch.object(custody.time,'time',return_value=1000):
            self.assertEqual(custody.initial_next(self.state,1,authority=lambda *args:None),'')
        row=self.row()
        self.assertEqual((row['status'],row['attempt'],row['last_attempt'],row['next_attempt_at']),
                         ('pending',1,1000,1060))
        self.assertIn('fetch',row['last_error'])
        self.git('remote','set-url','origin',str(origin))
        result=self.shell('task_lease initial-pending 1\n',1059)
        self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(result.stdout.strip(),'')
        with patch.object(custody.time,'time',return_value=1060):
            self.assertIn('INITIAL_RESUME=1',custody.initial_next(self.state,1,authority=lambda *args:None))
        self.assertEqual(self.row()['attempt'],1)
        result=self.publish(1060)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual((self.row()['status'],self.row()['attempt']),('bound',2))
        self.assertFalse((self.state/'ESCALATE-initial-S1.json').exists())

    def test_recovery_api_budget_backoff_and_shared_three_attempt_cap(self):
        from plan_evidence import Provider
        provider=Provider.__new__(Provider);provider.api_budget=0
        def authority(*args):provider.api('pulls?state=open',fresh=True)
        for now,attempt,due in ((1000,1,1060),(1060,2,1180),(1180,3,1360)):
            with patch.object(custody.time,'time',return_value=now):
                self.assertEqual(custody.initial_next(self.state,1,authority=authority),'')
            row=self.row()
            self.assertEqual((row['attempt'],row['last_attempt'],row['next_attempt_at']),(attempt,now,due))
            self.assertEqual(row['status'],'pending' if attempt<3 else 'terminal-held')
            self.assertIn('REST evidence budget exhausted',row['last_error'])
            before=self.job.read_bytes()
            with patch.object(custody.time,'time',return_value=due-1):
                self.assertEqual(custody.initial_next(self.state,1,authority=authority),'')
            self.assertEqual(self.job.read_bytes(),before)
        alert=json.loads((self.state/'ESCALATE-initial-S1.json').read_text())
        self.assertEqual((alert['status'],alert['attempt']),('terminal-held',3))
        self.assertIn('retry budget exhausted',alert['reason'])
        with patch.object(custody.time,'time',return_value=9999):
            self.assertEqual(custody.initial_next(self.state,1,authority=authority),'')
        self.assertEqual(self.row()['attempt'],3)

    def test_recovery_github_503_is_pending_after_provider_retries(self):
        from plan_evidence import Provider
        provider=Provider.__new__(Provider)
        def authority(*args):
            def response(*args,**kwargs):
                return subprocess.CompletedProcess([],1,b'HTTP/2 503 Service Unavailable\r\n\r\n',b'')
            with patch('plan_evidence.subprocess.run',side_effect=response) as transport, \
                    patch('plan_evidence.time.sleep'):
                try:provider.api('pulls?state=open',fresh=True)
                finally:self.assertEqual(transport.call_count,3)
        with patch.object(custody.time,'time',return_value=1000):
            self.assertEqual(custody.initial_next(self.state,1,authority=authority),'')
        self.assertEqual((self.row()['status'],self.row()['attempt'],self.row()['next_attempt_at']),
                         ('pending',1,1060))
        self.assertIn('GitHub evidence unreadable:',self.row()['last_error'])
        self.assertIn('503',self.row()['last_error'])

    def test_recovery_oserror_and_subprocess_timeout_are_pending(self):
        for error in (OSError('temporary I/O failure'),subprocess.TimeoutExpired('git',30)):
            with self.subTest(error=error):
                with patch.object(custody.time,'time',return_value=1000), \
                        patch.object(custody,'initial_authority',side_effect=error) as authority:
                    self.assertEqual(custody.initial_next(self.state,1,authority=authority),'')
                self.assertEqual((self.row()['status'],self.row()['attempt'],self.row()['next_attempt_at']),
                                 ('pending',1,1060))
                self.setUp()

    def test_real_authority_refusal_is_held_immediately_without_attempt(self):
        tasks=self.root/'missing-plan';tasks.mkdir()
        with patch.dict(os.environ,PILOT_EVIDENCE_TASKS=str(tasks)), \
                patch.object(custody.time,'time',return_value=1000):
            self.assertEqual(custody.initial_next(self.state,1),'')
        row=self.row()
        self.assertEqual((row['status'],row['attempt']),('terminal-held',0))
        self.assertNotIn('next_attempt_at',row)
        alert=json.loads((self.state/'ESCALATE-initial-S1.json').read_text())
        self.assertIn('initial recovery refused:',alert['reason'])
        self.assertIn('master-plan.json',alert['reason'])

    def test_recovery_semantic_refusals_hold_without_backoff(self):
        for fault in ('authority','packet','branch'):
            with self.subTest(fault=fault):
                if fault=='packet':(self.repo/'.autopilot/task-packet.md').write_text('changed packet')
                if fault=='branch':self.git('checkout','-q','main')
                def authority(*args):raise ValueError('plan no longer executable')
                with patch.object(custody.time,'time',return_value=1000):
                    self.assertEqual(custody.initial_next(self.state,1,authority=authority),'')
                row=self.row()
                self.assertEqual((row['status'],row['attempt']),('terminal-held',0))
                self.assertNotIn('next_attempt_at',row)
                self.assertIn('initial recovery refused:',row['last_error'])
                self.setUp()

    def test_changed_custody_is_held_then_scan_continues_to_later_job(self):
        import copy
        bad=copy.deepcopy(self.row());bad['task_code']='A0';bad['values']['PLAN_NEXT']='A0'
        path=self.job.parent/'A0.json';path.write_text(json.dumps(bad))
        (self.state/'task-leases/A0.json').write_text(json.dumps(dict(generation='changed')))
        # Missing plan authority is a real production refusal for the later job,
        # proving the bad first record did not abort the scan before that check.
        tasks=self.root/'tasks';tasks.mkdir()
        with patch.dict(os.environ,PILOT_EVIDENCE_TASKS=str(tasks)):
            self.assertEqual(custody.initial_next(self.state,1),'')
        self.assertIn('custody changed',json.loads(path.read_text())['last_error'])
        later=json.loads((self.state/'ESCALATE-initial-S1.json').read_text())
        self.assertIn('master-plan.json',later['reason']);self.assertEqual(self.row()['status'],'terminal-held')
        source=read_prep((Path(__file__).resolve().parents[2]/'prep.sh'))
        start=source.index('# The slot lock serializes recovery;')
        end=source.index('\nif [ -n "$fixpr" ]; then',start)
        result=self.shell('SLOT=1; fixpr=""; adopt=""\n'+source[start:end]+'\necho normal-work\n')
        self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(result.stdout.strip(),'normal-work')

    def test_abandoned_third_attempt_is_held_without_another_writer(self):
        row=self.row();row.update(attempt=3,last_attempt=1000);self.job.write_text(json.dumps(row))
        result=self.shell('task_lease initial-pending 1\n',9999)
        self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(result.stdout.strip(),'')
        self.assertEqual(self.row()['status'],'terminal-held')
        self.assertTrue((self.state/'ESCALATE-initial-S1.json').exists())

    def test_start_does_not_hold_another_slots_active_third_attempt(self):
        import copy
        other=copy.deepcopy(self.row());other['task_code']='S2';other['values'].update(PLAN_NEXT='S2',SLOT='2')
        other.update(attempt=3,last_attempt=1000,next_attempt_at=1180)
        path=self.job.parent/'S2.json';path.write_text(json.dumps(other))
        result=self.publish();self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(json.loads(path.read_text()),other)
        self.assertFalse((self.state/'ESCALATE-initial-S2.json').exists())

    def admission_job(self):
        import shlex
        self.job.unlink()
        admission=self.run/'libadmit-A.md';admission.write_text('NONE: no dependency work\n')
        self.values.update(LA_SHA=pa.sha(admission),LA_TC='S1',LA_AT='1970-01-01T00:00:01Z',LA_EPOCH='1',
                           LA_ARCH=str(self.root/'archive'),LA_HEAD=self.base,LA_REL='S1/initial.md')
        projection='\n'.join(k+'='+shlex.quote(v) for k,v in self.values.items())
        # Actual producer block, so a missing export would fail this test too.
        source=read_prep((Path(__file__).resolve().parents[2]/'prep.sh'))
        start=source.index('  export W SLOT PLAN_NEXT TASK_BASE_BRANCH TASK_WORK_BRANCH TASK_LEASE_RECORD TASK_START_HEAD')
        end=source.index('\nfi\ninitial_publish',start)
        result=self.shell(projection+'\n'+source[start:end]+'\n')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.row()['values'],self.values)

    def test_recovered_admission_epoch_is_durable_and_ordering_proven(self):
        self.admission_job()
        result=self.publish();self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        body=(self.run/'comment').read_text()
        self.assertIn('- ordering: PROVEN:',body);self.assertNotIn('NOT PROVEN',body)
        self.assertIn(self.values['LA_ARCH'],body)

    def test_admission_comment_lost_response_and_after_comment_crash_deduplicate(self):
        for fault in ('comment','after-comment'):
            with self.subTest(fault=fault):
                self.admission_job()
                result=self.publish(1000,fault);self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertEqual(self.row()['status'],'pending')
                result=self.publish(1061);self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertEqual((self.run/'comment-posts').read_text().splitlines(),['post'])
                self.assertEqual((self.repo/'.autopilot/pr-body.md').read_text().count('## LIBRARY_ADMISSION'),1)
                if fault=='comment':self.setUp()

    def test_closed_branch_pr_is_terminal_held_with_alert(self):
        result=self.publish(fault='closed');self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(self.row()['status'],'terminal-held')
        self.assertIn('closed or merged PR',self.row()['last_error'])
        self.assertTrue((self.state/'ESCALATE-initial-S1.json').exists())

    def test_nonplan_commit_failure_escalates_retained_patch(self):
        hook=self.repo/'.git/hooks/pre-commit';hook.write_text('#!/bin/sh\nexit 1\n');hook.chmod(0o755)
        result=self.shell('W='+repr(str(self.run))+'\nSLOT=1; INITIAL_JOB=""; PRIO_TAKEN=""; PRIO_FILE=""; initial_publish\n')
        self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
        alert=self.state/'ESCALATE-commit-rejected-s1';self.assertTrue(alert.exists())
        self.assertIn(str(self.run),alert.read_text());self.assertEqual(len(list(self.state.glob('wip-commit-rejected-*.patch'))),1)
        self.assertFalse((self.state/'roadmap-wip.patch').exists())
