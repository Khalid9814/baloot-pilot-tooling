import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backlog import admission, dependencies, has_code, parse_plan, read_backlog
from conductor import load_config, plan_feed


class BacklogTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config(ROOT)
        self.fixture = json.loads((Path(__file__).parent / 'fixtures/selection.json').read_text())
        self.row = self.fixture['row']

    def eligible(self, row=None, prs=None, claims=None, state=None):
        prs = self.fixture['merged'] if prs is None else prs
        return admission(row or self.row, {pr['number'] for pr in prs if pr.get('merged_at')}, prs, claims or {}, state or {}, self.config)

    def test_merged_required_not_closed(self):
        self.row['deps'] = ['pr:21']
        self.assertEqual(self.eligible(), '')
        self.row['deps'] = ['pr:22']
        self.assertIn('not MERGED', self.eligible(prs=[self.fixture['closed_unmerged']]))
        self.row['deps'] = ['T-1']
        self.assertEqual(self.eligible(), '')

    def test_owner_github_agents_and_missing_paths_are_held(self):
        for path in ('.github/workflows/a.yml', 'AGENTS.md', 'CLAUDE.md', 'docs/agents/GOVERNANCE.md', 'prisma/migrations/a.sql'):
            with self.subTest(path=path):
                self.row['paths'] = [path]
                self.assertIn('owner-reserved', self.eligible())
        self.row['owner_decision'] = 'Y: rule ambiguity'
        self.assertIn('owner decision', self.eligible())
        self.row['owner_decision'] = 'N'
        self.row['paths_complete'] = False
        self.assertIn('incomplete', self.eligible())

    def test_foundation_before_plan_snapshot_is_not_remaining_dependency(self):
        self.row['deps'] = ['T-1']
        prs = self.fixture['merged']
        reason = admission(self.row, {21}, prs, {}, {}, self.config,
                           {'T-1':{'snapshot_at':'2026-10-31T09:00:00Z'}})
        self.assertIn('not MERGED',reason)
        reason = admission(self.row, {21}, prs, {}, {}, self.config,
                           {'T-1':{'snapshot_at':'2026-10-31T07:00:00Z'}})
        self.assertEqual(reason,'')

    def test_no_relaunch_with_task_or_pr(self):
        self.assertIn('already has task', self.eligible(claims={'T-2':'impl-t2.md'}))
        self.assertIn('already has task', self.eligible(state={'tasks':{'T-2':{'task':'old'}}}))
        pr = copy.deepcopy(self.fixture['merged'][0]); pr['title'] = 'T-2: implemented'
        self.assertIn('already has PR', self.eligible(prs=[pr]))
        pr['title'] = 'Other task'; pr['head']['ref'] = 'codex/other'; pr['body'] = 'NEXT_TASK: T-2'
        self.assertEqual(self.eligible(prs=[pr]), '')

    def test_row_refs_are_not_github_numbers(self):
        self.assertEqual(dependencies('#2; @#1506 merge', {'2':'S01'}), ['S01','pr:1506'])
        self.assertTrue(any(d.startswith('unresolved:') for d in dependencies('@#1506 disposition', {})))
        self.assertTrue(has_code('impl-lr026', 'LR-026'))
        self.assertFalse(has_code('LR-026B', 'LR-026'))

    def test_flexible_markdown_headers_and_model_line(self):
        text = '| ID | title | paths touched | machine | model tier | review risk | depends-on | owner-decision-needed |\n|---|---|---|---|---|---|---|---|\n| T-2 | Item | `apps/api/a.ts` | khalidWorks | sol | high | — | N |\n'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'plan.md'; path.write_text(text)
            row = parse_plan(path)[0]
            self.assertEqual((row['id'],row['model_tier'],row['paths'],row['status']), ('T-2','sol',['apps/api/a.ts'],'READY'))

    def test_select_priority_and_capacity_and_path_reservations(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.config['paths']['tasks'] = tmp
            rows = []
            for number in range(8):
                row = copy.deepcopy(self.row); row['id'] = f'T-{number+2}'; row['paths'] = [f'apps/api/a{number}.ts']; rows.append(row)
            inventory = {'free':{'khalidWorks':2,'sknana':0},'active':{'khalidWorks':[],'sknana':[]},'queues':{'khalidWorks':[],'sknana':[]}}
            plans, _ = plan_feed(self.config, rows, {'merged':[],'all_prs':[]}, inventory, {}, lambda *_:'')
            self.assertEqual([p['row']['id'] for p in plans], ['T-2','T-3'])
            rows[1]['paths'] = rows[0]['paths']
            plans, _ = plan_feed(self.config, rows[:2], {'merged':[],'all_prs':[]}, inventory, {}, lambda *_:'')
            self.assertEqual(len(plans), 1)

    def test_overlap_conflict_skips_and_chooses_next(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.config['paths']['tasks'] = tmp
            second = copy.deepcopy(self.row); second['id'] = 'T-3'; second['paths'] = ['apps/api/b.ts']
            inventory = {'free':{'khalidWorks':1,'sknana':0},'active':{'khalidWorks':[],'sknana':[]},'queues':{'khalidWorks':[],'sknana':[]}}
            plans, _ = plan_feed(self.config, [self.row,second], {'merged':[],'all_prs':[]}, inventory, {}, lambda c,r:'overlapcheck exit 3' if r['id']=='T-2' else '')
            self.assertEqual(plans[0]['row']['id'], 'T-3')

    def test_highest_priority_ready_selected_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.config['paths']['tasks'] = tmp
            low = copy.deepcopy(self.row); low['id'] = 'T-LOW'; low['priority'] = 3
            high = copy.deepcopy(self.row); high['id'] = 'T-HIGH'; high['priority'] = 0
            inventory = {'free':{'khalidWorks':1,'sknana':0},'active':{'khalidWorks':[],'sknana':[]},'queues':{'khalidWorks':[],'sknana':[]}}
            plans, _ = plan_feed(self.config,[low,high],{'merged':[],'all_prs':[]},inventory,{},lambda *_:'')
            self.assertEqual(plans[0]['row']['id'],'T-HIGH')


if __name__ == '__main__':
    unittest.main()
