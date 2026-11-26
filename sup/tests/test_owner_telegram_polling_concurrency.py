"""Concurrency contracts for the Telegram polling entry point."""
import threading
import unittest
from unittest.mock import patch

from sup.tests import test_owner_telegram as fixture
import owner_telegram as tg


class PollingConcurrency(unittest.TestCase):
    def setUp(self):
        self.f = fixture.Telegram()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def add_pending(self, key):
        data = self.f.bridge.load()
        data['questions'][key] = {
            'status': 'pending',
            'completion_pending': True,
            'chat_id': 123,
        }
        self.f.bridge.save(data)

    def add_pending_batch(self, keys):
        data = self.f.bridge.load()
        for key in keys:
            data['questions'][key] = {
                'status': 'pending',
                'completion_pending': True,
                'chat_id': 123,
            }
        self.f.bridge.save(data)

    def cleanup_executor(self):
        bridge = self.f.bridge
        for attribute in ('executor', 'continuation_executor', 'clarification_executor'):
            executor = getattr(bridge, attribute, None)
            if executor is not None:
                executor.shutdown(wait=True)
                setattr(bridge, attribute, None)

    def test_single_bridge_intake_advances_while_operation_is_blocked(self):
        request = self.f.scope_request()
        entered = threading.Event()
        release = threading.Event()
        first_call = threading.Event()

        def blocked(*_):
            if not first_call.is_set():
                first_call.set()
                entered.set()
                self.assertTrue(release.wait(60))

        with patch.object(tg.Bridge, 'unhold', side_effect=blocked):
            self.f.transport.updates = [self.f.update(request)]
            self.f.bridge.poll_once(wait=False)
            self.assertTrue(entered.wait(5))
            self.f.question = 'Authorize same Bridge follow-up?'
            next_request = self.f.bridge.ask('FOLLOW-UP', self.f.question)
            self.f.transport.updates = [self.f.update(next_request, n=11)]
            self.f.bridge.poll_once(wait=True)
            saved = self.f.bridge.load()
            self.assertEqual(saved['offset'], 12)
            self.assertIn('cb11', saved['callback_acks'])
            self.assertEqual(saved['questions'][next_request['id']]['status'], 'answered')
        release.set()
        self.cleanup_executor()

    def test_fifth_pr_operation_runs_while_first_four_are_blocked(self):
        entered = [threading.Event() for _ in range(5)]
        release = threading.Event()

        def complete(section, key):
            index = int(key[1:]) - 1
            if index < 4:
                entered[index].set()
                self.assertTrue(release.wait(5))
            data = self.f.bridge.load()
            data.setdefault('completed_targets', []).append((section, key))
            self.f.bridge.save(data)
            entered[index].set()

        for index in range(1, 6):
            self.add_pending(f'p{index}')
        try:
            with patch.object(tg.Bridge, 'run_operation', side_effect=complete):
                self.f.bridge.dispatch_operations(wait=False)
                for event in entered[:4]:
                    self.assertTrue(event.wait(5))
                self.assertEqual(self.f.bridge.executor._max_workers, 48)
                self.assertTrue(entered[4].wait(5))
                self.assertIn(['questions', 'p5'], self.f.bridge.load()['completed_targets'])
        finally:
            release.set()
            self.cleanup_executor()

    def test_blocked_stopped_continuation_does_not_block_other_pr_or_intake(self):
        from pr_lifecycle import save
        first_entered = threading.Event()
        second_finished = threading.Event()
        operation_finished = threading.Event()
        release = threading.Event()

        for pr in (1, 2):
            save(self.f.state / f'pr-lifecycle-{pr}.json', {'stopped': True})

        def ask(_state, pr):
            if pr == 1:
                first_entered.set()
                self.assertTrue(release.wait(5))
            else:
                second_finished.set()

        request = self.f.request()
        self.f.transport.updates = [self.f.update(request)]
        original_operation = tg.Bridge.run_operation

        def complete_operation(section, key):
            original_operation(self.f.bridge, section, key)
            operation_finished.set()

        try:
            with patch('owner_continuation.ask_stopped', side_effect=ask), \
                    patch.object(tg.Bridge, 'run_operation', side_effect=complete_operation):
                self.f.bridge.poll_once(wait=False)
                self.assertTrue(first_entered.wait(5))
                self.assertTrue(second_finished.wait(5))
                self.assertTrue(operation_finished.wait(5))
                saved = self.f.bridge.load()
                self.assertEqual(saved['offset'], 11)
                self.assertIn('cb10', saved['callback_acks'])
                self.assertEqual(saved['questions'][request['id']]['status'], 'answered')
        finally:
            release.set()
            self.cleanup_executor()

    def test_wait_false_runs_clarification_dispatch_on_calling_thread(self):
        from owner_telegram_parts import clarification
        caller = threading.get_ident()
        observed = []
        self.f.transport.updates = []
        with patch.object(
            clarification,
            'dispatch',
            side_effect=lambda _: observed.append(threading.get_ident()),
        ) as send:
            self.f.bridge.poll_once(wait=False)
        self.assertEqual(observed, [caller])
        send.assert_called_once()

    def test_wait_true_does_not_join_unrelated_blocked_future(self):
        entered = threading.Event()
        release = threading.Event()
        second_finished = threading.Event()

        def complete(_section, key):
            if key == 'first':
                entered.set()
                self.assertTrue(release.wait(60))
            else:
                second_finished.set()

        self.add_pending('first')
        self.add_pending('second')
        try:
            with patch.object(tg.Bridge, 'run_operation', side_effect=complete):
                self.f.bridge.dispatch_operations(wait=False)
                self.assertTrue(entered.wait(5))
                self.f.bridge.poll_once(wait=True)
                self.assertTrue(second_finished.is_set())
                self.assertFalse(release.is_set())
                self.assertIn(('questions', 'first'), self.f.bridge.futures)
        finally:
            release.set()
            self.cleanup_executor()

    def test_wait_true_drains_its_selected_work(self):
        entered = threading.Event()
        release = threading.Event()

        def complete(section, key):
            entered.set()
            self.assertTrue(release.wait(5))
            data = self.f.bridge.load()
            data.setdefault('completed_targets', []).append((section, key))
            self.f.bridge.save(data)

        self.add_pending('selected')
        errors = []
        returned = threading.Event()

        def poll():
            try:
                self.f.bridge.poll_once(wait=True)
            except BaseException as error:
                errors.append(error)
            finally:
                returned.set()

        with patch.object(tg.Bridge, 'run_operation', side_effect=complete):
            thread = threading.Thread(target=poll)
            thread.start()
            self.assertTrue(entered.wait(5))
            self.assertTrue(thread.is_alive())
            self.assertFalse(returned.wait(0.2))
            release.set()
            thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(self.f.bridge.load()['completed_targets'], [['questions', 'selected']])

    def test_wait_true_joins_clarification_and_continuation_tasks(self):
        from pr_lifecycle import save
        from owner_telegram_parts import clarification
        clarification_entered = threading.Event()
        continuation_entered = threading.Event()
        release = threading.Event()
        save(self.f.state / 'pr-lifecycle-2.json', {'stopped': True})

        def blocked(event, *_):
            event.set()
            self.assertTrue(release.wait(5))

        errors = []

        def poll():
            try:
                self.f.bridge.poll_once(wait=True)
            except BaseException as error:
                errors.append(error)

        with patch.object(clarification, 'dispatch',
                          side_effect=lambda bridge: blocked(clarification_entered, bridge)), \
                patch('owner_continuation.ask_stopped',
                      side_effect=lambda state, pr: blocked(continuation_entered, state, pr)):
            thread = threading.Thread(target=poll)
            thread.start()
            self.assertTrue(clarification_entered.wait(5))
            self.assertTrue(continuation_entered.wait(5))
            self.assertEqual(self.f.bridge.clarification_executor._max_workers, 8)
            self.assertEqual(self.f.bridge.continuation_executor._max_workers, 8)
            self.assertTrue(thread.is_alive())
            release.set()
            thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertIsNone(self.f.bridge.executor)

    def test_operations_queue_all_eligible_targets_and_dedupe(self):
        self.add_pending_batch(f't{index:03}' for index in range(100))
        entered = threading.Event()
        release = threading.Event()
        calls = []

        def blocked(_section, key):
            calls.append(key)
            entered.set()
            self.assertTrue(release.wait(60))

        try:
            with patch.object(tg.Bridge, 'run_operation', side_effect=blocked):
                selected = self.f.bridge.dispatch_operations(wait=False)
                self.assertTrue(entered.wait(5))
                self.assertEqual(len(selected), 100)
                self.assertEqual(len(self.f.bridge.futures), 100)
                again = self.f.bridge.dispatch_operations(wait=False)
                self.assertEqual(again, [])
                self.assertEqual(len(calls), 48)
        finally:
            release.set()
            for future in list(self.f.bridge.futures.values()):
                future.result(timeout=10)
            self.cleanup_executor()

    def test_separate_queues_prevent_starvation_in_both_directions(self):
        from pr_lifecycle import save
        for pr in range(1, 101):
            save(self.f.state / f'pr-lifecycle-{pr}.json', {'stopped': True})
        self.add_pending_batch(f'op{index:03}' for index in range(100))
        self.f.transport.updates = []
        release = threading.Event()
        operations = set()
        continuations = set()
        operation_lock = threading.Lock()
        continuation_lock = threading.Lock()

        def fail_operation(_section, key):
            with operation_lock:
                operations.add(key)
            self.assertTrue(release.wait(60))
            raise ValueError('injected retryable operation failure')

        def ask_stopped(_state, pr):
            with continuation_lock:
                continuations.add(pr)
            self.assertTrue(release.wait(60))

        try:
            with patch.object(tg.Bridge, 'run_operation', side_effect=fail_operation), \
                    patch('owner_continuation.ask_stopped', side_effect=ask_stopped):
                self.f.bridge.poll_once(wait=False)
                self.assertTrue(self._wait_until(lambda: len(operations) >= 48))
                self.assertTrue(self._wait_until(lambda: len(continuations) >= 8))
                self.assertEqual(len(operations), 48)
                self.assertEqual(len(continuations), 8)
                self.f.bridge.poll_once(wait=False)
                self.assertEqual(len(self.f.bridge.futures), 200)
                saved = self.f.bridge.load()
                self.assertTrue(all(q['completion_pending'] for q in saved['questions'].values()))
                release.set()
                self.assertTrue(self._wait_until(lambda: len(continuations) == 100))
                self.assertTrue(self._wait_until(lambda: len(operations) == 100))
                for future in list(self.f.bridge.futures.values()):
                    try:
                        future.result(timeout=10)
                    except ValueError:
                        pass
            self.assertEqual(len(continuations), 100)
            self.assertEqual(len(operations), 100)
        finally:
            release.set()
            self.cleanup_executor()

    def test_executor_worker_limits_sum_to_64_and_keep_class_capacity(self):
        from pr_lifecycle import save
        for pr in range(1, 21):
            save(self.f.state / f'pr-lifecycle-{pr}.json', {'stopped': True})
        self.add_pending_batch(f'op{index:03}' for index in range(80))
        self.f.transport.updates = []
        release = threading.Event()
        active = {'operation': 0, 'continuation': 0}
        peak = {'operation': 0, 'continuation': 0}
        lock = threading.Lock()

        def blocked(work_class, key):
            with lock:
                active[work_class] += 1
                peak[work_class] = max(peak[work_class], active[work_class])
            self.assertTrue(release.wait(10))
            with lock:
                active[work_class] -= 1

        try:
            with patch.object(tg.Bridge, 'run_operation',
                              side_effect=lambda section, key: blocked('operation', key)), \
                    patch('owner_continuation.ask_stopped',
                          side_effect=lambda state, pr: blocked('continuation', pr)):
                self.f.bridge.poll_once(wait=False)
                self.assertTrue(self._wait_until(lambda: peak['operation'] == 48))
                self.assertTrue(self._wait_until(lambda: peak['continuation'] == 8))
                self.assertEqual(peak, {'operation': 48, 'continuation': 8})
                self.assertEqual(48 + 8 + 8, 64)
        finally:
            release.set()
            self.cleanup_executor()

    def test_blocked_operations_do_not_starve_failing_continuations(self):
        from pr_lifecycle import save
        for pr in range(1, 101):
            save(self.f.state / f'pr-lifecycle-{pr}.json', {'stopped': True})
        self.add_pending_batch(f'op{index:03}' for index in range(100))
        self.f.transport.updates = []
        release = threading.Event()
        attempted_operations = set()
        attempted_continuations = set()
        lock = threading.Lock()

        def block_operation(_section, key):
            with lock:
                attempted_operations.add(key)
            self.assertTrue(release.wait(60))

        def fail_continuation(_state, pr):
            with lock:
                attempted_continuations.add(pr)
            raise ValueError('injected retryable continuation failure')

        try:
            with patch.object(tg.Bridge, 'run_operation', side_effect=block_operation), \
                    patch('owner_continuation.ask_stopped', side_effect=fail_continuation):
                self.f.bridge.poll_once(wait=False)
                self.assertTrue(self._wait_until(lambda: len(attempted_operations) == 48))
                self.assertTrue(self._wait_until(lambda: len(attempted_continuations) == 100))
                self.assertEqual(len(attempted_operations), 48)
                self.assertEqual(len(attempted_continuations), 100)
                release.set()
                self.assertTrue(self._wait_until(lambda: len(attempted_operations) == 100))
        finally:
            release.set()
            self.cleanup_executor()

    def test_each_eligible_operation_attempted_within_two_polls(self):
        attempted = []
        attempt_lock = threading.Lock()
        self.add_pending_batch(f't{index:03}' for index in range(100))

        def fail(_section, key):
            with attempt_lock:
                attempted.append(key)
            raise ValueError('retryable')

        try:
            with patch.object(tg.Bridge, 'run_operation', side_effect=fail):
                for _ in range(2):
                    selected = self.f.bridge.dispatch_operations(wait=False)
                    for future in selected:
                        try:
                            future.result(timeout=10)
                        except ValueError:
                            pass
                self.assertEqual(set(attempted), {f't{index:03}' for index in range(100)})
        finally:
            self.cleanup_executor()

    def _wait_until(self, predicate):
        deadline = threading.Event()
        for _ in range(500):
            if predicate():
                return True
            deadline.wait(0.01)
        return predicate()


if __name__ == '__main__':
    unittest.main()
