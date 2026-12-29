"""Recorded tea/meal backgrounds must survive the blur-rejection guard."""

from pathlib import Path
from types import SimpleNamespace
import unittest

import cv2
import numpy as np

from src.tasks.ActivityCornerNavigationMixin import ActivityCornerNavigationMixin


class TestActivityCornerBlur(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(__file__).parent / 'fixtures' / 'activity_corner'
        cls.frames = {name: cv2.imread(str(folder / (name + '.png')))
                      for name in ('tea_scene', 'meal_scene')}
        if any(frame is None for frame in cls.frames.values()):
            raise AssertionError('Recorded activity-corner scene missing')

    def test_recorded_sharp_scenes_remain_valid_stability_samples(self):
        for name, frame in self.frames.items():
            with self.subTest(scene=name):
                self.assertTrue(ActivityCornerNavigationMixin._corner_frame_valid(frame))
                self.assertGreaterEqual(ActivityCornerNavigationMixin._corner_similarity(frame, frame), .99)

    def test_large_change_on_right_cannot_be_hidden_by_unchanged_left(self):
        for name, frame in self.frames.items():
            with self.subTest(scene=name):
                changed = frame.copy()
                changed[:, frame.shape[1] // 2:] = 255 - changed[:, frame.shape[1] // 2:]
                self.assertLessEqual(ActivityCornerNavigationMixin._corner_similarity(frame, changed), .90)

    def test_left_half_changes_preserve_right_similarity_at_native_and_4k_sizes(self):
        for name, recorded in self.frames.items():
            for size in ((640, 360), (3838, 2133)):
                with self.subTest(scene=name, size=size):
                    frame = cv2.resize(recorded, size, interpolation=cv2.INTER_CUBIC)
                    changed = frame.copy()
                    changed[:, :size[0] // 2] = 255 - changed[:, :size[0] // 2]
                    self.assertGreaterEqual(ActivityCornerNavigationMixin._corner_similarity(frame, changed), .99)

    def test_strong_blur_cannot_become_wall_stability(self):
        for name, frame in self.frames.items():
            with self.subTest(scene=name):
                blurred = cv2.GaussianBlur(frame, (35, 35), 12)
                # It retains contrast and passes the general frame check;
                # only the scenery-detail guard rejects this false evidence.
                self.assertTrue(ActivityCornerNavigationMixin._corner_frame_valid(blurred))
                self.assertIsNone(ActivityCornerNavigationMixin._corner_similarity(blurred, blurred))

    def test_sharp_to_blurred_transition_is_not_movement_evidence(self):
        for name, frame in self.frames.items():
            with self.subTest(scene=name):
                blurred = cv2.GaussianBlur(frame, (35, 35), 12)
                self.assertIsNone(ActivityCornerNavigationMixin._corner_similarity(frame, blurred))
                self.assertIsNone(ActivityCornerNavigationMixin._corner_similarity(blurred, frame))

    def test_dimmer_real_scenes_keep_enough_detail(self):
        for name, frame in self.frames.items():
            with self.subTest(scene=name):
                dimmer = np.round(frame.astype(np.float32) * .6).astype(np.uint8)
                self.assertGreaterEqual(ActivityCornerNavigationMixin._corner_similarity(dimmer, dimmer), .99)

    def test_uniform_lighting_offset_does_not_become_motion(self):
        for name, frame in self.frames.items():
            with self.subTest(scene=name):
                brighter = np.clip(frame.astype(np.int16) + 10, 0, 255).astype(np.uint8)
                self.assertGreaterEqual(ActivityCornerNavigationMixin._corner_similarity(frame, brighter), .90)

    def test_stationary_recorded_scenes_tolerate_sensor_noise_and_brightness(self):
        random = np.random.default_rng(60927)
        for name, frame in self.frames.items():
            for sigma in (2, 8):
                with self.subTest(scene=name, noise_sigma=sigma):
                    changed = np.clip(frame.astype(np.float32) + 5
                                      + random.normal(0, sigma, frame.shape), 0, 255).astype(np.uint8)
                    self.assertGreaterEqual(ActivityCornerNavigationMixin._corner_similarity(frame, changed), .90)

    def test_loading_overlay_blocks_a_visible_lounge_world(self):
        task = ActivityCornerNavigationMixin()
        task.width, task.height = 640, 360

        def label(text, x, y):
            return SimpleNamespace(name=text, x=x * 640 - 8, y=y * 360 - 4, width=16, height=8)

        world = [label('Esc', .03, .09), label('F1', .63, .09),
                 label('F2', .70, .09), label('F3', .76, .09), label('休憩大厅', .1, .15)]
        self.assertTrue(task._activity_nav_is_world(world))
        for overlay in ('移动中', '加载中', '正在移动中...', '场景加载中'):
            with self.subTest(overlay=overlay):
                self.assertFalse(task._activity_nav_is_world(world + [label(overlay, .5, .5)]))


if __name__ == '__main__':
    unittest.main()
