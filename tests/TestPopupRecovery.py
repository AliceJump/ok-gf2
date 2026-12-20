"""Delayed overlays exercise rapid blank clicks and bounded Escape fallback."""

import unittest
from unittest.mock import Mock

from ok import Box
from ok.task.exceptions import TaskDisabledException
from src.tasks.PopupRecoveryMixin import PopupRecoveryMixin


class AnimatedPopup(PopupRecoveryMixin):
    def __init__(self, *, escape_only=False):
        self.elapsed = 0
        self.escape_only = escape_only
        self.closed = False
        self.events = []

    def sleep(self, seconds):
        self.elapsed += seconds

    def click(self, x, y, *, after_sleep):
        self.events.append(('edge', x, y, self.elapsed))
        if self.elapsed >= 2 and not self.escape_only:
            self.closed = True
        self.sleep(after_sleep)

    def back(self, *, after_sleep):
        self.events.append(('esc', after_sleep, self.elapsed))
        self.closed = True
        self.sleep(after_sleep)

    def recover(self):
        for attempt in range(self.popup_recovery_limit):
            # A fresh capture/OCR on every round observes animation completion.
            if self.closed:
                return True
            self.dismiss_popup_step(attempt=attempt, allow_blank=True)
        return self.closed


class TestPopupRecovery(unittest.TestCase):
    def test_decorated_exit_title_uses_cancel_instead_of_confirm(self):
        task = AnimatedPopup()
        task.click, task.back = Mock(), Mock()
        cancel = Box(10, 20, 30, 40, name='【取 消】')
        boxes = [Box(10, 10, 30, 40, name='【退 出 游 戏】'),
                 Box(50, 20, 30, 40, name='【确认】'), cancel]
        self.assertTrue(task.dismiss_popup_step(boxes))
        task.click.assert_called_once_with(cancel, after_sleep=.5)
        task.back.assert_not_called()

    def test_zero_blank_rounds_provides_eight_escapes_without_edge_clicks(self):
        for allow_blank in (False, True):
            with self.subTest(allow_blank=allow_blank):
                task = AnimatedPopup()
                task.popup_blank_rounds = 0
                task.click = Mock()
                task.back = Mock()
                for attempt in range(10):
                    self.assertEqual(task.dismiss_popup_step(
                        [Box(600, 200, 300, 40, name='系统公告')],
                        attempt=attempt, allow_blank=allow_blank), attempt < 8)
                task.click.assert_not_called()
                self.assertEqual([c.kwargs['after_sleep'] for c in task.back.call_args_list],
                                 [1] + [2] * 7)

    def test_explicit_return_skips_blank_and_keeps_four_escape_limit(self):
        task = AnimatedPopup()
        task.back = Mock()
        task.click = Mock()
        for attempt in range(8):
            self.assertEqual(task.dismiss_popup_step(attempt=attempt, allow_blank=False), attempt < 4)
        task.click.assert_not_called()
        self.assertEqual([call.kwargs['after_sleep'] for call in task.back.call_args_list], [1, 2, 2, 2])

    def test_known_exit_only_uses_cancel_or_escape_even_on_first_attempt(self):
        for with_cancel in (False, True):
            with self.subTest(with_cancel=with_cancel):
                task = AnimatedPopup()
                task.click = Mock()
                task.back = Mock()
                cancel = Box(10, 20, 30, 40, name='取消')
                boxes = [Box(10, 10, 30, 40, name='是否退出游戏？'),
                         Box(50, 20, 30, 40, name='确认')]
                if with_cancel:
                    boxes.append(cancel)
                self.assertTrue(task.dismiss_popup_step(boxes))
                if with_cancel:
                    task.click.assert_called_once_with(cancel, after_sleep=.5)
                    task.back.assert_not_called()
                else:
                    task.click.assert_not_called()
                    task.back.assert_called_once_with(after_sleep=1.0)

    def test_expected_reward_close_is_one_targeted_click_even_with_blank_opt_in(self):
        task = AnimatedPopup()
        task.click = Mock()
        task.back = Mock()
        close = Box(700, 940, 500, 40, name='点击空白处关闭')
        for attempt in range(3):
            self.assertTrue(task.dismiss_popup_step([close], attempt=attempt, allow_blank=True))
        self.assertEqual([call.args for call in task.click.call_args_list], [(close,)] * 3)
        self.assertEqual([call.kwargs['after_sleep'] for call in task.click.call_args_list], [.5, 1., 1.])
        task.back.assert_not_called()

    def test_known_result_without_close_and_unknown_page_default_to_escape(self):
        for boxes in ([], [Box(700, 100, 500, 40, name='获得道具')]):
            task = AnimatedPopup()
            task.click = Mock()
            task.back = Mock()
            self.assertTrue(task.dismiss_popup_step(boxes))
            task.back.assert_called_once_with(after_sleep=1.)
            task.click.assert_not_called()

    def test_unexpected_notice_with_readable_close_does_not_use_edge(self):
        task = AnimatedPopup()
        task.click = Mock()
        close = Box(1200, 180, 100, 40, name='关闭')
        self.assertTrue(task.dismiss_popup_step(
            [Box(600, 200, 300, 40, name='系统公告'), close], allow_blank=True))
        task.click.assert_called_once_with(close, after_sleep=.5)

    def test_two_second_animation_closes_by_edge_without_returning_a_page(self):
        task = AnimatedPopup()
        self.assertTrue(task.recover())
        self.assertTrue(task.events)
        self.assertTrue(all(e[:3] == ('edge', .995, .005) for e in task.events))
        self.assertLessEqual(len(task.events), 32)

    def test_escape_only_overlay_first_gets_full_blank_budget_then_one_escape(self):
        task = AnimatedPopup(escape_only=True)
        self.assertTrue(task.recover())
        self.assertEqual([e[0] for e in task.events], ['edge'] * 32 + ['esc'])
        self.assertEqual(task.events[-1][1], 1)

    def test_stuck_screen_has_limited_escape_attempts_with_later_delays(self):
        task = AnimatedPopup()
        task.back = Mock()
        task.click = Mock()
        for attempt in range(12):
            task.dismiss_popup_step(attempt=attempt, allow_blank=True)
        self.assertEqual(task.click.call_count, 32)
        self.assertEqual([c.kwargs['after_sleep'] for c in task.back.call_args_list], [1, 2, 2, 2])

    def test_cancellation_between_rapid_clicks_stops_the_burst(self):
        task = AnimatedPopup()
        task.click = Mock(side_effect=[None, TaskDisabledException()])
        task.back = Mock()
        with self.assertRaises(TaskDisabledException):
            task.dismiss_popup_step(allow_blank=True)
        self.assertEqual(task.click.call_count, 2)
        task.back.assert_not_called()


if __name__ == '__main__':
    unittest.main()
