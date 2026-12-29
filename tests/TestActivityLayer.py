"""Activity-layer state checks with synthetic OCR; no window or game input."""

import re
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ok import Box
from ok.task.exceptions import TaskDisabledException

from src.tasks.DailyTask import DailyTask
from src.tasks.FoodStatusMixin import FoodStatusMixin


def screen(*labels, world=False):
    return {"labels": labels, "world": world}


class FoodFrames:
    """A click/key advances the UI; a new screenshot alone does not."""

    _food_find = FoodStatusMixin._food_find
    _food_dialogue_skip = FoodStatusMixin._food_dialogue_skip
    _food_meal_choices = FoodStatusMixin._food_meal_choices
    _food_finish_result = FoodStatusMixin._food_finish_result
    width, height = 1918, 1053

    def __init__(self, screens, *, adb=False, status='available'):
        self.screens = screens
        self.index = 0
        self.adb = adb
        self.actions = []
        self.clock = 0.
        self.refreshes = 0
        self.box = SimpleNamespace(top="top", bottom="bottom", bottom_right="bottom_right", right="right")
        self.config = {"喝水": "1.087-1.4-0.5", "吃饭": "1.0"}
        self.enter = Mock()
        self.sleep = Mock(side_effect=lambda seconds: setattr(self, 'clock', self.clock + seconds))
        self.press_keys_sequence = Mock()
        self.info_set = Mock()
        self.log_error = Mock()
        self.screenshot = Mock()
        self.ensure_main = Mock()
        self.return_to_activity_world = Mock(return_value=True)
        self.food_daily_status = Mock(side_effect=[status, 'done'])

    def ocr(self):
        boxes = []
        positions = {'用餐效果': (.5, .23), '饮品加成': (.5, .23),
                     '前往战役': (.51, .689), '确认': (.687, .689),
                     '取消': (.3, .7), '跳过': (.9, .08),
                     '经典饮品': (.06, .105), '制作': (.88, .932)}
        for name in self.current['labels']:
            x, y = positions.get(name, (.4, .4))
            boxes.append(Box(round(x * self.width) - 30, round(y * self.height) - 10, 60, 20, name=name))
        return boxes

    @property
    def current(self):
        return self.screens[min(self.index, len(self.screens) - 1)]

    def next_frame(self):
        self.refreshes += 1

    def _food_is_world(self, boxes):
        return self.current['world']

    def wait_ocr(self, match, *, box=None, **_):
        patterns = match if isinstance(match, list) else [match]
        result = []
        for label in self.current["labels"]:
            # The real SDK filters the OCR ROI before matching. The free-meal
            # description is at the bottom, and cannot supply the top title.
            is_description = any(word in label for word in ('免费', '效果', '叠加'))
            if box == 'top' and is_description:
                continue
            if any((pattern.search(label) if hasattr(pattern, "search") else pattern in label)
                   for pattern in patterns):
                result.append(Box(100, 100, 100, 25, name=label))
        return result

    def wait_click_ocr(self, match, **kwargs):
        found = self.wait_ocr(match, **kwargs)
        if found:
            self.click(found[0])
        return found

    def click(self, box, **_):
        self.actions.append(("click", box.name))
        self.index += 1

    def send_key(self, key, **_):
        self.actions.append(("key", key))
        self.index += 1

    def click_with_key(self, key, boxes):
        self.actions.append(("modified_click", key, boxes[0].name))
        self.index += 1

    def back(self, **_):
        self.actions.append(("back",))
        self.index += 1

    def is_free_layer(self, **_):
        return self.current["world"]

    def is_adb(self):
        return self.adb

    def skip_dialogs(self, end_match, **kwargs):
        self.actions.append(("skip_dialogs", kwargs.get("has_dialog")))
        return self.wait_ocr(end_match)

    def run(self, *, meal=False):
        with patch('src.tasks.FoodStatusMixin.time.monotonic', side_effect=lambda: self.clock):
            return DailyTask.do_food_flow(
                self, enter_func=self.enter,
                entry_match=re.compile("美味烹调" if meal else "茶歇一刻"),
                main_btn="下一步" if meal else "制作",
                second_btn="确认邀请" if meal else "确认",
                skip_end_match=["前往战役" if meal else "饮品加成"],
                need_extra_confirm=meal, need_again_test=meal,
            )


def tea_screens(*ending):
    return [screen("茶歇一刻 0/1", world=True), screen("经典饮品", "制作"),
            screen("确认"), screen("饮品加成", "确认"), *ending]


MEAL_FREE_NOTE = "常规菜品每日首次免费，与自研菜品效果不叠加"


def meal_screens(*ending):
    return [screen("美味烹调", world=True), screen("常规菜品", MEAL_FREE_NOTE, "下一步"),
            screen("02邀请人形", "确认邀请"), screen("跳过"), screen("跳过"),
            screen("用餐效果", "前往战役", "确认"), *ending]


class TestFoodFlow(unittest.TestCase):
    def test_tea_counter_authorizes_f_and_verified_result_closes(self):
        flow = FoodFrames(tea_screens(screen("点击空白处关闭"), screen(world=True)))
        self.assertIs(flow.run(), True)
        flow.enter.assert_called_once_with(after_sleep=1)
        self.assertEqual(flow.actions, [("key", "f"), ("click", "制作"), ("click", "确认"),
                                       ("click", "确认"), ("click", "点击空白处关闭")])

    def test_blue_hud_skips_before_any_navigation(self):
        for meal in (False, True):
            with self.subTest(meal=meal):
                flow = FoodFrames([screen(world=True)], status='done')
                self.assertIs(flow.run(meal=meal), True)
                flow.enter.assert_not_called()
                self.assertEqual(flow.actions, [])

    def test_preflight_failure_blocks_navigation(self):
        flow = FoodFrames([screen(world=True)], status='failed')
        self.assertIs(flow.run(), False)
        flow.enter.assert_not_called()

    def test_meal_unknown_does_not_use_permanent_free_note_as_permission(self):
        flow = FoodFrames(meal_screens(screen(world=True)), status='unknown')
        flow.food_daily_status.side_effect = ['unknown', 'unknown']
        self.assertIs(flow.run(meal=True), False)
        flow.enter.assert_called_once_with(after_sleep=1)
        self.assertEqual(flow.actions, [])

    def test_tea_unknown_hud_can_use_real_zero_counter(self):
        flow = FoodFrames(tea_screens(screen(world=True)), status='unknown')
        self.assertIs(flow.run(), True)

    def test_tea_missing_or_ambiguous_counter_never_opens_menu(self):
        for prompts in (('茶歇一刻',), ('茶歇一刻 0/0',), ('茶歇一刻 0/2',),
                        ('茶歇一刻 0/1', '茶歇一刻 1/1')):
            with self.subTest(prompts=prompts):
                flow = FoodFrames([screen(*prompts, world=True)], status='unknown')
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.actions, [])

    def test_full_tea_counter_requires_blue_hud_without_interaction(self):
        flow = FoodFrames([screen('茶歇一刻 1 / 1', world=True)], status='unknown')
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.actions, [])
        self.assertEqual(flow.food_daily_status.call_count, 2)
        flow.return_to_activity_world.assert_not_called()

    def test_full_tea_counter_without_blue_hud_is_not_complete(self):
        for observed in ('available', 'unknown', 'failed'):
            with self.subTest(observed=observed):
                flow = FoodFrames([screen('茶歇一刻 1/1', world=True)])
                flow.food_daily_status.side_effect = ['available', observed]
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.actions, [])
                self.assertEqual(flow.food_daily_status.call_count, 2)

    def test_full_tea_counter_hud_cancellation_propagates_without_interaction(self):
        flow = FoodFrames([screen('茶歇一刻 1/1', world=True)])
        cancelled = TaskDisabledException()
        flow.food_daily_status.side_effect = ['available', cancelled]
        with self.assertRaises(TaskDisabledException) as raised:
            flow.run()
        self.assertIs(raised.exception, cancelled)
        self.assertEqual(flow.actions, [])

    def test_explicit_already_drunk_menu_does_not_make_another_drink(self):
        flow = FoodFrames([screen('茶歇一刻 0/1', world=True), screen('今日已饮用', '制作')])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.actions, [('key', 'f')])
        flow.return_to_activity_world.assert_called_once_with()
        self.assertEqual(flow.food_daily_status.call_count, 2)

    def test_already_drunk_text_without_blue_hud_is_not_complete(self):
        for after_result in (False, True):
            for observed in ('available', 'unknown', 'failed'):
                with self.subTest(after_result=after_result, observed=observed):
                    screens = (tea_screens(screen('今日已饮用')) if after_result else
                               [screen('茶歇一刻 0/1', world=True), screen('今日已饮用', '制作')])
                    flow = FoodFrames(screens)
                    flow.food_daily_status.side_effect = ['available', observed]
                    self.assertIs(flow.run(), False)
                    flow.return_to_activity_world.assert_called_once_with()
                    self.assertEqual(flow.food_daily_status.call_count, 2)
                    self.assertEqual(flow.actions.count(('key', 'f')), 1)
                    self.assertEqual(flow.actions.count(('click', '制作')), int(after_result))

    def test_already_drunk_text_requires_closed_menu_before_reading_hud(self):
        for after_result in (False, True):
            with self.subTest(after_result=after_result):
                screens = (tea_screens(screen('今日已饮用')) if after_result else
                           [screen('茶歇一刻 0/1', world=True), screen('今日已饮用', '制作')])
                flow = FoodFrames(screens)
                flow.return_to_activity_world.return_value = False
                self.assertIs(flow.run(), False)
                flow.return_to_activity_world.assert_called_once_with()
                flow.food_daily_status.assert_called_once_with(is_drink=True)

    def test_already_drunk_menu_recovery_and_hud_cancellation_propagate(self):
        for after_result in (False, True):
            for cancelled_at in ('recovery', 'hud'):
                with self.subTest(after_result=after_result, cancelled_at=cancelled_at):
                    screens = (tea_screens(screen('今日已饮用')) if after_result else
                               [screen('茶歇一刻 0/1', world=True), screen('今日已饮用', '制作')])
                    flow = FoodFrames(screens)
                    cancelled = TaskDisabledException()
                    if cancelled_at == 'recovery':
                        flow.return_to_activity_world.side_effect = cancelled
                    else:
                        flow.food_daily_status.side_effect = ['available', cancelled]
                    with self.assertRaises(TaskDisabledException) as raised:
                        flow.run()
                    self.assertIs(raised.exception, cancelled)
                    self.assertEqual(flow.actions.count(('key', 'f')), 1)
                    self.assertEqual(flow.actions.count(('click', '制作')), int(after_result))

    def test_meal_has_no_counter_or_extra_confirmation_and_uses_two_skips(self):
        flow = FoodFrames(meal_screens(screen(world=True)))
        self.assertIs(flow.run(meal=True), True)
        self.assertEqual(flow.actions, [('key', 'f'), ('click', '下一步'), ('click', '确认邀请'),
                                       ('click', '跳过'), ('click', '跳过'), ('click', '确认')])
        self.assertEqual(flow.food_daily_status.call_count, 2)

    def test_meal_requires_current_regular_menu_and_full_free_description(self):
        for menu in (screen('自研菜品', MEAL_FREE_NOTE, '下一步'),
                     screen('常规菜品', '每日首次免费', '下一步'),
                     screen('常规菜品', '购买', '下一步'), screen('今日已用餐')):
            with self.subTest(menu=menu['labels']):
                flow = FoodFrames([screen('美味烹调', world=True), menu])
                self.assertIs(flow.run(meal=True), False)
                self.assertEqual(flow.actions, [('key', 'f')])

    def test_missing_world_prompt_sends_no_interaction_key(self):
        flow = FoodFrames([screen('其他页面')])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.actions, [])

    def test_second_button_missing_cannot_report_success(self):
        flow = FoodFrames([screen('茶歇一刻 0/1', world=True), screen('经典饮品', '制作'), screen('未知')])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.actions, [('key', 'f'), ('click', '制作')])

    def test_confirm_invite_on_unknown_page_is_never_clicked(self):
        flow = FoodFrames([screen('美味烹调', world=True),
                           screen('常规菜品', MEAL_FREE_NOTE, '下一步'),
                           screen('其他页面', '确认邀请')])
        self.assertIs(flow.run(meal=True), False)
        self.assertEqual(flow.actions, [('key', 'f'), ('click', '下一步')])

    def test_payment_popup_after_invite_is_not_confirmed(self):
        for popup in (screen('需支付100', '确认', '取消'),
                      screen('今日不再提示', '确认'), screen('未知', '确认')):
            with self.subTest(popup=popup['labels']):
                flow = FoodFrames([*meal_screens()[:3], popup])
                self.assertIs(flow.run(meal=True), False)
                self.assertNotIn(('click', '确认'), flow.actions)

    def test_payment_prompt_before_tea_confirmation_is_not_clicked(self):
        flow = FoodFrames([screen('茶歇一刻 0/1', world=True), screen('经典饮品', '制作'),
                           screen('需要消耗100坍塌晶条', '确认', '取消')])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.actions, [('key', 'f'), ('click', '制作')])

    def test_payment_prompt_over_meal_menu_does_not_click_next_step(self):
        flow = FoodFrames([screen('美味烹调', world=True),
                           screen('常规菜品', MEAL_FREE_NOTE, '下一步', '需支付100')])
        self.assertIs(flow.run(meal=True), False)
        self.assertEqual(flow.actions, [('key', 'f')])

    def test_result_requires_heading_stage_and_confirm(self):
        for result in (screen('前往战役', '确认'), screen('用餐效果', '确认'),
                       screen('用餐效果', '前往战役')):
            with self.subTest(result=result['labels']):
                flow = FoodFrames([*meal_screens()[:3], result])
                self.assertIs(flow.run(meal=True), False)
                self.assertNotIn(('click', '确认'), flow.actions)

    def test_result_with_payment_controls_cannot_be_confirmed(self):
        flow = FoodFrames([*meal_screens()[:3], screen('用餐效果', '前往战役', '确认', '取消')])
        self.assertIs(flow.run(meal=True), False)
        self.assertNotIn(('click', '确认'), flow.actions)

    def test_animation_skip_has_bounded_retries(self):
        flow = FoodFrames([*meal_screens()[:3], screen('跳过')])
        self.assertIs(flow.run(meal=True), False)
        self.assertEqual(flow.actions.count(('click', '跳过')), 8)
        self.assertGreaterEqual(flow.clock, 120)

    def test_result_confirm_followed_by_unknown_screen_is_not_success(self):
        flow = FoodFrames(tea_screens(screen('未知')))
        self.assertIs(flow.run(), False)

    def test_post_result_requires_blue_hud(self):
        for meal in (False, True):
            for observed in ('available', 'unknown', 'failed'):
                with self.subTest(meal=meal, observed=observed):
                    screens = meal_screens if meal else tea_screens
                    flow = FoodFrames(screens(screen(world=True)))
                    flow.food_daily_status.side_effect = ['available', observed]
                    self.assertIs(flow.run(meal=meal), False)

    def test_repeated_reward_popups_have_a_hard_limit(self):
        flow = FoodFrames(tea_screens(screen('点击空白处关闭')))
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.actions.count(('click', '点击空白处关闭')), 3)

    def test_retry_requires_recovery_to_known_activity_layer(self):
        flow = FoodFrames([screen('美味烹调', world=True),
                           screen('常规菜品', MEAL_FREE_NOTE), screen('仍在未知菜单')])
        self.assertIs(flow.run(meal=True), False)
        self.assertEqual(flow.actions.count(('key', 'f')), 1)
        self.assertEqual(flow.actions.count(('back',)), 1)

    def test_recovered_retry_does_not_repeat_calibrated_walk(self):
        flow = FoodFrames([screen('美味烹调', world=True),
                           screen('常规菜品', MEAL_FREE_NOTE), *meal_screens(screen(world=True))])
        self.assertIs(flow.run(meal=True), True)
        flow.enter.assert_called_once()
        self.assertEqual(flow.actions.count(('key', 'f')), 2)

    def test_legacy_adb_entry_still_uses_existing_modified_click(self):
        flow = FoodFrames([screen('茶歇一刻', world=True), screen('今日已饮用')], adb=True)
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.actions, [('modified_click', 'alt', '茶歇一刻')])
        flow.food_daily_status.assert_not_called()

    def test_cancellation_propagates_unchanged(self):
        flow = FoodFrames(tea_screens(screen(world=True)))
        cancelled = TaskDisabledException()
        flow.food_daily_status.side_effect = cancelled
        with self.assertRaises(TaskDisabledException) as raised:
            flow.run()
        self.assertIs(raised.exception, cancelled)
        flow.enter.assert_not_called()

    def test_existing_movement_configuration_and_sequence_are_preserved(self):
        flow = FoodFrames([screen(world=True)])
        DailyTask.go_drink(flow, after_sleep=1)
        flow.press_keys_sequence.assert_called_once_with(['a', 'w', 'd'], [1.087, 1.4, 0.5],
                                                         sleep_between=0.5)
        flow.press_keys_sequence.reset_mock()
        DailyTask.go_eat(flow, after_sleep=1)
        flow.press_keys_sequence.assert_called_once_with(['s', 'd'], [1.0, 0], sleep_between=1)


class LayerFrames(FoodFrames):
    def __init__(self, *, foods=(True, True), cultivation=True, reward=True, entry_known=True):
        super().__init__([screen(world=True)])
        self.do_food_flow = Mock(side_effect=foods)
        self.daily_cultivation = Mock(return_value=cultivation)
        self.collect_activity_leisure_rewards = Mock(return_value=reward)
        self.return_to_activity_world = Mock(return_value=True)
        self.go_drink = Mock()
        self.go_eat = Mock()
        self.is_free_layer = Mock(return_value=entry_known)

    def wait_click_ocr(self, match, **kwargs):
        if match == '活动层':
            self.actions.append(('enter_activity',))
            return True
        return super().wait_click_ocr(match, **kwargs)

    def run_layer(self):
        return DailyTask.free_time_layer(self)


class TestActivityLayerResults(unittest.TestCase):
    def test_all_four_steps_run_in_one_activity_visit(self):
        flow = LayerFrames()
        self.assertIs(flow.run_layer(), True)
        self.assertEqual(flow.actions, [('enter_activity',)])
        self.assertEqual(flow.ensure_main.call_count, 1)
        flow.daily_cultivation.assert_called_once()
        flow.collect_activity_leisure_rewards.assert_called_once()
        flow.screenshot.assert_not_called()
        self.assertEqual([call.kwargs['main_btn'] for call in flow.do_food_flow.call_args_list],
                         ['制作', '下一步'])

    def test_food_failure_is_retained_but_world_recovery_keeps_later_steps(self):
        for foods in ((False, True), (True, False), (None, True)):
            with self.subTest(foods=foods):
                flow = LayerFrames(foods=foods)
                self.assertIs(flow.run_layer(), False)
                flow.screenshot.assert_called_once()
                self.assertEqual(flow.ensure_main.call_count, 1)
                flow.daily_cultivation.assert_called_once()
                flow.collect_activity_leisure_rewards.assert_called_once()

    def test_unknown_panel_recovers_home_then_reenters_once(self):
        flow = LayerFrames()
        flow.return_to_activity_world.side_effect = [True, False, True, True, True]
        self.assertIs(flow.run_layer(), True)
        self.assertEqual(flow.actions.count(('enter_activity',)), 2)
        self.assertEqual(flow.ensure_main.call_count, 2)

    def test_unstable_initial_world_does_not_start_food(self):
        flow = LayerFrames()
        flow.return_to_activity_world.return_value = False
        self.assertIs(flow.run_layer(), False)
        flow.do_food_flow.assert_not_called()
        flow.daily_cultivation.assert_not_called()
        flow.collect_activity_leisure_rewards.assert_not_called()

    def test_watering_failure_preserves_final_reward_step(self):
        flow = LayerFrames(cultivation=False)
        self.assertIs(flow.run_layer(), False)
        flow.screenshot.assert_called_once()
        flow.collect_activity_leisure_rewards.assert_called_once()

    def test_final_reward_needs_explicit_confirmed_result(self):
        for result in (False, None):
            with self.subTest(result=result):
                flow = LayerFrames(reward=result)
                self.assertIs(flow.run_layer(), False)
                flow.screenshot.assert_called_once()

    def test_food_and_cultivation_run_before_final_reward(self):
        flow = LayerFrames()
        flow.do_food_flow.side_effect = lambda **kwargs: flow.actions.append(('food', kwargs['main_btn'])) or True
        flow.daily_cultivation.side_effect = lambda: flow.actions.append(('cultivation',)) or True
        flow.collect_activity_leisure_rewards.side_effect = lambda: flow.actions.append(('reward',)) or True
        self.assertIs(flow.run_layer(), True)
        self.assertEqual(flow.actions, [('enter_activity',), ('food', '制作'), ('food', '下一步'),
                                        ('cultivation',), ('reward',)])

    def test_cultivation_cancellation_stops_final_reward(self):
        flow = LayerFrames()
        cancelled = TaskDisabledException()
        flow.daily_cultivation.side_effect = cancelled
        with self.assertRaises(TaskDisabledException) as raised:
            flow.run_layer()
        self.assertIs(raised.exception, cancelled)
        flow.collect_activity_leisure_rewards.assert_not_called()

    def test_home_recovery_error_propagates_and_stops_later_actions(self):
        flow = LayerFrames()
        flow.return_to_activity_world.side_effect = [True, False]
        error = RuntimeError('Cannot recover home')
        flow.ensure_main.side_effect = error
        with self.assertRaises(RuntimeError) as raised:
            flow.run_layer()
        self.assertIs(raised.exception, error)
        flow.do_food_flow.assert_called_once()
        flow.collect_activity_leisure_rewards.assert_not_called()


if __name__ == '__main__':
    unittest.main()
