"""Recorded UI graphics in synthetic layouts that retain each glyph's shape."""

import unittest

import cv2
import numpy as np

from src.tasks.ActivityWorldRecognition import (
    has_activity_world_icons, has_dimmed_activity_world_icons,
)
from src.tasks.HomeNavigationRecognition import navigation_button
from src.tasks.UiGeometry import reference_frame
import TestActivityWorldRecognition as world_fixture
import TestHomeNavigation as home_fixture


SIZES = ((1280, 720), (1600, 1200), (1920, 1200), (2560, 1080),
         (3440, 1440), (3840, 2160))


def scaled_patch(image, scale):
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)


def world_layout(original, width, height):
    scale = min(width / 1920, height / 1080)
    frame = np.zeros((height, width, 3), np.uint8)
    left = scaled_patch(original[:88, :300], scale)
    right = scaled_patch(original[:88, 1300:1600], scale)
    frame[:left.shape[0], :left.shape[1]] = left
    x = width - round(620 * scale)
    frame[:right.shape[0], x:x + right.shape[1]] = right
    return frame


class TestAspectPreservingUi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        world_fixture.TestActivityWorldRecognition.setUpClass()
        cls.world = world_fixture.TestActivityWorldRecognition.world

    def test_top_world_graphics_remain_visible_in_tall_and_wide_layouts(self):
        for width, height in SIZES:
            with self.subTest(size=(width, height)):
                frame = world_layout(self.world, width, height)
                self.assertTrue(has_activity_world_icons(frame))
                self.assertFalse(has_dimmed_activity_world_icons(frame))

    def test_dimmed_world_is_still_an_overlay_at_every_aspect_ratio(self):
        for width, height in SIZES:
            with self.subTest(size=(width, height)):
                frame = np.round(world_layout(self.world, width, height) * .7).astype(np.uint8)
                self.assertFalse(has_activity_world_icons(frame))
                self.assertTrue(has_dimmed_activity_world_icons(frame))

    def test_missing_right_graphics_do_not_turn_a_wide_window_into_world(self):
        frame = world_layout(self.world, 3440, 1440)
        frame[:, 1720:] = 0
        self.assertFalse(has_activity_world_icons(frame))

    def test_home_glyph_stays_in_top_left_and_returns_native_click_coordinates(self):
        for theme in ('light', 'dark'):
            source = home_fixture.screen(theme)[:126, :307]
            for width, height in SIZES:
                with self.subTest(theme=theme, size=(width, height)):
                    scale = min(width / 1918, height / 1053)
                    frame = np.zeros((height, width, 3), np.uint8)
                    patch = scaled_patch(source, scale)
                    frame[:patch.shape[0], :patch.shape[1]] = patch
                    button = navigation_button(frame)
                    self.assertIsNotNone(button)
                    self.assertAlmostEqual(button.x + button.width / 2, 142 * scale, delta=4)

    def test_uniform_reference_view_keeps_a_circle_round(self):
        for width, height in SIZES:
            with self.subTest(size=(width, height)):
                frame = np.zeros((height, width, 3), np.uint8)
                cv2.circle(frame, (width // 2, height // 2), 45, (255, 255, 255), -1)
                view = reference_frame(frame, (1920, 1080))
                rows, columns = np.nonzero(view[:, :, 0] >= 128)
                self.assertLessEqual(abs(np.ptp(rows) - np.ptp(columns)), 1)
                self.assertAlmostEqual(view.shape[1] / view.shape[0], width / height, delta=.002)

    def test_invalid_frames_do_not_enter_template_matching(self):
        for frame in (None, np.zeros((0, 0, 3), np.uint8),
                      np.zeros((800, 1280), np.uint8), np.zeros((800, 1280, 3), float)):
            self.assertIsNone(reference_frame(frame, (1920, 1080)))


if __name__ == '__main__':
    unittest.main()
