"""Recorded food-result controls through real tasks with simulated game I/O."""

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import cv2
import numpy as np
from ok import Box
from ok.task.exceptions import FinishedException, TaskDisabledException

from src.tasks.DailyTask import DailyTask
from src.tasks.FoodResultRecognition import food_result_control
from src.tasks.daily.ActivityAreaTask import ActivityAreaTask


FIXTURE = Path(__file__).parent / 'fixtures/food_result/tea_buff.ocr.json'
WIDTH, HEIGHT = 3838, 2133
TASK_CLASSES = (DailyTask, ActivityAreaTask)


def recorded_tea(width=WIDTH, height=HEIGHT):
    data = json.loads(FIXTURE.read_text(encoding='utf-8'))
    boxes = []
    for record in data['records']:
        x, y, w, h = record['rect']
        boxes.append(Box(round(x * width / data['width']),
                         round(y * height / data['height']),
                         round(w * width / data['width']),
                         round(h * height / data['height']), name=record['text']))
    return boxes


def label(name, x=.5, y=.4):
    return Box(round(x * WIDTH) - 30, round(y * HEIGHT) - 10, 60, 20, name=name)


def meal_result():
    return [label('用餐效果', .45, .34), label('前往战役', .51, .68),
            label('确认', .689, .679)]


def world():
    return [label('Esc', .028, .089), label('F1', .634, .093),
            label('F2', .705, .092), label('F3', .756, .092)]


def home():
    return [label('整备室', .83, .25), label('活动层', .83, .35)]


class ResultIO:
    """An accepted click changes the page only when a new frame is captured."""

    def __init__(self, task_class, *, boxes=None, accept_after=1, destination=None):
        self.boxes = recorded_tea() if boxes is None else boxes
        self.destination = world() if destination is None else destination
        self.accept_after = accept_after
        self.pending = False
        self.confirm_count = 0
        self.frame_number = 0
        self.events = []
        executor = SimpleNamespace(
            scene=None, debug=False, method=SimpleNamespace(width=WIDTH, height=HEIGHT),
            frame=None, device_manager=SimpleNamespace(supported_ratio=None))
        self.task = task_class(executor, None)
        self.task.next_frame = Mock(side_effect=self.capture)
        self.task.ocr = Mock(side_effect=self.read)
        self.task.click = Mock(side_effect=self.click)
        self.task.back = Mock(side_effect=lambda **kw: self.events.append(('back',)))
        self.task.send_key = Mock(side_effect=lambda key, **kw: self.events.append(('key', key)))
        self.task.sleep = Mock()
        self.task.find_one = Mock(return_value=None)
        self.task.is_adb = Mock(return_value=False)
        for name in ('screenshot', 'log_info', 'log_error'):
            setattr(self.task, name, Mock())

    def capture(self):
        self.frame_number += 1
        if self.pending:
            self.boxes = self.destination
            self.pending = False
        self.events.append(('frame', self.frame_number))

    def read(self):
        self.events.append(('ocr', self.frame_number, tuple(box.name for box in self.boxes)))
        return self.boxes

    def click(self, box, y=None, **kwargs):
        if not isinstance(box, Box):
            self.events.append(('point_click', box, y, self.frame_number))
            return
        self.events.append(('click', box.name, self.frame_number))
        if box.name == '确认':
            self.confirm_count += 1
            if self.accept_after is not None and self.confirm_count >= self.accept_after:
                self.pending = True

    def assert_only_confirmation(self, case, count):
        case.assertEqual([call.args[0].name for call in self.task.click.call_args_list],
                         ['确认'] * count)
        self.task.back.assert_not_called()
        self.task.send_key.assert_not_called()


class TestFoodResultRecognition(unittest.TestCase):
    def test_fixed_result_titles_and_controls_accept_decoration_and_merged_text(self):
        for boxes, expected in ((recorded_tea(), 'tea'), (meal_result(), 'meal')):
            with self.subTest(kind=expected):
                for box in boxes:
                    if box.name in ('饮品加成', '用餐效果', '前往战役', '确认'):
                        box.name = "【 " + box.name + " 】'"
                kind, target = food_result_control(boxes, WIDTH, HEIGHT)
                self.assertEqual(kind, expected)
                self.assertEqual(target.name, "【 确认 】'")

    def test_confirm_purchase_or_cost_is_not_a_food_result_close(self):
        for text in ('确认购买', '【确认支付】', '确认消耗10', '本次消耗10', '确定充值'):
            with self.subTest(text=text):
                boxes = [box for box in recorded_tea() if box.name != '确认']
                boxes += [label(text, .69, .68)]
                self.assertEqual(food_result_control(boxes, WIDTH, HEIGHT), ('tea', None))

    def test_recorded_three_button_tea_only_selects_right_confirmation_at_supported_sizes(self):
        for width, height in ((1280, 720), (1920, 1080), (2560, 1440), (WIDTH, HEIGHT)):
            with self.subTest(size=(width, height)):
                boxes = recorded_tea(width, height)
                kind, target = food_result_control(boxes, width, height, is_drink=True)
                self.assertEqual(kind, 'tea')
                self.assertIs(target, next(box for box in boxes if box.name == '确认'))
                self.assertTrue(any('每消耗10' in box.name for box in boxes))
                self.assertTrue(any(box.name == '前往自主循环' for box in boxes))
                self.assertTrue(any(box.name == '前往战役' for box in boxes))

    def test_legacy_two_button_tea_and_meal_select_confirmation(self):
        tea = [box for box in recorded_tea() if box.name != '前往自主循环']
        for boxes, expected in ((tea, 'tea'), (meal_result(), 'meal')):
            with self.subTest(kind=expected):
                kind, target = food_result_control(boxes, WIDTH, HEIGHT)
                self.assertEqual(kind, expected)
                self.assertEqual(target.name, '确认')

    def test_meal_without_campaign_control_is_recognized_but_not_actionable(self):
        boxes = [box for box in meal_result() if box.name != '前往战役']
        self.assertEqual(food_result_control(boxes, WIDTH, HEIGHT), ('meal', None))

    def test_missing_duplicate_or_misplaced_confirmation_never_selects_navigation(self):
        without = [box for box in recorded_tea() if box.name != '确认']
        cases = (without, recorded_tea() + [label('确认', .72, .68)],
                 without + [label('确认', .31, .68)],
                 without + [label('确认', .69, .85)])
        for boxes in cases:
            with self.subTest(controls=[(box.name, box.x, box.y) for box in boxes if box.name == '确认']):
                self.assertEqual(food_result_control(boxes, WIDTH, HEIGHT), ('tea', None))

    def test_duplicate_titles_and_wrong_result_kind_are_not_actionable(self):
        for extra in ('饮品加成', '用餐效果'):
            with self.subTest(extra=extra):
                self.assertEqual(food_result_control(
                    recorded_tea() + [label(extra, .45, .34)], WIDTH, HEIGHT), ('tea', None))
        self.assertEqual(food_result_control(recorded_tea(), WIDTH, HEIGHT, is_drink=False),
                         ('tea', None))

    def test_payment_cancel_notice_and_exit_overlay_veto_background_result(self):
        for text in ('购买', '支付100', '需要消耗10', '是否花费100', '取消', '今日不再提示',
                     '系统公告', '维护通知', '更新说明', '版本更新内容', '是否退出游戏？', '确定'):
            with self.subTest(text=text):
                self.assertEqual(food_result_control(
                    recorded_tea() + [label(text)], WIDTH, HEIGHT), ('tea', None))

    def test_archive_and_food_selection_are_not_result_modals(self):
        for text in ('菜品档案', '常规菜品', '经典饮品'):
            with self.subTest(text=text):
                self.assertEqual(food_result_control(
                    recorded_tea() + [label(text)], WIDTH, HEIGHT), (None, None))
        self.assertEqual(food_result_control([label('确认', .689, .679)], WIDTH, HEIGHT),
                         (None, None))


class TestFoodResultFinishing(unittest.TestCase):
    def test_ignored_first_click_retries_confirmation_then_checks_two_fresh_world_frames(self):
        for task_class in TASK_CLASSES:
            for drink in (True, False):
                with self.subTest(task=task_class.__name__, drink=drink):
                    flow = ResultIO(task_class, boxes=recorded_tea() if drink else meal_result(),
                                    accept_after=2)
                    self.assertIs(flow.task._food_finish_result(is_drink=drink), True)
                    flow.assert_only_confirmation(self, 2)
                    clicks = [event for event in flow.events if event[0] == 'click']
                    self.assertLess(clicks[0][2], clicks[1][2])
                    observations = [event for event in flow.events
                                    if event[0] == 'ocr' and 'Esc' in event[2]]
                    self.assertGreaterEqual(len(observations), 2)
                    self.assertGreater(observations[0][1], clicks[-1][2])
                    self.assertGreater(observations[1][1], observations[0][1])
                    self.assertTrue(all(call.kwargs['after_sleep'] >= 1
                                        for call in flow.task.click.call_args_list))

    def test_four_ignored_confirmations_fail_without_escaping_or_selecting_other_buttons(self):
        for task_class in TASK_CLASSES:
            with self.subTest(task=task_class.__name__):
                flow = ResultIO(task_class, accept_after=None)
                self.assertIs(flow.task._food_finish_result(is_drink=True), False)
                flow.assert_only_confirmation(self, 4)
                self.assertGreater(flow.task.next_frame.call_count, 4)

    def test_confirmation_followed_by_unknown_page_is_not_success(self):
        flow = ResultIO(DailyTask, destination=[label('未知页面')])
        self.assertIs(flow.task._food_finish_result(is_drink=True), False)
        flow.assert_only_confirmation(self, 1)

    def test_result_reappearance_resets_the_consecutive_closed_frame_check(self):
        flow = ResultIO(DailyTask, accept_after=None)
        screens = iter([recorded_tea(), world(), recorded_tea(), world(), world()])

        def next_screen():
            flow.boxes = next(screens)
            flow.capture()

        flow.task.next_frame.side_effect = next_screen
        self.assertIs(flow.task._food_finish_result(is_drink=True), True)
        flow.assert_only_confirmation(self, 2)
        self.assertEqual(flow.task.next_frame.call_count, 5)

    def test_notice_or_exit_after_confirmation_cannot_prove_the_result_closed(self):
        for task_class in TASK_CLASSES:
            for title in ('系统公告', '维护通知', '更新说明', '版本更新内容',
                          '是否退出游戏？', '结束游戏', '返回登录', '返回标题'):
                for background in ('点击空白处关闭', '今日已饮用'):
                    with self.subTest(task=task_class.__name__, title=title, background=background):
                        flow = ResultIO(task_class, destination=[label(title), label(background, .5, .9)])
                        self.assertIs(flow.task._food_finish_result(is_drink=True), False)
                        flow.assert_only_confirmation(self, 1)
                        blocked_frames = [event for event in flow.events
                                          if event[0] == 'ocr' and title in event[2]]
                        self.assertGreaterEqual(len(blocked_frames), 2)

    def test_notice_hiding_the_result_never_authorizes_background_skip(self):
        for task_class in TASK_CLASSES:
            for title in ('系统公告', '版本更新内容', '是否退出游戏？'):
                with self.subTest(task=task_class.__name__, title=title):
                    flow = ResultIO(task_class, destination=[label(title), label('跳过', .9, .08)])
                    self.assertIs(flow.task._food_finish_result(is_drink=True), False)
                    flow.assert_only_confirmation(self, 1)

    def test_notice_disappearance_requires_two_new_consecutive_closed_frames(self):
        for task_class in TASK_CLASSES:
            for title in ('系统公告', '版本更新内容'):
                with self.subTest(task=task_class.__name__, title=title):
                    flow = ResultIO(task_class, accept_after=None)
                    overlay = [label(title), label('点击空白处关闭', .5, .9)]
                    screens = iter([recorded_tea(), world(), overlay, overlay, world(), world()])

                    def next_screen():
                        flow.boxes = next(screens)
                        flow.capture()

                    flow.task.next_frame.side_effect = next_screen
                    self.assertIs(flow.task._food_finish_result(is_drink=True), True)
                    flow.assert_only_confirmation(self, 1)
                    self.assertEqual(flow.task.next_frame.call_count, 6)
                    world_frames = [event[1] for event in flow.events
                                    if event[0] == 'ocr' and 'Esc' in event[2]]
                    self.assertEqual(world_frames, [2, 5, 6])

    def test_receipt_of_result_does_not_mark_gray_food_hud_complete(self):
        for name, expected in (('before_tea', 'available'), ('after_tea', 'done')):
            with self.subTest(hud=name):
                flow = ResultIO(DailyTask)
                self.assertTrue(flow.task._food_finish_result(is_drink=True))
                crop_path = Path(__file__).parent / 'fixtures/food_status' / (name + '_hud_20260927.png')
                crop = cv2.imread(str(crop_path))
                self.assertIsNotNone(crop)
                frame = np.zeros((HEIGHT, WIDTH, 3), np.uint8)
                frame[1890:2010, 180:390] = crop
                flow.task.executor.frame = frame
                self.assertEqual(flow.task.food_daily_status(is_drink=True), expected)
                flow.assert_only_confirmation(self, 1)

    def test_blocked_result_and_unknown_confirmation_never_receive_a_click(self):
        cases = ([box for box in recorded_tea() if box.name != '确认'],
                 recorded_tea() + [label('确认', .72, .68)],
                 recorded_tea() + [label('需要消耗10')],
                 recorded_tea() + [label('系统公告')],
                 recorded_tea() + [label('版本更新内容')],
                 [label('确认', .689, .679)])
        for boxes in cases:
            with self.subTest(labels=[box.name for box in boxes]):
                flow = ResultIO(DailyTask, boxes=boxes)
                self.assertIs(flow.task._food_finish_result(is_drink=True), False)
                flow.assert_only_confirmation(self, 0)


class TestFoodResultRecovery(unittest.TestCase):
    def test_popup_recovery_clicks_recorded_confirmation_with_or_without_blank_opt_in(self):
        for task_class in TASK_CLASSES:
            for allow_blank in (False, True):
                with self.subTest(task=task_class.__name__, allow_blank=allow_blank):
                    flow = ResultIO(task_class)
                    self.assertTrue(flow.task.dismiss_popup_step(flow.boxes, allow_blank=allow_blank))
                    flow.assert_only_confirmation(self, 1)

    def test_world_recovery_retries_result_then_requires_stable_world(self):
        for task_class in TASK_CLASSES:
            for boxes in (recorded_tea(), meal_result()):
                with self.subTest(task=task_class.__name__, result=boxes[0].name):
                    flow = ResultIO(task_class, boxes=boxes, accept_after=2)
                    self.assertIs(flow.task.return_to_activity_world(), True)
                    flow.assert_only_confirmation(self, 2)
                    reads = [event for event in flow.events if event[0] == 'ocr' and 'Esc' in event[2]]
                    self.assertGreaterEqual(len(reads), 2)
                    self.assertGreater(reads[-1][1], reads[-2][1])

    def test_home_recovery_clicks_result_before_trusting_background_navigation(self):
        for task_class in TASK_CLASSES:
            for boxes in (recorded_tea(), meal_result()):
                with self.subTest(task=task_class.__name__, result=boxes[0].name):
                    flow = ResultIO(task_class, boxes=boxes + home(), accept_after=2, destination=home())
                    self.assertIs(flow.task.is_main(), False)
                    self.assertIs(flow.task.is_main(), False)
                    self.assertIs(flow.task.is_main(), True)
                    flow.assert_only_confirmation(self, 2)

    def test_home_read_only_probe_never_clicks_result(self):
        for task_class in TASK_CLASSES:
            with self.subTest(task=task_class.__name__):
                flow = ResultIO(task_class, boxes=recorded_tea() + home())
                self.assertIs(flow.task.is_main(esc=False), False)
                flow.assert_only_confirmation(self, 0)

    def test_incomplete_or_payment_result_waits_without_escape_in_all_recovery_paths(self):
        cases = ([box for box in recorded_tea() if box.name != '确认'],
                 recorded_tea() + [label('确认', .72, .68)],
                 recorded_tea() + [label('需要消耗10')],
                 recorded_tea() + [label('取消')])
        for task_class in TASK_CLASSES:
            for boxes in cases:
                for path in ('popup', 'home', 'world'):
                    with self.subTest(task=task_class.__name__, path=path,
                                      labels=[box.name for box in boxes]):
                        flow = ResultIO(task_class, boxes=boxes)
                        if path == 'popup':
                            self.assertFalse(flow.task.dismiss_popup_step(boxes, allow_blank=True))
                        elif path == 'home':
                            self.assertIs(flow.task.is_main(), False)
                        else:
                            self.assertIs(flow.task.return_to_activity_world(), False)
                        flow.assert_only_confirmation(self, 0)

    def test_notice_never_authorizes_underlying_result_confirmation(self):
        for task_class in TASK_CLASSES:
            for path in ('popup', 'home', 'world'):
                with self.subTest(task=task_class.__name__, path=path):
                    flow = ResultIO(task_class, boxes=recorded_tea() + [label('系统公告')])
                    if path == 'popup':
                        flow.task.dismiss_popup_step(flow.boxes)
                    elif path == 'home':
                        self.assertIs(flow.task.is_main(), False)
                    else:
                        self.assertIs(flow.task.return_to_activity_world(), False)
                    flow.task.click.assert_not_called()
                    flow.task.send_key.assert_not_called()

    def test_stuck_result_has_bounded_recovery_clicks_and_never_escapes(self):
        for task_class in TASK_CLASSES:
            with self.subTest(task=task_class.__name__):
                flow = ResultIO(task_class, accept_after=None)
                self.assertIs(flow.task.return_to_activity_world(), False)
                self.assertLessEqual(flow.confirm_count, flow.task.popup_recovery_limit)
                self.assertGreater(flow.confirm_count, 0)
                flow.assert_only_confirmation(self, flow.confirm_count)
                flow = ResultIO(task_class, accept_after=None)
                for _ in range(12):
                    self.assertIs(flow.task.is_main(), False)
                self.assertLessEqual(flow.confirm_count, flow.task.popup_recovery_limit)
                self.assertGreater(flow.confirm_count, 0)
                flow.assert_only_confirmation(self, flow.confirm_count)

    def test_cancellation_before_confirmation_propagates_without_fallback_input(self):
        for task_class in TASK_CLASSES:
            for exception_class in (TaskDisabledException, FinishedException):
                for path in ('finish', 'popup', 'home', 'world'):
                    with self.subTest(task=task_class.__name__, exception=exception_class.__name__, path=path):
                        flow = ResultIO(task_class)
                        cancelled = exception_class()

                        def cancellation_checkpoint(seconds):
                            if seconds == .01:
                                raise cancelled

                        flow.task.sleep.side_effect = cancellation_checkpoint
                        with self.assertRaises(exception_class) as raised:
                            if path == 'finish':
                                flow.task._food_finish_result(is_drink=True)
                            elif path == 'popup':
                                flow.task.dismiss_popup_step(flow.boxes)
                            elif path == 'home':
                                flow.task.is_main()
                            else:
                                flow.task.return_to_activity_world()
                        self.assertIs(raised.exception, cancelled)
                        flow.assert_only_confirmation(self, 0)


if __name__ == '__main__':
    unittest.main()
