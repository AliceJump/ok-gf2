"""Minute-scale frozen-loop evidence without game input or real waiting."""

from types import SimpleNamespace
import unittest

import cv2
import numpy as np

from src.tasks.NativeLoopProgress import NativeLoopProgressTracker


def label(text, x=.2, y=.1, width=.15):
    return SimpleNamespace(name=text, x=x * 640, y=y * 360,
                           width=width * 640, height=.04 * 360)


class TestNativeLoopProgress(unittest.TestCase):
    def setUp(self):
        self.tracker = NativeLoopProgressTracker()
        rng = np.random.default_rng(21)
        base = rng.integers(20, 230, (180, 320), dtype=np.uint8)
        self.frame = cv2.cvtColor(cv2.resize(base, (640, 360)), cv2.COLOR_GRAY2BGR)
        self.boxes = [label('105/07回合'), label('HP84%', .6, .3), label('32', .94, .15, .03)]

    def sample(self, time, boxes=None, frame=None):
        return self.tracker.observe(self.frame if frame is None else frame,
                                    self.boxes if boxes is None else boxes, time)

    def test_six_identical_samples_spanning_five_minutes_are_required(self):
        for minute in range(5):
            self.assertFalse(self.sample(minute * 60))
        self.assertTrue(self.sample(300))
        self.assertEqual(self.tracker.evidence['elapsed'], 300)
        self.assertEqual(self.tracker.evidence['sample_count'], 6)
        self.assertEqual(self.tracker.evidence['reason'], 'stalled')

    def test_frequent_monitor_calls_do_not_accelerate_the_sampling(self):
        for second in range(300):
            self.assertFalse(self.sample(second))
        self.assertTrue(self.sample(300))
        self.assertEqual(self.tracker.evidence['sample_count'], 6)

    def test_due_avoids_intermediate_frame_access_and_samples_once_per_minute(self):
        self.assertTrue(self.tracker.due(0))
        self.sample(0)
        self.assertFalse(self.tracker.due(59.999))
        self.assertTrue(self.tracker.due(60))
        # Invalid placeholder is never evaluated before the next due sample.
        self.assertFalse(self.tracker.observe(None, [], 59))
        self.assertEqual(self.tracker.evidence['sample_count'], 1)

    def test_long_battle_with_changing_numbers_never_stalls(self):
        for minute in range(120):
            self.assertFalse(self.sample(minute * 60, [label(f'{minute}/200回合')]))
        self.assertEqual(self.tracker.evidence['sample_count'], 1)

    def test_any_changed_number_resets_even_if_round_number_is_unchanged(self):
        for replacement in (label('HP83%', .6, .3), label('HP85%', .6, .3), label('伤害125', .6, .3)):
            with self.subTest(value=replacement.name):
                self.tracker.reset()
                for minute in range(5):
                    self.sample(minute * 60)
                self.assertFalse(self.sample(300, [self.boxes[0], replacement, self.boxes[2]]))
                self.assertEqual(self.tracker.evidence['reason'], 'numbers_changed')
                self.assertEqual(self.tracker.evidence['sample_count'], 1)

    def test_bare_numbers_resources_speed_and_hp_all_participate(self):
        boxes = [label('体力120/240'), label('x2800', .6, .3), label('84%', .6, .4), label('32', .8, .4)]
        for index in range(len(boxes)):
            with self.subTest(index=index):
                self.tracker.reset()
                self.sample(0, boxes)
                changed = list(boxes)
                item = boxes[index]
                changed[index] = SimpleNamespace(**vars(item), )
                changed[index].name += '9'
                self.assertFalse(self.sample(60, changed))
                self.assertEqual(self.tracker.evidence['reason'], 'numbers_changed')

    def test_all_numeric_tokens_in_one_ocr_line_are_kept(self):
        self.sample(0, [label('击杀0/3 伤害50 x2')])
        self.assertEqual([number[0] for number in self.tracker.evidence['numbers']], ['0/3', '50', '2'])
        self.assertFalse(self.sample(60, [label('击杀0/3 伤害51 x2')]))
        self.assertEqual(self.tracker.evidence['reason'], 'numbers_changed')

    def test_number_addition_and_disappearance_restart_evidence(self):
        for changed in (self.boxes[:-1], self.boxes + [label('15', .7, .5)]):
            self.tracker.reset()
            self.sample(0)
            self.assertFalse(self.sample(60, changed))
            self.assertEqual(self.tracker.evidence['reason'], 'numbers_changed')

    def test_missing_all_numbers_resets_without_establishing_a_baseline(self):
        self.sample(0)
        self.assertFalse(self.sample(60, [label('循环进行中——')]))
        self.assertEqual(self.tracker.evidence['sample_count'], 0)
        self.assertEqual(self.tracker.evidence['reason'], 'missing_numbers')
        self.sample(120)
        self.assertEqual(self.tracker.evidence['sample_count'], 1)

    def test_moving_number_over_one_percent_of_screen_resets(self):
        self.sample(0, [label('12', .2)])
        self.assertFalse(self.sample(60, [label('12', .212)]))
        self.assertEqual(self.tracker.evidence['reason'], 'numbers_changed')

    def test_small_ocr_box_jitter_is_allowed(self):
        for minute in range(6):
            result = self.sample(minute * 60, [label('12', .2 + (minute % 2) * .003)])
        self.assertTrue(result)

    def test_number_position_drift_must_also_match_the_original_sample(self):
        for minute in range(5):
            self.assertFalse(self.sample(minute * 60, [label('12', .2 + minute * .004)]))
        self.assertLessEqual(self.tracker.evidence['sample_count'], 2)

    def test_repeated_numbers_require_one_to_one_position_matches(self):
        first = [('12', .1, .1), ('12', .12, .1)]
        second = [('12', .105, .1), ('12', .5, .1)]
        self.assertFalse(self.tracker._same_numbers(first, second))
        self.assertTrue(self.tracker._same_numbers(first, list(reversed(first))))

    def test_ocr_order_does_not_change_all_number_matching(self):
        for minute in range(6):
            result = self.sample(minute * 60, list(reversed(self.boxes)) if minute % 2 else self.boxes)
        self.assertTrue(result)

    def test_bad_number_geometry_cannot_be_ignored(self):
        self.sample(0)
        self.assertFalse(self.sample(60, self.boxes + [SimpleNamespace(name='999')]))
        self.assertEqual(self.tracker.evidence['reason'], 'missing_numbers')

    def test_battle_scene_change_resets_unchanged_numbers(self):
        self.sample(0)
        changed = np.roll(self.frame, 60, axis=1)
        self.assertFalse(self.sample(60, frame=changed))
        self.assertEqual(self.tracker.evidence['reason'], 'scene_changed')

    def test_gradual_scene_change_must_match_original_and_previous_frames(self):
        original = self.frame.astype(np.float32)
        other = np.roll(original, 93, axis=1)
        reasons = []
        for minute in range(6):
            alpha = minute * .09
            changed = np.clip(original * (1 - alpha) + other * alpha, 0, 255).astype(np.uint8)
            self.assertFalse(self.sample(minute * 60, frame=changed))
            reasons.append(self.tracker.evidence['reason'])
        self.assertIn('scene_changed', reasons)

    def test_central_battle_changes_cannot_be_hidden_by_static_outer_hud(self):
        changed = self.frame.copy()
        changed[90:290, 130:510] = np.roll(changed[90:290, 130:510], 40, axis=1)
        self.sample(0)
        self.assertFalse(self.sample(60, frame=changed))
        self.assertEqual(self.tracker.evidence['reason'], 'scene_changed')

    def test_black_flat_and_invalid_frames_are_never_stall_evidence(self):
        for frame in (None, np.zeros_like(self.frame), np.full_like(self.frame, 100),
                      self.frame.astype(np.float32), self.frame[:20, :20], np.zeros((360, 640), np.uint8)):
            with self.subTest(shape=getattr(frame, 'shape', None)):
                self.tracker.reset()
                for minute in range(6):
                    self.assertFalse(self.tracker.observe(frame, self.boxes, minute * 60))
                self.assertEqual(self.tracker.evidence['reason'], 'invalid_frame')

    def test_empty_central_scene_with_visible_outer_hud_is_invalid(self):
        frame = self.frame.copy()
        frame[50:330, 50:590] = 0
        self.assertFalse(self.sample(0, frame=frame))
        self.assertEqual(self.tracker.evidence['reason'], 'invalid_frame')

    def test_pause_or_missing_samples_over_ninety_seconds_restart_the_clock(self):
        for minute in range(5):
            self.sample(minute * 60)
        self.assertFalse(self.sample(600))
        self.assertEqual(self.tracker.evidence['reason'], 'sampling_gap')
        self.assertEqual(self.tracker.evidence['elapsed'], 0)
        self.assertEqual(self.tracker.evidence['sample_count'], 1)

    def test_five_minutes_elapsed_without_six_samples_is_not_enough(self):
        for minute in range(5):
            self.assertFalse(self.sample(minute * 75))
        self.assertEqual(self.tracker.evidence['elapsed'], 300)
        self.assertTrue(self.sample(375))

    def test_clock_rollback_resets_instead_of_delaying_indefinitely(self):
        self.sample(300)
        self.assertTrue(self.tracker.due(100))
        self.assertFalse(self.sample(100))
        self.assertEqual(self.tracker.evidence['reason'], 'sampling_gap')

    def test_resolution_change_requires_a_fresh_baseline(self):
        self.sample(0)
        self.assertFalse(self.sample(60, frame=cv2.resize(self.frame, (1280, 720))))
        self.assertEqual(self.tracker.evidence['reason'], 'frame_size_changed')

    def test_frame_is_copied_so_capture_buffer_reuse_cannot_freeze_comparison(self):
        self.sample(0)
        self.frame[:] = np.roll(self.frame, 80, axis=1)
        self.assertFalse(self.sample(60))
        self.assertEqual(self.tracker.evidence['reason'], 'scene_changed')

    def test_reset_discards_previous_stall_and_exposes_no_mutable_evidence(self):
        for minute in range(6):
            self.sample(minute * 60)
        evidence = self.tracker.evidence
        evidence['sample_count'] = 999
        self.assertEqual(self.tracker.evidence['sample_count'], 6)
        self.tracker.reset()
        self.assertTrue(self.tracker.due(301))
        self.assertFalse(self.sample(301))
        self.assertEqual(self.tracker.evidence['sample_count'], 1)


if __name__ == '__main__':
    unittest.main()
