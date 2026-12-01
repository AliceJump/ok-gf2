import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from src.tasks.daily.daily_activity_mixin import DailyActivityMixin


class SelectFoodTest(unittest.TestCase):
    def make_task(self, dish="九转大肠", found_page=0, locked=False, detail="九转大肠", label="九 转 大 肠"):
        task = Mock()
        task.config = {"指定菜品": dish}
        task.width, task.height = 2560, 1600
        task.box_of_screen.side_effect = lambda *args: args
        state = {"page": 0}

        def scroll(x, y, count):
            state["page"] = 0 if count > 0 else state["page"] + 1

        def ocr(*, match, box, **kwargs):
            if box[0] == 0.20:
                if state["page"] == found_page and match.search(label):
                    return [SimpleNamespace(x=710, y=475, width=160, height=30)]
                return []
            if box[0] == 0.58:
                return [detail] if match.search(detail) else []
            return ["可解锁"] if locked else []

        task.scroll_relative.side_effect = scroll
        task.wait_ocr.side_effect = ocr
        return task

    def test_blank_preserves_default_without_navigation(self):
        task = self.make_task(dish="  ")
        self.assertTrue(DailyActivityMixin.select_food(task))
        task.scroll_relative.assert_not_called()
        task.click.assert_not_called()

    def test_finds_spaced_name_after_scrolling_and_checks_detail(self):
        task = self.make_task(found_page=2)
        self.assertTrue(DailyActivityMixin.select_food(task))
        self.assertEqual(3, task.scroll_relative.call_count)
        task.click.assert_called_once()

    def test_partial_name_is_accepted(self):
        task = self.make_task(dish="大肠")
        self.assertTrue(DailyActivityMixin.select_food(task))
        task.click.assert_called_once()

    def test_icon_noise_in_card_and_detail_is_accepted(self):
        task = self.make_task(label="上★九 转 大 肠图", detail="※ 九转大肠 •")
        self.assertTrue(DailyActivityMixin.select_food(task))
        task.click.assert_called_once()

    def test_unrelated_name_is_not_selected(self):
        task = self.make_task(dish="芝士烤土豆")
        self.assertFalse(DailyActivityMixin.select_food(task))
        task.click.assert_not_called()
        self.assertEqual(12, task.scroll_relative.call_count)

    def test_locked_dish_is_not_clicked(self):
        task = self.make_task(locked=True)
        self.assertFalse(DailyActivityMixin.select_food(task))
        task.click.assert_not_called()

    def test_unchanged_detail_is_failure(self):
        task = self.make_task(detail="糖醋狮子头")
        self.assertFalse(DailyActivityMixin.select_food(task))

    def test_failed_selection_blocks_next_step_and_invitation(self):
        task = Mock()
        task.wait_ocr.return_value = True
        selector = Mock(return_value=False)
        result = DailyActivityMixin.do_food_flow(
            task,
            enter_func=Mock(),
            entry_match="美味烹调",
            main_btn="下一步",
            second_btn="确认邀请",
            skip_end_match=[],
            select_dish=selector,
        )
        self.assertEqual("dish", result)
        selector.assert_called_once()
        task.wait_click_ocr.assert_not_called()

    def test_switches_only_run_selected_steps_and_keep_panel_rewards(self):
        for drink, meal in ((False, False), (True, False), (False, True), (True, True)):
            with self.subTest(drink=drink, meal=meal):
                task = Mock()
                task.config = {
                    "跳过活动层喝水": not drink,
                    "跳过活动层吃饭": not meal,
                    "活动层浇花": False,
                    "指定菜品": "九转大肠",
                }
                task.do_food_flow.return_value = True
                self.assertIs(DailyActivityMixin.free_time_layer(task), True)
                calls = task.do_food_flow.call_args_list
                self.assertEqual(
                    [label for enabled, label in ((drink, "制作"), (meal, "下一步")) if enabled],
                    [call.kwargs["main_btn"] for call in calls],
                )
                if meal:
                    self.assertIs(calls[-1].kwargs["select_dish"], task.select_food)
                task._claim_activity_panel_rewards.assert_called_once()

    def test_default_and_existing_timing_config_keep_both_actions(self):
        from src.tasks.DailyTask import DailyTask

        task = Mock()
        task.default_config = {}
        task.config_description = {}
        DailyTask._init_default_config(task)
        self.assertIs(task.default_config["跳过活动层喝水"], False)
        self.assertIs(task.default_config["跳过活动层吃饭"], False)
        self.assertEqual("", task.default_config["指定菜品"])
        for config in (task.default_config, {"喝水": "1.2-1-0.8", "吃饭": "1.5", "活动层浇花": False}):
            task.config = config
            task.do_food_flow.reset_mock()
            task.do_food_flow.return_value = True
            self.assertIs(DailyActivityMixin.free_time_layer(task), True)
            drink, meal = task.do_food_flow.call_args_list
            self.assertEqual(["制作", "下一步"], [c.kwargs["main_btn"] for c in (drink, meal)])
            self.assertIsNone(meal.kwargs["select_dish"])

    def test_selector_preserves_entry_retry_after_dropped_alt_click(self):
        task = Mock()
        # 入口 -> 未出现下一步 -> 仍在入口 -> 第二次进入后才出现下一步。
        task.wait_ocr.side_effect = [True, False, True, True, True]
        selector = Mock(return_value=False)
        result = DailyActivityMixin.do_food_flow(
            task,
            enter_func=Mock(),
            entry_match="美味烹调",
            main_btn="下一步",
            second_btn="确认邀请",
            skip_end_match=[],
            need_again_test=True,
            select_dish=selector,
        )
        self.assertEqual("dish", result)
        self.assertEqual(2, task.click_with_key.call_count)
        selector.assert_called_once()
        task.wait_click_ocr.assert_not_called()
