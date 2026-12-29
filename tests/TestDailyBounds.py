"""Regressions for stalled daily loops, using no window or game input."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ok import Box
from ok.task.exceptions import TaskDisabledException
from src.tasks.DailyTask import DailyTask


def task_stub():
    task = DailyTask(SimpleNamespace(scene=None, method=SimpleNamespace(width=1920, height=1080)), None)
    task.config = dict(task.default_config)
    for name in ('next_frame', 'click_relative', 'sleep', 'back', 'ensure_main',
                 'wait_pop_up', 'info_set', 'log_error', 'screenshot'):
        setattr(task, name, Mock())
    task.is_adb = Mock(return_value=False)
    task.wait_click_ocr = Mock(return_value=True)
    task.wait_ocr = Mock(return_value=True)
    task.stamina_counts = Mock()
    def read_count(*_args, **_kwargs):
        count = task.stamina_counts()
        return [Box(1750, 20, 100, 25, name=f'{count}/180')]
    task.ocr = Mock(side_effect=read_count)
    task.fast_combat = Mock(return_value=0)
    return task


class TestDailyBounds(unittest.TestCase):
    def test_stalled_stamina_stops_even_when_sweep_claims_zero_remaining(self):
        task = task_stub()
        task.stamina_counts.side_effect = [100, 100]
        self.assertIs(task.battle(), False)
        task.fast_combat.assert_called_once_with(set_cost=10)
        task.ensure_main.assert_not_called()
        task.screenshot.assert_called_once()

    def test_observed_increase_also_stops_instead_of_spending_more(self):
        task = task_stub()
        task.stamina_counts.side_effect = [100, 101]
        self.assertIs(task.battle(), False)
        self.assertEqual(task.fast_combat.call_count, 1)

    def test_stamina_uses_fresh_observations_until_below_stage_cost(self):
        task = task_stub()
        task.stamina_counts.side_effect = [125, 25, 5]
        task.fast_combat.return_value = 10000  # Deliberately wrong estimate.
        self.assertIs(task.battle(), True)
        self.assertEqual(task.fast_combat.call_count, 2)
        self.assertEqual(task.next_frame.call_count, 3)
        task.ensure_main.assert_called_once()

    def test_insufficient_stamina_does_not_attempt_sweep(self):
        task = task_stub()
        task.stamina_counts.return_value = 9
        self.assertIs(task.battle(), True)
        task.fast_combat.assert_not_called()

    def test_money_stage_checks_progress_before_entering_another_stage(self):
        task = task_stub()
        task.config['刷钱本'] = True
        task.stamina_counts.side_effect = [100, 100]
        self.assertIs(task.battle(), False)
        task.fast_combat.assert_called_once_with(battle_max=4, set_cost=20)

    def test_money_and_selected_stage_use_observed_stamina(self):
        task = task_stub()
        task.config['刷钱本'] = True
        task.stamina_counts.side_effect = [100, 20, 0]
        self.assertIs(task.battle(), True)
        self.assertEqual([call.kwargs for call in task.fast_combat.call_args_list],
                         [{'battle_max': 4, 'set_cost': 20}, {'set_cost': 10}])

    def test_directional_stage_keeps_existing_sweep_controls(self):
        task = task_stub()
        task.config['体力本'] = '定向'
        task.stamina_counts.side_effect = [60, 0]
        self.assertIs(task.battle(), True)
        task.fast_combat.assert_called_once_with(plus_x=0.69, plus_y=0.59, set_cost=30)

    def test_missing_stamina_is_not_treated_as_zero_or_completed(self):
        task = task_stub()
        error = RuntimeError('找不到当前体力或票')
        task.stamina_counts.side_effect = [100, error]
        with self.assertRaises(RuntimeError) as caught:
            task.battle()
        self.assertIs(caught.exception, error)
        self.assertEqual(task.fast_combat.call_count, 1)

    def test_decreasing_but_implausibly_long_sweep_is_bounded(self):
        task = task_stub()
        task.stamina_counts.side_effect = range(1000, 900, -1)
        self.assertIs(task.battle(), False)
        self.assertEqual(task.fast_combat.call_count, 30)
        task.screenshot.assert_called_once()

    def test_stamina_deadline_stops_further_sweeps(self):
        task = task_stub()
        task.stamina_counts.side_effect = [100, 90]
        with patch('src.tasks.DailyTask.time.monotonic', side_effect=[0, 0, 301]):
            self.assertIs(task.battle(), False)
        self.assertEqual(task.fast_combat.call_count, 1)

    def test_stamina_cancellation_propagates(self):
        task = task_stub()
        task.stamina_counts.return_value = 100
        error = TaskDisabledException()
        task.fast_combat.side_effect = error
        with self.assertRaises(TaskDisabledException) as caught:
            task.battle()
        self.assertIs(caught.exception, error)
        task.screenshot.assert_not_called()

    def test_supply_repeated_claim_button_is_bounded(self):
        task = task_stub()
        self.assertIs(task.activities(), False)
        self.assertEqual(task.wait_pop_up.call_count, 12)
        self.assertEqual(task.next_frame.call_count, 12)
        task.screenshot.assert_called_once()
        task.ensure_main.assert_not_called()

    def test_supply_absent_claim_is_not_assumed_complete(self):
        task = task_stub()
        task.wait_click_ocr.side_effect = [True, True, False, True, False]
        self.assertIsNone(task.activities())
        task.wait_pop_up.assert_not_called()
        task.ensure_main.assert_called_once()

    def test_supply_progresses_to_second_tab_without_repeating_stale_clicks(self):
        task = task_stub()
        task.wait_click_ocr.side_effect = [True, True, True, False, True, True, False]
        self.assertIsNone(task.activities())
        self.assertEqual(task.wait_pop_up.call_count, 2)
        self.assertEqual(task.next_frame.call_count, 4)

    def test_supply_deadline_and_cancellation(self):
        task = task_stub()
        with patch('src.tasks.DailyTask.time.monotonic', side_effect=[0, 91]):
            self.assertIs(task.activities(), False)
        task.wait_pop_up.assert_not_called()
        task = task_stub()
        error = TaskDisabledException()
        task.wait_pop_up.side_effect = error
        with self.assertRaises(TaskDisabledException) as caught:
            task.activities()
        self.assertIs(caught.exception, error)

    def test_arena_unreadable_or_ambiguous_counter_stops_cleanly(self):
        for labels in ([], ['未知'], ['3/'], ['0/0'], ['3/5', '100/180']):
            with self.subTest(labels=labels):
                task = task_stub()
                task.ocr = Mock(return_value=[Box(0, 0, 1, 1, name=label) for label in labels])
                with self.assertRaisesRegex(RuntimeError, '无法确认剩余演习次数'):
                    task.arena_remaining()
                task.screenshot.assert_called_once()

    def test_arena_zero_and_spaced_counter_are_valid(self):
        for label, expected in [('0/5', 0), (' 3 / 5 ', 3)]:
            task = task_stub()
            task.ocr = Mock(return_value=[Box(0, 0, 1, 1, name=label)])
            self.assertEqual(task.arena_remaining(), expected)
            task.next_frame.assert_called_once()
            task.screenshot.assert_not_called()

    def test_resource_counter_passes_real_framework_filter_before_parsing(self):
        from ok import find_boxes_by_name

        cases = (([' 3 / 5 '], 3), (['0 / 5'], 0),
                 (['other text', ' 3 / 5 '], 3),
                 (['3 / 5', '0 / 4'], None), (['3 / 5 extra'], None))
        for labels, expected in cases:
            with self.subTest(labels=labels):
                task = task_stub()
                raw_boxes = [Box(1750, 20, 100, 25, name=label) for label in labels]

                def filtered_ocr(*_args, match, **_kwargs):
                    # Real ok-script OCR applies this filter before returning
                    # boxes; returning raw boxes would hide an overly strict
                    # pre-filter even when the subsequent parser accepts spaces.
                    return find_boxes_by_name(raw_boxes, match)

                task.ocr = Mock(side_effect=filtered_ocr)
                if expected is None:
                    with self.assertRaisesRegex(RuntimeError, '无法确认剩余演习次数'):
                        task.arena_remaining()
                    task.screenshot.assert_called_once()
                else:
                    self.assertEqual(task.arena_remaining(), expected)
                    task.screenshot.assert_not_called()
                task.next_frame.assert_called_once()

    def test_resource_reader_uses_narrow_roi_without_overriding_named_box(self):
        task = task_stub()
        task.stamina_counts.return_value = 100
        self.assertEqual(task._daily_resource_count('剩余体力'), 100)
        self.assertEqual(task.ocr.call_args.args, (0.89, 0.01, 0.99, 0.1))
        self.assertNotIn('box', task.ocr.call_args.kwargs)
        task.next_frame.assert_called_once()

    def test_ambiguous_stamina_prevents_first_sweep(self):
        task = task_stub()
        task.ocr = Mock(return_value=[Box(1750, 20, 50, 20, name=label)
                                      for label in ('0/4', '100/180')])
        with self.assertRaisesRegex(RuntimeError, '无法确认剩余体力'):
            task.battle()
        task.fast_combat.assert_not_called()
        task.screenshot.assert_called_once()


if __name__ == '__main__':
    unittest.main()
