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
        self.assertIs(DailyPublicMixin.auto_loop(task), True)
        self.assertEqual([1, 2, 5], [c.kwargs["step_num"] for c in task._auto_loop_step_with_retry.call_args_list])
        task.wait_click_ocr.assert_called_once()
        self.assertEqual("循环结束", task.wait_click_ocr.call_args.kwargs["match"].pattern)
        task.log_info.assert_not_called()

    def test_present_confirmation_is_handled_before_waiting(self):
        task = self.make_task(confirm=True)
        # A slow dialog can first render four seconds after the start button.
        task.wait_ocr.side_effect = lambda **kwargs: kwargs["time_out"] >= 4
        self.assertIs(DailyPublicMixin.auto_loop(task), True)
        self.assertEqual(5, task.wait_ocr.call_args.kwargs["time_out"])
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
        self.assertIs(DailyPublicMixin.auto_loop(task), False)
        task.log_info.assert_called_once_with("自主循环步骤4未完成，退出循环", notify=True)

    def test_failed_clicks_report_failure(self):
        for failed in (1, 2, 5):
            with self.subTest(step=failed):
                task = self.make_task()
                task._auto_loop_step_with_retry.side_effect = lambda failed=failed, **kwargs: (
                    kwargs["step_num"] != failed
                )
                self.assertIs(DailyPublicMixin.auto_loop(task), False)

    def test_start_requires_a_button_not_body_text(self):
        task = self.make_task()
        center_text = iter(["请确认设置", "确 认"])

        def ocr(*, box, match):
            if box != task.box.center:
                return True
            return bool(match.search(next(center_text)))

        task.ocr.side_effect = ocr
        DailyPublicMixin._auto_loop_step_with_retry(task, 2, "开始循环", need_confirm=True, box=task.box.bottom_left)
        task.sleep.assert_called_once_with(0.3)
