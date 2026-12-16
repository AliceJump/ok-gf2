import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from src.patches import ocr_text_fix_patch
from src.tasks import CookingTask as cooking
from src.tasks.CookingTask import CookingTask


class CookingTest(unittest.TestCase):
    def task(self):
        task = Mock(spec=CookingTask)
        for method in (
            "_enter_cooking",
            "_select_chef_tab",
            "_select_dish",
            "_click_text",
            "_finish_cooking",
            "_confirm_cooking_result",
            "run",
        ):
            setattr(task, method, getattr(CookingTask, method).__get__(task))
        task.config = {"菜品名称": "椒香紫薯包", "循环次数": 2}
        for name in ("info_set", "log_info", "click", "sleep", "send_key", "next_frame", "scroll_relative"):
            setattr(task, name, Mock())
        task.ocr.return_value = []
        task.fix_match_regex.side_effect = ocr_text_fix_patch._apply_confusion_to_match
        task.find_boxes.side_effect = lambda boxes, match, **kw: [b for b in boxes if match.search(b.name)]
        task.is_free_layer.return_value = False
        task._read = Mock(return_value=[])
        return task

    def test_cooking_is_manual_and_preserves_existing_task_numbers(self):
        from src.config import config
        from src.tasks.DailyTask import DailyTask

        existing = ["DailyTask", "WeeklyTask", "ClearMapTask", "TestStartGame", "TestTask", "DiagnosisTask"]
        registered = [cls for _, cls in config["onetime_tasks"]]
        self.assertEqual(existing, registered[: len(existing)])
        self.assertEqual(1, registered.count("CookingTask"))
        self.assertNotIn("CookingTask", [cls for _, cls in config["trigger_tasks"]])
        self.assertNotIn("自研菜品", [item[0] for item in DailyTask.build_task_plan(Mock())])

    def test_color_only_accepts_yellow_chef_tab(self):
        frame = np.zeros((1600, 2560, 3), dtype=np.uint8)
        frame[1200:, :500] = (60, 225, 250)  # unrelated yellow control
        self.assertFalse(cooking.chef_tab_selected(frame))
        frame[408:536, 340:420] = (60, 225, 250)
        self.assertTrue(cooking.chef_tab_selected(frame))

    def test_name_is_exact_but_allows_ocr_spaces(self):
        pattern = cooking.name_pattern("椒香紫薯包")
        self.assertTrue(pattern.fullmatch(" 椒 香紫薯包 "))
        self.assertFalse(pattern.fullmatch("椒香紫薯包子"))

    def test_already_selected_tab_is_not_clicked(self):
        task = self.task()
        task.frame = None
        task._read.return_value = [object()]
        with patch.object(cooking, "chef_tab_selected", Mock(return_value=True)):
            task._select_chef_tab()
        task.click.assert_not_called()

    def test_black_tab_clicked_once_and_verified(self):
        task = self.task()
        task.frame = None
        task._read.return_value = [object()]
        with patch.object(cooking, "chef_tab_selected", Mock(side_effect=[False, True])):
            task._select_chef_tab()
        task.click.assert_called_once_with(0.148, 0.295, after_sleep=1)

    def test_scrolls_to_dish_and_verifies_detail(self):
        task = self.task()
        card = object()
        task._read.side_effect = [[], [card], [object()], []]
        task._select_dish("椒香紫薯包")
        self.assertEqual(task.scroll_relative.call_count, 2)
        task.click.assert_called_once_with(card, after_sleep=1)

    def test_wrong_detail_stops_before_invitation(self):
        task = self.task()
        task._read.side_effect = [[object()], []]
        with self.assertRaisesRegex(RuntimeError, "未确认选中"):
            task._select_dish("椒香紫薯包")

    def test_delayed_skip_and_result(self):
        task = self.task()
        animation, skip, confirm = object(), object(), object()
        # iteration 1: animation skip; 2: skip not ready; 3: skip ready;
        # iteration 4: reward heading, matching dish, confirmation, stove.
        task._read.side_effect = [
            [],
            [],
            [animation],
            [],
            [],
            [],
            [],
            [],
            [skip],
            [],
            [object()],
            [object()],
            [object()],
            [confirm],
            [],
            [object()],
        ]
        task._finish_cooking("椒香紫薯包")
        self.assertEqual([call.args[0] for call in task.click.call_args_list], [animation, skip, confirm])

    def test_reward_appearing_during_skip_wait_cannot_bypass_dish_check(self):
        task = self.task()
        # First poll sees animation, then the dialog frame already shows a reward.
        task._read.side_effect = [[], [], [], [], [object()], []]
        task.ocr.return_value = [SimpleNamespace(name=t) for t in ("获得道具", "确认", "取消")]
        with self.assertRaisesRegex(RuntimeError, "菜名不符"):
            task._finish_cooking("椒香紫薯包")
        task.click.assert_not_called()

    def test_invitation_confirmation_requires_dialog_context(self):
        task = self.task()
        button = SimpleNamespace(name="确认")
        task.ocr.side_effect = [[button], [SimpleNamespace(name="取消"), button]]
        task._read.side_effect = [[], [], [], [], [], [], [], [object()], [object()]]
        task._confirm_cooking_result = Mock()
        task._finish_cooking("椒香紫薯包")
        task.click.assert_called_once_with(button, after_sleep=0.5)
        task._confirm_cooking_result.assert_called_once()

    def test_dialog_uses_configured_ocr_variants_for_buttons_and_reward_title(self):
        task = self.task()
        reward_button = SimpleNamespace(name="确 人", x=1)
        invite_button = SimpleNamespace(name="确 人", x=2)
        cancel = SimpleNamespace(name="取 肖")
        task.ocr.side_effect = [
            [SimpleNamespace(name="獲得道具"), cancel, reward_button],
            [cancel, invite_button],
        ]
        task._read.side_effect = [[], [], [], [], [], [], [], [object()], [object()]]
        task._confirm_cooking_result = Mock()
        fixes = ocr_text_fix_patch._build_char_confusion({"确人": "确认", "取肖": "取消", "獲得道具": "获得道具"})
        with patch.dict(ocr_text_fix_patch._CHAR_CONFUSION, fixes, clear=True):
            task._finish_cooking("椒香紫薯包")
        task.click.assert_called_once_with(invite_button, after_sleep=0.5)
        task._confirm_cooking_result.assert_called_once()

    def test_missed_reward_title_does_not_consume_stove_movement(self):
        task = self.task()
        events = []
        task.click.side_effect = lambda *args, **kwargs: events.append("confirm")
        task.send_key.side_effect = lambda *args, **kwargs: events.append("move")
        task._read.side_effect = [[], [], [object()], [object()], [], [], [], [object()]]
        task.is_free_layer.side_effect = [False, True]
        task._confirm_cooking_result()
        self.assertEqual(events, ["confirm", "move"])

    def test_missing_return_does_not_succeed(self):
        task = self.task()
        with (
            patch.object(time, "monotonic", side_effect=[0, 1, 31]),
            self.assertRaisesRegex(RuntimeError, "未确认返回灶台"),
        ):
            task._confirm_cooking_result()

    def test_ignored_confirmation_is_retried_at_fresh_position(self):
        task = self.task()
        first, second = object(), object()
        task._read.side_effect = [[object()], [first], [object()], [second], [], [object()]]
        task._confirm_cooking_result()
        self.assertEqual([call.args[0] for call in task.click.call_args_list], [first, second])

    def test_waits_for_confirmation_button_and_never_clicks_other_actions(self):
        task = self.task()
        confirm = object()
        task._read.side_effect = [[object()], [], [object()], [confirm], [], [], [], [object()]]
        task._confirm_cooking_result()
        task.click.assert_called_once_with(confirm, after_sleep=1)
        for call in task._read.call_args_list:
            if call.args[0].search("确认"):
                self.assertFalse(call.args[0].search("前往自主循环"))
                self.assertFalse(call.args[0].search("前往战役"))

    def test_approaches_stove_once_after_reward_closes(self):
        task = self.task()
        events = []
        task.is_free_layer.return_value = True
        task.click.side_effect = lambda *a, **kw: events.append("confirm")
        task.send_key.side_effect = lambda *a, **kw: events.append("move")
        # First confirm is ignored; after the second one, the label takes two
        # checks to reappear. Neither condition should cause extra movement.
        task._read.side_effect = [[object()], [object()], [object()], [object()], [], [], [], [object()]]
        task._confirm_cooking_result()
        self.assertEqual(events, ["confirm", "confirm", "move"])
        task.send_key.assert_called_once_with("w", down_time=0.1, after_sleep=0.5)

    def test_confirmation_bounds_cover_both_screenshot_layouts(self):
        task = self.task()
        task._read.side_effect = [[object()], [object()], [], [object()]]
        task._confirm_cooking_result()
        bounds = task._read.call_args_list[1].args[1]
        # Actual text rectangles in the original 2560x1600 capture and the
        # user's wider 2297x1183 screenshot, expressed as screen fractions.
        for left, top, right, bottom in ((0.675, 0.660, 0.706, 0.685), (0.706, 0.735, 0.738, 0.763)):
            self.assertLessEqual(bounds[0], left)
            self.assertLessEqual(bounds[1], top)
            self.assertGreaterEqual(bounds[2], right)
            self.assertGreaterEqual(bounds[3], bottom)

    def test_material_shortage_stops(self):
        task = self.task()
        task._read.return_value = [object()]
        with self.assertRaisesRegex(RuntimeError, "不足"):
            task._finish_cooking("椒香紫薯包")
        task.click.assert_not_called()

    def test_wait_timeout_is_bounded(self):
        task = self.task()
        with (
            patch.object(time, "monotonic", side_effect=[0, 181]),
            self.assertRaisesRegex(RuntimeError, "超时"),
        ):
            task._finish_cooking("椒香紫薯包")

    def test_only_completed_rounds_count(self):
        task = self.task()
        for name in ("_enter_cooking", "_select_chef_tab", "_select_dish", "_click_text", "_finish_cooking"):
            setattr(task, name, Mock())
        task.run()
        self.assertEqual(task._enter_cooking.call_count, 2)
        self.assertEqual(task._finish_cooking.call_count, 2)
        task.info_set.assert_any_call("已完成次数", "2/2")
        task._finish_cooking.side_effect = RuntimeError("failure")
        task.info_set.reset_mock()
        with self.assertRaises(RuntimeError):
            task.run()
        self.assertNotIn(("已完成次数", "1/2"), [call.args for call in task.info_set.call_args_list])

    def test_invalid_count_rejected_before_interaction(self):
        for value in (0, -1, 1.5, "", True):
            task = self.task()
            task.config["循环次数"] = value
            with self.assertRaises(ValueError):
                task.run()
            task._read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
