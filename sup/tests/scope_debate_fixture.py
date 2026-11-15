"""Hosted measured source -> actual debate/packet checks; transport alone is synthetic."""
import json
import agreement_producer as producer
import packet_agreement as packet
import plan_agreement
from sup.tests.test_agreement_producer import ProducerTests,doc


def agreed(test,authority,sid):
    """Do not replace source, Owner, proof, consensus, or agreement validators."""
    plan=authority.plan();row,p,manifest,built=authority.build(plan,sid)
    f=ProducerTests();f.setUp();test.addCleanup(f.doCleanups)
    values={'OBJECTIVE':row['objective'],'TASK_TITLE':row['title'],
            'EXPECTED_FILES':json.dumps(row['expected_files'],ensure_ascii=False),
            'UNRESOLVED_QUESTIONS':'none'}
    for agent in ('Codex','Claude'):
        path=f.fixture.d/(agent.lower()+'-position.md');meta,body=packet.document(path)
        body='\n'.join(key+': '+values[key] if key in values else line
                       for line in body.splitlines() for key in [line.partition(':')[0]])+'\n'
        doc(path,meta,body)
        cfgpath=f.fixture.d/(agent.lower()+'-isolation/config.json')
        cfg=json.loads(cfgpath.read_bytes());cfg['position']['base']=authority.f.base
        cfgpath.write_text(json.dumps(cfg));f.fixture.reseal(agent)
    agreements=authority.state/'packet-agreements';p.agreements=agreements
    def publish(directory,metadata):
        number=10000+len(f.posted)
        doc(directory/'agreement.md',dict(metadata,posted_comment_url=producer.COMMENT_URL+str(number)))
        f.posted[number]=dict(issue_url=producer.ISSUE_URL,body=(directory/'agreement.md').read_text())
    f.p=producer.Producer(authority.state,agreements,authority.f.base,p.owner.block,
        authority.primary(p,sid),f.launch,f.review,publish,lambda n:f.posted[n],
        lambda path:f.dryruns.append(path.read_bytes()),owner=p.owner,
        ask_owner=lambda *a,**kw:(_ for _ in ()).throw(AssertionError('technical scope must not ask Owner')))
    previous=f.p.packet_path(row)
    original=previous.read_text() if previous.exists() else None
    result=f.p.produce(row,manifest,original=original)
    test.assertEqual(result['status'],'agreed',result)
    test.assertEqual(f.launched,['Codex','Claude']);test.assertEqual(f.reviewed,['Codex','Claude'])
    test.assertEqual([r['status'] for r in result['rounds']],['agreed'])
    installed=f.p.packet_path(row);test.assertEqual(len(f.dryruns),1)
    test.assertEqual(producer.exact_files(installed.read_text()),set(row['expected_files']))
    checked=f.p.validate(agreements/sid,row,installed)
    test.assertEqual(checked['packet_sha256'],packet.sha(installed))
    def api(path,*args,**kwargs):
        prefix='issues/comments/'
        if not path.startswith(prefix):raise AssertionError('unexpected external transport '+path)
        n=int(path[len(prefix):]);url=producer.COMMENT_URL+str(n)
        if n in f.posted:
            value=dict(f.posted[n],id=n,html_url=url,user=dict(login='fixture-supervisor'),updated_at='2026-11-15T00:00:00Z')
            p.inputs['github:'+path]=json.dumps(value).encode();return value
        # Referenced root/MINI evidence uses the fixture's original recorded
        # transport. The publication above never replaces those authorities.
        p.read(url);return json.loads(p.inputs['github:'+path])
    p.api=api
    # A successful production status alone is insufficient: consume the actual
    # installed packet through the same sealed-directory validator as admission.
    actual=plan_agreement.check(p,row,installed,authority.f.base)
    test.assertEqual(actual['packet_sha256'],checked['packet_sha256'])
    test.assertTrue(any('/plan-scope-proof-files/' in key for key in p.inputs))
    return row,p,installed,checked,built
