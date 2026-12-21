"""Cultivation OCR transitions from the 2026-09-20 captures; no game input."""

from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from ok import Box
from ok.task.exceptions import TaskDisabledException

from src.tasks.DailyTask import DailyTask
from src.tasks.daily.ActivityAreaTask import ActivityAreaTask


WIDTH, HEIGHT = 1918, 1053


def label(name, x, y):
    return Box(round(x * WIDTH) - 30, round(y * HEIGHT) - 10, 60, 20, name=name)


def world():
    return [label(name, x, .091) for name, x in
            [('Esc', .028), ('P', .076), ('M', .124), ('F1', .635),
             ('F2', .705), ('F3', .756), ('F4', .808)]]


def overlay(*, selected=False):
    boxes = world() + [label('逸趣事件', .200, .179), label('松宜居值', .280, .180),
                       label('栽培', .362, .179)]
    if selected:
        boxes += [label('栽培天数', .412, .455), label('生长阶段', .414, .504),
                  label('今日未浇水', .755, .749), label('前往', .764, .798)]
    return boxes


def plant(count='1/1', fertilizer='0/1'):
    boxes = [label('番茄', .777, .089), label('盛放值：12(+4/天)', .813, .146),
             label('栽培天数', .802, .284), label('生长阶段', .796, .325),
             label('山生长速度', .795, .367), label('浇灌', .812, .538),
             label('施肥', .928, .537), label(fertilizer, .927, .605),
             label('邀请人形', .897, .904), label('当前存在可领取的奖励', .117, .931)]
    if count is not None:
        boxes.append(label(count, .811, .604))
    return boxes


def reward_popup(title='获得道具'):
    return [label(title, .499, .108), label('点击空白处关闭', .500, .895)]


def planting_rewards(*, available=False, claim_name='键领取'):
    boxes = [label('种植奖励', .499, .186), label('X', .783, .184),
             label('花朵盛放值', .293, .342), label('累积浇灌7天(8/7)', .458, .267),
             label('累积浇灌30天（10/30)', .470, .426),
             label('累积浇灌60天（41/60)', .470, .587),
             label('未达成', .736, .472), label('未达成', .736, .632)]
    if available:
        boxes += [label('领取', .736, .312), label(claim_name, .724, .789)]
    return boxes


def no_rewards_end():
    return [planting_rewards(), planting_rewards(), plant()]


def cultivation_hint_frame(strip_state='done', face_state='done'):
    frame = np.full((HEIGHT, WIDTH, 3), 40, dtype=np.uint8)
    folder = Path(__file__).parent / 'fixtures/cultivation'
    for name, state, roi in [('strip', strip_state, (.677, .735, .829, .765)),
                             ('face', face_state, (.798, .532, .827, .577))]:
        x1, y1, x2, y2 = roi
        x1, x2, y1, y2 = round(x1*WIDTH), round(x2*WIDTH), round(y1*HEIGHT), round(y2*HEIGHT)
        crop = cv2.imread(str(folder / f'{state}_{name}.png'))
        if crop is None:
            raise AssertionError('Missing recorded cultivation status crop')
        frame[y1:y2, x1:x2] = cv2.resize(crop, (x2-x1, y2-y1))
    return frame


class CultivationFrames:
    def __init__(self, frames, pixels=None, task_class=DailyTask, size=(WIDTH, HEIGHT)):
        self.frames = frames
        self.pixels = pixels
        self.index = -1
        self.events = []
        executor = SimpleNamespace(scene=None, method=SimpleNamespace(width=size[0], height=size[1]),
                                   frame=None, device_manager=SimpleNamespace(supported_ratio=None))
        self.task = task_class(executor, None)
        self.task.next_frame = Mock(side_effect=self.advance)
        self.task.ocr = Mock(side_effect=self.read)
        self.task.click = Mock(side_effect=self.click)
        self.task.send_key = Mock(side_effect=lambda key, **kw: self.events.append(('key', key)))
        for name in ('sleep', 'info_set', 'log_error', 'log_info', 'screenshot'):
            setattr(self.task, name, Mock())

    def advance(self):
        self.index += 1
        self.task.executor.frame = self.pixels

    def read(self):
        if self.index < 0:
            raise AssertionError('OCR must follow a fresh frame')
        return self.frames[min(self.index, len(self.frames) - 1)]

    def click(self, *args, **_):
        value = args[0].name if isinstance(args[0], Box) else args
        self.events.append(('click', value))

    def run(self):
        return self.task.daily_cultivation()

    @property
    def water_clicks(self):
        return self.events.count(('click', (.812, .508)))


def overlay_harvest():
    boxes = world() + [label('逸趣事件', .200, .180), label('宜居值', .280, .180),
                       label('栽培', .363, .180), label('栽培天数', .421, .455),
                       label('生长阶段', .419, .504), label('可收获', .826, .520),
                       label('花朵可收获', .779, .783), label('前往', .790, .834)]
    return boxes


def plant_harvest(*, include_button_text=True):
    boxes = [
        label('三色堇', .784, .086),
        label('盛放值：90', .793, .141),
        label('栽培天数', .801, .287),
        label('23天', .963, .286),
        label('生长阶段', .795, .331),
        label('可收获', .959, .331),
        label('获得【三色堇】', .844, .965),
    ]
    if include_button_text:
        boxes.append(label('收获', .822, .936))
    return boxes


def overlay_unplanted():
    return world() + [label('逸趣事件', .200, .180), label('宜居值', .280, .180),
                      label('栽培', .363, .180),
                      label('当前未种植花朵，可找到海伦娜进行种植', .509, .500),
                      label('前往', .765, .797)]


def seed_picker(*, extra=()):
    return [
        label('请选择一个种子进行播种', .866, .042),
        label('三色堇', .850, .138),
        label('成熟后可收获【三色堇】', .886, .167),
        label('幽蓝美人', .855, .280),
        label('成熟后可收获【幽蓝美人】', .893, .310),
        label('确认', .866, .936),
        *extra,
    ]


class TestCultivation(unittest.TestCase):
    def test_fixed_labels_allow_ocr_decoration_through_watering_and_reward_flow(self):
        frames = [overlay(), overlay(selected=True), plant('0/1'), reward_popup(),
                  plant(), planting_rewards(available=True), reward_popup(), *no_rewards_end()]
        fixed_labels = {'逸趣事件', '栽培', '栽培天数', '生长阶段', '今日未浇水',
                        '前往', '浇灌', '获得道具', '点击空白处关闭', '种植奖励', '领取', '键领取'}
        for boxes in frames:
            for box in boxes:
                if box.name in fixed_labels:
                    box.name = "【 " + box.name + " 】'"
        flow = CultivationFrames(frames)
        self.assertTrue(flow.run())
        self.assertEqual(flow.water_clicks, 1)
        self.assertEqual(flow.events.count(('click', "【 键领取 】'")), 1)

    def test_claimed_status_does_not_keep_planting_reward_open_or_trigger_claim(self):
        for text in ('【已领取】', '领取完成', '不可领取'):
            with self.subTest(text=text):
                rewards = planting_rewards() + [label(text, .724, .789), label(text, .736, .312)]
                flow = CultivationFrames([plant(), rewards, rewards, plant()])
                self.assertTrue(flow.run())
                self.assertNotIn(('click', text), flow.events)

    @classmethod
    def setUpClass(cls):
        folder = Path(__file__).parent / 'fixtures' / 'activity_world'
        cls.white_hotkey_world = np.zeros((1080, 1920, 3), dtype=np.uint8)
        cls.white_hotkey_world[:88, :300] = cv2.imread(str(folder / 'left_hud.png'))
        cls.white_hotkey_world[:88, 1300:1600] = cv2.imread(str(folder / 'right_hud.png'))

    def test_white_hotkeys_open_f2_and_complete_existing_cultivation_path(self):
        flow = CultivationFrames([[], [], overlay(), overlay(selected=True), plant(),
                                  *no_rewards_end()], pixels=self.white_hotkey_world,
                                 task_class=ActivityAreaTask)
        self.assertTrue(flow.run())
        self.assertEqual(flow.events, [('key', 'f2'), ('click', '栽培'), ('click', '前往'),
                                       ('click', (.036, .934)), ('click', (.783, .184))])
        self.assertEqual(flow.water_clicks, 0)

    def test_already_watered_f2_uses_two_frames_and_escape_without_entering_plant(self):
        boxes = [b for b in overlay(selected=True) if b.name != '今日未浇水']
        flow = CultivationFrames([boxes], pixels=cultivation_hint_frame(), task_class=ActivityAreaTask)
        flow.task.back = Mock()
        flow.task.return_to_activity_world = Mock(return_value=True)
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.events, [])
        self.assertEqual(flow.task.next_frame.call_count, 2)
        flow.task.back.assert_called_once_with(after_sleep=.4)
        flow.task.return_to_activity_world.assert_called_once()

    def test_missing_watering_text_without_both_visual_signals_is_unknown(self):
        boxes = [b for b in overlay(selected=True) if b.name != '今日未浇水']
        for strip, face in [('available', 'available'), ('available', 'done'), ('done', 'available')]:
            with self.subTest(strip=strip, face=face):
                flow = CultivationFrames([boxes], pixels=cultivation_hint_frame(strip, face))
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.events, [])

    def test_popup_between_watered_frames_requires_two_new_clear_observations(self):
        boxes = [b for b in overlay(selected=True) if b.name != '今日未浇水']
        for interruption in (reward_popup(), planting_rewards(), boxes + [label('公告', .5, .2)]):
            with self.subTest(interruption=[b.name for b in interruption]):
                flow = CultivationFrames([boxes, interruption, boxes], pixels=cultivation_hint_frame())
                flow.task.back = Mock()
                flow.task.return_to_activity_world = Mock(return_value=True)
                self.assertIs(flow.run(), True)
                self.assertEqual(flow.task.next_frame.call_count, 4)
                self.assertEqual(flow.events, [])

    def test_notice_over_watered_overlay_never_confirms_or_clicks_through(self):
        boxes = [b for b in overlay(selected=True) if b.name != '今日未浇水']
        flow = CultivationFrames([boxes + [label('活动公告', .5, .2)]],
                                 pixels=cultivation_hint_frame())
        flow.task.back = Mock()
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [])
        flow.task.back.assert_not_called()

    def test_today_not_watered_text_takes_precedence_over_green_growth_icon(self):
        flow = CultivationFrames([overlay(selected=True)], pixels=cultivation_hint_frame())
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [('click', '前往')])

    def test_already_watered_escape_failure_is_not_reported_as_completed(self):
        boxes = [b for b in overlay(selected=True) if b.name != '今日未浇水']
        flow = CultivationFrames([boxes], pixels=cultivation_hint_frame())
        flow.task.back = Mock()
        flow.task.return_to_activity_world = Mock(return_value=False)
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [])

    def test_cancel_when_closing_watered_f2_propagates_without_recovery(self):
        boxes = [b for b in overlay(selected=True) if b.name != '今日未浇水']
        flow = CultivationFrames([boxes], pixels=cultivation_hint_frame())
        flow.task.back = Mock(side_effect=TaskDisabledException())
        flow.task.return_to_activity_world = Mock()
        with self.assertRaises(TaskDisabledException):
            flow.run()
        flow.task.return_to_activity_world.assert_not_called()

    def test_dimmed_white_hotkeys_do_not_authorize_f2(self):
        dimmed = np.round(self.white_hotkey_world * .7).astype(np.uint8)
        flow = CultivationFrames([[]], pixels=dimmed, task_class=ActivityAreaTask)
        self.assertFalse(flow.run())
        self.assertEqual(flow.events, [])

    def test_notice_or_partial_overlay_over_white_hotkeys_blocks_f2(self):
        for title in ('游戏公告', '逸趣事件', '确认'):
            with self.subTest(title=title):
                flow = CultivationFrames([[label(title, .2, .179)]], pixels=self.white_hotkey_world,
                                         task_class=ActivityAreaTask)
                self.assertFalse(flow.run())
                self.assertEqual(flow.events, [])

    def test_f2_tab_go_load_water_reward_counter_and_planting_rewards(self):
        flow = CultivationFrames([world(), world(), overlay(), overlay(selected=True), [], plant('0/1'),
                                  [label('浇灌中', .812, .508)], reward_popup(), plant(),
                                  planting_rewards(available=True), reward_popup(), *no_rewards_end()])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.events, [('key', 'f2'), ('click', '栽培'), ('click', '前往'),
                                       ('click', (.812, .508)), ('click', '点击空白处关闭'),
                                       ('click', (.036, .934)), ('click', '键领取'),
                                       ('click', '点击空白处关闭'), ('click', (.783, .184))])
        flow.task.screenshot.assert_not_called()

    def test_already_watered_checks_rewards_without_watering_or_fertilizing(self):
        flow = CultivationFrames([plant(), *no_rewards_end()])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.water_clicks, 0)
        self.assertEqual(flow.events, [('click', (.036, .934)), ('click', (.783, .184))])

    def test_fertilizer_counter_does_not_replace_watering_counter(self):
        flow = CultivationFrames([plant('0/1', '1/1'), reward_popup(), plant('1/1', '1/1'),
                                  *no_rewards_end()])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.water_clicks, 1)
        for count in (None, 'O/1', '0/0', '1/2', '101'):
            with self.subTest(count=count):
                flow = CultivationFrames([plant(count, '0/1')])
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.events, [])

    def test_ambiguous_watering_counter_never_clicks(self):
        flow = CultivationFrames([plant('0/1') + [label('1/1', .82, .604)]])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [])

    def test_counter_allows_ocr_whitespace(self):
        flow = CultivationFrames([plant(' 1 / 1 '), *no_rewards_end()])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.water_clicks, 0)

    def test_unknown_page_or_missing_plant_marker_cannot_water(self):
        for missing in ('盛放值：12(+4/天)', '栽培天数', '生长阶段', '浇灌'):
            with self.subTest(missing=missing):
                boxes = [box for box in plant('0/1') if box.name != missing]
                flow = CultivationFrames([boxes])
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.water_clicks, 0)
                self.assertEqual(flow.events, [])

    def test_overlay_plant_labels_are_not_actual_plant_page(self):
        flow = CultivationFrames([overlay(selected=True) + [label('0/1', .811, .604)]])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [('click', '前往')])

    def test_foreign_go_button_on_overlay_is_not_clicked(self):
        boxes = overlay(selected=True)
        boxes = [box for box in boxes if box.name != '前往'] + [label('前往', .20, .80)]
        flow = CultivationFrames([boxes])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [])

    def test_unknown_page_does_not_send_f2(self):
        flow = CultivationFrames([[label('F2', .705, .091)]])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [])

    def test_navigation_retries_f2_only_three_times_on_confirmed_world(self):
        flow = CultivationFrames([world()])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [('key', 'f2')] * 3)
        self.assertEqual(flow.task.next_frame.call_count, flow.task.cultivation_max_frames)

    def test_actual_leaf_icon_ocr_prefix_does_not_block_cultivation_tab(self):
        for title in ('上栽培', '工栽培'):
            with self.subTest(title=title):
                first = overlay()
                next(box for box in first if box.name == '栽培').name = title
                second = overlay(selected=True)
                next(box for box in second if box.name == '栽培').name = title
                flow = CultivationFrames([first, second, plant(), *no_rewards_end()])
                self.assertIs(flow.run(), True)
                self.assertEqual(flow.events[:2], [('click', title), ('click', '前往')])

    def test_partial_overlay_prevents_f2_toggle_retry(self):
        flow = CultivationFrames([world(), world(), world() + [label('逸趣事件', .2, .179)]])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [('key', 'f2')])

    def test_stuck_animation_never_waters_twice_and_idle_zero_retries_boundedly(self):
        # While watering animation is active, never click again.
        anim = CultivationFrames([plant('0/1'), [label('浇灌中', .812, .508)]])
        self.assertIs(anim.run(), False)
        self.assertEqual(anim.water_clicks, 1)
        self.assertEqual(anim.events, [('click', (.812, .508))])

        # When completely stuck on idle 0/1 with zero feedback, retries are bounded to 3.
        idle = CultivationFrames([plant('0/1'), plant('0/1')])
        self.assertIs(idle.run(), False)
        self.assertEqual(idle.water_clicks, 3)

    def test_swallowed_first_water_click_retries_after_settle_and_completes(self):
        # First click after F2 -> 前往 teleport is swallowed by camera transition (stays on 0/1
        # for 5 frames); bounded retry clicks again and completes watering + reward check.
        flow = CultivationFrames([
            plant('0/1'),
            plant('0/1'), plant('0/1'), plant('0/1'), plant('0/1'), plant('0/1'),
            reward_popup(), plant(), *no_rewards_end(),
        ])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.water_clicks, 2)

    def test_reward_popup_without_final_one_of_one_is_failure(self):
        for count in ('0/1', None):
            with self.subTest(count=count):
                flow = CultivationFrames([plant('0/1'), reward_popup(), plant(count)])
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.events, [('click', (.812, .508)), ('click', '点击空白处关闭')])

    def test_counter_transition_without_observed_watering_reward_is_unconfirmed(self):
        flow = CultivationFrames([plant('0/1'), plant()])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [('click', (.812, .508))])

    def test_unrelated_popup_does_not_expose_background_water_button(self):
        flow = CultivationFrames([plant('0/1') + reward_popup('提示')])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [])

    def test_stuck_reward_close_is_bounded(self):
        flow = CultivationFrames([plant('0/1'), reward_popup()])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.water_clicks, 1)
        self.assertEqual(flow.events.count(('click', '点击空白处关闭')), 3)

    def test_gift_description_is_not_a_click_target(self):
        flow = CultivationFrames([plant(), planting_rewards(available=True), reward_popup(), *no_rewards_end()])
        self.assertIs(flow.run(), True)
        self.assertNotIn(('click', '当前存在可领取的奖励'), flow.events)
        self.assertIn(('click', (.036, .934)), flow.events)

    def test_wrong_reward_page_does_not_claim(self):
        for boxes in ([label('键领取', .724, .789)],
                      [label('种植奖励', .499, .186), label('键领取', .724, .789)]):
            with self.subTest(labels=[box.name for box in boxes]):
                flow = CultivationFrames([plant(), boxes])
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.events, [('click', (.036, .934))])

    def test_planting_reward_claim_accepts_observed_ocr_variants(self):
        for name in ('键领取', '一键领取'):
            with self.subTest(name=name):
                flow = CultivationFrames([plant(), planting_rewards(available=True, claim_name=name),
                                          reward_popup(), *no_rewards_end()])
                self.assertIs(flow.run(), True)
                self.assertIn(('click', name), flow.events)

    def test_planting_reward_never_retries_claim_without_feedback(self):
        flow = CultivationFrames([plant(), planting_rewards(available=True)])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [('click', (.036, .934)), ('click', '键领取')])

    def test_disappearing_claim_without_reward_popup_is_unconfirmed(self):
        flow = CultivationFrames([plant(), planting_rewards(available=True), planting_rewards()])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [('click', (.036, .934)), ('click', '键领取')])

    def test_planting_reward_requires_claim_button_disappearance(self):
        flow = CultivationFrames([plant(), planting_rewards(available=True), reward_popup(),
                                  planting_rewards(available=True)])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events.count(('click', '键领取')), 1)
        self.assertNotIn(('click', (.783, .184)), flow.events)

    def test_empty_reward_frame_must_stabilize_before_closing(self):
        flow = CultivationFrames([plant(), planting_rewards(), planting_rewards(available=True),
                                  reward_popup(), *no_rewards_end()])
        self.assertIs(flow.run(), True)
        self.assertIn(('click', '键领取'), flow.events)

    def test_modal_closed_without_verified_plant_page_is_failure(self):
        flow = CultivationFrames([plant(), planting_rewards(), planting_rewards(), []])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [('click', (.036, .934)), ('click', (.783, .184))])

    def test_cancellation_propagates_unchanged(self):
        flow = CultivationFrames([plant()])
        cancelled = TaskDisabledException()
        flow.task.next_frame.side_effect = cancelled
        with self.assertRaises(TaskDisabledException) as raised:
            flow.run()
        self.assertIs(raised.exception, cancelled)
        flow.task.screenshot.assert_not_called()

    def test_timeout_during_ocr_prevents_stale_click(self):
        flow = CultivationFrames([plant('0/1')])
        with patch('src.tasks.CultivationMixin.time.monotonic', side_effect=[0, 0, 121]):
            self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [])

    def test_harvest_clicks_go_on_f2_then_harvest_on_plant_page_and_waters(self):
        frames = [
            world(), world(),
            overlay(), overlay_harvest(),
            [label('资源加载中', .5, .5)],
            plant_harvest(),
            reward_popup(),
            world(), world(),
            overlay(),
            overlay_unplanted(),
            [label('资源加载中', .5, .5)],
            seed_picker(),
            [label('资源加载中', .5, .5)],
            plant('0/1'),
            reward_popup(),
            plant(),
            *no_rewards_end(),
        ]
        flow = CultivationFrames(frames)
        self.assertIs(flow.run(), True)
        self.assertNotIn(('click', '花朵可收获'), flow.events)
        self.assertEqual(flow.events, [
            ('key', 'f2'), ('click', '栽培'),
            ('click', '前往'), ('click', '收获'), ('click', '点击空白处关闭'),
            ('key', 'f2'), ('click', '栽培'),
            ('click', '前往'), ('click', '确认'),
            ('click', (.812, .508)), ('click', '点击空白处关闭'),
            ('click', (.036, .934)), ('click', (.783, .184)),
        ])

    def test_harvest_handles_close_only_banner_fallback_button_and_seed_card_pick(self):
        frames = [
            world(), world(),
            overlay_harvest(),
            plant_harvest(include_button_text=False),  # fallback to 获得【三色堇】
            [label('确认', .60, .68)],                 # optional harvest confirmation dialog
            [label('点击空白处关闭', .50, .90)],         # harvest popup without 获得道具 title
            world(), world(),                          # auto-left plant interaction -> reopen F2
            overlay(),                                 # reopened on wrong tab -> switch to 栽培
            overlay_unplanted(),
            seed_picker(),                             # 1st direct confirm
            seed_picker(), seed_picker(),              # unexpected stay -> pick flower card
            seed_picker(),                             # confirm after picking flower
            plant('0/1'),
            reward_popup(),
            plant(),
            *no_rewards_end(),
        ]
        flow = CultivationFrames(frames)
        self.assertIs(flow.run(), True)
        self.assertNotIn(('click', '花朵可收获'), flow.events)
        self.assertEqual(flow.events, [
            ('key', 'f2'),
            ('click', '前往'), ('click', '获得【三色堇】'), ('click', '确认'), ('click', '点击空白处关闭'),
            ('key', 'f2'), ('click', '栽培'), ('click', '前往'),
            ('click', '确认'), ('click', '成熟后可收获【三色堇】'), ('click', '确认'),
            ('click', (.812, .508)), ('click', '点击空白处关闭'),
            ('click', (.036, .934)), ('click', (.783, .184)),
        ])

    def test_harvest_f2_banner_is_never_clicked_directly(self):
        # If 前往 is missing on F2 harvestable tab, never click the status banner 花朵可收获.
        no_go = [b for b in overlay_harvest() if b.name != '前往']
        flow = CultivationFrames([no_go])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [])

    def test_planting_unexpected_world_return_reopens_f2_and_recovers_watering(self):
        frames = [
            overlay_unplanted(),
            seed_picker(),
            world(), world(),  # unexpected return to world after confirming seed
            overlay(), overlay(selected=True),
            plant('0/1'),
            reward_popup(),
            plant(),
            *no_rewards_end(),
        ]
        flow = CultivationFrames(frames)
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.events, [
            ('click', '前往'), ('click', '确认'),
            ('key', 'f2'), ('click', '栽培'), ('click', '前往'),
            ('click', (.812, .508)), ('click', '点击空白处关闭'),
            ('click', (.036, .934)), ('click', (.783, .184)),
        ])

    def test_seed_picker_with_payment_or_cancel_never_clicks_confirm(self):
        for danger in ('购买', '取消', '坍塌晶条'):
            with self.subTest(danger=danger):
                flow = CultivationFrames([seed_picker(extra=[label(danger, .5, .6)])])
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.events, [])


if __name__ == '__main__':
    unittest.main()
