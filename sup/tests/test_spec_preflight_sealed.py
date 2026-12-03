"""Seal ownership and declaration tests for spec preflight."""
import unittest

from sup.engine import spec_preflight
from sup.tests.support.spec_preflight import SpecPreflightFixture


class SpecPreflightSealTests(SpecPreflightFixture):
    def assert_closure_manifest_seal(self, name, bootstrap):
        manifest = self.root / name
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text('{}\n', encoding='utf-8')
        entry = self.root / bootstrap
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text("manifest = '" + name + "'\n", encoding='utf-8')
        self.ref = self.commit('add digest-pinned closure manifest')
        text = self.valid_spec().replace(
            '| `sup/tests/test_existing.py` | 3 | 0 |',
            '| `' + name + '` | 1 | 0 |')
        text = text.replace('- `sup/tests/test_existing.py`', '- `' + name + '`')
        self.assertEqual(['sealed file not declared: ' + name], self.check_text(text))
        declared = text.replace(
            '## Allowed files',
            '## Sealed files\n\n- `' + name + '`\n\n## Allowed files')
        self.assertEqual([], self.check_text(declared))

    def test_prep_closure_manifest_requires_seal_declaration(self):
        self.assert_closure_manifest_seal('sup/prep/closure.json', 'prep.sh')

    def test_baloot_closure_manifest_requires_seal_declaration(self):
        self.assert_closure_manifest_seal('sup/baloot/closure.json', 'baloot.sh')

    def test_sealed_record_selection_and_quoted_membership(self):
        names = [
            'a/extraction.json', 'sample-extraction.json', 'sup/prep/closure.json',
            'sup/baloot/closure.json', 'sup/checks/sample.json',
        ]
        for record in names:
            with self.subTest(record=record):
                self.reset_fixture()
                self.add_seal('sup/tests/test_existing.py', record)
                self.assertEqual(
                    ['sealed file not declared: sup/tests/test_existing.py'], self.run_check())
        for record in ('sup/checks/foo.txt', 'sup/x/foo.json'):
            with self.subTest(record=record):
                self.reset_fixture()
                self.add_seal('sup/tests/test_existing.py', record)
                self.assertEqual([], self.run_check())
        self.reset_fixture()
        self.add_seal('sup/tests/test_existing.py')
        path = self.root / 'sup/checks/sample-extraction.json'
        path.write_text('sup/tests/test_existing.py', encoding='utf-8')
        self.ref = self.commit('make seal unquoted')
        self.assertEqual([], self.run_check())

    def test_implicitly_pinned_public_entries_require_seal_declarations(self):
        families = [
            ('baloot-autoreview-cloud.sh', 'sup/cloud_review/extraction.json'),
            ('baloot.sh', 'sup/baloot/extraction.json'),
            ('baloot.sh', 'sup/baloot/closure.json'),
            ('baloot.sh', 'sup/baloot/current-wiring.json'),
            ('sup/cmdlink-worker.sh', 'sup/cmdlink/extraction.json'),
            ('prep.sh', 'sup/prep/extraction.json'),
            ('prep.sh', 'sup/prep/closure.json'),
            ('prep.sh', 'sup/prep/behavior-revisions.json'),
            ('prep.sh', 'sup/prep/history/s1-extraction.json'),
            ('sup/agreement_producer.py', 'sup/agreement_producer_parts/extraction.json'),
            ('sup/health_invariants.py', 'sup/health_parts/extraction.json'),
            ('sup/isolate.py', 'sup/isolate_parts/extraction.json'),
            ('sup/landing.py', 'sup/landing_parts/extraction.json'),
            ('sup/owner_telegram.py', 'sup/owner_telegram_parts/extraction.json'),
            ('sup/plan_evidence.py', 'sup/plan_evidence_parts/extraction.json'),
            ('sup/plan-next.py', 'sup/plan_next_parts/extraction.json'),
            ('sup/state_generation.py', 'sup/state_generation_parts/extraction.json'),
            ('sup/state_generation.py',
             'sup/state_generation_parts/custody-extraction.json'),
            ('watchdog.py', 'sup/watchdog_parts/extraction.json'),
        ]
        for entry, record in families:
            with self.subTest(entry=entry):
                self.reset_fixture()
                paths = [entry]
                text = self.spec_for_paths(paths)
                self.add_entry_seal(entry, record)
                self.assertEqual(['sealed file not declared: ' + entry],
                                 self.check_text(text))
                declared = text.replace('## Allowed files',
                                        '## Sealed files\n\n- `' + entry + '`\n\n'
                                        '## Allowed files')
                self.assertEqual([], self.check_text(declared))

    def test_entry_certificate_table_has_all_rows(self):
        self.assertEqual(13, len(spec_preflight._ENTRY_CERTIFICATES))
        self.assertEqual(19, sum(map(len, spec_preflight._ENTRY_CERTIFICATES.values())))

    def test_sealed_section_prose_does_not_declare_paths(self):
        text = '## Sealed files\n\nDo not touch `sup/x.json`.\n'
        self.assertEqual('## Allowed files\n', spec_preflight._section_text(
            spec_preflight._tokens(text), 'Sealed files'))
        text = '## Sealed files\n\n`sup/x.json` and `sup/y.json`.\n'
        self.assertEqual('## Allowed files\n', spec_preflight._section_text(
            spec_preflight._tokens(text), 'Sealed files'))

    def test_vendor_manifest_member_requires_seal_declaration(self):
        name = 'companion/conductor/README.md'
        text = self.spec_for_paths([name])
        self.add_vendor_seal(name)
        self.assertEqual(['sealed file not declared: ' + name], self.check_text(text))
        declared = text.replace('## Allowed files',
                                '## Sealed files\n\n- `' + name + '`\n\n'
                                '## Allowed files')
        self.assertEqual([], self.check_text(declared))

    def test_direct_frozen_paths_are_refused(self):
        for name in ('companion/manifest.json', 'sup/checks/other-text-debt.json'):
            with self.subTest(name=name):
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('{}\n', encoding='utf-8')
                self.ref = self.commit('add frozen record')
                self.assertEqual(['frozen file in allowed files: ' + name],
                                 self.check_text(self.spec_for_paths([name])))

    def test_sealed_frozen_owner_and_declaration_contract(self):
        self.add_seal('sup/tests/test_existing.py', 'sup/tests/runtime-entry-inventory.json')
        self.assertEqual([], self.run_check())
        self.reset_fixture()
        self.add_seal('sup/tests/test_existing.py', 'sup/checks/other-text-debt.json')
        self.assertEqual(['frozen file in allowed files: sup/tests/test_existing.py'],
                         self.run_check())
        cases = [
            ('duplicate', '## Sealed files\n\n- `sup/tests/test_existing.py`\n'
             '## Sealed files\n\n- `sup/tests/test_existing.py`',
             ['sealed-files section not parseable']),
            ('heading variant', '## sealed files\n\n- `sup/tests/test_existing.py`',
             ['sealed file not declared: sup/tests/test_existing.py']),
            ('prose', '## Sealed files\n\nplain prose\n',
             ['sealed-files section not parseable']),
            ('empty', '## Sealed files\n\n',
             ['sealed-files section not parseable']),
            ('not allowed', '## Sealed files\n\n- `sup/tests/other.py`\n',
             ['declared sealed file not allowed: sup/tests/other.py']),
            ('not pinned', '## Sealed files\n\n- `sup/tests/test_existing.py`\n',
             ['declared sealed file is not pinned: sup/tests/test_existing.py']),
            ('inline only', '## Sealed files\n\n`sup/tests/test_existing.py`\n',
             []),
            ('section end', '## Sealed files\n\n## Notes\n\n'
             '- `sup/tests/test_existing.py`\n',
             ['sealed-files section not parseable']),
        ]
        for name, section, expected in cases:
            with self.subTest(name=name):
                self.reset_fixture()
                text = self.valid_spec().replace('## Allowed files',
                                                 section + '\n## Allowed files', 1)
                if name not in {'not allowed', 'not pinned', 'section end'}:
                    self.add_seal('sup/tests/test_existing.py')
                self.assertEqual(expected, self.check_text(text))
        pinned = self.valid_spec().replace('## Allowed files',
            '## Sealed files\n\n- `sup/tests/test_existing.py`\n\n## Allowed files')
        self.reset_fixture()
        self.add_seal('sup/tests/test_existing.py')
        self.assertEqual([], self.check_text(pinned))

    def test_section_text_heading_specific_error(self):
        tokens = spec_preflight._tokens(self.valid_spec())
        self.assert_value_error(
            'notes section missing', spec_preflight._section_text, tokens, 'Notes')

    def test_sealed_section_keeps_each_declared_file_line(self):
        text = self.valid_spec().replace(
            '## Allowed files', '## Sealed files\n\n### Entries\n\n'
            '- `one.py`\n- `two.py`\n\n'
            '## Allowed files')
        lines = spec_preflight._section_text(spec_preflight._tokens(text), 'Sealed files')
        self.assertEqual('## Allowed files\n- `one.py`\n- `two.py`', lines)

