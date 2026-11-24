"""CI test sharding stays complete, disjoint, stable, and fail closed."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
RUNNER_PATH = ROOT/'sup/ci/run_unittests.py'
SPEC = importlib.util.spec_from_file_location('pilot_run_unittests', RUNNER_PATH)
RUNNER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RUNNER)


class CiShardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = RUNNER.discover_test_modules()

    def test_shards_partition_real_tree_for_counts_one_through_six(self):
        expected = set(self.modules)
        for count in range(1, 7):
            with self.subTest(count=count):
                shards = RUNNER.partition_modules(self.modules, count)
                flattened = [module for shard in shards for module in shard]
                self.assertEqual(len(flattened), len(set(flattened)))
                self.assertEqual(set(flattened), expected)

    def test_partition_is_deterministic(self):
        first = RUNNER.partition_modules(self.modules, 4)
        second = RUNNER.partition_modules(self.modules, 4)
        self.assertEqual(first, second)

    def test_unset_shard_selects_every_module(self):
        selected = RUNNER.select_modules(self.modules, None)
        self.assertEqual(selected, list(self.modules))

    def test_failed_import_pseudo_module_lands_in_one_shard(self):
        failed_test = unittest.loader._FailedTest(
            'missing_test_module', ImportError('module import failed')
        )
        failed_module = failed_test.__class__.__module__
        modules = {
            failed_module: unittest.TestSuite([failed_test]),
            'unittest': unittest.TestSuite(),
            'pathlib': unittest.TestSuite(),
            're': unittest.TestSuite(),
        }
        shards = RUNNER.partition_modules(modules, 4)
        self.assertEqual(sum(failed_module in shard for shard in shards), 1)

    def test_shard_count_cannot_exceed_module_count(self):
        with self.assertRaisesRegex(ValueError, 'discovered module count'):
            RUNNER.select_modules({'one': unittest.TestSuite()}, '1/2')

    def test_malformed_values_are_refused(self):
        for value in ('0/4', '5/4', 'a/b', '1/0', '1/17', '١/٤', ''):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, 'PILOT_TEST_SHARD'):
                    RUNNER.select_modules(self.modules, value)


if __name__ == '__main__':
    unittest.main()
