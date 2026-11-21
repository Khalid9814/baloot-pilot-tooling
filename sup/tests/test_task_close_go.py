"""Public Task GO protocol contracts, isolated from missing producer modules."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from task_close import go, records, source_profile, source_profiles


class TaskCloseGoTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.state=Path(temp.name)/'state'; self.state.mkdir()
        self.code='A6-21'; self.generation='a'*32
        self.profile={'schema':'task-source-profile/v2','files':{},'modes':{},'types':{},'digest':'b'*64}
        self.row={'task_code':self.code,'generation':self.generation,'packet':'packet',
            'identity':{'pid':123,'boot':'boot','created':4},'host':'sknana','phase':'bound',
            'branch':'pilot/task','pr':17,'source_profile_ref':{'schema':'task-source-profile-reference/v1','digest':'b'*64}}
        records.save(self.state/'task-leases'/f'{self.code}.json',self.row)
        self.session={'peer':['192.0.2.1','1234','192.0.2.2','22'],
                      'issuer_key_sha256':'c'*64,'account':'khalid'}
        self.provider=lambda state,row:self.profile

    def begin(self, **kw):
        return go.begin(self.state,task_code=self.code,generation=self.generation,kind='writer',
            request_token='d'*64,session_provider=lambda:self.session,profile_provider=self.provider,**kw)

    def test_public_begin_accept_issue_finish_transitions(self):
        reservation,challenge=self.begin()
        self.assertEqual(reservation['phase'],'starting')
        accepted=go.accept(challenge,task_row=self.row,actual_profile_digest='b'*64,
                           actor=self.row['identity'])
        message={'schema':'task-effect-go/v1','publication_id':challenge['publication_id'],
                 'challenge':challenge,'actor':accepted['actor']}
        receipt=go.issue(self.state,message,session_provider=lambda:self.session,profile_provider=self.provider)
        self.assertEqual(receipt['schema'],'task-effect-go/v1')
        self.assertEqual(go.issue(self.state,message,session_provider=lambda:self.session,
                                  profile_provider=self.provider),receipt)
        completion={'publication_id':challenge['publication_id'],'actor':accepted['actor'],'status':'completed'}
        done=go.finish(self.state,challenge['publication_id'],task_code=self.code,generation=self.generation,
                       completion=completion,profile_provider=self.provider)
        saved=records.load(self.state/'task-publications'/self.generation/(challenge['publication_id']+'.json'))
        self.assertEqual(saved['phase'],'completed')
        self.assertEqual(done['schema'],'worker-completion/v1')

    def test_generation_terminal_profile_and_effect_refusals(self):
        with self.assertRaisesRegex(ValueError,'Task GO Task generation differs from current Task'):
            go.begin(self.state,task_code=self.code,generation='e'*32,kind='writer',request_token='d'*64,
                session_provider=lambda:self.session,profile_provider=self.provider)
        with mock.patch.dict(go.records.__dict__,{}):
            records.save(self.state/'.task-close'/'by-task'/f'{self.code}-{self.generation}.json',{'intent':True})
            with self.assertRaisesRegex(ValueError,'Task GO terminal barrier active'):
                self.begin()
        records.member(self.state,'.task-close/by-task/'+self.code+'-'+self.generation+'.json').unlink()
        with self.assertRaisesRegex(ValueError,'Task GO effect kind is unknown'):
            go.begin(self.state,task_code=self.code,generation=self.generation,kind='unknown',request_token='d'*64,
                session_provider=lambda:self.session,profile_provider=self.provider)
        with self.assertRaisesRegex(ValueError,'Task GO profile differs from Task reference'):
            go.begin(self.state,task_code=self.code,generation=self.generation,kind='writer',request_token='d'*64,
                session_provider=lambda:self.session,profile_provider=lambda *_:dict(self.profile,digest='f'*64))

    def test_duplicate_begin_and_lost_response_replay(self):
        first,challenge=self.begin(publication_id='1'*32)
        again,again_challenge=self.begin(publication_id='1'*32)
        self.assertEqual(first,again); self.assertEqual(challenge,again_challenge)
        with self.assertRaisesRegex(ValueError,'Task GO effect already has unresolved custody'):
            go.begin(self.state,task_code=self.code,generation=self.generation,kind='writer',request_token='e'*64,
                publication_id='2'*32,session_provider=lambda:self.session,profile_provider=self.provider)

    def test_challenge_shape_actor_and_session_refuse_independently(self):
        _,challenge=self.begin()
        with self.assertRaisesRegex(ValueError,'Task GO message shape differs'):
            go.accept(dict(challenge,unexpected=True),task_row=self.row,actual_profile_digest='b'*64,
                      actor=self.row['identity'])
        with self.assertRaisesRegex(ValueError,'Task GO actor identity differs'):
            go.accept(challenge,task_row=self.row,actual_profile_digest='b'*64,actor={'pid':1})
        actor=self.row['identity']; message={'schema':'task-effect-go/v1','publication_id':challenge['publication_id'],
            'challenge':challenge,'actor':actor}
        changed=dict(self.session,peer=['192.0.2.9','1234','192.0.2.2','22'])
        with self.assertRaisesRegex(ValueError,'Task GO session differs from reservation'):
            go.issue(self.state,message,session_provider=lambda:changed,profile_provider=self.provider)

    def test_projection_validation_and_lazy_expiry(self):
        with self.assertRaisesRegex(ValueError,'Task GO projection differs'):
            go.begin(self.state,task_code=self.code,generation=self.generation,kind='projection',mode='bad',paths=['a'],
                request_token='d'*64,session_provider=lambda:self.session,profile_provider=self.provider)
        with mock.patch.object(go,'_now',return_value=1000):
            old,_=self.begin(publication_id='3'*32)
        with mock.patch.object(go,'_now',return_value=1601):
            new,_=go.begin(self.state,task_code=self.code,generation=self.generation,kind='writer',request_token='e'*64,
                publication_id='4'*32,session_provider=lambda:self.session,profile_provider=self.provider)
        self.assertEqual(new['phase'],'starting')
        self.assertEqual(records.load(self.state/'task-publications'/self.generation/(old['publication_id']+'.json'))['phase'],'expired')

    def test_real_capture_holds_on_missing_producer_modules(self):
        with self.assertRaises(source_profile.Held) as caught:
            source_profiles.capture(self.state)
        self.assertEqual(str(caught.exception),'required producer modules missing: sup/task_close')

    def test_source_profile_drops_missing_legacy_fixed_member_and_inventories_go(self):
        self.assertNotIn('sup/task-publish.py',source_profile._FIXED)
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            for directory,minimum in source_profile._MINIMUM.items():
                target=root/directory; target.mkdir(parents=True)
                suffix='.sh' if directory in ('sup/prep','sup/cloud_review') else '.py'
                for name in minimum: (target/(name+suffix)).touch()
            for name in source_profile._FIXED:
                path=root/name; path.parent.mkdir(parents=True,exist_ok=True); path.touch()
            (root/'sup/task_close/go.py').touch()
            (root/'sup/task_close/new_test_helper.py').touch()
            (root/'sup').mkdir(exist_ok=True)
            names,_=source_profile._members(root)
        self.assertIn('sup/task_close/go.py',names)
        self.assertNotIn('sup/task-publish.py',names)


if __name__=='__main__': unittest.main()
