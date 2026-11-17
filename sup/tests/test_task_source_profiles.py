"""Complete profile storage has a compact immutable wire reference, never GO."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
from task_close import source_profiles as profiles,source_profile


def _missing_producer_modules():
    # The full producer profile needs modules from later A6-21 slices. Skip
    # only while those files are absent; once they exist, any Held from
    # capture() is a real failure and must fail these tests.
    missing = []
    for directory, names in source_profile._MINIMUM.items():
        suffix = '.sh' if directory in ('sup/prep', 'sup/cloud_review') else '.py'
        missing += [directory + '/' + name + suffix for name in names
                    if not (SUP.parent / directory / (name + suffix)).is_file()]
    return missing


_MISSING = _missing_producer_modules()


@unittest.skipIf(_MISSING, 'needs producer modules from a later A6-21 slice: '
                 + ', '.join(_MISSING[:6]) + (' ...' if len(_MISSING) > 6 else ''))
class TaskSourceProfiles(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.state=Path(temp.name)/'baloot-state';self.state.mkdir()
        # Actual current code bytes are observed; no deployment/Owner/runtime
        # permission is manufactured by retaining this read-only source data.
        self.profile=source_profile.capture()
        self.ref=profiles.retain(self.state,self.profile)
        self.row=dict(task_code='PROFILE',source_profile_ref=self.ref)

    def test_compact_wire_reference_retains_all_canonical_files_modes_types(self):
        self.assertLess(len(json.dumps(self.ref).encode()),256)
        self.assertEqual(profiles.load(self.state,self.row),self.profile)
        loaded=profiles.require(self.state,self.row)
        self.assertEqual(loaded,self.profile)
        for key in ('files','modes','types'):
            self.assertEqual(set(loaded[key]),set(self.profile[key]))
        self.assertGreater(len(loaded['files']),1)
        self.assertNotIn('source_profile',self.row)

    def test_identical_profile_retains_one_immutable_sidecar(self):
        before=profiles.path(self.state,self.ref['digest']).read_bytes()
        self.assertEqual(profiles.retain(self.state,self.profile),self.ref)
        self.assertEqual(profiles.path(self.state,self.ref['digest']).read_bytes(),before)
        self.assertEqual(len(list((self.state/'.task-close/source-profiles').glob('*.json'))),1)

    def test_forged_digest_or_full_row_profile_cannot_substitute_retained_reference(self):
        for row in (dict(self.row,source_profile_ref=dict(self.ref,digest='a'*64)),
                    dict(self.row,source_profile=self.profile),
                    dict(source_profile=self.profile),
                    dict(self.row,source_profile_ref=dict(self.ref,files=self.profile['files']))):
            with self.subTest(keys=list(row)):
                with self.assertRaises(ValueError):profiles.require(self.state,row)
        self.assertEqual(profiles.load(self.state,self.row),self.profile)

    def test_corrupt_retained_map_never_becomes_a_partial_success(self):
        changed=copy.deepcopy(self.profile);changed['files'].pop(next(iter(changed['files'])))
        path=profiles.path(self.state,self.ref['digest']);path.write_text(json.dumps(changed))
        before=path.read_bytes()
        with self.assertRaisesRegex(ValueError,'digest differs'):profiles.require(self.state,self.row)
        self.assertEqual(path.read_bytes(),before)
        with self.assertRaisesRegex(ValueError,'immutable retained'):profiles.retain(self.state,self.profile)
        self.assertEqual(path.read_bytes(),before)

    def test_missing_sidecar_is_held_instead_of_recapturing_or_blessing_current_bytes(self):
        profiles.path(self.state,self.ref['digest']).unlink()
        with self.assertRaisesRegex(ValueError,'unavailable'):profiles.require(self.state,self.row)
        self.assertFalse(profiles.path(self.state,self.ref['digest']).exists())

    def test_sidecar_or_directory_symlink_is_not_profile_authority(self):
        path=profiles.path(self.state,self.ref['digest']);raw=path.read_bytes()
        outside=self.state.parent/'foreign.json';outside.write_bytes(raw)
        path.unlink();path.symlink_to(outside)
        with self.assertRaises(ValueError):profiles.require(self.state,self.row)
        self.assertEqual(outside.read_bytes(),raw)
        path.unlink();parent=path.parent;parent.rmdir();parent.symlink_to(self.state.parent,target_is_directory=True)
        with self.assertRaises(ValueError):profiles.require(self.state,self.row)
        self.assertEqual(outside.read_bytes(),raw)

    def test_saved_profiles_are_excluded_from_worker_snapshots_and_forged_install(self):
        from state_generation import snapshot,install
        import base64,hashlib
        name='.task-close/source-profiles/'+self.ref['digest']+'.json'
        before=profiles.path(self.state,self.ref['digest']).read_bytes()
        observed=snapshot(self.state,'khalidWorks')
        self.assertNotIn(name,observed['files'])
        record=dict(data=base64.b64encode(before).decode(),sha256=hashlib.sha256(before).hexdigest())
        with self.assertRaisesRegex(ValueError,'unsafe state member'):
            install(self.state,dict(version=1,files={name:record}),observed,worker_output=True)
        self.assertEqual(profiles.path(self.state,self.ref['digest']).read_bytes(),before)

    def test_large_profile_data_has_small_real_process_wire_and_no_launch_authority(self):
        import hashlib,os,subprocess
        names=['baloot-autopilot3/docs/'+('p'*200)+format(n,'04d')+'.md' for n in range(2048)]
        body=dict(schema=source_profile.SCHEMA,files={n:'a'*64 for n in names},
                  modes={n:292 for n in names},types={n:'file' for n in names})
        raw=json.dumps(body,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()
        self.assertGreater(len(raw),1024*1024)
        self.assertLess(len(raw),profiles.LIMIT)
        large=dict(body,digest=hashlib.sha256(raw).hexdigest())
        ref=profiles.retain(self.state,large);wire=json.dumps(dict(task_code='LARGE',source_profile_ref=ref))
        self.assertLess(len(wire.encode()),512)
        result=subprocess.run([sys.executable,'-c','import json,os;print(json.loads(os.environ["TASK_LEASE_RECORD"])["source_profile_ref"]["digest"])'],
            env=dict(os.environ,TASK_LEASE_RECORD=wire),capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.strip(),ref['digest'])
        self.assertEqual(profiles.load(self.state,json.loads(wire)),large)
        # Storage/digest validity cannot bless synthetic maps as this actual
        # producer's complete code. No app writer or Task GO runs in this test.
        with self.assertRaisesRegex(ValueError,'differs from actual complete'):
            profiles.require(self.state,json.loads(wire))
        self.assertEqual(profiles.load(self.state,self.row),self.profile)


if __name__=='__main__':unittest.main()
