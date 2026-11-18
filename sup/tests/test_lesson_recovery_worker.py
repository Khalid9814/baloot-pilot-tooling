"""Autonomous lesson journal recovery is wired into the existing worker cadence."""
from pathlib import Path
import unittest

from sup.tests.test_lesson_publication import Publication


ROOT=Path(__file__).resolve().parents[2]


class LessonRecoveryWorker(unittest.TestCase):
    def test_periodic_worker_invokes_recovery_and_keeps_sync_retry(self):
        worker=(ROOT/'sup/cmdlink-worker.sh').read_text()
        cadence=worker.split('n_ap3=$(( ${n_ap3:-0} + 1 ))',1)[1].split('# Claude 2026-11-07 (root fix)',1)[0]
        self.assertIn('$((n_ap3 % 15)) = 0',cadence)
        self.assertIn('sup/add-lesson.sh --recover',cadence)
        self.assertIn('run_handler "ap3-sync"',cadence)

    def test_recovery_finishes_a_valid_journal_without_writer_inputs(self):
        fixture=Publication();fixture.setUp();self.addCleanup(fixture.doCleanups)
        fixture.stage(fixture.source)
        result=fixture.invoke('--recover')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertFalse(fixture.pending.exists())
        self.assertEqual(fixture.source.read_text().count('Keep lesson allocation'),1)
        self.assertEqual(len(list(fixture.queue.glob('*.cmd'))),1)


if __name__=='__main__':unittest.main()
