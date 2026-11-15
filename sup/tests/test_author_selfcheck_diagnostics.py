"""Hosted actual author checker CLI, offline Git and private budget commands."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]


class AuthorSelfcheckDiagnostics(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name);self.repo=self.root/'repo';self.repo.mkdir()
        self.tools=self.root/'tools';self.tools.mkdir();self.events=self.root/'budget-events'
        self.auto=self.repo/'.autopilot';self.auto.mkdir()
        self.packet=self.auto/'task-packet.md';self.body=self.auto/'pr-body-update.md'
        self.admission=self.root/'frozen.md';self.guidance=self.auto/'supervisor-guidance.md'
        self.output=self.root/'diagnostics.json'
        self.entries=[f'LIBRARY_ADMISSION: API {i} | Python@3 | pathlib | fixture' for i in range(7)]
        self.admission.write_text('\n'.join(self.entries)+'\n');self.body.write_bytes(self.admission.read_bytes())
        (self.auto/'pr-body-current.md').write_text('Legacy LIBRARY_ADMISSION\nNONE: legacy helper\n')
        self.packet.write_text('EXPECTED_FILES: ["source.txt"]\nSAFETY_CHECK: private fixture\n')
        self.guidance.write_text('No extra scope\n');(self.repo/'.gitignore').write_text('.autopilot/\n')
        (self.repo/'source.txt').write_text('base\n');self.scripts({'verify:source-file-size':0})
        (self.tools/'gate.py').write_text('''import json,sys
from types import SimpleNamespace
def package_manifests(repo):
    path=repo/'package.json'
    return [SimpleNamespace(path=path,scripts=json.loads(path.read_text())['scripts'])]
def scripts_named(manifests,predicate):
    return [(manifest,name) for manifest in manifests for name in manifest.scripts if predicate(name)]
def script_spec(repo,manifest,name):
    code="import os,sys;from pathlib import Path;f=Path(os.environ['BUDGET_EVENTS']).open('a');f.write(sys.argv[1]+'\\\\n');f.close();sys.exit(int(sys.argv[2]))"
    return SimpleNamespace(argv=[sys.executable,'-c',code,name,str(manifest.scripts[name])])
''')
        self.git('init','-q');self.git('config','user.name','Test');self.git('config','user.email','test@example.com')
        self.git('add','.');self.git('commit','-qm','base');self.git('update-ref','refs/remotes/origin/main','HEAD')
        (self.repo/'source.txt').write_text('candidate repair\n');self.git('commit','-qam','repair')

    def git(self,*args):
        return subprocess.check_output(['git','-C',str(self.repo),*args],text=True,stderr=subprocess.DEVNULL).strip()

    def scripts(self,values):(self.repo/'package.json').write_text(json.dumps(dict(scripts=values)))

    def check(self,*options,diagnostics=True):
        args=[sys.executable,'-B',str(ROOT/'sup/author_selfcheck.py')]
        if diagnostics:args+=['--diagnostics-file',str(self.output)]
        return subprocess.run([*args,*options,*map(str,(self.repo,self.packet,self.body,self.admission,self.guidance))],
                              cwd=self.root,env=dict(os.environ,CODEX_TASKS_DEVTOOLS=str(self.tools),BUDGET_EVENTS=str(self.events)),
                              capture_output=True,text=True,timeout=60)

    def result(self):
        value=json.loads(self.output.read_bytes());payload={k:v for k,v in value.items() if k!='payload_sha256'}
        raw=json.dumps(payload,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
        self.assertEqual(value['payload_sha256'],hashlib.sha256(raw).hexdigest())
        return value,{row['name']:row for row in value['checks']}

    def test_existing_five_arguments_and_optional_report_run_real_budget_and_bind_inputs(self):
        ordinary=self.check(diagnostics=False);self.assertEqual(ordinary.returncode,0,ordinary.stderr+ordinary.stdout)
        self.assertFalse(self.output.exists());before=self.body.read_bytes(),self.admission.read_bytes()
        completed=self.check();self.assertEqual(completed.returncode,0,completed.stderr+completed.stdout)
        value,checks=self.result();self.assertTrue(value['ok']);self.assertEqual(value['context']['head'],self.git('rev-parse','HEAD'))
        self.assertEqual(checks['file-size.command.0']['details']['returncode'],0)
        self.assertIn('verify:source-file-size',self.events.read_text())
        self.assertEqual(value['inputs']['admission']['sha256'],hashlib.sha256(before[1]).hexdigest())
        self.assertEqual(value['inputs']['body']['sha256'],hashlib.sha256(before[0]).hexdigest())
        self.assertEqual(value['inputs']['budget-manifest.0']['sha256'],hashlib.sha256((self.repo/'package.json').read_bytes()).hexdigest())
        self.assertEqual((self.body.read_bytes(),self.admission.read_bytes()),before)

    def test_actual_cli_collects_two_missing_entries_failed_commands_and_scope_together(self):
        self.body.write_text('Repair narrative\n'+'\n'.join(self.entries[:5]))
        self.scripts({'verify:source-file-size':7,'verify:other-file-size':9})
        (self.repo/'unapproved.txt').write_text('outside scope\n')
        completed=self.check();self.assertEqual(completed.returncode,1,completed.stderr)
        value,checks=self.result();self.assertFalse(value['ok'])
        self.assertEqual(checks['library-admission']['details']['missing_entries'],self.entries[5:])
        self.assertEqual([checks[f'file-size.command.{i}']['details']['returncode'] for i in range(2)],[7,9])
        for i in range(2):
            self.assertEqual(checks[f'file-size.command.{i}']['code'],'FILE_SIZE_FAILED')
            self.assertEqual(checks[f'file-size.command.{i}']['details']['timeout_seconds'],600)
            self.assertIn('-c',checks[f'file-size.command.{i}']['details']['argv'])
        self.assertIn('unapproved.txt',checks['expected-files']['details']['outside'])
        self.assertIn('LIBRARY_ADMISSION missing or not repeated',completed.stdout)
        for entry in self.entries[5:]:self.assertIn('missing LIBRARY_ADMISSION entry: '+entry,completed.stdout)
        self.assertIn('verify:other-file-size',self.events.read_text())

    def test_absent_budget_and_genuine_missing_admission_are_distinct_typed_failures(self):
        self.scripts({});self.admission.write_text('No entries');(self.auto/'pr-body-current.md').write_text('No entries')
        completed=self.check();self.assertEqual(completed.returncode,1)
        _,checks=self.result();self.assertEqual(checks['file-size.discovery']['code'],'FILE_SIZE_SCRIPT_MISSING')
        self.assertEqual(checks['library-admission']['code'],'ADMISSION_AUTHORITY_MISSING')
        self.assertFalse(self.events.exists())

    def test_frozen_precedence_and_exact_legacy_fallback_are_unchanged(self):
        completed=self.check();self.assertEqual(completed.returncode,0,completed.stderr)
        value,checks=self.result();self.assertEqual(checks['library-admission']['details']['source'],'frozen')
        self.assertNotIn('legacy-current-body',value['inputs'])
        legacy=(self.auto/'pr-body-current.md').read_bytes();self.admission.write_text('No frozen entries')
        self.body.write_bytes(legacy);completed=self.check();self.assertEqual(completed.returncode,0,completed.stderr)
        value,checks=self.result();self.assertEqual(checks['library-admission']['details']['source'],'legacy-current-body')
        self.assertEqual(checks['library-admission']['details']['required_entries'],['NONE: legacy helper'])
        self.assertEqual(value['inputs']['legacy-current-body']['sha256'],hashlib.sha256(legacy).hexdigest())

    def test_command_execution_error_retains_argv_and_timeout_budget_without_pass(self):
        with (self.tools/'gate.py').open('a') as stream:
            stream.write("\ndef script_spec(repo,manifest,name):return SimpleNamespace(argv=['/nonexistent/private-budget-command'])\n")
        completed=self.check();self.assertEqual(completed.returncode,1)
        value,checks=self.result();self.assertFalse(value['ok'])
        row=checks['file-size.command.0'];self.assertEqual(row['status'],'infrastructure')
        self.assertEqual(row['code'],'FILE_SIZE_EXECUTION_ERROR');self.assertIsNone(row['details']['returncode'])
        self.assertEqual(row['details']['argv'],['/nonexistent/private-budget-command'])
        self.assertEqual(row['details']['timeout_seconds'],600);self.assertEqual(row['details']['cwd'],str(self.repo))
        self.assertIn('error',row['details']);self.assertEqual(checks['library-admission']['status'],'pass')

    def test_gate_discovery_failure_and_scope_collection_failure_are_observations_not_pass(self):
        (self.tools/'gate.py').unlink();self.git('update-ref','-d','refs/remotes/origin/main')
        completed=self.check();self.assertEqual(completed.returncode,1)
        value,checks=self.result();self.assertFalse(value['ok'])
        self.assertEqual(checks['file-size.discovery']['status'],'infrastructure')
        self.assertEqual(checks['expected-files']['code'],'EXPECTED_FILES_COLLECTION_ERROR')
        self.assertEqual(checks['library-admission']['status'],'pass')

    def test_diagnostics_never_replace_candidate_source_and_no_skip_checks_mode_exists(self):
        self.output=self.repo/'source.txt';before=self.output.read_bytes()
        completed=self.check();self.assertEqual(completed.returncode,1)
        self.assertIn('outside source',completed.stderr);self.assertEqual(self.output.read_bytes(),before)
        self.assertTrue(self.events.exists())
        completed=self.check('--diagnostics-only');self.assertEqual(completed.returncode,2)
        self.assertIn('unrecognized arguments',completed.stderr)

    def test_unobserved_supplied_guidance_remains_protected_on_failed_scope_collection(self):
        self.guidance=self.root/'external-guidance.md';original=b'Original supervisor guidance stays verbatim\n'
        self.guidance.write_bytes(original);self.output=self.guidance
        for mode in ('missing-expected-files','git-collection-failed'):
            with self.subTest(mode=mode):
                self.packet.write_text('No EXPECTED_FILES\n' if mode=='missing-expected-files' else 'EXPECTED_FILES: ["source.txt"]\n')
                if mode=='git-collection-failed':self.git('update-ref','-d','refs/remotes/origin/main')
                completed=self.check();self.assertEqual(completed.returncode,1,completed.stderr+completed.stdout)
                self.assertIn('diagnostics cannot replace a check input',completed.stderr)
                self.assertEqual(self.guidance.read_bytes(),original)
                self.assertEqual(list(self.root.glob('.author-check-*')),[])

    def test_unused_implicit_legacy_body_cannot_be_replaced_through_an_external_target(self):
        legacy=self.root/'external-current-body.md';original=b'Original legacy body remains untouched\n'
        legacy.write_bytes(original);current=self.auto/'pr-body-current.md';current.unlink();current.symlink_to(legacy)
        self.output=legacy
        completed=self.check();self.assertEqual(completed.returncode,1,completed.stderr+completed.stdout)
        self.assertIn('diagnostics cannot replace a check input',completed.stderr)
        self.assertEqual(legacy.read_bytes(),original);self.assertTrue(current.is_symlink())

    def test_assembly_control_path_still_repeats_frozen_bytes_and_does_not_run_diagnostics(self):
        self.body.write_text('Preserve narrative\n');before=self.admission.read_bytes();receipt=self.root/'assembly.json'
        completed=subprocess.run([sys.executable,'-B',str(ROOT/'sup/author_selfcheck.py'),'--assemble',str(self.body),
                                  str(self.admission),str(receipt),str(self.auto/'pr-body-current.md')],capture_output=True,text=True)
        self.assertEqual(completed.returncode,0,completed.stderr);self.assertIn(before,self.body.read_bytes())
        self.assertTrue(self.body.read_text().startswith('Preserve narrative\n'))
        self.assertEqual(self.admission.read_bytes(),before);self.assertFalse(self.output.exists());self.assertFalse(self.events.exists())


if __name__=='__main__':unittest.main()
