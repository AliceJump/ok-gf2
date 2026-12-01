import unittest
from unittest.mock import Mock

from src.tasks.daily.daily_public_mixin import DailyPublicMixin


class AutoLoopTest(unittest.TestCase):
    def make_task(self, confirm=False):
        task = Mock()
        task.wait_ocr.return_value = confirm
        task._auto_loop_step_with_retry.return_value = True
        task.wait_click_ocr.return_value = True
        return task

    def test_no_confirmation_continues_without_failure_notification(self):
        task = self.make_task()
        DailyPublicMixin.auto_loop(task)
        self.assertEqual([1, 2, 5], [c.kwargs["step_num"] for c in task._auto_loop_step_with_retry.call_args_list])
        task.wait_click_ocr.assert_called_once()
        self.assertEqual("循环结束", task.wait_click_ocr.call_args.kwargs["match"].pattern)
        task.log_info.assert_not_called()

    def test_present_confirmation_is_handled_before_waiting(self):
        task = self.make_task(confirm=True)
        DailyPublicMixin.auto_loop(task)
        self.assertEqual([1, 2, 3, 5], [c.kwargs["step_num"] for c in task._auto_loop_step_with_retry.call_args_list])
        task.wait_click_ocr.assert_called_once()

    def test_failed_present_confirmation_stops(self):
        task = self.make_task(confirm=True)
        task._auto_loop_step_with_retry.side_effect = [True, True, False]
        self.assertIs(DailyPublicMixin.auto_loop(task), False)
        task.wait_click_ocr.assert_not_called()

    def test_loop_timeout_still_reports_failure(self):
        task = self.make_task()
        task.wait_click_ocr.return_value = False
        DailyPublicMixin.auto_loop(task)
        task.log_info.assert_called_once_with("自主循环步骤4未完成，退出循环", notify=True)
