"""Public Task GO protocol contracts, isolated from missing producer modules."""
from pathlib import Path
import sys
import tempfile
import unittest
import json
import os
import subprocess
from unittest import mock

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from task_close import go, go_support, records, source_profile, source_profiles


class TaskCloseGoTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state=Path(temp.name)/'state'
        self.state.mkdir()
        self.code='A6-21'
        self.generation='a'*32
        self.profile={'schema':'task-source-profile/v2','files':{},'modes':{},'types':{},'digest':'b'*64}
        self.row={'task_code':self.code,'generation':self.generation,'packet':'packet',
            'identity':{'pid':123,'boot':'boot','created':4},'host':'sknana','phase':'bound',
            'branch':'pilot/task','pr':17,'source_profile_ref':{'schema':'task-source-profile-reference/v1','digest':'b'*64}}
        self.claim={'pr':17,'generation':'f'*32}
        claim_dir=self.state/'claimlock-17'
        claim_dir.mkdir()
        (claim_dir/'generation').write_text(self.claim['generation']+'\n')
        records.save(self.state/'task-leases'/f'{self.code}.json',self.row)
        self.session={'peer':['192.0.2.1','1234','192.0.2.2','22'],
                      'issuer_key_sha256':'c'*64,'account':'khalid'}
        self.provider=lambda state,row:self.profile

    def begin(self, **kw):
        args=dict(task_code=self.code,generation=self.generation,kind='writer',request_token='d'*64,
                  session_provider=lambda:self.session,profile_provider=self.provider,claim=self.claim)
        args.update(kw)
        return go.begin(self.state,**args)



    def test_generation_terminal_profile_and_effect_refusals(self):
        with self.assertRaisesRegex(ValueError,'Task GO Task generation differs from current Task'):
            go.begin(self.state,task_code=self.code,generation='e'*32,kind='writer',request_token='d'*64,
                session_provider=lambda:self.session,profile_provider=self.provider,claim=self.claim)
        self.assertFalse((self.state/'task-publications').exists())
        reservation,_=self.begin(publication_id='f'*32)
        with mock.patch.dict(go.records.__dict__,{}):
            records.save(self.state/'.task-close'/'by-task'/f'{self.code}-{self.generation}.json',{'intent':True})
            with self.assertRaisesRegex(ValueError,'Task GO terminal barrier active'):
                self.begin()
        self.assertEqual(records.load(self.state/'task-publications'/self.generation/
                                      (reservation['publication_id']+'.json'))['phase'],'starting')
        records.member(self.state,'.task-close/by-task/'+self.code+'-'+self.generation+'.json').unlink()
        with self.assertRaisesRegex(ValueError,'Task GO effect kind is unknown'):
            go.begin(self.state,task_code=self.code,generation=self.generation,kind='unknown',request_token='d'*64,
                session_provider=lambda:self.session,profile_provider=self.provider,claim=self.claim)
        with self.assertRaisesRegex(ValueError,'Task GO profile differs from Task reference'):
            self.begin(profile_provider=lambda *_:dict(self.profile,digest='f'*64))
        self.assertEqual(len(list((self.state/'task-publications'/self.generation).glob('*.json'))),1)

    def test_duplicate_begin_and_lost_response_replay(self):
        first,challenge=self.begin(publication_id='1'*32)
        again,again_challenge=self.begin(publication_id='1'*32)
        self.assertEqual(first,again)
        self.assertEqual(challenge,again_challenge)
        with self.assertRaisesRegex(ValueError,'Task GO effect already has unresolved custody'):
            go.begin(self.state,task_code=self.code,generation=self.generation,kind='writer',request_token='e'*64,
                publication_id='2'*32,session_provider=lambda:self.session,profile_provider=self.provider,claim=self.claim)

    def test_challenge_shape_actor_and_session_refuse_independently(self):
        _,challenge=self.begin()
        with self.assertRaisesRegex(ValueError,'Task GO message shape differs'):
            go.accept(dict(challenge,unexpected=True),task_row=self.row,actual_profile_digest='b'*64,
                      actor=self.row['identity'],claim=self.claim)
        with self.assertRaisesRegex(ValueError,'Task GO actor identity differs'):
            go.accept(challenge,task_row=self.row,actual_profile_digest='b'*64,actor={'pid':1},claim=self.claim)

    def test_MUTATION_GO_ACCEPT_TASK_BINDING(self):
        _,challenge=self.begin()
        for key,value in (('task_code','A6-22'),('packet','changed'),('pr',18),
                          ('host','other'),('identity',dict(self.row['identity'],pid=124))):
            with self.subTest(field=key),self.assertRaisesRegex(ValueError,'Task GO challenge differs from current Task'):
                go.accept(challenge,task_row=dict(self.row,**{key:value}),claim=self.claim,
                          actual_profile_digest='b'*64,actor=self.row['identity'])

    def test_MUTATION_GO_ACCEPT_ACTOR_HOLDER(self):
        _,challenge=self.begin()
        with self.assertRaisesRegex(ValueError,'Task GO actor differs from Task holder'):
            go.accept(challenge,task_row=self.row,claim=self.claim,actual_profile_digest='b'*64,
                      actor=dict(self.row['identity'],pid=124))

    def test_MUTATION_GO_ACCEPT_CLAIM_GENERATION(self):
        _,challenge=self.begin()
        challenge['claim_generation']='e'*32
        with self.assertRaisesRegex(ValueError,'Task GO accept claim generation differs'):
            go.accept(challenge,task_row=self.row,claim=self.claim,actual_profile_digest='b'*64,
                      actor=self.row['identity'])

    def test_projection_validation_and_lazy_expiry(self):
        with self.assertRaisesRegex(ValueError,'Task GO projection differs'):
            go.begin(self.state,task_code=self.code,generation=self.generation,kind='projection',mode='bad',paths=['a'],
                request_token='d'*64,session_provider=lambda:self.session,profile_provider=self.provider,claim=self.claim)
        with mock.patch.object(go,'_now',return_value=1000):
            old,_=self.begin(publication_id='3'*32)
        with mock.patch.object(go,'_now',return_value=1601):
            new,_=go.begin(self.state,task_code=self.code,generation=self.generation,kind='writer',request_token='e'*64,
                publication_id='4'*32,session_provider=lambda:self.session,profile_provider=self.provider,claim=self.claim)
        self.assertEqual(new['phase'],'starting')
        self.assertEqual(records.load(self.state/'task-publications'/self.generation/(old['publication_id']+'.json'))['phase'],'expired')

    def test_MUTATION_GO_CLAIM_GENERATION(self):
        bad=dict(self.claim,generation='e'*32)
        with self.assertRaisesRegex(ValueError,'Task GO claim generation differs'):
            self.begin(claim=bad,publication_id='1'*32)

    def test_MUTATION_GO_ABSENT_CLAIM(self):
        with self.assertRaisesRegex(ValueError,'Task GO claim is missing'):
            self.begin(claim=None,publication_id='2'*32)

    def test_MUTATION_GO_CLAIM_UNBOUNDED_READ(self):
        path=self.state/'claimlock-17'/'generation'
        path.unlink()
        os.mkfifo(path)
        script=("import sys\nsys.path.insert(0, %r)\nfrom task_close import go_support\n"
                "from pathlib import Path\ntry:\n go_support.claim(Path(sys.argv[1]),17,{'pr':17,'generation':'%s'})\n"
                "except ValueError as error:\n print(error)\n" % (str(SUP), 'f'*32))
        result=subprocess.run([sys.executable,'-c',script,str(self.state)],capture_output=True,text=True,timeout=2)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.strip(),'Task GO claim is missing')

    def test_MUTATION_GO_CLAIM_SIZE_LIMIT(self):
        generation=self.claim['generation'].encode()
        (self.state/'claimlock-17'/'generation').write_bytes(generation+b' '*(129-len(generation)))
        with self.assertRaisesRegex(ValueError,'Task GO claim is missing'):
            self.begin(publication_id='2'*32)


    def test_MUTATION_GO_CHALLENGE_SCHEMA(self):
        _,challenge=self.begin(publication_id='4'*32)
        challenge['schema']='wrong'
        with self.assertRaisesRegex(ValueError,'Task GO challenge schema differs'):
            go.accept(challenge,task_row=self.row,claim=self.claim,actual_profile_digest='b'*64,actor=self.row['identity'])




    def test_MUTATION_GO_BEGIN_LOST_RESPONSE_REPLAY(self):
        first,challenge=self.begin(publication_id='8'*32)
        again,again_challenge=self.begin(publication_id='9'*32)
        # Same token and peer locate the durable first reservation, regardless of requested publication ID.
        self.assertEqual(first,again)
        self.assertEqual(challenge,again_challenge)
        self.assertEqual(len(list((self.state/'task-publications'/self.generation).glob('*.json'))),1)

    def test_MUTATION_GO_BEGIN_REPLAY_CONFLICT(self):
        self.begin(publication_id='a'*32)
        with self.assertRaisesRegex(ValueError,'Task GO begin replay conflicts with reservation'):
            go.begin(self.state,task_code=self.code,generation=self.generation,kind='create',
                request_token='d'*64,publication_id='a'*32,session_provider=lambda:self.session,
                profile_provider=self.provider,claim=self.claim)

    def test_MUTATION_GO_PUBLICATION_ID_DIFFERENT_TOKEN(self):
        self.begin(publication_id='b'*32)
        with self.assertRaisesRegex(ValueError,'Task GO begin replay conflicts with reservation'):
            self.begin(publication_id='b'*32,kind='create',request_token='e'*64)

    def test_MUTATION_GO_BEGIN_REPLAY_REQUIRES_STARTING_PHASE(self):
        reservation,_=self.begin(publication_id='c'*32)
        path=self.state/'task-publications'/self.generation/(reservation['publication_id']+'.json')
        records.save(path,dict(reservation,phase='completed'))
        with self.assertRaisesRegex(ValueError,'Task GO reservation phase is unknown'):
            self.begin(publication_id='c'*32)

    def test_MUTATION_GO_LAZY_EXPIRY(self):
        with mock.patch.object(go,'_now',return_value=1000):
            old,_=self.begin(publication_id='c'*32)
        with mock.patch.object(go,'_now',return_value=1601):
            newer,_=go.begin(self.state,task_code=self.code,generation=self.generation,kind='writer',
                request_token='e'*64,publication_id='d'*32,session_provider=lambda:self.session,
                profile_provider=self.provider,claim=self.claim)
        self.assertEqual(newer['phase'],'starting')
        oldpath=self.state/'task-publications'/self.generation/(old['publication_id']+'.json')
        self.assertEqual(records.load(oldpath)['phase'],'expired')

    def test_MUTATION_GO_EXPIRE_SYMLINK(self):
        outside=Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(outside))
        reservation,_=self.begin(publication_id='5'*32)
        external=outside/(reservation['publication_id']+'.json')
        external_row=dict(reservation,deadline=0)
        records.save(external,external_row)
        publications=self.state/'task-publications'
        (publications/self.generation).rename(publications/(self.generation+'.saved'))
        (publications/self.generation).symlink_to(outside,target_is_directory=True)
        with self.assertRaisesRegex(ValueError,'Task GO generation directory is unsafe'):
            self.begin(request_token='e'*64,publication_id='6'*32)
        self.assertEqual(records.load(external),external_row)


    def test_MUTATION_GO_PROJECTION_UNIQUE_and_parent_paths(self):
        for paths in (['a','a'],['../secret'],['a/../secret'],[[1]], [{}]):
            with self.subTest(paths=paths),self.assertRaisesRegex(ValueError,'Task GO projection differs'):
                go.begin(self.state,task_code=self.code,generation=self.generation,kind='projection',
                    request_token='d'*64,session_provider=lambda:self.session,profile_provider=self.provider,
                    claim=self.claim,mode='capture',paths=paths,publication_id='1'*32)

    def test_MUTATION_GO_ABSOLUTE_PATH(self):
        with self.assertRaisesRegex(ValueError,'Task GO projection differs'):
            self.begin(kind='projection',mode='capture',paths=['/x'],publication_id='1'*32)

    def test_MUTATION_GO_NON_PROJECTION_MODE_PATHS(self):
        for mode,paths in (('capture',[]),(None,['file'])):
            with self.subTest(mode=mode,paths=paths),self.assertRaisesRegex(ValueError,'Task GO message shape differs'):
                self.begin(mode=mode,paths=paths,publication_id='2'*32)




    def test_MUTATION_GO_ACCEPT_PROFILE_DIGEST(self):
        _,challenge=self.begin(publication_id='6'*32)
        with self.assertRaisesRegex(ValueError,'Task GO profile differs from Task reference'):
            go.accept(challenge,task_row=self.row,claim=self.claim,actual_profile_digest='f'*64,actor=self.row['identity'])


    def test_MUTATION_GO_CORRUPT_PUBLICATION(self):
        path=self.state/'task-publications'/self.generation/'bad.json'
        path.parent.mkdir(parents=True)
        path.write_text('null')
        with self.assertRaisesRegex(ValueError,'Task GO reservation is corrupt'):
            self.begin(publication_id='8'*32)

    def test_MUTATION_GO_RESERVATION_SCHEMA(self):
        reservation,_=self.begin(publication_id='9'*32)
        path=self.state/'task-publications'/self.generation/(reservation['publication_id']+'.json')
        for change in (dict(reservation,phase='startin'),
                       {key:value for key,value in reservation.items() if key!='holder'}):
            records.save(path,change)
            with self.assertRaisesRegex(ValueError,'Task GO reservation is corrupt'):
                self.begin(request_token='e'*64,publication_id='a'*32)

    def test_JSON_INPUT_BOUNDS_and_recursion(self):
        with self.assertRaisesRegex(ValueError,'Task GO message shape differs'):
            go.accept('{',task_row=self.row,claim=self.claim)
        with mock.patch.object(go.support,'encode',side_effect=RecursionError):
            with self.assertRaisesRegex(ValueError,'Task GO message shape differs'):
                go.accept([],task_row=self.row,claim=self.claim)

    def test_MUTATION_GO_INPUT_SIZE(self):
        oversized=json.dumps('x'*65537)
        with self.assertRaisesRegex(ValueError,'Task GO message exceeds size limit'):
            go.accept(oversized,task_row=self.row,claim=self.claim)


    def test_MUTATION_GO_SSH_TUPLE_FIELDS(self):
        self.assertEqual(go._peer({'SSH_CONNECTION':'2001:db8::1 1234 192.0.2.2 22'}),
                         ['2001:db8::1','1234','192.0.2.2','22'])
        with self.assertRaisesRegex(ValueError,'Task GO authenticated peer unavailable'):
            go._peer({'SSH_CONNECTION':'192.0.2.1 1234 192.0.2.2 22','SSH_CLIENT':'192.0.2.9 1234 22'})
        self.assertEqual(go._peer({'SSH_CONNECTION':'192.0.2.1 1234 198.51.100.20 22',
                                   'SSH_CLIENT':'192.0.2.1 1234 22'}),
                         ['192.0.2.1','1234','198.51.100.20','22'])
        with tempfile.TemporaryDirectory() as directory:
            key=Path(directory)/'id_ed25519.pub'
            import base64
            keydata=base64.b64encode(b'fake-public-key').decode()
            key.write_text('ssh-ed25519 '+keydata+' test\n')
            key.chmod(0o600)
            self.assertEqual(go._issuer(key,expected_uid=__import__('os').getuid()),
                             __import__('hashlib').sha256(b'fake-public-key').hexdigest())

    def test_MUTATION_GO_ISSUER_PERMS(self):
        with tempfile.TemporaryDirectory() as directory:
            key=Path(directory)/'id_ed25519.pub'
            import base64
            key.write_text('ssh-ed25519 '+base64.b64encode(b'fake-public-key').decode()+' test\n')
            key.chmod(0o622)
            with self.assertRaisesRegex(ValueError,'Task GO authenticated peer unavailable'):
                go._issuer(key,expected_uid=__import__('os').getuid())

    def test_MUTATION_GO_ISSUER_UID(self):
        import base64, os
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); key=root/'id_ed25519.pub'
            key.write_text('ssh-ed25519 '+base64.b64encode(b'fake-public-key').decode()+' test\n')
            key.chmod(0o600)
            with self.assertRaisesRegex(ValueError,'Task GO authenticated peer unavailable'):
                go._issuer(key,expected_uid=os.getuid()+1)

    def test_MUTATION_GO_ISSUER_REGULAR_FILE(self):
        import base64, os
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); key=root/'id_ed25519.pub'
            key.write_text('ssh-ed25519 '+base64.b64encode(b'fake-public-key').decode()+' test\n')
            key.chmod(0o600)
            link=root/'link.pub'; link.symlink_to(key)
            info=mock.Mock(st_mode=__import__('stat').S_IFLNK|0o600,st_uid=os.getuid())
            with mock.patch.object(Path,'lstat',return_value=info):
                with self.assertRaisesRegex(ValueError,'Task GO authenticated peer unavailable'):
                    go._issuer(link,expected_uid=os.getuid())

    def test_MUTATION_GO_PEER_FIELD_COUNTS(self):
        for fields in ('192.0.2.1 1234 192.0.2.2',
                       '192.0.2.1 1234 192.0.2.2 22 extra'):
            with self.subTest(fields=fields), self.assertRaisesRegex(
                    ValueError,'Task GO authenticated peer unavailable'):
                go._peer({'SSH_CONNECTION':fields})

    def test_MUTATION_GO_SESSION_ACCOUNT(self):
        with self.assertRaisesRegex(ValueError,'Task GO authenticated peer unavailable'):
            go.support.session(lambda:dict(self.session,account='other'))

    def test_MUTATION_GO_SESSION_SHAPE(self):
        for session in (dict(self.session,peer=['192.0.2.1','1234','192.0.2.2']),
                        dict(self.session,unexpected=True)):
            with self.subTest(session=session), self.assertRaisesRegex(
                    ValueError,'Task GO authenticated peer unavailable'):
                go.support.session(lambda:session)

    def test_MUTATION_GO_REPLAY_PEER(self):
        self.begin(publication_id='7'*32)
        other=dict(self.session,peer=['192.0.2.9','1234','192.0.2.2','22'])
        with self.assertRaisesRegex(ValueError,'Task GO authenticated SSH peer differs from reservation'):
            self.begin(session_provider=lambda:other,publication_id='8'*32)


    def test_missing_listed_producer_module_refuses_capture_inventory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for directory, minimum in source_profile._MINIMUM.items():
                target = root / directory
                target.mkdir(parents=True)
                suffix = '.sh' if directory in ('sup/prep', 'sup/cloud_review') else '.py'
                for name in minimum:
                    if (directory == 'sup/task_close' and
                            name == 'worker_transport_recovery'):
                        continue
                    (target / (name + suffix)).touch()
            for name in source_profile._FIXED:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            (root / 'sup').mkdir(exist_ok=True)
            with self.assertRaises(source_profile.Held) as caught:
                source_profile._members(root)
        self.assertEqual(str(caught.exception),
                         'required producer modules missing: sup/task_close')

    def test_source_profile_drops_missing_legacy_fixed_member_and_inventories_go(self):
        self.assertNotIn('sup/task-publish.py',source_profile._FIXED)
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            for directory,minimum in source_profile._MINIMUM.items():
                target=root/directory
                target.mkdir(parents=True)
                suffix='.sh' if directory in ('sup/prep','sup/cloud_review') else '.py'
                for name in minimum: (target/(name+suffix)).touch()
            for name in source_profile._FIXED:
                path=root/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.touch()
            (root/'sup/task_close/go.py').touch()
            (root/'sup/task_close/new_test_helper.py').touch()
            (root/'sup').mkdir(exist_ok=True)
            names,_=source_profile._members(root)
        self.assertIn('sup/task_close/go.py',names)
        self.assertNotIn('sup/task-publish.py',names)

    test_MUTATION_GO_TASK_GENERATION=test_generation_terminal_profile_and_effect_refusals
    test_MUTATION_GO_PROFILE_PROVIDER_IDENTITY=test_generation_terminal_profile_and_effect_refusals
    test_MUTATION_GO_TERMINAL_BARRIER=test_generation_terminal_profile_and_effect_refusals
    test_MUTATION_GO_DUPLICATE_BEGIN=test_duplicate_begin_and_lost_response_replay


if __name__=='__main__': unittest.main()
