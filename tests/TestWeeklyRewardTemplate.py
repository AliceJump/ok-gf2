"""The PC template is exercised as pixels, including duplicate controls."""

import unittest

import cv2
import numpy as np

from src.tasks.WeeklyRewardMixin import max_count_template, weekly_max_control


class TestWeeklyRewardTemplate(unittest.TestCase):
    def frame(self, scale=1, copies=1, border_color=None, position=(800, 350)):
        template = max_count_template().copy()
        self.assertIsNotNone(template)
        if border_color is not None:
            green = cv2.inRange(template, (0, 200, 0), (100, 255, 100)) > 0
            template[green] = border_color
        frame = np.zeros((round(720 * scale), round(1280 * scale), 3), dtype=np.uint8)
        icon = cv2.resize(template, (round(template.shape[1] * scale), round(template.shape[0] * scale)))
        for offset in range(copies):
            x, y = round((position[0] + 100 * offset) * scale), round(position[1] * scale)
            frame[y:y + icon.shape[0], x:x + icon.shape[1]] = icon
        return frame

    def test_real_template_at_multiple_resolutions(self):
        for scale in (1, 1.5, 2):
            with self.subTest(scale=scale):
                target = weekly_max_control(self.frame(scale))
                self.assertIsNotNone(target)
                self.assertAlmostEqual(target.x / scale, 800, delta=3)

    def test_two_icons_rejected(self):
        self.assertIsNone(weekly_max_control(self.frame(copies=2)))

    def test_maximum_button_keeps_its_shape_in_tall_and_wide_windows(self):
        original = max_count_template()
        for width, height in ((1280, 720), (1600, 1200), (1920, 1200),
                              (2560, 1080), (3440, 1440), (3840, 2160)):
            with self.subTest(size=(width, height)):
                scale = min(width / 1280, height / 720)
                icon = cv2.resize(original, None, fx=scale, fy=scale)
                frame = np.zeros((height, width, 3), np.uint8)
                x, y = round(width * .6), round(height * .5)
                frame[y:y + icon.shape[0], x:x + icon.shape[1]] = icon
                target = weekly_max_control(frame)
                self.assertIsNotNone(target)
                self.assertAlmostEqual(target.x, x, delta=3)
                self.assertAlmostEqual(target.y, y, delta=3)

    def test_green_annotation_border_is_ignored_at_fractional_scale(self):
        for color in ((0, 0, 0), (255, 255, 255), (180, 50, 120)):
            for scale in (1, 1.5, 2):
                with self.subTest(color=color, scale=scale):
                    target = weekly_max_control(self.frame(scale, border_color=color))
                    self.assertIsNotNone(target)
                    self.assertAlmostEqual(target.x / scale, 800, delta=3)

    def test_invalid_blank_and_unrelated_frames_rejected(self):
        self.assertIsNone(weekly_max_control(None))
        self.assertIsNone(weekly_max_control(np.zeros((720, 1280, 3), dtype=np.uint8)))
        self.assertIsNone(weekly_max_control(np.full((720, 1280, 3), 190, dtype=np.uint8)))

    def test_effective_pc_roi_includes_its_new_top_left_boundary(self):
        for position in ((221, 101), (235, 350)):
            for scale in (1, 1.5, 2):
                with self.subTest(position=position, scale=scale):
                    target = weekly_max_control(self.frame(scale, position=position))
                    self.assertIsNotNone(target)
                    self.assertAlmostEqual(target.x / scale, position[0], delta=3)

    def test_only_base_roi_right_edge_is_rejected_by_pc_override(self):
        for scale in (1, 1.5, 2):
            with self.subTest(scale=scale):
                self.assertIsNone(weekly_max_control(self.frame(scale, position=(990, 350))))

    def test_outside_pc_top_left_and_bottom_is_rejected(self):
        template = max_count_template()
        for position in ((221 - template.shape[1] - 2, 350),
                         (600, 101 - template.shape[0] - 2), (600, 604)):
            with self.subTest(position=position):
                self.assertIsNone(weekly_max_control(self.frame(position=position)))


if __name__ == '__main__':
    unittest.main()
