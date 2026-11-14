import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from plan_catalog import (WAVES, build_catalog, dependency_fields, expected_paths,
                          known_paths, packet_index, packet_sections)


class CatalogTests(unittest.TestCase):
    def test_all_source_slices_covered_once_and_waves_reuse_their_ids(self):
        comments = []
        for filename in WAVES:
            for code, body in packet_sections((ROOT.parent / filename).read_text()):
                number = 100 + len(comments)
                comments.append({'id': number, 'body': body,
                                 'html_url': f'https://github.com/test/repo/issues/1527#issuecomment-{number}'})
        rows, counts = build_catalog(ROOT.parent, comments)
        self.assertEqual(counts, {'planws-b-table.md': 119, 'planws-e-table.md': 35,
                                  'planws-fgh-table.md': 418, 'planws-ac-table.md': 196})
        self.assertEqual(len(rows), 770)  # 768 counted slices + two explicit held entries.
        self.assertEqual(len({r['id'] for r in rows}), 770)
        lookup = {r['id']: r for r in rows}
        self.assertEqual(sum(bool(r['packet_ref']) for r in rows), 32)
        self.assertEqual(sum(r['id'].startswith('WD2-') for r in rows), 27)
        self.assertEqual(lookup['B025-1']['status'], 'READY_AFTER')
        self.assertEqual(lookup['A-SS']['status'], 'READY-NOW')
        self.assertEqual(lookup['B037-H']['owner_question'], ['Q-REFERRAL'])
        self.assertEqual(lookup['B037-H']['status'], 'OWNER-HELD')
        self.assertEqual(lookup['A-S30D']['deps'], ['A-SS'])
        self.assertEqual(lookup['A-S30D']['conditions'], [])
        self.assertIn('wave780-sec04-ss', lookup['A-SS']['aliases'])
        self.assertEqual([r['id'] for r in rows if r.get('prerequisite_packet')],
                         ['WD2-V0', 'WD2-H0', 'WD2-S0', 'WD2-A0'])
        self.assertFalse(any(r['id'] == 'B170-X' for r in rows))  # Explicitly no separate PR.

    def test_dependency_abbreviations_and_owner_questions_are_not_dropped(self):
        ids = {'WD2-A0': {}, 'WD2-A1': {}}
        deps, holds, conditions = dependency_fields('WD2-A0/A1 merged; #1518; Q-PAR; O059', ids, {})
        self.assertEqual(set(deps), {'WD2-A0', 'WD2-A1', 'pr:1518'})
        self.assertEqual(holds, ['O059', 'Q-PAR'])
        self.assertEqual(conditions, [])
        _, _, conditions = dependency_fields('LR-044 catalogue contract', ids, {'LR-044': []})
        self.assertIn('parent-contract:LR-044', conditions[0])

    def test_alias_paths_and_absolute_worktree_paths_are_normalized(self):
        self.assertEqual(known_paths('`P/admin/a.ts; prisma/a.prisma; W/page.js`'),
                         ['apps/api/prisma/a.prisma', 'apps/api/src/platform/admin/a.ts', 'apps/web/admin-shell/page.js'])
        self.assertEqual(known_paths('`/home/khalid/work/wt-slice/apps/api/src/a.ts`'), ['apps/api/src/a.ts'])
        self.assertEqual(expected_paths('EXPECTED_FILES:\n- `.github/workflows/a.yml`\n\n'), ['.github/workflows/a.yml'])

    def test_unknown_and_wildcard_expected_files_are_not_complete_scopes(self):
        self.assertEqual(expected_paths('EXPECTED_FILES:\n- `apps/api/src/a.ts`\n- focused new specs\n\n'), [])
        self.assertEqual(expected_paths('EXPECTED_FILES:\n- `apps/api/src/*.ts`\n\n'), [])

    def test_combined_design_comment_keeps_each_packet_scope_separate(self):
        def body(code, path):
            return (f'TASK_CODE: {code}\nBASE_BRANCH: main\nEXPECTED_FILES:\n- `{path}`\n\n'
                    'Done when: exact bounded slice.\nSAFETY_CHECK: preserve boundary.\nVerification: focused tests.\n')
        packets = packet_index([{'html_url': 'https://github.com/test/repo/issues/1527#issuecomment-1',
                                 'body': body('WD2-H0', 'apps/mobile/lib/home.dart') +
                                 '\n## Packet 2\n' + body('WD2-S0', 'apps/mobile/lib/settings.dart')}])
        self.assertEqual(packets['WD2-H0']['paths'], ['apps/mobile/lib/home.dart'])
        self.assertEqual(packets['WD2-S0']['paths'], ['apps/mobile/lib/settings.dart'])


if __name__ == '__main__':
    unittest.main()
