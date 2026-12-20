"""Independent activity-area selection and recovery; no game input."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from ok.task.exceptions import FinishedException, TaskDisabledException

from src.core.exceptions import SessionStopException
from src.tasks.ActivityAreaMixin import ActivityAreaMixin
from src.tasks.NativeLoopMixin import NativeLoopMixin


class AreaFlow(ActivityAreaMixin):
    def __init__(self, outcomes=None):
        self.config = {'喝水': '1.087-1.4-0.5', '吃饭': '1.0'}
        self.box = SimpleNamespace(right='right')
        self.actions = []
        self.outcomes = outcomes or {}
        self.wait_click_ocr = Mock(return_value=True)
        self.is_free_layer = Mock(return_value=True)
        self.return_to_activity_world = Mock(return_value=True)
        self.ensure_main = Mock()
        self.info_set = Mock()
        self.log_error = Mock()
        self.screenshot = Mock()
        self.press_keys_sequence = Mock()
        self.sleep = Mock()
        self.do_food_flow = Mock(side_effect=lambda **kwargs: self.record(
            'tea' if kwargs['main_btn'] == '制作' else 'meal'))
        self.daily_cultivation = Mock(side_effect=lambda: self.record('cultivation'))
        self.collect_activity_leisure_rewards = Mock(side_effect=lambda: self.record('leisure'))

    def record(self, key):
        self.actions.append(key)
        value = self.outcomes.get(key, True)
        return value.pop(0) if isinstance(value, list) else value


class TestActivityAreaModule(unittest.TestCase):
    def test_selection_uses_fixed_order_in_one_visit(self):
        flow = AreaFlow()
        self.assertIs(flow.run_activity_area(('leisure', 'tea', 'cultivation', 'meal')), True)
        self.assertEqual(flow.actions, ['tea', 'meal', 'cultivation', 'leisure'])
        flow.wait_click_ocr.assert_called_once()
        flow.ensure_main.assert_called_once_with()
        self.assertEqual(flow.return_to_activity_world.call_count, 4)

    def test_cultivation_then_leisure_stays_in_one_visit_until_final_home_return(self):
        for retries in (0, 3):
            with self.subTest(max_retries=retries):
                flow = AreaFlow()
                events = []
                flow.wait_click_ocr.side_effect = lambda **kwargs: events.append('enter') or True
                flow.return_to_activity_world.side_effect = lambda: events.append('world') or True
                flow.ensure_main.side_effect = lambda **kwargs: events.append('home') or True
                flow.go_drink = Mock()
                flow.go_eat = Mock()
                flow.navigate_activity_station = Mock()
                original_record = flow.record

                def record(key):
                    if key == 'leisure':
                        flow.ensure_main.assert_not_called()
                        flow.wait_click_ocr.assert_called_once()
                        self.assertEqual(flow.actions, ['cultivation'])
                    events.append(key)
                    return original_record(key)

                flow.record = record
                self.assertIs(flow.run_activity_area(('cultivation', 'leisure'),
                                                     max_retries=retries), True)
                self.assertEqual(events, ['enter', 'world', 'cultivation', 'world', 'leisure', 'home'])
                flow.wait_click_ocr.assert_called_once_with(
                    match='活动层', box='right', time_out=2, raise_if_not_found=False)
                flow.ensure_main.assert_called_once_with()
                flow.daily_cultivation.assert_called_once()
                flow.collect_activity_leisure_rewards.assert_called_once()
                flow.go_drink.assert_not_called()
                flow.go_eat.assert_not_called()
                flow.navigate_activity_station.assert_not_called()
                flow.press_keys_sequence.assert_not_called()
                flow.do_food_flow.assert_not_called()

    def test_unselected_items_never_run(self):
        for selection in (('tea',), ('meal',), ('cultivation',), ('leisure',), ('tea', 'leisure')):
            with self.subTest(selection=selection):
                flow = AreaFlow()
                self.assertIs(flow.run_activity_area(selection), True)
                self.assertEqual(flow.actions, list(selection))
                flow.wait_click_ocr.assert_called_once()
                flow.ensure_main.assert_called_once()

    def test_duplicate_ids_do_not_repeat_actions(self):
        flow = AreaFlow()
        self.assertIs(flow.run_activity_area(('tea', 'tea')), True)
        self.assertEqual(flow.actions, ['tea'])

    def test_empty_selection_is_not_completion_evidence(self):
        flow = AreaFlow()
        self.assertIs(flow.run_activity_area(()), False)
        self.assertEqual(flow.actions, [])
        flow.wait_click_ocr.assert_not_called()
        flow.ensure_main.assert_not_called()

    def test_unknown_id_does_not_partially_execute(self):
        flow = AreaFlow()
        self.assertIs(flow.run_activity_area(('tea', 'unknown')), False)
        flow.wait_click_ocr.assert_not_called()
        self.assertEqual(flow.actions, [])

    def test_missing_entry_does_not_run_selected_actions(self):
        flow = AreaFlow()
        flow.wait_click_ocr.return_value = False
        self.assertIs(flow.run_activity_area(('tea',)), False)
        self.assertEqual(flow.actions, [])
        flow.is_free_layer.assert_not_called()
        flow.ensure_main.assert_not_called()

    def test_unknown_initial_world_stops_all_actions(self):
        flow = AreaFlow()
        flow.is_free_layer.return_value = False
        self.assertIs(flow.run_activity_area(flow.activity_area_ids), False)
        self.assertEqual(flow.actions, [])
        flow.wait_click_ocr.assert_called_once()
        flow.ensure_main.assert_called_once()

    def test_failed_world_recovery_stops_remaining_actions_without_reentry(self):
        flow = AreaFlow()
        flow.return_to_activity_world.side_effect = [True, False]
        self.assertIs(flow.run_activity_area(flow.activity_area_ids), False)
        self.assertEqual(flow.actions, ['tea'])
        flow.wait_click_ocr.assert_called_once()
        flow.ensure_main.assert_called_once()
        flow.info_set.assert_any_call('美味烹调', '未执行：无法确认活动世界，停止后续项目')

    def test_action_failure_still_runs_later_actions_after_world_recovery(self):
        flow = AreaFlow({'tea': False})
        self.assertIs(flow.run_activity_area(('tea', 'meal')), False)
        self.assertEqual(flow.actions, ['tea', 'meal'])
        self.assertEqual(flow.return_to_activity_world.call_count, 2)
        flow.ensure_main.assert_called_once()

    def test_unverified_action_is_not_success(self):
        flow = AreaFlow({'cultivation': None})
        self.assertIs(flow.run_activity_area(('cultivation',)), False)

    def test_failed_round_recovers_locally_before_retrying(self):
        flow = AreaFlow({'tea': [False, None, True]})
        self.assertTrue(flow.run_activity_area(('tea', 'meal', 'leisure'), max_retries=3))
        self.assertEqual(flow.actions, ['tea', 'meal', 'leisure', 'tea', 'tea', 'leisure'])
        self.assertEqual(flow.wait_click_ocr.call_count, 1)
        self.assertEqual(flow.ensure_main.call_count, 1)
        self.assertFalse(flow.activity_area_retries_exhausted)

    def test_retry_input_order_recovers_locally_and_skips_completed_ids(self):
        flow = AreaFlow({'meal': [False, True]})
        events = []
        flow.wait_click_ocr.side_effect = lambda **kwargs: events.append('enter') or True
        flow.ensure_main.side_effect = lambda **kwargs: events.append('home') or True
        original_record = flow.record

        def record(key):
            events.append(key)
            return original_record(key)

        flow.record = record
        self.assertTrue(flow.run_activity_area(('tea', 'meal', 'leisure'), max_retries=3))
        self.assertEqual(events, ['enter', 'tea', 'meal', 'leisure', 'meal', 'leisure', 'home'])

    def test_three_retry_rounds_are_shared_by_all_unfinished_items(self):
        flow = AreaFlow({'tea': [False, True], 'meal': [False, True], 'cultivation': False})
        self.assertFalse(flow.run_activity_area(('tea', 'meal', 'cultivation'), max_retries=3))
        self.assertEqual(flow.actions, ['tea', 'meal', 'cultivation',
                                        'tea', 'meal', 'cultivation',
                                        'cultivation', 'cultivation'])
        self.assertEqual(flow.wait_click_ocr.call_count, 1)
        self.assertEqual(flow.ensure_main.call_count, 1)
        self.assertTrue(flow.activity_area_retries_exhausted)

    def test_existing_world_retries_without_any_entry_click(self):
        flow = AreaFlow({'meal': [False, True]})
        flow._activity_world_recovery_left = True  # A prior invocation is stale.
        self.assertTrue(flow.run_activity_area(('meal', 'cultivation'), max_retries=3,
                                               start_in_world=True))
        self.assertEqual(flow.actions, ['meal', 'cultivation', 'meal'])
        flow.wait_click_ocr.assert_not_called()
        flow.is_free_layer.assert_not_called()
        flow.ensure_main.assert_called_once_with()

    def test_observed_leave_reenters_and_only_retries_unfinished_actions(self):
        flow = AreaFlow()
        observations = iter((True, False, True))
        events = []

        def recover():
            ready = next(observations)
            flow._activity_world_recovery_left = not ready
            return ready

        flow.return_to_activity_world.side_effect = recover
        flow.wait_click_ocr.side_effect = lambda **_: events.append('enter') or True
        flow.ensure_main.side_effect = lambda **_: events.append('home') or True
        self.assertTrue(flow.run_activity_area(('tea', 'meal'), max_retries=3))
        self.assertEqual(flow.actions, ['tea', 'meal'])
        self.assertEqual(events, ['enter', 'home', 'enter', 'home'])
        self.assertFalse(flow.activity_area_retries_exhausted)

    def test_observed_leave_requires_home_before_any_new_entry(self):
        flow = AreaFlow()

        def recover():
            flow._activity_world_recovery_left = True
            return False

        flow.return_to_activity_world.side_effect = recover
        flow.ensure_main.return_value = False
        self.assertFalse(flow.run_activity_area(('meal',), max_retries=3,
                                                start_in_world=True))
        flow.wait_click_ocr.assert_not_called()
        flow.do_food_flow.assert_not_called()
        flow.ensure_main.assert_called_once_with()
        self.assertFalse(flow.activity_area_retries_exhausted)

    def test_world_recovery_failure_retries_locally_without_repeating_completed_tea(self):
        flow = AreaFlow()
        flow.return_to_activity_world.side_effect = [True, False, True]
        entered = flow._activity_area_entered = Mock()
        invalidated = flow._activity_area_anchor_invalidated = Mock()
        self.assertTrue(flow.run_activity_area(('tea', 'meal'), max_retries=3))
        self.assertEqual(flow.actions, ['tea', 'meal'])
        self.assertEqual(flow.wait_click_ocr.call_count, 1)
        self.assertEqual(flow.ensure_main.call_count, 1)
        self.assertEqual(entered.call_count, 1)
        invalidated.assert_not_called()
        self.assertFalse(flow.activity_area_retries_exhausted)

    def test_unknown_world_exhausts_the_same_three_local_retry_budget(self):
        flow = AreaFlow()
        flow.is_free_layer.return_value = False
        flow.return_to_activity_world.return_value = False
        entered = flow._activity_area_entered = Mock()
        self.assertFalse(flow.run_activity_area(('tea', 'meal'), max_retries=3))
        self.assertEqual(flow.actions, [])
        self.assertEqual(flow.wait_click_ocr.call_count, 1)
        self.assertEqual(flow.ensure_main.call_count, 1)
        entered.assert_not_called()
        self.assertTrue(flow.activity_area_retries_exhausted)

    def test_missing_entry_is_retried_without_executing_any_action(self):
        flow = AreaFlow()
        flow.wait_click_ocr.return_value = False
        self.assertFalse(flow.run_activity_area(('tea',), max_retries=3))
        self.assertEqual(flow.wait_click_ocr.call_count, 4)
        flow.is_free_layer.assert_not_called()
        self.assertEqual(flow.actions, [])
        self.assertTrue(flow.activity_area_retries_exhausted)

    def test_persistent_tea_failure_does_not_starve_three_independent_actions(self):
        flow = AreaFlow({'tea': False})
        self.assertFalse(flow.run_activity_area(flow.activity_area_ids, max_retries=3))
        self.assertEqual(flow.actions, ['tea', 'meal', 'cultivation', 'leisure',
                                        'tea', 'tea', 'tea'])
        self.assertEqual(flow.return_to_activity_world.call_count, 7)
        flow.wait_click_ocr.assert_called_once()
        flow.ensure_main.assert_called_once_with()
        self.assertTrue(flow.activity_area_retries_exhausted)
        for label in ('美味烹调', '栽培浇水', '逸趣导算'):
            flow.info_set.assert_any_call(label, '已完成')
        self.assertNotIn(unittest.mock.call('茶歇一刻', '已完成'), flow.info_set.call_args_list)

    def test_every_failed_item_is_attempted_once_per_bounded_round(self):
        flow = AreaFlow(dict.fromkeys(AreaFlow.activity_area_ids, False))
        self.assertFalse(flow.run_activity_area(flow.activity_area_ids, max_retries=3))
        self.assertEqual(flow.actions, list(flow.activity_area_ids) * 4)
        self.assertEqual(flow.return_to_activity_world.call_count, 16)
        flow.ensure_main.assert_called_once_with()
        self.assertTrue(flow.activity_area_retries_exhausted)

    def test_failed_action_does_not_allow_later_input_when_world_cannot_recover(self):
        flow = AreaFlow({'tea': False})
        flow.return_to_activity_world.side_effect = [True, False, False, False, False]
        self.assertFalse(flow.run_activity_area(flow.activity_area_ids, max_retries=3))
        self.assertEqual(flow.actions, ['tea'])
        flow.daily_cultivation.assert_not_called()
        flow.collect_activity_leisure_rewards.assert_not_called()
        flow.ensure_main.assert_called_once_with()
        self.assertTrue(flow.activity_area_retries_exhausted)

    def test_recoverable_action_exception_does_not_delay_other_items_to_next_round(self):
        flow = AreaFlow()
        original_record = flow.record
        tea_attempts = 0

        def record(key):
            nonlocal tea_attempts
            result = original_record(key)
            if key == 'tea':
                tea_attempts += 1
                if tea_attempts == 1:
                    raise RuntimeError('temporary tea capture failed')
            return result

        flow.record = record
        self.assertTrue(flow.run_activity_area(flow.activity_area_ids, max_retries=3))
        self.assertEqual(flow.actions, ['tea', 'meal', 'cultivation', 'leisure', 'tea', 'leisure'])
        flow.info_set.assert_any_call('茶歇一刻', '未完成：temporary tea capture failed')
        self.assertFalse(flow.activity_area_retries_exhausted)
        flow.ensure_main.assert_called_once_with()

    def test_last_round_food_success_rechecks_new_leisure_rewards_in_same_round(self):
        flow = AreaFlow({'tea': [False, False, False, True]})
        self.assertTrue(flow.run_activity_area(flow.activity_area_ids, max_retries=3))
        self.assertEqual(flow.actions, ['tea', 'meal', 'cultivation', 'leisure',
                                        'tea', 'tea', 'tea', 'leisure'])
        self.assertEqual(flow.collect_activity_leisure_rewards.call_count, 2)
        flow.daily_cultivation.assert_called_once_with()
        self.assertEqual(flow.sleep.call_count, 4)
        self.assertFalse(flow.activity_area_retries_exhausted)

    def test_multiple_retry_successes_only_append_one_leisure_recheck(self):
        flow = AreaFlow({key: [False, True] for key in ('tea', 'meal', 'cultivation')})
        self.assertTrue(flow.run_activity_area(flow.activity_area_ids, max_retries=3))
        self.assertEqual(flow.actions, list(flow.activity_area_ids) * 2)
        self.assertEqual(flow.collect_activity_leisure_rewards.call_count, 2)
        self.assertEqual(flow.sleep.call_count, 2)
        self.assertFalse(flow.activity_area_retries_exhausted)

    def test_retry_success_does_not_add_unselected_leisure(self):
        flow = AreaFlow({'tea': [False, True]})
        self.assertTrue(flow.run_activity_area(('tea', 'meal', 'cultivation'), max_retries=3))
        self.assertEqual(flow.actions, ['tea', 'meal', 'cultivation', 'tea'])
        flow.collect_activity_leisure_rewards.assert_not_called()
        self.assertFalse(flow.activity_area_retries_exhausted)

    def test_failed_last_round_leisure_recheck_keeps_overall_failure(self):
        flow = AreaFlow({'tea': [False, False, False, True], 'leisure': [True, False]})
        self.assertFalse(flow.run_activity_area(('tea', 'leisure'), max_retries=3))
        self.assertEqual(flow.actions, ['tea', 'leisure', 'tea', 'tea', 'tea', 'leisure'])
        self.assertTrue(flow.activity_area_retries_exhausted)
        self.assertEqual(flow.sleep.call_count, 4)
        flow.ensure_main.assert_called_once_with()

    def test_fresh_entry_hook_preserves_read_only_food_anchor_until_non_food_action(self):
        flow = AreaFlow()
        events = []
        flow._activity_area_entered = Mock(side_effect=lambda: events.append('entered'))
        flow._activity_area_anchor_invalidated = Mock(side_effect=lambda: events.append('invalidated'))
        original_record = flow.record

        def record(key):
            events.append(key)
            return original_record(key)

        flow.record = record
        self.assertTrue(flow.run_activity_area(flow.activity_area_ids, max_retries=3))
        self.assertEqual(events, ['entered', 'tea', 'meal',
                                  'invalidated', 'cultivation', 'invalidated', 'leisure'])

    def test_exhaustion_marker_is_reset_for_success_empty_selection_and_legacy_failure(self):
        for selected, outcomes in ((('tea',), {}), ((), {}), (('tea',), {'tea': False})):
            with self.subTest(selected=selected, outcomes=outcomes):
                flow = AreaFlow(outcomes)
                flow.activity_area_retries_exhausted = True
                flow.run_activity_area(selected)
                self.assertFalse(flow.activity_area_retries_exhausted)

    def test_retry_cancellation_does_not_recover_home_or_allow_later_module(self):
        flow = AreaFlow()
        cancelled = TaskDisabledException()
        flow.do_food_flow.side_effect = [False, cancelled]
        with self.assertRaises(TaskDisabledException) as raised:
            flow.run_activity_area(('tea',), max_retries=3)
        self.assertIs(raised.exception, cancelled)
        self.assertEqual(flow.do_food_flow.call_count, 2)
        self.assertEqual(flow.wait_click_ocr.call_count, 1)
        flow.ensure_main.assert_not_called()
        self.assertFalse(flow.activity_area_retries_exhausted)

    def test_local_recovery_cancellation_never_clicks_activity_entry_again(self):
        flow = AreaFlow({'tea': False})
        cancelled = TaskDisabledException()
        flow.return_to_activity_world.side_effect = [True, cancelled]
        with self.assertRaises(TaskDisabledException) as raised:
            flow.run_activity_area(('tea',), max_retries=3)
        self.assertIs(raised.exception, cancelled)
        self.assertEqual(flow.actions, ['tea'])
        flow.wait_click_ocr.assert_called_once()
        self.assertFalse(flow.activity_area_retries_exhausted)

    def test_final_home_failure_does_not_grant_exhaustion_override(self):
        for outcomes in ({}, {'tea': False}):
            with self.subTest(outcomes=outcomes):
                flow = AreaFlow(outcomes)
                flow.ensure_main.return_value = False
                self.assertFalse(flow.run_activity_area(('tea',), max_retries=3))
                self.assertFalse(flow.activity_area_retries_exhausted)

    def test_failure_after_all_four_rounds_still_requires_final_home_success(self):
        for recovery in (False, RuntimeError('final home failed')):
            with self.subTest(recovery=recovery):
                flow = AreaFlow({'tea': False})
                flow.ensure_main.side_effect = [recovery]
                self.assertFalse(flow.run_activity_area(('tea',), max_retries=3))
                self.assertEqual(flow.actions, ['tea'] * 4)
                self.assertEqual(flow.ensure_main.call_count, 1)
                self.assertFalse(flow.activity_area_retries_exhausted)

    def test_action_cancellation_propagates_without_home_input(self):
        flow = AreaFlow()
        cancelled = TaskDisabledException()
        flow.daily_cultivation.side_effect = cancelled
        with self.assertRaises(TaskDisabledException) as raised:
            flow.run_activity_area(('cultivation', 'leisure'))
        self.assertIs(raised.exception, cancelled)
        flow.collect_activity_leisure_rewards.assert_not_called()
        flow.ensure_main.assert_not_called()

    def test_session_stop_skips_other_items_and_prevents_local_recovery(self):
        for operation in ('do_food_flow', 'return_to_activity_world', 'ensure_main'):
            with self.subTest(operation=operation):
                flow = AreaFlow()
                stop = SessionStopException('战斗回合')
                getattr(flow, operation).side_effect = stop
                with self.assertRaises(SessionStopException) as raised:
                    flow.run_activity_area(('tea', 'meal'), max_retries=3)
                self.assertIs(raised.exception, stop)
                self.assertEqual(flow.wait_click_ocr.call_count, 1)
                if operation == 'ensure_main':
                    flow.ensure_main.assert_called_once()
                else:
                    flow.ensure_main.assert_not_called()
                    self.assertLessEqual(flow.do_food_flow.call_count, 1)
                    flow.return_to_activity_world.assert_called_once()

    def test_regular_action_error_retries_only_failed_items_and_keeps_original_reason(self):
        flow = AreaFlow()
        error = RuntimeError('cultivation capture failed')
        flow.daily_cultivation.side_effect = error
        self.assertFalse(flow.run_activity_area(('tea', 'cultivation', 'leisure'), max_retries=3))
        self.assertEqual(flow.actions, ['tea', 'leisure'])
        self.assertEqual(flow.daily_cultivation.call_count, 4)
        self.assertEqual(flow.ensure_main.call_count, 1)
        self.assertEqual(flow.wait_click_ocr.call_count, 1)
        flow.collect_activity_leisure_rewards.assert_called_once_with()
        self.assertTrue(flow.activity_area_retries_exhausted)
        flow.info_set.assert_any_call('栽培浇水', '未完成：cultivation capture failed')

    def test_world_recovery_error_retries_locally_and_preserves_completed_items(self):
        flow = AreaFlow()
        error = RuntimeError('world capture failed')
        flow.return_to_activity_world.side_effect = [True, error, True]
        self.assertTrue(flow.run_activity_area(('tea', 'meal'), max_retries=3))
        self.assertEqual(flow.actions, ['tea', 'meal'])
        self.assertEqual(flow.ensure_main.call_count, 1)
        self.assertEqual(flow.wait_click_ocr.call_count, 1)
        self.assertFalse(flow.activity_area_retries_exhausted)
        flow.info_set.assert_any_call('美味烹调', '未完成：world capture failed')

    def test_final_home_error_retains_original_reason_after_local_retries(self):
        for recovery in (False, RuntimeError('home also failed')):
            with self.subTest(recovery=recovery):
                flow = AreaFlow()
                original = RuntimeError('original action failed')
                flow.do_food_flow.side_effect = original
                if isinstance(recovery, Exception):
                    flow.ensure_main.side_effect = recovery
                else:
                    flow.ensure_main.return_value = recovery
                self.assertFalse(flow.run_activity_area(('tea',), max_retries=3))
                flow.info_set.assert_any_call('茶歇一刻', '未完成：original action failed')
                self.assertEqual(flow.do_food_flow.call_count, 4)
                flow.ensure_main.assert_called_once_with()
                self.assertFalse(flow.activity_area_retries_exhausted)

    def test_cancellation_during_local_recovery_takes_priority_and_stops(self):
        for exception_type in (TaskDisabledException, FinishedException):
            with self.subTest(exception=exception_type.__name__):
                flow = AreaFlow()
                flow.do_food_flow.side_effect = RuntimeError('action failed')
                cancellation = exception_type()
                flow.return_to_activity_world.side_effect = [True, cancellation]
                with self.assertRaises(exception_type) as raised:
                    flow.run_activity_area(('tea', 'meal'), max_retries=3)
                self.assertIs(raised.exception, cancellation)
                flow.do_food_flow.assert_called_once()
                flow.ensure_main.assert_not_called()
                self.assertFalse(flow.activity_area_retries_exhausted)

    def test_finished_task_never_runs_error_fallback(self):
        flow = AreaFlow()
        cancellation = FinishedException()
        flow.do_food_flow.side_effect = cancellation
        with self.assertRaises(FinishedException) as raised:
            flow.run_activity_area(('tea',), max_retries=3)
        self.assertIs(raised.exception, cancellation)
        flow.ensure_main.assert_not_called()
        self.assertFalse(flow.activity_area_retries_exhausted)

    def test_final_home_error_does_not_start_a_second_home_attempt(self):
        flow = AreaFlow({'tea': False})
        flow.return_to_activity_world.side_effect = [True, False, False, False]
        error = RuntimeError('final return failed')
        flow.ensure_main.side_effect = error
        self.assertFalse(flow.run_activity_area(('tea',), max_retries=3))
        flow.wait_click_ocr.assert_called_once()
        flow.ensure_main.assert_called_once_with()
        self.assertFalse(flow.activity_area_retries_exhausted)

    def test_recovery_cancellation_does_not_run_or_reenter(self):
        flow = AreaFlow()
        flow.return_to_activity_world.side_effect = [True, TaskDisabledException()]
        with self.assertRaises(TaskDisabledException):
            flow.run_activity_area(('tea', 'meal'))
        self.assertEqual(flow.actions, ['tea'])
        flow.wait_click_ocr.assert_called_once()
        flow.ensure_main.assert_not_called()

    def test_final_home_failure_is_not_success(self):
        flow = AreaFlow()
        flow.ensure_main.side_effect = RuntimeError('home recovery failed')
        self.assertFalse(flow.run_activity_area(('tea',)))
        self.assertFalse(flow.activity_area_retries_exhausted)
        flow.info_set.assert_any_call('活动层', '未完成：返回导航失败：home recovery failed')

    def test_initial_entry_exception_still_returns_home_without_retry_budget(self):
        flow = AreaFlow()
        flow.wait_click_ocr.side_effect = RuntimeError('entry click failed')
        self.assertFalse(flow.run_activity_area(('tea',)))
        flow.ensure_main.assert_called_once_with()
        flow.do_food_flow.assert_not_called()
        self.assertFalse(flow.activity_area_retries_exhausted)

    def test_explicit_home_failure_is_not_success(self):
        flow = AreaFlow()
        flow.ensure_main.return_value = False
        self.assertIs(flow.run_activity_area(('tea',)), False)

    def test_legacy_walk_keys_remain_default(self):
        flow = AreaFlow()
        flow.go_drink()
        flow.press_keys_sequence.assert_called_once_with(
            ['a', 'w', 'd'], [1.087, 1.4, 0.5], sleep_between=0.5)
        flow.press_keys_sequence.reset_mock()
        flow.go_eat()
        flow.press_keys_sequence.assert_called_once_with(['s', 'd'], [1.0, 0], sleep_between=1)

    def test_new_task_can_override_walk_keys_without_changing_navigation(self):
        class NewKeysFlow(AreaFlow):
            def _tea_walk_option(self):
                return self.config['茶歇移动时长']

            def _meal_walk_option(self):
                return self.config['用餐移动时长']

        flow = NewKeysFlow()
        flow.config = {'茶歇移动时长': '1.2-2.3-0.4', '用餐移动时长': '2.5'}
        flow.go_drink(after_sleep=1)
        flow.press_keys_sequence.assert_called_once_with(
            ['a', 'w', 'd'], [1.2, 2.3, 0.4], sleep_between=0.5)
        flow.press_keys_sequence.reset_mock()
        flow.go_eat(after_sleep=1)
        flow.press_keys_sequence.assert_called_once_with(['s', 'd'], [2.5, 0], sleep_between=1)


class TestNativeLoopCore(unittest.TestCase):
    def test_independent_entry_runs_without_legacy_switch(self):
        flow = NativeLoopMixin()
        flow.config = {}
        flow.info_set = Mock()
        flow._loop_open_page = Mock(return_value=[])
        flow._loop_end_title = Mock(return_value=True)
        flow._home_finish_login_entry = Mock()
        flow._loop_finish_results = Mock(return_value=True)
        self.assertIs(flow.run_native_loop(), True)
        flow._loop_open_page.assert_called_once()
        flow._home_finish_login_entry.assert_called_once()
        flow._loop_finish_results.assert_called_once()

    def test_legacy_entry_preserves_skip_and_delegation(self):
        flow = NativeLoopMixin()
        flow.config = {}
        flow.info_set = Mock()
        flow.run_native_loop = Mock(return_value=False)
        self.assertIs(flow.auto_loop(), True)
        flow.run_native_loop.assert_not_called()
        flow.config['自主循环'] = True
        self.assertIs(flow.auto_loop(), False)
        flow.run_native_loop.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
