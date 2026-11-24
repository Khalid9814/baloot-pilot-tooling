import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from sup.tests.test_ci_test_scope import ScopeFixture, REPO


class ScopeDataReaderTests(ScopeFixture):
    def test_generic_ancestors_do_not_match_readers_or_manifests(self):
        self.write(
            'sup/tests/test_generic.py',
            "A = 'sup'\nB = 'sup/tests'\n",
        )
        self.write('sup/unrelated/test-data.json', '{"value": 1}\n')
        self.write('sup/change.py', 'VALUE=2\n')
        self.commit('add unrelated data')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/change.py', 'VALUE=3\n')
        self.commit('change source')
        modules = self.modules()['modules']
        self.assertNotIn('test_generic.py', modules)

    def test_manifest_only_maps_own_directory_or_referenced_path(self):
        self.write('sup/elsewhere/nested.json', '{"value": "unrelated"}\n')
        self.write('sup/checks/test-data.json', '{"value": "reader.py"}\n')
        self.write('sup/checks/reader.py', 'VALUE=2\n')
        self.write('sup/tests/test_manifest_parent.py', "VALUE='sup'\n")
        self.commit('manifest fixtures')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/checks/reader.py', 'VALUE=3\n')
        self.commit('reader change')
        self.assertNotIn('test_manifest_parent.py', self.modules()['modules'])

    def test_string_referenced_runner_is_reverse_reachable(self):
        self.write('sup/primary_evidence.py', 'from sup.primary_evidence_parts import identity\n')
        self.write('sup/primary_evidence_parts/__init__.py', 'identity = True\n')
        self.write('sup/tests/test_primary_evidence_identity_bounds.py', "RUNNER='sup/primary_evidence.py'\n")
        self.commit('path runner fixture')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/primary_evidence_parts/__init__.py', 'identity = False\n')
        self.commit('change extracted part')
        self.assertIn('test_primary_evidence_identity_bounds.py', self.modules()['modules'])

    def test_high_risk_reader_expansion_and_cmdlink_pathreader_fixture(self):
        self.write('sup/cmdlink/source.py', 'VALUE=2\n')
        self.commit('cmdlink source change')
        modules = set(self.modules()['modules'])
        self.assertIn('test_pathreader.py', modules)
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/prep/source.py', 'VALUE=2\n')
        self.commit('prep change')
        self.assertIn('test_pathreader.py', self.modules()['modules'])
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/checks/source.py', 'VALUE=2\n')
        self.commit('reader change')
        self.assertIn('test_pathreader.py', self.modules()['modules'])

    def test_MUTATION_PREP_READER_PREFIX_DROPPED(self):
        self.write('sup/prep/prep_only.py', 'VALUE=1\n')
        self.write('sup/checks/prep_only_reader.py',
                   "SOURCE='reader-prefix:sup/prep/'\n")
        self.write('sup/tests/test_prep_only_reader.py',
                   'from sup.checks import prep_only_reader\n')
        self.commit('prep reader fixture')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/prep/prep_only.py', 'VALUE=2\n')
        self.commit('change prep-only reader target')
        self.assertIn('test_prep_only_reader.py', self.modules()['modules'])

    def test_deleted_json_manifest_is_read_from_trusted_base(self):
        self.write('sup/data/old.json', '{"files": ["sup/alpha.py"]}\n')
        self.commit('manifest base')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/alpha.py', 'VALUE=2\n')
        self.git('rm', 'sup/data/old.json')
        self.commit('change data and delete manifest')
        self.assertIn('test_direct.py', self.modules()['modules'])



if __name__ == '__main__':
    unittest.main()
