"""Recover ordinary failures before retry/skip, without interrupting live work."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from ok.task.exceptions import FinishedException, TaskDisabledException

from TestDailyModules import RoutineScenario


class TestDailyRetryRecovery(unittest.TestCase):
    def test_false_or_exception_recovers_home_before_a_successful_second_attempt(self):
        for first in (False, RuntimeError('temporary dialog')):
            with self.subTest(first=first):
                scenario = RoutineScenario()
                child = scenario.children['event_supply']
                outcomes = [first, True]
                events = []

                def execute():
                    events.append('attempt')
                    value = outcomes.pop(0)
                    if isinstance(value, Exception):
                        raise value
                    return value

                child.execute_module.side_effect = execute
                child.ensure_main.side_effect = lambda: events.append('home') or True
                self.assertTrue(scenario.task.execute_module())
                self.assertEqual(events, ['attempt', 'home', 'attempt'])
                self.assertEqual(scenario.task.module_results['event_supply'], 'completed')
                scenario.children['pass_rewards'].execute_module.assert_called_once_with()

    def test_three_exceptions_are_preserved_as_failure_but_later_modules_run(self):
        scenario = RoutineScenario(outcomes={'event_supply': ValueError('bad control')})
        scenario.task.run()
        child = scenario.children['event_supply']
        self.assertEqual(child.execute_module.call_count, 3)
        self.assertEqual(child.ensure_main.call_count, 3)
        self.assertEqual(scenario.task.module_results['event_supply'], 'failed')
        self.assertEqual(scenario.task.account_results[0]['status'], 'completed_with_skips')
        self.assertEqual(scenario.task.module_results['pass_rewards'], 'completed')
        self.assertIn('部分任务失败或跳过', scenario.task.log_info.call_args.args[0])

    def test_exhausted_activity_uses_its_existing_budget_without_top_level_retries(self):
        scenario = RoutineScenario(outcomes={'activity_area': False}, activity_exhausted=True)
        self.assertTrue(scenario.task.execute_module())
        scenario.children['activity_area'].execute_module.assert_called_once_with()
        scenario.children['activity_area'].ensure_main.assert_called_once_with()
        self.assertEqual(scenario.task.module_results['native_loop'], 'completed')

    def test_cancellation_during_retry_propagates_without_another_recovery(self):
        for error_type in (TaskDisabledException, FinishedException):
            with self.subTest(error=error_type.__name__):
                scenario = RoutineScenario()
                child = scenario.children['event_supply']
                error = error_type()
                child.execute_module.side_effect = [False, error]
                with self.assertRaises(error_type) as caught:
                    scenario.task.execute_module()
                self.assertIs(caught.exception, error)
                self.assertEqual(child.execute_module.call_count, 2)
                child.ensure_main.assert_called_once_with()
                scenario.children['supplemental_rewards'].execute_module.assert_not_called()

    def test_failed_or_exceptional_return_home_blocks_followups_and_switch(self):
        for recovery in (False, RuntimeError('home timeout')):
            with self.subTest(recovery=recovery):
                scenario = RoutineScenario(outcomes={'event_supply': False})
                scenario.task.config['自动切换账号'] = True
                scenario.task.switch_to_next_saved_account = Mock(return_value=True)
                child = scenario.children['event_supply']
                if isinstance(recovery, Exception):
                    child.ensure_main.side_effect = recovery
                else:
                    child.ensure_main.return_value = recovery
                self.assertFalse(scenario.task.execute_module())
                self.assertEqual(child.execute_module.call_count, 1)
                self.assertEqual(scenario.task.module_results['event_supply'], 'blocked')
                scenario.children['supplemental_rewards'].execute_module.assert_not_called()
                scenario.task.switch_to_next_saved_account.assert_not_called()

    def test_cancellation_during_return_home_is_not_downgraded_to_skip(self):
        scenario = RoutineScenario(outcomes={'event_supply': False})
        error = TaskDisabledException()
        scenario.children['event_supply'].ensure_main.side_effect = error
        with self.assertRaises(TaskDisabledException) as caught:
            scenario.task.execute_module()
        self.assertIs(caught.exception, error)
        scenario.children['supplemental_rewards'].execute_module.assert_not_called()
        self.assertEqual(scenario.task.account_results[0]['status'], 'interrupted')

    def test_unreleased_activity_input_prevents_recovery_navigation_and_later_work(self):
        scenario = RoutineScenario(outcomes={'activity_area': False})
        marker = object()
        child = scenario.children['activity_area']
        child._corner_active_hold = marker
        self.assertFalse(scenario.task.execute_module())
        child.ensure_main.assert_not_called()
        self.assertIs(child._corner_active_hold, marker)
        scenario.children['native_loop'].execute_module.assert_not_called()

    def test_backend_release_failure_blocks_recovery_after_hold_handle_is_cleared(self):
        scenario = RoutineScenario(outcomes={'activity_area': False})
        scenario.task.config['自动切换账号'] = True
        scenario.task.switch_to_next_saved_account = Mock(return_value=True)
        child = scenario.children['activity_area']
        child._corner_active_hold = None
        scenario.executor.interaction = SimpleNamespace(has_pending_input=Mock(return_value=True))
        self.assertFalse(scenario.task.execute_module())
        child.execute_module.assert_called_once_with()
        child.ensure_main.assert_not_called()
        scenario.children['native_loop'].execute_module.assert_not_called()
        scenario.task.switch_to_next_saved_account.assert_not_called()
        self.assertEqual(scenario.task.module_results['activity_area'], 'blocked')

    def test_backend_cleanup_query_failure_does_not_authorize_recovery_input(self):
        scenario = RoutineScenario(outcomes={'activity_area': False})
        scenario.executor.interaction = SimpleNamespace(
            has_pending_input=Mock(side_effect=RuntimeError('input state unavailable')))
        self.assertFalse(scenario.task.execute_module())
        scenario.children['activity_area'].ensure_main.assert_not_called()
        scenario.children['native_loop'].execute_module.assert_not_called()

    def test_successful_backend_cleanup_keeps_ordinary_retry_available(self):
        scenario = RoutineScenario()
        scenario.executor.interaction = SimpleNamespace(has_pending_input=Mock(return_value=False))
        child = scenario.children['event_supply']
        child.execute_module.side_effect = [False, True]
        self.assertTrue(scenario.task.execute_module())
        self.assertEqual(child.execute_module.call_count, 2)
        child.ensure_main.assert_called_once_with()
        scenario.children['supplemental_rewards'].execute_module.assert_called_once_with()

    def test_loop_entry_failure_retries_but_an_active_loop_never_restarts(self):
        for safe_entry in (True, False):
            with self.subTest(safe_entry=safe_entry):
                scenario = RoutineScenario(outcomes={'native_loop': False})
                child = scenario.children['native_loop']
                child.recover_failed_loop.return_value = safe_entry
                self.assertEqual(scenario.task.execute_module(), safe_entry)
                self.assertEqual(child.execute_module.call_count, 3 if safe_entry else 1)
                self.assertEqual(child.ensure_main.call_count, 3 if safe_entry else 0)
                self.assertEqual(scenario.task.module_results['native_loop'], 'failed' if safe_entry else 'blocked')

    def test_loop_result_recovery_counts_as_completed_and_never_starts_another_loop(self):
        scenario = RoutineScenario(outcomes={'activity_area': False, 'native_loop': False}, activity_exhausted=True)
        child = scenario.children['native_loop']
        child._native_loop_phase = 'active'

        def finish_results():
            child._native_loop_phase = 'idle'
            return True

        child.recover_failed_loop.side_effect = finish_results
        child.can_retry_failed_loop.return_value = False
        self.assertTrue(scenario.task.execute_module())
        child.execute_module.assert_called_once_with()
        self.assertEqual(scenario.task.module_results['native_loop'], 'completed')
        scenario.children['pass_rewards'].execute_module.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
