"""The recorded meal dialogue with timed animations and deliberately lost input."""

import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from ok import Box
from ok.task.exceptions import TaskDisabledException

from src.tasks.FoodStatusMixin import FoodStatusMixin


FIXTURE = Path(__file__).parent / 'fixtures/food_result/meal_dialogue.ocr.json'
WIDTH, HEIGHT = 1918, 1053


def label(name, x=.5, y=.4):
    return Box(round(x * WIDTH) - 40, round(y * HEIGHT) - 12, 80, 24, name=name)


def recorded_choices(width=WIDTH, height=HEIGHT):
    data = json.loads(FIXTURE.read_text(encoding='utf-8'))
    return [Box(round(row['x'] * width / data['width']),
                round(row['y'] * height / data['height']),
                round(row['width'] * width / data['width']),
                round(row['height'] * height / data['height']), name=row['name'])
            for row in data['records']]


class MealFlow(FoodStatusMixin):
    width, height = WIDTH, HEIGHT

    def __init__(self, *, accept_skip=1, choices=False, accept_choice=1,
                 result_at=None, visible_skip=True, skip_dialog=False,
                 accept_skip_confirmation=1):
        self.now = 0.
        self.frame_number = 0
        self.phase = 'animation'
        self.accept_skip = accept_skip
        self.show_choices = choices
        self.accept_choice = accept_choice
        self.result_at = result_at
        self.visible_skip = visible_skip
        self.skip_dialog = skip_dialog
        self.accept_skip_confirmation = accept_skip_confirmation
        self.skip_count = self.choice_count = self.skip_confirm_count = 0
        self.actions = []
        self.overlay = None
        self.boxes = []
        self.screenshot = Mock()
        self.back = Mock(side_effect=AssertionError('Meal animation must not use ESC'))
        self.send_key = Mock(side_effect=AssertionError('Meal animation must not send keys'))

    def is_adb(self):
        return False

    def sleep(self, seconds):
        self.now += seconds

    def next_frame(self):
        self.now += .05
        self.frame_number += 1
        if self.result_at is not None and self.now >= self.result_at and self.phase != 'world':
            self.phase = 'result'
        if self.phase == 'choices':
            self.boxes = recorded_choices()
        elif self.phase == 'result':
            self.boxes = [label('用餐效果', .45, .34), label('前往战役', .51, .68),
                          label('确认', .69, .68)]
        elif self.phase == 'world':
            self.boxes = [label('Esc', .03, .08)]
        elif self.phase == 'skip-confirm':
            self.boxes = [label('是否跳过本段动画？'), label('确认', .65, .67),
                          label('取消', .35, .67)]
        else:
            self.boxes = [label('自动', .89, .04)]
            if self.visible_skip:
                self.boxes += [label('跳过', .95, .04)]
        if self.overlay:
            self.boxes += [label(self.overlay)]

    def ocr(self):
        return self.boxes

    def _food_is_world(self, boxes):
        return self.phase == 'world' and not self.overlay

    def click(self, box, *, after_sleep=0):
        self.actions.append((box.name, self.now, self.frame_number))
        if box.name == '跳过':
            self.skip_count += 1
            if self.phase == 'choices':
                pass  # The recorded selection can block further skipping.
            elif self.skip_dialog:
                self.phase = 'skip-confirm'
            elif self.accept_skip is not None and self.skip_count >= self.accept_skip:
                self.phase = 'choices' if self.show_choices and not self.choice_count else 'result'
        elif box.name in ('感觉还行。', '整体不错。'):
            self.choice_count += 1
            if self.accept_choice is not None and self.choice_count >= self.accept_choice:
                self.phase = 'animation'
        elif box.name == '确认':
            if self.phase == 'skip-confirm':
                self.skip_confirm_count += 1
                if self.skip_confirm_count >= self.accept_skip_confirmation:
                    self.phase = 'result'
            elif self.phase == 'result':
                self.phase = 'world'
        self.sleep(after_sleep)

    def run(self):
        with patch('src.tasks.FoodStatusMixin.time.monotonic', side_effect=lambda: self.now):
            return self._food_finish_result(is_drink=False)

    @property
    def clicks(self):
        return [event[0] for event in self.actions]


class TestFoodMealAnimation(unittest.TestCase):
    def test_decorated_animation_controls_still_find_numbered_meal_choices(self):
        boxes = recorded_choices()
        for box in boxes:
            if box.name in ('跳过', '自动'):
                box.name = "【 " + box.name + " 】'"
        self.assertEqual([number for number, _ in MealFlow()._food_meal_choices(boxes)], [1, 2])

    def test_fifth_skip_can_succeed_without_returning_home_or_reinviting(self):
        flow = MealFlow(accept_skip=5)
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks, ['跳过'] * 5 + ['确认'])
        skips = [event for event in flow.actions if event[0] == '跳过']
        self.assertTrue(all(b[1] - a[1] >= 3 for a, b in zip(skips, skips[1:])))
        self.assertEqual(len({event[2] for event in flow.actions}), len(flow.actions))

    def test_ignored_skips_still_wait_for_natural_result_after_original_failure_time(self):
        flow = MealFlow(accept_skip=None, result_at=45)
        self.assertTrue(flow.run())
        self.assertEqual(flow.skip_count, 8)
        self.assertGreater(flow.actions[-1][1], 45)
        flow.back.assert_not_called()

    def test_animation_without_skip_can_finish_naturally(self):
        flow = MealFlow(visible_skip=False, result_at=38)
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks, ['确认'])

    def test_recorded_numbered_answers_unblock_animation_before_next_skip(self):
        flow = MealFlow(choices=True)
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks, ['跳过', '感觉还行。', '跳过', '确认'])

    def test_lost_answer_retries_same_answer_not_another_option(self):
        flow = MealFlow(choices=True, accept_choice=3)
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks, ['跳过'] + ['感觉还行。'] * 3 + ['跳过', '确认'])
        attempts = [event for event in flow.actions if event[0] == '感觉还行。']
        self.assertTrue(all(b[1] - a[1] >= 1.5 for a, b in zip(attempts, attempts[1:])))

    def test_answer_attempts_are_bounded_and_then_still_allow_natural_result(self):
        flow = MealFlow(choices=True, accept_choice=None, result_at=40)
        self.assertTrue(flow.run())
        self.assertEqual(flow.choice_count, 4)
        self.assertNotIn('整体不错。', flow.clicks)

    def test_own_skip_confirmation_with_cancel_retries_before_result_confirmation(self):
        flow = MealFlow(skip_dialog=True, accept_skip_confirmation=3)
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks, ['跳过'] + ['确认'] * 4)
        self.assertEqual(flow.skip_confirm_count, 3)

    def test_unowned_skip_confirmation_is_not_clicked(self):
        flow = MealFlow()
        flow.phase = 'skip-confirm'
        self.assertFalse(flow.run())
        self.assertEqual(flow.clicks, [])

    def test_payment_after_skip_never_authorizes_confirmation(self):
        flow = MealFlow(skip_dialog=True)
        original = flow.next_frame

        def capture():
            original()
            if flow.phase == 'skip-confirm':
                flow.boxes.append(label('需要消耗100坍塌晶条'))

        flow.next_frame = capture
        self.assertFalse(flow.run())
        self.assertEqual(flow.clicks, ['跳过'])

    def test_notice_or_unknown_confirmation_blocks_background_answers_and_skip(self):
        for overlay in ('系统公告', '确认', '请选择奖励'):
            with self.subTest(overlay=overlay):
                flow = MealFlow()
                flow.phase = 'choices'
                flow.overlay = overlay
                self.assertFalse(flow.run())
                self.assertEqual(flow.clicks, [])

    def test_stuck_animation_uses_shared_timeout_without_escape(self):
        flow = MealFlow(accept_skip=None)
        self.assertFalse(flow.run())
        self.assertGreaterEqual(flow.now, 120)
        self.assertLess(flow.now, 121)
        self.assertEqual(flow.skip_count, 8)
        flow.back.assert_not_called()

    def test_cancel_before_skip_or_answer_does_not_emit_input(self):
        for phase in ('animation', 'choices'):
            with self.subTest(phase=phase):
                flow = MealFlow()
                flow.phase = phase
                original = flow.sleep

                def sleep(seconds):
                    if seconds == .01:
                        raise TaskDisabledException()
                    original(seconds)

                flow.sleep = sleep
                with self.assertRaises(TaskDisabledException):
                    flow.run()
                self.assertEqual(flow.clicks, [])

    def test_deadline_expiring_at_preclick_checkpoint_does_not_emit_input(self):
        flow = MealFlow()
        original = flow.sleep

        def sleep(seconds):
            original(121 if seconds == .01 else seconds)

        flow.sleep = sleep
        self.assertFalse(flow.run())
        self.assertEqual(flow.clicks, [])

    def test_real_ocr_answer_rows_scale_without_character_or_subtitle_matching(self):
        for width, height in ((WIDTH, HEIGHT), (1280, 720), (2560, 1440)):
            with self.subTest(size=(width, height)):
                flow = MealFlow()
                flow.width, flow.height = width, height
                self.assertEqual([answer.name for _, answer in flow._food_meal_choices(
                    recorded_choices(width, height))], ['感觉还行。', '整体不错。'])

    def test_single_number_duplicate_number_or_unpaired_text_is_not_a_dialogue(self):
        boxes = recorded_choices()
        flow = MealFlow()
        for changed in ([box for box in boxes if box.name != '2'],
                        boxes + [next(box for box in boxes if box.name == '1')],
                        [box for box in boxes if box.name != '整体不错。']):
            self.assertEqual(flow._food_meal_choices(changed), [])

    def test_speech_bubble_noise_next_to_choice_number_does_not_drop_answer_row(self):
        boxes = recorded_choices() + [
            Box(round(.693 * WIDTH), round(.654 * HEIGHT), round(.021 * WIDTH), round(.027 * HEIGHT), name='一'),
            Box(round(.692 * WIDTH), round(.720 * HEIGHT), round(.041 * WIDTH), round(.030 * HEIGHT), name='一：'),
        ]
        flow = MealFlow()
        self.assertEqual(
            [(number, answer.name) for number, answer in flow._food_meal_choices(boxes)],
            [(1, '感觉还行。'), (2, '整体不错。')],
        )

    def test_4k_missing_choice_number_and_icon_prefixed_auto_skip_complete_meal(self):
        # Reproduce the 2026-12-19 3838x2133 failure: full-frame OCR merges the
        # top-right controls as 'C自动跳过', drops '[1]', and reads the bubble as '一：'.
        width, height = 3838, 2133
        merged_skip = Box(3274, 55, 476, 67, name='C自动跳过')
        crop_skip = Box(3634, 55, 114, 67, name='跳过')
        num_1 = Box(2526, 1403, 42, 50, name='1')
        num_2 = Box(2519, 1537, 52, 59, name='2')
        ans_1 = Box(2790, 1383, 225, 77, name='感觉还行。')
        ans_2 = Box(2787, 1533, 223, 67, name='整体不错。')
        bubble_2 = Box(2655, 1533, 160, 67, name='一：')
        full_choices = [merged_skip, ans_1, num_2, bubble_2, ans_2]
        full_dialogue = [merged_skip, Box(1839, 1721, 156, 90, name='莱娜'),
                         Box(1667, 1835, 500, 67, name='下次我会尝试把它做得更好吃的！')]
        result = [
            Box(round(.45 * width) - 40, round(.34 * height) - 12, 80, 24, name='用餐效果'),
            Box(round(.51 * width) - 40, round(.68 * height) - 12, 80, 24, name='前往战役'),
            Box(round(.69 * width) - 40, round(.68 * height) - 12, 80, 24, name='确认'),
        ]
        world = [Box(round(.03 * width) - 40, round(.08 * height) - 12, 80, 24, name='Esc')]

        flow = MealFlow(choices=True)
        flow.width, flow.height = width, height
        flow.frame = object()
        flow.phase = 'choices'
        crop_regions = []

        def next_frame():
            flow.now += .05
            flow.frame_number += 1
            if flow.phase == 'choices':
                flow.boxes = full_choices
            elif flow.phase == 'animation':
                flow.boxes = full_dialogue
            elif flow.phase == 'result':
                flow.boxes = result
            else:
                flow.boxes = world

        def ocr(*region, **kwargs):
            if not region:
                return flow.boxes
            self.assertIs(kwargs['frame'], flow.frame)
            crop_regions.append(region)
            if region[0] < .8:
                return [num_1, num_2]
            return [crop_skip]

        flow.next_frame = next_frame
        flow.ocr = ocr
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks, ['感觉还行。', '跳过', '确认'])
        self.assertTrue(any(region[0] == .62 for region in crop_regions))
        self.assertTrue(any(region[0] == .94 for region in crop_regions))

    def test_choice_band_recheck_is_skipped_on_plain_dialogue_without_right_side_answers(self):
        flow = MealFlow()
        flow.frame = object()
        flow.ocr = Mock(side_effect=AssertionError('Plain dialogue must not re-read choice strip'))
        boxes = [label('C自动跳过', .915, .04), label('莱娜', .5, .83),
                 label('嘿嘿嘿，下次我会尝试把它做得更好吃的！', .5, .875)]
        self.assertEqual(flow._food_meal_choices(boxes), [])
        flow.ocr.assert_not_called()


if __name__ == '__main__':
    unittest.main()
