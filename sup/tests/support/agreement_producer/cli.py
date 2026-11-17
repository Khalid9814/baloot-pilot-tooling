"""ProducerTests: cli methods; dependencies resolve through the public entry."""


class CliMethods:
    def test_tick_failure_does_not_fail_parent_or_wait_for_producer(self):
        with self._test_api.tempfile.TemporaryDirectory() as tmp:
            root = self._test_api.Path(tmp); (root/'sup').mkdir(); (root/'state').mkdir()
            self._test_api.shutil.copyfile(self._test_api.SUP/'agreement-tick.sh', root/'sup/agreement-tick.sh')
            (root/'sup/agreement-producer.py').write_text('import sys; sys.exit(17)\n')
            r = self._test_api.subprocess.run(['bash','-euc', 'D="$1"; S="$D/state"; source "$D/sup/agreement-tick.sh"; echo tick-continues', '_', str(root)], capture_output=True, text=True, timeout=5)
            self.assertEqual(r.returncode, 0, r.stderr); self.assertIn('tick-continues', r.stdout)
            self.assertIn('agreement-tick.sh', self._test_api.read_baloot(self._test_api.SUP.parent/'baloot.sh'))

    def test_agent_scope_mismatch_cannot_be_hidden_by_pilot_scope(self):
        old = self.p.launch
        def divergent(d, a):
            old(d, a)
            if a == 'Claude':
                meta, body = self._test_api.pa.document(d/'claude-position.md')
                self._test_api.doc(d/'claude-position.md', meta, body.replace('EXPECTED_FILES: ["docs/x.md"]', 'EXPECTED_FILES: ["other.ts"]'))
                original = self.fixture.d
                try:
                    self.fixture.d = d; self.fixture.reseal(a)
                finally: self.fixture.d = original
        self.p.launch = divergent
        out = self.produce()
        self.assertEqual(out['status'], 'failed', out)
        self.assertEqual(out['rounds'][0]['differences'], ['EXPECTED_FILES'])
        self.assertFalse(self.dryruns)
        self.assertFalse(self.posted)

    def test_reviewer_cannot_assent_to_another_packet_hash(self):
        old = self.p.review
        self.p.review = lambda d,a,p:dict(old(d,a,p), packet_sha256='0'*64)
        self.assertEqual(self.produce()['status'], 'escalated')
        self.assertFalse(self.posted)

    def test_dryrun_failure_does_not_publish_or_install(self):
        def fail(_): raise self._test_api.subprocess.CalledProcessError(2, ['scope-dryrun'])
        self.p.dry_run = fail
        self.assertEqual(self.produce()['status'], 'failed')
        self.assertFalse(self.posted)
        self.assertFalse((self.state/'plan-packets/S1.md').exists())

    def test_cli_with_stub_launchers_publishes_valid_bound_artifacts(self):
        # The entire process boundary is injectable, but production validators
        # still consume full synthetic trace/proxy receipts from the launchers.
        script = self.root/'stub.py'; templates = self.root/'templates'; templates.mkdir()
        evidence = self._test_api.json.loads(self._test_api.json.dumps(self.evidence))
        source = self._test_api.ap.COMMENT_URL+'1'
        for key in ('primary_evidence', 'scope_constraints'):
            for row in evidence[key]:
                if row['source'] != self._test_api.ap.sources.ADMIN_SOURCE: row['source'] = source
        from sup.tests import test_owner_ledger_chain as owner_fixture
        seed = owner_fixture.OwnerChain(); seed.setUp()
        ledger = self.root/'ledger.md'; chain = self.root/'chain.tsv'
        ledger.write_text(seed.ledger+'- 2026-11-12T00:00:00Z OWNER chat S1 Question: «S1: do this exact task?» Answer verbatim: «yes»\n')
        chain.write_text(owner_fixture.CHAIN.encode(owner_fixture.CHAIN.inventory(ledger.read_text(), seed.plan)))
        owner_fixture.CHAIN.record_checkpoint(owner_fixture.CHAIN.checkpoint_path(chain),owner_fixture.CHAIN.decode(chain.read_text())[-1][3],'fixture:completed-owner-echo')
        for row in evidence['owner_instructions']:
            row['source'] = 'ledger:2026-11-12T00:00:00Z'
        evidence_dir = self.root/'evidence'; evidence_dir.mkdir()
        (evidence_dir/'S1.json').write_text(self._test_api.json.dumps(evidence))
        inputs = self._test_api.ap.build_inputs(self.slice, evidence, self.p.base, self.p.owner_source, self.p.primary_source)
        self._test_api.doc(templates/'inputs.md', inputs)
        for agent in ('Codex', 'Claude'): self.launch(templates, agent)
        posts = self.root/'posts.json'; calls = self.root/'calls'
        script.write_text(r"""import json,sys,shutil
from pathlib import Path
mode=sys.argv[1]
root=Path(__file__).parent
if mode=='choose':
    ready=(root/'agreements/S1/agreement.md').exists()
    print(json.dumps(dict(result='AGREEMENT_REPORT',ready=[dict(slice_id='S1',request='READY')] if ready else [],packet_requests=[] if ready else [dict(slice_id='S1',request='WRITE')],first_executable=dict(slice_id='S1',request='READY' if ready else 'WRITE'))))
elif mode=='launch':
    d=Path(sys.argv[sys.argv.index('--directory')+1]);a=sys.argv[sys.argv.index('--agent')+1].lower()
    shutil.copyfile(root/'templates'/(a+'-position.md'),d/(a+'-position.md'))
    shutil.copytree(root/'templates'/(a+'-isolation'),d/(a+'-isolation'))
    with (root/'calls').open('a') as out:out.write(a+'\n')
    with (root/'models').open('a') as out:out.write(sys.argv[sys.argv.index('--model')+1]+'\n')
elif mode=='review':
    r=json.load(sys.stdin);print(json.dumps(dict(author=r['agent'],packet_sha256=r['packet_sha256'],verdict='agree',questions=[],reason='Both fixed positions match the final scope and approach.')))
elif mode=='publish':
    r=json.load(sys.stdin);d=Path(r['directory']);m=r['metadata'];m['posted_comment_url']='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-2'
    text='```json\n'+json.dumps(m)+'\n```\n';(d/'agreement.md').write_text(text)
    (root/'posts.json').write_text(json.dumps(dict(id=2,html_url=m['posted_comment_url'],updated_at='2026-11-12T00:00:00Z',user=dict(login='fixture'),issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527',body=text)))
elif mode=='comment':
    r=json.load(sys.stdin)
    if r['comment_id']==1:print(json.dumps(dict(id=1,html_url='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-1',updated_at='2026-11-12T00:00:00Z',user=dict(login='Khalid9814'),issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527',body='S1: do this exact task')))
    else:print((root/'posts.json').read_text())
elif mode=='dryrun':pass
else:sys.exit(9)
""")
        plan = self.root/'plan.json'; plan.write_text(self._test_api.json.dumps(dict(slices=[self.slice])))
        command = [self._test_api.sys.executable, str(self._test_api.SUP/'agreement-producer.py'), '--slice-id', 'S1',
                   '--plan', str(plan), '--state', str(self.state), '--agreements', str(self.agreements),
                   '--repo', str(self.root/'unused-repo'), '--base', self.p.base,
                   '--evidence-dir', str(evidence_dir), '--config', str(self.root/'no-config'),
                   '--ledger', str(ledger), '--chain', str(chain),
                   '--codex-model','fixture-codex','--claude-model','fixture-claude']
        for flag, mode in [('plan-next','choose'),('position','launch'),('review','review'),('publish','publish'),('comment','comment'),('dry-run','dryrun')]:
            command += ['--'+flag+'-command-json', self._test_api.json.dumps([self._test_api.sys.executable,str(script),mode])]
        # A GitHub comment cannot authorize intent, even from the owner.
        unchained = self._test_api.json.loads(self._test_api.json.dumps(evidence))
        unchained['owner_instructions'][0]['source'] = source
        (evidence_dir/'S1.json').write_text(self._test_api.json.dumps(unchained))
        rejected = self._test_api.subprocess.run(command, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn('chained owner chat', rejected.stdout+rejected.stderr)
        self.assertFalse(calls.exists())
        (evidence_dir/'S1.json').write_text(self._test_api.json.dumps(evidence))
        first = list(command)
        first[first.index('--slice-id'):first.index('--slice-id')+2] = ['--next', '1']
        # The scheduler now honors the same real governor gate as prep. Keep
        # the observation and all process output inside this private fixture.
        import os
        now=int(self._test_api.time.time())
        (self.state/'load-level').write_text('LEVEL=green\nSLOTS=5\nVITEST_WORKERS=4\nGENERATION='+'a'*32+f'\nUPDATED={now}\nSINCE={now}\n')
        process_env=dict(os.environ,BALOOT_HOST='khalidWorks',BALOOT_LOG=str(self.root/'remedy.log'))
        for invocation in (first, command):
            result = self._test_api.subprocess.run(invocation, capture_output=True, text=True, timeout=20,env=process_env)
            self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
            # A skipped --next followed by successful direct production must
            # not accidentally satisfy the scheduler integration assertion.
            if invocation is first:
                self.assertTrue(posts.is_file(),result.stdout+result.stderr)
                self.assertEqual(calls.read_text().splitlines(),['codex','claude'])
                self.assertTrue((self.agreements/'S1/agreement.md').is_file())
                self.assertEqual((self.root/'models').read_text().splitlines(),['fixture-codex','fixture-claude'])
        self.assertEqual(calls.read_text().splitlines(), ['codex','claude'])
        self._test_api.pa.check(self.agreements/'S1', 'S1', self.state/'plan-packets/S1.md', self.p.base,
                 lambda n:self._test_api.json.loads(posts.read_text()), self.p.owner_source,
                 primary_source=self.p.primary_source, slice_intent=self.slice, owner=self.p.owner)
        self.assertFalse((self.state/'agreement-wait.json').exists())

        # The real CLI launch/reporting boundary must retain stderr too. Every
        # path and command remains in this test's temporary state/fixture tree.
        failed_state = self.root/'refused-state'
        failed_agreements = self.root/'refused-agreements'
        failed_command = list(command)
        failed_command[failed_command.index('--state')+1] = str(failed_state)
        failed_command[failed_command.index('--agreements')+1] = str(failed_agreements)
        refusal = 'ISOLATION REFUSED: actual access escaped the declared sandbox surface'
        failed_command[failed_command.index('--position-command-json')+1] = self._test_api.json.dumps([
            self._test_api.sys.executable, '-c', 'import sys;print('+repr(refusal)+',file=sys.stderr);sys.exit(125)'])
        result = self._test_api.subprocess.run(failed_command,capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,1,result.stdout+result.stderr)
        failed = self._test_api.json.loads(result.stdout)[0]
        directory = self._test_api.Path(failed['directory'])
        self.assertIn(refusal,failed['reason'])
        retained=self._test_api.json.loads((directory/'status.json').read_text())
        self.assertIn(refusal,retained['rounds'][0]['reason'])
        self.assertNotIn('rounds',failed)
        self.assertLess(len(result.stdout),2000)
        self.assertIn(refusal,(directory/'codex-launcher.log').read_text())
        self.assertIn(refusal,(failed_state/'ESCALATE-agreement-S1').read_text())
        failures=self._test_api.json.loads((failed_state/'agreement-producer-alert.json').read_text())['failures']
        detail=(failed_state/failures['S1']['diagnostic_ref']['path']).read_text()
        self.assertIn(refusal,self._test_api.json.loads(detail)['reason'])
