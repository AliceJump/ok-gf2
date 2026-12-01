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
                task.config = {"活动层喝水": drink, "活动层吃饭": meal, "活动层浇花": False, "指定菜品": "九转大肠"}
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
