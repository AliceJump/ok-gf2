"""Read-only food HUD checks using real glyphs, captures and modal negatives."""

from pathlib import Path
from types import SimpleNamespace
import re
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from ok import Box
from ok.task.exceptions import FinishedException, TaskDisabledException

from src.tasks.ActivityFoodHudRecognition import has_food_hud, read_food_hud
from src.tasks.DailyTask import DailyTask


WIDTH, HEIGHT = 1918, 1053
ASSETS = Path(__file__).resolve().parents[1] / 'assets/images/daily_status'


def label(name, x, y):
    return Box(round(x * WIDTH) - 30, round(y * HEIGHT) - 10, 60, 20, name=name)


def world():
    return [label('Esc', .0276, .0888), label('F1', .634, .0926),
            label('F2', .705, .0916), label('F3', .756, .0916)]


def archive():
    return world() + [label('菜品档案', .4995, .2042), label('用餐效果', .2761, .2825),
                      label('饮用效果', .2766, .5408),
                      label('增益效果将于每日05:00重置', .4984, .7735)]


def hud_frame(*, tea='inactive', meal='inactive', background=70):
    frame = np.full((HEIGHT, WIDTH, 3), background, dtype=np.uint8)
    for kind, state, left in (('drink', tea, 103), ('meal', meal, 143)):
        if state is None:
            continue
        path = ASSETS / (kind + '_' + state + '.png')
        crop = cv2.imread(str(path))
        if crop is None:
            raise AssertionError('Recorded HUD crop missing: ' + str(path))
        frame[944:979, left:left + 36] = crop
    return frame


def recorded_hud(name):
    path = Path(__file__).parent / 'fixtures/food_status' / (name + '_hud_20260927.png')
    crop = cv2.imread(str(path))
    if crop is None or crop.shape != (120, 210, 3):
        raise AssertionError('Recorded HUD capture missing or changed: ' + str(path))
    frame = np.zeros((2133, 3838, 3), dtype=np.uint8)
    frame[1890:2010, 180:390] = crop
    return frame


class StatusFrames:
    def __init__(self, screens, *, image=None, images=None, repeat=2):
        self.screens = [screen for screen in screens for _ in range(repeat)]
        self.images = ([frame for frame in images for _ in range(repeat)]
                       if images is not None else None)
        self.index = -1
        self.events = []
        executor = SimpleNamespace(scene=None, debug=False, method=SimpleNamespace(width=WIDTH, height=HEIGHT),
                                   frame=image, device_manager=SimpleNamespace(supported_ratio=None))
        self.task = DailyTask(executor, None)
        self.task.is_adb = Mock(return_value=False)
        self.task.next_frame = Mock(side_effect=self.advance)
        self.task.ocr = Mock(side_effect=self.read)
        self.task.click = Mock(side_effect=lambda *args, **kw: self.events.append(('click', args)))
        self.task.send_key = Mock(side_effect=lambda key, **kw: self.events.append(('key', key)))
        self.task.back = Mock(side_effect=lambda **kw: self.events.append(('key', 'esc')))
        self.task.sleep = Mock()
        self.task.screenshot = Mock()
        self.task.log_info = Mock()
        self.task.log_error = Mock()

    def advance(self):
        self.index += 1
        if self.images is not None:
            self.task.executor.frame = self.images[min(self.index, len(self.images) - 1)]

    def read(self):
        if self.index < 0:
            raise AssertionError('A fresh frame is required before OCR')
        return self.screens[min(self.index, len(self.screens) - 1)]

    def run(self, *, drink=False):
        return self.task.food_daily_status(is_drink=drink)


class TestFoodHudStatus(unittest.TestCase):
    def test_two_stable_blue_glyphs_complete_without_any_input(self):
        for drink in (False, True):
            with self.subTest(drink=drink):
                flow = StatusFrames([world()], image=hud_frame(tea='active', meal='active'))
                self.assertEqual(flow.run(drink=drink), 'done')
                self.assertEqual(flow.task.next_frame.call_count, 2)
                self.assertEqual(flow.events, [])
                flow.task.back.assert_not_called()

    def test_two_stable_gray_glyphs_are_available_without_opening_archive(self):
        for drink in (False, True):
            with self.subTest(drink=drink):
                flow = StatusFrames([world()], image=hud_frame())
                self.assertEqual(flow.run(drink=drink), 'available')
                self.assertEqual(flow.task.next_frame.call_count, 2)
                self.assertEqual(flow.events, [])

    def test_done_hud_short_circuits_real_food_flow_before_navigation(self):
        for drink in (False, True):
            with self.subTest(drink=drink):
                flow = StatusFrames([world()], image=hud_frame(tea='active', meal='active'))
                enter = Mock(side_effect=AssertionError('Completed food must not navigate'))
                result = flow.task.do_food_flow(
                    enter_func=enter, entry_match=re.compile('茶歇一刻' if drink else '美味烹调'),
                    main_btn='制作' if drink else '下一步', second_btn='确认' if drink else '确认邀请',
                    skip_end_match=['饮品加成'] if drink else ['前往战役'])
                self.assertIs(result, True)
                enter.assert_not_called()
                self.assertEqual(flow.events, [])

    def test_state_must_agree_on_two_new_frames(self):
        flow = StatusFrames([world()], images=[hud_frame(), hud_frame(tea='active'),
                                              hud_frame(tea='active')], repeat=1)
        self.assertEqual(flow.run(drink=True), 'done')
        self.assertEqual(flow.task.next_frame.call_count, 3)
        self.assertEqual(flow.events, [])

    def test_one_blue_frame_followed_by_gray_is_not_completion(self):
        flow = StatusFrames([world()], images=[hud_frame(tea='active'), hud_frame(), hud_frame()], repeat=1)
        self.assertEqual(flow.run(drink=True), 'available')
        self.assertEqual(flow.task.next_frame.call_count, 3)

    def test_loading_frame_requires_two_later_world_frames(self):
        flow = StatusFrames([[], world(), world()], image=hud_frame(tea=None, meal='active'), repeat=1)
        self.assertEqual(flow.run(), 'done')
        self.assertEqual(flow.task.next_frame.call_count, 3)
        self.assertEqual(flow.events, [])

    def test_notice_between_matching_frames_resets_stability(self):
        notice = world() + [label('系统公告', .5, .2)]
        flow = StatusFrames([world(), notice, world(), world()],
                            image=hud_frame(tea='active'), repeat=1)
        self.assertEqual(flow.run(drink=True), 'done')
        self.assertEqual(flow.task.next_frame.call_count, 4)
        self.assertEqual(flow.events, [])

    def test_unknown_glyph_on_verified_world_stays_unknown(self):
        flow = StatusFrames([world()], image=hud_frame(tea=None))
        now = [0.]
        flow.task.sleep.side_effect = lambda seconds: now.__setitem__(0, now[0] + seconds)
        with patch('src.tasks.FoodStatusMixin.time.monotonic', side_effect=lambda: now[0]):
            self.assertEqual(flow.run(drink=True), 'unknown')
        self.assertGreaterEqual(now[0], 8)
        self.assertGreater(flow.task.next_frame.call_count, 2)
        self.assertEqual(flow.events, [])

    def test_occluded_glyph_waits_for_two_later_clear_frames(self):
        for state, expected in (('inactive', 'available'), ('active', 'done')):
            with self.subTest(state=state):
                frames = [hud_frame(meal=None)] * 4 + [hud_frame(meal=state)] * 2
                flow = StatusFrames([world()], images=frames, repeat=1)
                self.assertEqual(flow.run(), expected)
                self.assertEqual(flow.task.next_frame.call_count, 6)
                self.assertEqual(flow.events, [])

    def test_notice_or_archive_cannot_be_completed_through_visible_hud(self):
        for boxes in (archive(), world() + [label('公告', .5, .2)],
                      world() + [label('今日已饮用', .5, .5)]):
            with self.subTest(labels=[box.name for box in boxes]):
                flow = StatusFrames([boxes], image=hud_frame(tea='active', meal='active'))
                self.assertEqual(flow.run(drink=True), 'failed')
                self.assertEqual(flow.events, [])
                self.assertEqual(flow.task.next_frame.call_count, 30)

    def test_unknown_world_does_not_send_b_or_any_recovery_input(self):
        flow = StatusFrames([[]], image=np.zeros((HEIGHT, WIDTH, 3), np.uint8))
        self.assertEqual(flow.run(), 'failed')
        self.assertEqual(flow.events, [])
        flow.task.back.assert_not_called()

    def test_alternating_colors_never_report_completion(self):
        frames = [hud_frame(tea='active'), hud_frame()] * 15
        flow = StatusFrames([world()], images=frames, repeat=1)
        self.assertEqual(flow.run(drink=True), 'failed')
        self.assertEqual(flow.task.next_frame.call_count, 30)
        self.assertEqual(flow.events, [])

    def test_timeout_during_ocr_cannot_report_completion(self):
        flow = StatusFrames([world()], image=hud_frame(tea='active'))
        with patch('src.tasks.FoodStatusMixin.time.monotonic', side_effect=[0, 0, 9]):
            self.assertEqual(flow.run(drink=True), 'failed')
        self.assertEqual(flow.events, [])

    def test_cancellation_propagates_without_fallback_input(self):
        flow = StatusFrames([world()], image=hud_frame())
        cancelled = TaskDisabledException()
        flow.task.next_frame.side_effect = cancelled
        with self.assertRaises(TaskDisabledException) as raised:
            flow.run()
        self.assertIs(raised.exception, cancelled)
        self.assertEqual(flow.events, [])


class TestFoodHudRecognition(unittest.TestCase):
    def test_recorded_translucent_gray_cutlery_remains_available(self):
        for name in ('after_tea', 'meal_station'):
            crop = cv2.imread(str(Path(__file__).parent / 'fixtures/food_status' /
                                  (name + '_hud_20261002.png')))
            original = np.zeros((2087, 3838, 3), np.uint8)
            original[1840:1965, 180:390] = crop
            for size in ((3838, 2087), (1920, 1080), (2560, 1440)):
                with self.subTest(name=name, size=size):
                    frame = cv2.resize(original, size, interpolation=cv2.INTER_AREA)
                    self.assertEqual(read_food_hud(frame), {'tea': 'done', 'meal': 'available'})
                    self.assertTrue(has_food_hud(frame))

    def test_recorded_faint_cutlery_does_not_survive_modal_darkening(self):
        for name in ('after_tea', 'meal_station'):
            crop = cv2.imread(str(Path(__file__).parent / 'fixtures/food_status' /
                                  (name + '_hud_20261002.png')))
            original = np.zeros((2087, 3838, 3), np.uint8)
            original[1840:1965, 180:390] = crop
            for factor in (.4, .7, .85):
                with self.subTest(name=name, factor=factor):
                    frame = np.round(original * factor).astype(np.uint8)
                    self.assertEqual(read_food_hud(frame), {'tea': 'unknown', 'meal': 'unknown'})

    def test_clear_bottom_icons_override_changed_top_icons(self):
        from src.tasks.ActivityWorldRecognition import has_activity_world_icons
        frame = hud_frame(tea='active', meal='active')
        flow = StatusFrames([world()], image=frame)
        with patch('src.tasks.FoodStatusMixin.has_dimmed_activity_world_icons', return_value=True), \
                patch('src.tasks.ActivityWorldRecognition.has_dimmed_activity_world_icons', return_value=True):
            self.assertTrue(has_activity_world_icons(frame))
            self.assertTrue(flow.task._food_is_world(world()))
            self.assertTrue(flow.task.return_to_activity_world())
            self.assertEqual(flow.events, [])

    def test_visible_cup_and_cutlery_do_not_bypass_food_confirmation(self):
        frame = hud_frame(tea='active', meal='active')
        flow = StatusFrames([world()], image=frame)
        for text in ('用餐效果', '饮品加成', '确认', '公告'):
            with self.subTest(text=text):
                self.assertFalse(flow.task._food_is_world(world() + [label(text, .5, .5)]))

    def test_recorded_hud_with_world_plant_labels_does_not_send_escape(self):
        frame = cv2.resize(recorded_hud('after_tea'), (WIDTH, HEIGHT))
        for text in ('种植', '栽培', '绿意栽培', '逸趣事件', '宜居值'):
            with self.subTest(text=text):
                boxes = world() + [label(text, .65, .62), label('F', .6, .62)]
                flow = StatusFrames([boxes], image=frame)
                self.assertTrue(flow.task._food_is_world(boxes))
                self.assertTrue(flow.task.return_to_activity_world())
                self.assertEqual(flow.events, [])
                self.assertEqual(flow.task.next_frame.call_count, 2)

    def test_actual_panel_layouts_veto_even_clear_world_glyphs(self):
        frame = cv2.resize(recorded_hud('after_tea'), (WIDTH, HEIGHT))
        panels = ([label('逸趣事件', .20, .18), label('上栽培', .36, .18)],
                  [label('今日逸趣值', .45, .27)],
                  [label('当前未种植花朵，可找到海伦娜进行种植', .509, .50)],
                  [label('请选择一个种子进行播种', .866, .042)],
                  [label('盛放值：12(+4/天)', .81, .14), label('栽培天数', .80, .28),
                   label('生长阶段', .8, .32), label('浇灌', .81, .54)],
                  [label('种植奖励', .5, .186)], archive(),
                  [label('饮品加成', .5, .3), label('确认', .69, .68)],
                  [label('公告', .5, .2)])
        for panel in panels:
            with self.subTest(labels=[box.name for box in panel]):
                flow = StatusFrames([world() + panel, world()], image=frame)
                self.assertFalse(flow.task._food_is_world(world() + panel))
                # The local recovery must first service the foreground panel;
                # it cannot immediately accept the HUD behind it.
                flow.task.return_to_activity_world()
                self.assertTrue(flow.events or flow.task.next_frame.call_count > 2)

    def test_recorded_before_after_and_next_entry_huds_at_supported_sizes(self):
        for name, tea in (('before_tea', 'available'), ('after_tea', 'done'), ('next_entry', 'done')):
            original = recorded_hud(name)
            for size in ((1280, 720), (1920, 1080), (2560, 1440), (3838, 2133)):
                with self.subTest(name=name, size=size):
                    frame = cv2.resize(original, size, interpolation=cv2.INTER_AREA)
                    self.assertEqual(read_food_hud(frame), {'tea': tea, 'meal': 'available'})
                    self.assertTrue(has_food_hud(frame))

    def test_historical_meal_samples_still_classify_both_states(self):
        for state, result in (('active', 'done'), ('inactive', 'available')):
            with self.subTest(state=state):
                self.assertEqual(read_food_hud(hud_frame(meal=state))['meal'], result)

    def test_gray_glyphs_on_blue_scene_do_not_become_completed(self):
        frame = hud_frame(background=(229, 157, 8))
        self.assertEqual(read_food_hud(frame), {'tea': 'available', 'meal': 'available'})

    def test_uniform_gray_blue_black_or_missing_frame_are_not_glyphs(self):
        for value in (0, 70, 125, (229, 157, 8)):
            with self.subTest(value=value):
                frame = np.full((HEIGHT, WIDTH, 3), value, np.uint8)
                self.assertEqual(read_food_hud(frame), {'tea': 'unknown', 'meal': 'unknown'})
                self.assertFalse(has_food_hud(frame))
        self.assertFalse(has_food_hud(None))

    def test_darkened_icons_are_neither_completion_nor_verified_world(self):
        for name in ('before_tea', 'after_tea', 'next_entry'):
            for factor in (.4, .7, .85):
                with self.subTest(name=name, factor=factor):
                    frame = np.round(recorded_hud(name) * factor).astype(np.uint8)
                    self.assertEqual(read_food_hud(frame), {'tea': 'unknown', 'meal': 'unknown'})
                    self.assertFalse(has_food_hud(frame))

    def test_correct_glyph_at_wrong_position_does_not_count(self):
        frame = hud_frame(tea='active', meal='active')
        frame[944:979, 63:99] = frame[944:979, 103:139]
        frame[944:979, 103:139] = 70
        self.assertEqual(read_food_hud(frame)['tea'], 'unknown')
        self.assertFalse(has_food_hud(frame))

    def test_one_recognized_glyph_does_not_prove_world(self):
        for tea, meal in (('active', None), (None, 'inactive')):
            self.assertFalse(has_food_hud(hud_frame(tea=tea, meal=meal)))

    def test_swapped_glyphs_are_not_accepted_as_the_other_activity(self):
        frame = hud_frame(tea='active', meal='active')
        cup = frame[944:979, 103:139].copy()
        frame[944:979, 103:139] = frame[944:979, 143:179]
        frame[944:979, 143:179] = cup
        self.assertEqual(read_food_hud(frame), {'tea': 'unknown', 'meal': 'unknown'})

    def test_hidden_glyph_is_not_completed_by_its_blue_disk(self):
        frame = hud_frame(tea='active', meal='active')
        frame[950:975, 110:134] = (90, 74, 58)
        self.assertEqual(read_food_hud(frame)['tea'], 'unknown')


class TestFoodDialogueControls(unittest.TestCase):
    # PP-OCRv6 full-frame and cropped detections from the 2026-12-14 captures.
    merged = Box(1672, 27, 200, 35, name='自动跳过')
    skip = Box(1805, 20, 74, 47, name='跳过')
    dialogue = (merged, label('角色', .5, .83), label('对话内容', .5, .875))

    def flow(self, screens):
        frame = np.zeros((HEIGHT, WIDTH, 3), np.uint8)
        flow = StatusFrames(screens, image=frame, repeat=1)

        def read(*region, **kwargs):
            if not region:
                return flow.read()
            self.assertIs(kwargs['frame'], frame)
            x1, y1, x2, y2 = region
            self.assertGreater(x1 * WIDTH, self.merged.x + self.merged.width / 2)
            self.assertTrue(x1 < .96 < x2 and y1 < .04 < y2)
            return [self.skip]

        flow.task.ocr.side_effect = read
        return flow

    def test_tea_and_meal_recheck_only_right_hand_skip_then_require_result(self):
        for drink in (True, False):
            with self.subTest(drink=drink):
                confirm = label('确认', .69, .68)
                result = [label('饮品加成' if drink else '用餐效果', .45, .34), confirm]
                if not drink:
                    result.append(label('前往战役', .51, .68))
                flow = self.flow([self.dialogue, result, world(), world()])
                self.assertIs(flow.task._food_finish_result(is_drink=drink), True)
                self.assertEqual(flow.events, [('click', (self.skip,)), ('click', (confirm,))])
                self.assertEqual(flow.task.next_frame.call_count, 4)

    def test_unconfirmed_or_ambiguous_crop_never_clicks_merged_control(self):
        task = self.flow([self.dialogue]).task
        task.ocr.side_effect = None
        for local in ([], [self.merged], [self.skip, self.skip], [label('跳过', .89, .04)],
                      [label('是否跳过', .96, .04)]):
            task.ocr.return_value = local
            self.assertIsNone(task._food_dialogue_skip(self.dialogue))
        task.ocr.reset_mock()
        for row in ([self.merged] * 2, [label('自动跳过', .93, .04)],
                    [label('自动跳过', .5, .5)], [label('不要自动跳过', .93, .04)]):
            self.assertIsNone(task._food_dialogue_skip(row))
        task.ocr.assert_not_called()

    def test_timeout_recovery_waits_for_dialogue_then_result_and_world(self):
        confirm = label('确认', .69, .68)
        result = [label('饮品加成', .45, .34), confirm]
        flow = self.flow([self.dialogue] * 2 + [result] * 2 + [world()] * 2)
        flow.task._food_dialogue_timed_out = True
        self.assertTrue(flow.task.return_to_activity_world())
        self.assertEqual(flow.events, [('click', (self.skip,)), ('click', (confirm,))])
        self.assertFalse(flow.task._food_dialogue_timed_out)

    def test_recovery_does_not_skip_unowned_dialogue_topics_answers_or_modal(self):
        for timed_out, extra in ((False, []), (True, [label('关于天气', .72, .3)]),
                                 (True, [label('1', .66, .67), label('感觉还行。', .76, .67)]),
                                 (True, [label('确认', .65, .70)]), (True, [label('购买', .5, .9)])):
            with self.subTest(timed_out=timed_out, extra=extra):
                flow = self.flow([[*self.dialogue, *extra]] * 2 + [world()] * 2)
                flow.task._food_dialogue_timed_out = timed_out
                self.assertTrue(flow.task.return_to_activity_world())
                flow.task.click.assert_not_called()

    def test_icon_prefixed_merged_auto_skip_rechecks_only_right_hand_skip_and_recovers(self):
        for text in ('C自动跳过', 'O自动跳过', '8自动#跳过', '(自动)跳过'):
            merged = Box(1636, 27, 238, 35, name=text)
            dialogue = (merged, label('莱娜', .5, .83), label('下次我会尝试把它做得更好吃的！', .5, .875))
            for drink in (True, False):
                with self.subTest(text=text, drink=drink):
                    confirm = label('确认', .69, .68)
                    result = [label('饮品加成' if drink else '用餐效果', .45, .34), confirm]
                    if not drink:
                        result.append(label('前往战役', .51, .68))
                    flow = self.flow([dialogue, result, world(), world()])
                    self.assertIs(flow.task._food_finish_result(is_drink=drink), True)
                    self.assertEqual(flow.events, [('click', (self.skip,)), ('click', (confirm,))])
            with self.subTest(text=text, recovery=True):
                confirm = label('确认', .69, .68)
                result = [label('用餐效果', .45, .34), label('前往战役', .51, .68), confirm]
                flow = self.flow([dialogue] * 2 + [result] * 2 + [world()] * 2)
                flow.task._food_dialogue_timed_out = True
                self.assertTrue(flow.task.return_to_activity_world())
                self.assertEqual(flow.events, [('click', (self.skip,)), ('click', (confirm,))])

    def test_meal_skip_fallback_recovers_missing_top_right_skip_without_touching_world_or_modals(self):
        confirm = label('确认', .69, .68)
        result = [label('用餐效果', .45, .34), label('前往战役', .51, .68), confirm]
        skip_anim = Box(1730, 20, 150, 47, name='跳过动画')
        for full_boxes, crop_target, expected_x1 in (
            ([label('莱娜', .5, .83), label('希望不会让你失望~', .5, .875)], self.skip, .94),
            ([label('烹饪过场', .5, .5)], skip_anim, .88),
        ):
            with self.subTest(target=crop_target.name):
                frame = np.zeros((HEIGHT, WIDTH, 3), np.uint8)
                flow = StatusFrames([full_boxes, result, world(), world()], image=frame, repeat=1)

                def read(*region, **kwargs):
                    if not region:
                        return flow.read()
                    self.assertIs(kwargs['frame'], frame)
                    if abs(region[0] - expected_x1) < .001:
                        return [crop_target]
                    return []

                flow.task.ocr.side_effect = read
                self.assertIs(flow.task._food_finish_result(is_drink=False), True)
                self.assertEqual(flow.events, [('click', (crop_target,)), ('click', (confirm,))])
        # Activity world must never trigger the meal skip fallback crop.
        world_flow = self.flow([world()])
        world_flow.task.ocr.reset_mock()
        self.assertIsNone(world_flow.task._food_meal_skip_fallback(world()))
        world_flow.task.ocr.assert_not_called()


class TestActivityWorldRecovery(unittest.TestCase):
    @staticmethod
    def run_with_clock(flow):
        now = [0.]
        flow.task.sleep.side_effect = lambda seconds: now.__setitem__(0, now[0] + seconds)
        with patch('src.tasks.FoodStatusMixin.time.monotonic', side_effect=lambda: now[0]):
            result = flow.task.return_to_activity_world()
        return result, now[0]

    def test_world_must_be_stable_without_sending_escape(self):
        flow = StatusFrames([world()])
        self.assertTrue(flow.task.return_to_activity_world())
        self.assertEqual(flow.events, [])
        self.assertEqual(flow.task.next_frame.call_count, 2)

    def test_observed_f2_panel_closes_with_escape_without_clicks_or_f2_toggle(self):
        overlay = world() + [label('逸趣事件', .2, .18), label('上栽培', .362, .18)]
        flow = StatusFrames([overlay, world()])
        self.assertTrue(flow.task.return_to_activity_world())
        self.assertEqual(flow.events, [('key', 'esc')])
        flow.task.click.assert_not_called()
        flow.task.send_key.assert_not_called()

    def test_b_archive_closes_without_leaving_activity_layer(self):
        flow = StatusFrames([archive(), world()])
        self.assertTrue(flow.task.return_to_activity_world())
        self.assertEqual(flow.events, [('key', 'esc')])

    def test_partial_overlay_has_only_bounded_escapes_without_faking_world(self):
        flow = StatusFrames([world() + [label('今日逸趣值', .45, .27)]])
        self.assertFalse(flow.task.return_to_activity_world())
        self.assertEqual(flow.events, [('key', 'esc')] * flow.task.popup_recovery_limit)
        flow.task.click.assert_not_called()

    def test_notice_with_world_hud_is_dismissed_before_world_success(self):
        flow = StatusFrames([world() + [label('系统公告', .5, .2)], world()])
        self.assertTrue(flow.task.return_to_activity_world())
        self.assertEqual(flow.events, [('key', 'esc')])

    def test_plant_and_planting_reward_panels_close_with_escape(self):
        for boxes in ([label('盛放值：12(+4/天)', .81, .14), label('栽培天数', .80, .28),
                       label('生长阶段', .8, .32), label('浇灌', .81, .54)],
                      [label('种植奖励', .50, .186)]):
            with self.subTest(panel=boxes[0].name):
                flow = StatusFrames([boxes, world()])
                self.assertTrue(flow.task.return_to_activity_world())
                self.assertEqual(flow.events, [('key', 'esc')])

    def test_plant_close_waits_through_unreadable_animation_without_second_escape(self):
        plant = [label('盛放值：12(+4/天)', .81, .14), label('栽培天数', .80, .28),
                 label('生长阶段', .8, .32), label('浇灌', .81, .54)]
        flow = StatusFrames([plant, plant] + [[]] * 6 + [world(), world()], repeat=1)
        result, elapsed = self.run_with_clock(flow)
        self.assertTrue(result)
        self.assertLess(elapsed, 3.)
        self.assertEqual(flow.events, [('key', 'esc')])
        self.assertFalse(flow.task._activity_world_recovery_left)

    def test_clear_world_after_panel_close_does_not_wait_out_grace_period(self):
        flow = StatusFrames([archive(), world()])
        result, elapsed = self.run_with_clock(flow)
        self.assertTrue(result)
        self.assertLess(elapsed, 1.5)
        self.assertEqual(flow.events, [('key', 'esc')])

    def test_persistently_unknown_page_after_panel_close_can_still_use_bounded_recovery(self):
        flow = StatusFrames([archive(), archive()] + [[]] * 30, repeat=1)
        back_times = []
        now = [0.]
        flow.task.sleep.side_effect = lambda seconds: now.__setitem__(0, now[0] + seconds)
        flow.task.back.side_effect = lambda **kw: back_times.append(now[0])
        with patch('src.tasks.FoodStatusMixin.time.monotonic', side_effect=lambda: now[0]):
            self.assertFalse(flow.task.return_to_activity_world())
        self.assertGreaterEqual(len(back_times), 2)
        self.assertGreaterEqual(back_times[1] - back_times[0], 3.)
        self.assertLessEqual(len(back_times), flow.task.popup_recovery_limit)

    def test_own_escape_leave_prompt_cancels_once_and_waits_for_world(self):
        cancel = label('取消', .403, .699)
        leave = [label('是否离开活动层？', .496, .477), cancel, label('确认', .617, .701)]
        flow = StatusFrames([[], [], leave] + [[]] * 4 + [world(), world()], repeat=1)
        result, _ = self.run_with_clock(flow)
        self.assertTrue(result)
        self.assertEqual(flow.events, [('key', 'esc'), ('click', (cancel,))])
        self.assertFalse(flow.task._activity_world_recovery_left)

    def test_failed_cancel_is_not_repeated_and_hands_existing_leave_to_caller(self):
        cancel = label('取消', .403, .699)
        leave = [label('是否离开活动层？', .496, .477), cancel, label('确认', .617, .701)]
        flow = StatusFrames([[], [], leave], repeat=1)
        result, elapsed = self.run_with_clock(flow)
        self.assertFalse(result)
        self.assertGreaterEqual(elapsed, 3.)
        self.assertEqual(flow.events, [('key', 'esc'), ('click', (cancel,))])
        self.assertTrue(flow.task._activity_world_recovery_left)

    def test_unreadable_world_after_cancel_stops_without_another_escape(self):
        cancel = label('取消', .403, .699)
        leave = [label('是否离开活动层？', .496, .477), cancel, label('确认', .617, .701)]
        flow = StatusFrames([[], [], leave, []], repeat=1)
        result, elapsed = self.run_with_clock(flow)
        self.assertFalse(result)
        self.assertGreaterEqual(elapsed, 3.)
        self.assertEqual(flow.events, [('key', 'esc'), ('click', (cancel,))])
        self.assertFalse(flow.task._activity_world_recovery_left)

    def test_missing_ambiguous_or_misplaced_cancel_does_not_authorize_click(self):
        for candidates in ([], [label('取消', .403, .699)] * 2, [label('取消', .8, .2)]):
            with self.subTest(candidates=len(candidates)):
                leave = [label('是否离开活动层？', .496, .477), label('确认', .617, .701)] + candidates
                flow = StatusFrames([[], [], leave], repeat=1)
                result, _ = self.run_with_clock(flow)
                self.assertFalse(result)
                self.assertEqual(flow.events, [('key', 'esc')])
                self.assertTrue(flow.task._activity_world_recovery_left)

    def test_cancellation_before_accidental_leave_cancel_prevents_click(self):
        cancel = label('取消', .403, .699)
        leave = [label('是否离开活动层？', .496, .477), cancel, label('确认', .617, .701)]
        for error in (TaskDisabledException(), FinishedException()):
            with self.subTest(error=type(error).__name__):
                flow = StatusFrames([[], [], leave], repeat=1)
                def check_cancel(seconds):
                    if seconds == .01 and flow.events:
                        raise error
                flow.task.sleep.side_effect = check_cancel
                with self.assertRaises(type(error)):
                    flow.task.return_to_activity_world()
                self.assertEqual(flow.events, [('key', 'esc')])

    def test_recorded_leave_dialog_hud_does_not_authorize_world(self):
        # Only the small cup/cutlery area from the 22:07:31 failure is saved;
        # the full screenshot and personal data remain outside the repository.
        path = Path(__file__).parent / 'fixtures/food_status/leave_after_water_hud_20261005.png'
        crop = cv2.imread(str(path))
        self.assertEqual(crop.shape, (120, 210, 3))
        frame = np.zeros((2133, 3838, 3), np.uint8)
        frame[1890:2010, 180:390] = crop
        self.assertFalse(has_food_hud(frame))
        self.assertEqual(read_food_hud(frame), {'tea': 'unknown', 'meal': 'unknown'})
        flow = StatusFrames([world()], image=cv2.resize(frame, (WIDTH, HEIGHT)))
        leave = [label('是否离开活动层？', .496, .477), label('取消', .403, .699),
                 label('确认', .617, .701)]
        self.assertFalse(flow.task._food_is_world(leave))

    def test_unknown_page_never_uses_edge_bursts_or_f2(self):
        flow = StatusFrames([[label('未知页面', .5, .5)]])
        flow.task.dismiss_popup_step = Mock(side_effect=AssertionError('No generic click fallback'))
        self.assertFalse(flow.task.return_to_activity_world())
        self.assertEqual(flow.events, [('key', 'esc')] * flow.task.popup_recovery_limit)
        flow.task.click.assert_not_called()
        flow.task.send_key.assert_not_called()
        flow.task.dismiss_popup_step.assert_not_called()

    def test_loading_over_retained_world_or_home_labels_sends_no_input(self):
        for title in ('移动中..63%', '资源加载中', '加载中', 'NOW LOADING...'):
            with self.subTest(title=title):
                boxes = world() + [label(title, .5, .5), label('整备室', .8, .3), label('活动层', .8, .4)]
                flow = StatusFrames([boxes, world()])
                self.assertTrue(flow.task.return_to_activity_world())
                self.assertEqual(flow.events, [])
                self.assertEqual(flow.task.next_frame.call_count, 4)

    def test_stuck_loading_exhausts_frame_budget_without_input(self):
        flow = StatusFrames([[label('资源加载中', .5, .5)]])
        self.assertFalse(flow.task.return_to_activity_world())
        self.assertEqual(flow.task.next_frame.call_count, 32)
        self.assertEqual(flow.events, [])

    def test_home_navigation_immediately_hands_reentry_to_caller(self):
        for home in ([label('整备室', .8, .3), label('活动层', .8, .4)],
                     [label('战役推进 限时开启 巡录', .8, .7)]):
            with self.subTest(home=[box.name for box in home]):
                flow = StatusFrames([home])
                self.assertFalse(flow.task.return_to_activity_world())
                self.assertEqual(flow.task.next_frame.call_count, 1)
                self.assertEqual(flow.events, [])
                flow = StatusFrames([archive(), home])
                self.assertFalse(flow.task.return_to_activity_world())
                self.assertEqual(flow.task.next_frame.call_count, 3)
                self.assertEqual(flow.events, [('key', 'esc')])

    def test_duplicate_or_left_home_words_do_not_fake_navigation(self):
        for boxes in ([label('活动层', .8, .3)] * 3,
                      [label('战役推进 限时开启 巡录', .2, .7)]):
            with self.subTest(labels=[box.name for box in boxes]):
                flow = StatusFrames([boxes, world()])
                self.assertTrue(flow.task.return_to_activity_world())
                self.assertEqual(flow.events, [('key', 'esc')])

    def test_leave_confirmation_hands_control_to_home_recovery_without_cancel(self):
        for title in ('是否离开活动层？', '是否离开活动区',
                      '当前处于派对中，是否离开活动层？离开派对后回顾进度将不会保存',
                      '当前处于派对中，是否离开活动区？离开派对后回顾进度将不会保存'):
            with self.subTest(title=title):
                flow = StatusFrames([world() + [label(title, .5, .4), label('确认', .6, .6),
                                               label('取消', .4, .6)]])
                self.assertFalse(flow.task.return_to_activity_world())
                self.assertFalse(flow.task._food_is_world(flow.read()))
                self.assertEqual(flow.task.next_frame.call_count, 1)
                self.assertEqual(flow.events, [])

    def test_explicit_reward_close_is_one_targeted_click(self):
        close = label('点击空白处关闭', .5, .9)
        popup = world() + [label('获得道具', .5, .12), close]
        flow = StatusFrames([popup, world()])
        self.assertTrue(flow.task.return_to_activity_world())
        flow.task.click.assert_called_once_with(close, after_sleep=.5)
        flow.task.back.assert_not_called()

    def test_notice_blocks_underlying_home_and_reward_controls(self):
        notice = [label('系统公告', .5, .2), label('整备室', .8, .3),
                  label('活动层', .8, .4), label('获得道具', .5, .12),
                  label('点击空白处关闭', .5, .9)]
        flow = StatusFrames([notice, world()])
        self.assertTrue(flow.task.return_to_activity_world())
        self.assertEqual(flow.events, [('key', 'esc')])

    def test_stuck_reward_close_is_not_repeated(self):
        close = label('点击空白处关闭', .5, .9)
        flow = StatusFrames([[label('获得道具', .5, .12), close]])
        self.assertFalse(flow.task.return_to_activity_world())
        flow.task.click.assert_called_once_with(close, after_sleep=.5)
        self.assertEqual(flow.task.back.call_count, flow.task.popup_recovery_limit - 1)

    def test_exit_game_confirmation_only_cancels(self):
        cancel = label('取消', .4, .6)
        popup = world() + [label('是否退出游戏？', .5, .4), label('确认', .6, .6)]
        flow = StatusFrames([popup + [cancel], world()])
        self.assertTrue(flow.task.return_to_activity_world())
        flow.task.click.assert_called_once_with(cancel, after_sleep=.5)
        flow = StatusFrames([popup, world()])
        self.assertTrue(flow.task.return_to_activity_world())
        self.assertEqual(flow.events, [('key', 'esc')])

    def test_one_world_frame_does_not_complete_or_send_escape(self):
        flow = StatusFrames([world(), [], world(), world()], repeat=1)
        self.assertTrue(flow.task.return_to_activity_world())
        self.assertEqual(flow.task.next_frame.call_count, 4)
        self.assertEqual(flow.events, [])

    def test_each_escape_invalidates_the_previous_entry_permission(self):
        flow = StatusFrames([archive(), archive(), world()])
        flow.task._activity_area_anchor_invalidated = Mock()
        self.assertTrue(flow.task.return_to_activity_world())
        self.assertEqual(flow.events, [('key', 'esc')] * 2)
        self.assertEqual(flow.task._activity_area_anchor_invalidated.call_count, 2)
        self.assertTrue(flow.task._activity_world_recovery_used_input)
        self.assertTrue(flow.task._activity_recovery_touched)

    def test_cancellation_before_local_escape_propagates_without_more_input(self):
        for exception in (TaskDisabledException(), FinishedException()):
            with self.subTest(exception=type(exception).__name__):
                flow = StatusFrames([archive()])
                def sleep(seconds):
                    if seconds == .01:
                        raise exception
                flow.task.sleep.side_effect = sleep
                with self.assertRaises(type(exception)) as raised:
                    flow.task.return_to_activity_world()
                self.assertIs(raised.exception, exception)
                self.assertEqual(flow.events, [])

    def test_timeout_before_escape_prevents_late_input(self):
        flow = StatusFrames([archive()])
        now = [0]
        def sleep(seconds):
            if seconds == .01:
                now[0] = 31
        flow.task.sleep.side_effect = sleep
        with patch('src.tasks.FoodStatusMixin.time.monotonic', side_effect=lambda: now[0]):
            self.assertFalse(flow.task.return_to_activity_world())
        self.assertEqual(flow.events, [])



if __name__ == '__main__':
    unittest.main()
