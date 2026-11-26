"""Concurrency contracts for the Telegram polling entry point."""
import threading
import unittest
from concurrent.futures import Future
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

    def cleanup_executor(self):
        bridge = self.f.bridge
        if bridge.executor is not None:
            bridge.executor.shutdown(wait=True)
            bridge.executor = None

    def test_single_bridge_intake_advances_while_operation_is_blocked(self):
        request = self.f.scope_request()
        entered = threading.Event()
        release = threading.Event()
        first_call = threading.Event()

        def blocked(*_):
            if not first_call.is_set():
                first_call.set()
                entered.set()
                self.assertTrue(release.wait(10))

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
                self.assertTrue(release.wait(5))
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
            self.assertTrue(thread.is_alive())
            release.set()
            thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertIsNone(self.f.bridge.executor)

    def test_per_target_worker_ceiling_defers_excess_targets(self):
        for index in range(65):
            self.add_pending(f't{index}')
        entered = threading.Event()
        release = threading.Event()

        def blocked(*_):
            entered.set()
            self.assertTrue(release.wait(5))

        try:
            with patch.object(tg.Bridge, 'run_operation', side_effect=blocked):
                self.f.bridge.dispatch_operations(wait=False)
                self.assertTrue(entered.wait(5))
                self.assertEqual(len(self.f.bridge.futures), 64)
                deferred = next(
                    key for key in (f't{index}' for index in range(65))
                    if ('questions', key) not in self.f.bridge.futures)
                self.assertTrue(self.f.bridge.load()['questions'][deferred]['completion_pending'])
                self.assertIsNotNone(self.f.bridge.executor)
                self.f.bridge.dispatch_operations(wait=False)
                self.assertEqual(len(self.f.bridge.futures), 64)
        finally:
            release.set()
            self.cleanup_executor()

    def test_failing_operations_cannot_starve_stopped_continuations(self):
        from pr_lifecycle import save
        stopped = set(range(1, 71))
        for pr in stopped:
            save(self.f.state / f'pr-lifecycle-{pr}.json', {'stopped': True})
        for index in range(64):
            self.add_pending(f'op{index}')
        scheduled = set()
        operation_gate = [threading.Event()]

        def fail_operation(*_):
            self.assertTrue(operation_gate[0].wait(5))
            raise ValueError('injected retryable operation failure')

        def ask_stopped(_state, pr):
            scheduled.add(pr)

        self.f.transport.updates = []
        try:
            with patch.object(tg.Bridge, 'run_operation', side_effect=fail_operation), \
                    patch('owner_continuation.ask_stopped', side_effect=ask_stopped):
                for _ in range(5):
                    operation_gate[0] = threading.Event()
                    self.f.bridge.poll_once(wait=False)
                    pending = [future for key, future in self.f.bridge.futures.items()
                               if isinstance(key, tuple) and key[0] == 'ask-stopped']
                    for future in pending:
                        future.result(timeout=5)
                    operation_gate[0].set()
                    operations = [future for key, future in self.f.bridge.futures.items()
                                  if isinstance(key, tuple) and key[0] in
                                  ('questions', 'continue_backfills', 'scope_backfills')]
                    for future in operations:
                        try:
                            future.result(timeout=5)
                        except ValueError:
                            pass
            self.assertEqual(scheduled, stopped)
        finally:
            self.cleanup_executor()

    def test_many_continuations_leave_operation_capacity_available(self):
        from pr_lifecycle import save
        for pr in range(1, 81):
            save(self.f.state / f'pr-lifecycle-{pr}.json', {'stopped': True})
        for index in range(64):
            self.add_pending(f'op{index}')
        completed = set()

        def complete(_section, key):
            completed.add(key)

        self.f.transport.updates = []
        try:
            with patch.object(tg.Bridge, 'run_operation', side_effect=complete), \
                    patch('owner_continuation.ask_stopped'):
                self.f.bridge.poll_once(wait=False)
                pending = [future for key, future in self.f.bridge.futures.items()
                           if isinstance(key, tuple) and len(key) == 2 and
                           key[0] in ('questions', 'continue_backfills', 'scope_backfills')]
                for future in pending:
                    future.result(timeout=5)
            self.assertTrue(completed)
            self.assertLessEqual(len(pending), 48)
        finally:
            self.cleanup_executor()

    def test_full_registry_keeps_clarification_inline_and_defers_continuation(self):
        from owner_telegram_parts import clarification
        from pr_lifecycle import save
        for index in range(64):
            self.f.bridge.futures[('occupied', str(index))] = Future()
        save(self.f.state / 'pr-lifecycle-9.json', {'stopped': True})
        observed = []
        caller = threading.get_ident()
        self.f.transport.updates = []
        with patch.object(
            clarification,
            'dispatch',
            side_effect=lambda _: observed.append(threading.get_ident()),
        ) as dispatch, patch('owner_continuation.ask_stopped') as ask:
            self.f.bridge.poll_once(wait=True)
        self.assertEqual(observed, [caller])
        dispatch.assert_called_once()
        ask.assert_not_called()
        self.assertEqual(len(self.f.bridge.futures), 64)

    def test_recoverable_failures_rotate_deferred_targets_across_polls(self):
        attempted = []
        attempt_lock = threading.Lock()
        first_batch_entered = threading.Event()
        second_batch_entered = threading.Event()
        first_release = threading.Event()
        second_release = threading.Event()

        for index in range(65):
            self.add_pending(f't{index:02}')

        def recoverably_fail(_section, _key):
            with attempt_lock:
                attempted.append(_key)
                if len(attempted) == 64:
                    first_batch_entered.set()
                if len(attempted) == 128:
                    second_batch_entered.set()
                attempt_number = attempted.count(_key)
            release = first_release if attempt_number == 1 else second_release
            self.assertTrue(release.wait(5))
            raise ValueError('recoverable operation failure')

        def join_failures(futures):
            for future in futures:
                with self.assertRaises(ValueError):
                    future.result()

        try:
            with patch.object(tg.Bridge, 'run_operation', side_effect=recoverably_fail):
                selected = self.f.bridge.dispatch_operations(wait=False)
                self.assertTrue(first_batch_entered.wait(5))
                self.assertEqual(len(self.f.bridge.futures), 64)
                first_release.set()
                join_failures(selected)
                selected = self.f.bridge.dispatch_operations(wait=False)
                self.assertTrue(second_batch_entered.wait(5))
                self.assertIn('t64', attempted)
                second_release.set()
                join_failures(selected)
                selected = self.f.bridge.dispatch_operations(wait=False)
                join_failures(selected)
        finally:
            first_release.set()
            second_release.set()
            self.cleanup_executor()

        self.assertEqual(set(attempted), {f't{index:02}' for index in range(65)})
        self.assertTrue(all(
            self.f.bridge.load()['questions'][f't{index:02}']['completion_pending']
            for index in range(65)
        ))

    def test_completed_failures_release_slots_during_the_same_pass(self):
        attempted = []

        for index in range(65):
            self.add_pending(f'i{index:02}')

        class InlineExecutor:
            def __init__(self, **_kwargs):
                pass

            def submit(self, callback, *args):
                future = Future()
                try:
                    future.set_result(callback(*args))
                except BaseException as error:
                    future.set_exception(error)
                return future

            def shutdown(self, wait=True):
                return None

        def recoverably_fail(_section, key):
            attempted.append(key)
            raise ValueError('recoverable operation failure')

        with patch.object(tg, 'ThreadPoolExecutor', InlineExecutor), \
                patch.object(tg.Bridge, 'run_operation', side_effect=recoverably_fail):
            self.f.bridge.dispatch_operations(wait=False)

        self.assertEqual(set(attempted), {f'i{index:02}' for index in range(65)})
        self.assertEqual(len(self.f.bridge.futures), 65)
        self.cleanup_executor()

    def test_wait_true_dispatches_clarification_after_64_operations_drain(self):
        from owner_telegram_parts import clarification
        sent = threading.Event()
        returned = threading.Event()
        registered = threading.Event()
        errors = []
        selected = [Future() for _ in range(64)]
        self.f.bridge.futures = {('operation', index): future
                                 for index, future in enumerate(selected)}

        def dispatch(_bridge):
            sent.set()

        def dispatch_operations(*, wait):
            self.assertFalse(wait)
            registered.set()
            return selected

        def poll():
            try:
                self.f.bridge.poll_once(wait=True)
            except BaseException as error:
                errors.append(error)
            finally:
                returned.set()

        with patch.object(clarification, 'dispatch', side_effect=dispatch), \
                patch.object(self.f.bridge, 'dispatch_operations', side_effect=dispatch_operations):
            thread = threading.Thread(target=poll)
            thread.start()
            self.assertTrue(registered.wait(5))
            self.assertEqual(len(self.f.bridge.futures), 64)
            self.assertEqual(sum(not future.done() for future in self.f.bridge.futures.values()), 64)
            self.assertFalse(sent.is_set())
            for future in selected:
                future.set_result(None)
            thread.join(5)

        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertTrue(sent.is_set())
        self.assertTrue(returned.is_set())

    def test_stopped_continuations_rotate_past_64_running_callbacks(self):
        from pr_lifecycle import save
        scheduled = []

        for pr in range(1, 66):
            save(self.f.state / f'pr-lifecycle-{pr}.json', {'stopped': True})

        for _ in range(2):
            accepted = 0

            def submit(pr, callback):
                nonlocal accepted
                if accepted == 64:
                    return False
                accepted += 1
                scheduled.append(pr)
                callback()
                return True

            self.f.bridge.ask_stopped_continuations(submit=submit)

        self.assertEqual(set(scheduled), set(range(1, 66)))


if __name__ == '__main__':
    unittest.main()
