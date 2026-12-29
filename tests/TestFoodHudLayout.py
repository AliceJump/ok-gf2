"""Bottom-anchored food HUD regressions from the 2026-10-08 tall window."""

from pathlib import Path
import unittest

import cv2
import numpy as np

from src.tasks.ActivityFoodHudRecognition import has_food_hud, read_food_hud
from src.tasks.ActivityWorldRecognition import has_activity_world_icons
from TestFoodStatus import hud_frame


def recorded_tall_hud(height=1173):
    crop = cv2.imread(str(Path(__file__).parent / 'fixtures/food_status/tall_window_hud_20261008.png'))
    if crop is None or crop.shape != (55, 105, 3):
        raise AssertionError('Recorded tall-window HUD crop missing or changed')
    frame = np.zeros((height, 1918, 3), np.uint8)
    # Original capture: [1055:1110, 85:190] in a 1918x1173 client. Only the
    # cup/cutlery crop is retained; changing the window height keeps its gap.
    frame[height - 118:height - 63, 85:190] = crop
    return frame


def independently_scaled_hud(width, height, scale, crop=None):
    """Render the recorded HUD at a UI scale unrelated to window width."""
    if crop is None:
        crop = recorded_tall_hud()[1055:1110, 85:190]
    crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    frame = np.zeros((height, width, 3), np.uint8)
    top, left = height - round(118 * scale), round(85 * scale)
    frame[top:top + crop.shape[0], left:left + crop.shape[1]] = crop
    return frame


class TestFoodHudLayout(unittest.TestCase):
    def test_actual_tall_window_reads_blue_cup_and_gray_cutlery(self):
        frame = recorded_tall_hud()
        self.assertEqual(read_food_hud(frame), {'tea': 'done', 'meal': 'available'})
        self.assertTrue(has_food_hud(frame))
        self.assertTrue(has_activity_world_icons(frame))

    def test_changing_window_height_preserves_bottom_hud_state(self):
        for height in (1053, 1080, 1173, 1260, 1440):
            with self.subTest(height=height):
                self.assertEqual(read_food_hud(recorded_tall_hud(height)),
                                 {'tea': 'done', 'meal': 'available'})

    def test_tall_hud_keeps_state_at_uniform_display_scales(self):
        original = recorded_tall_hud()
        for width in (1280, 1918, 2560, 3836):
            with self.subTest(width=width):
                frame = cv2.resize(original, (width, round(1173 * width / 1918)),
                                   interpolation=cv2.INTER_AREA)
                self.assertEqual(read_food_hud(frame), {'tea': 'done', 'meal': 'available'})

    def test_both_historical_food_states_survive_extra_window_height(self):
        for tea in ('active', 'inactive'):
            for meal in ('active', 'inactive'):
                with self.subTest(tea=tea, meal=meal):
                    frame = np.pad(hud_frame(tea=tea, meal=meal), ((120, 0), (0, 0), (0, 0)))
                    expected = lambda state: 'done' if state == 'active' else 'available'
                    self.assertEqual(read_food_hud(frame), {'tea': expected(tea), 'meal': expected(meal)})

    def test_tall_window_modal_dimming_still_rejects_both_glyphs(self):
        for factor in (.4, .7, .85):
            with self.subTest(factor=factor):
                frame = np.round(recorded_tall_hud() * factor).astype(np.uint8)
                self.assertEqual(read_food_hud(frame), {'tea': 'unknown', 'meal': 'unknown'})
                self.assertFalse(has_activity_world_icons(frame))

    def test_wrong_vertical_position_is_not_rescued_by_a_whole_screen_search(self):
        frame = recorded_tall_hud()
        frame[995:1050, 85:190] = frame[1055:1110, 85:190]
        frame[1055:1110, 85:190] = 0
        self.assertEqual(read_food_hud(frame), {'tea': 'unknown', 'meal': 'unknown'})
        self.assertFalse(has_food_hud(frame))

    def test_uniform_gray_or_blue_is_not_a_tall_window_hud(self):
        for color in ((125, 125, 125), (229, 157, 8)):
            with self.subTest(color=color):
                frame = np.full((1173, 1918, 3), color, np.uint8)
                self.assertEqual(read_food_hud(frame), {'tea': 'unknown', 'meal': 'unknown'})

    def test_occluded_cup_cannot_use_the_remaining_blue_disk(self):
        frame = recorded_tall_hud()
        frame[1070:1095, 110:134] = (90, 74, 58)
        self.assertEqual(read_food_hud(frame), {'tea': 'unknown', 'meal': 'available'})
        self.assertFalse(has_food_hud(frame))

    def test_invalid_bottom_region_does_not_wrap_to_top_of_frame(self):
        frame = np.zeros((360, 10000, 3), np.uint8)
        self.assertEqual(read_food_hud(frame), {'tea': 'unknown', 'meal': 'unknown'})

    def test_common_aspect_ratios_support_independent_ui_scale(self):
        cases = (
            (1280, 720, (.67, 1., 1.33)),
            (1920, 1080, (.75, 1., 1.5, 2.)),
            (1920, 1200, (.75, 1., 1.5, 2.)),
            (2560, 1440, (1., 1.33, 1.5, 2., 2.5)),
            (3440, 1440, (1., 1.5, 2., 2.5)),
            (3840, 2160, (1., 1.5, 2., 3., 4.)),
        )
        for width, height, scales in cases:
            for scale in scales:
                with self.subTest(size=(width, height), ui_scale=scale):
                    frame = independently_scaled_hud(width, height, scale)
                    self.assertEqual(read_food_hud(frame), {'tea': 'done', 'meal': 'available'})

    def test_widening_window_does_not_require_larger_glyphs(self):
        for width in (1920, 2560, 3440, 3840):
            with self.subTest(width=width):
                frame = independently_scaled_hud(width, 1440, 1.5)
                self.assertEqual(read_food_hud(frame), {'tea': 'done', 'meal': 'available'})

    def test_both_food_colors_support_independent_ui_scales(self):
        expected = {'active': 'done', 'inactive': 'available'}
        for tea in expected:
            for meal in expected:
                crop = hud_frame(tea=tea, meal=meal)[935:990, 85:190]
                for scale in (.67, 1.5, 2.5):
                    with self.subTest(tea=tea, meal=meal, ui_scale=scale):
                        frame = independently_scaled_hud(3440, 1440, scale, crop)
                        self.assertEqual(read_food_hud(frame),
                                         {'tea': expected[tea], 'meal': expected[meal]})

    def test_independently_scaled_modal_still_cannot_complete_food(self):
        for scale in (.75, 1.5, 2.5):
            for factor in (.4, .7, .85):
                with self.subTest(ui_scale=scale, dimming=factor):
                    frame = np.round(independently_scaled_hud(3440, 1440, scale) * factor).astype(np.uint8)
                    self.assertEqual(read_food_hud(frame), {'tea': 'unknown', 'meal': 'unknown'})
                    self.assertFalse(has_food_hud(frame))

    def test_two_glyphs_at_inconsistent_ui_scales_are_not_one_hud(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        source = hud_frame(tea='active', meal='inactive')
        for left, scale in ((103, 1.), (143, 1.5)):
            crop = cv2.resize(source[944:979, left:left + 36], None,
                              fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            x, y = round(left * scale), 1440 - round(109 * scale)
            frame[y:y + crop.shape[0], x:x + crop.shape[1]] = crop
        self.assertEqual(read_food_hud(frame), {'tea': 'unknown', 'meal': 'unknown'})
        self.assertFalse(has_food_hud(frame))

    def test_window_center_icons_are_not_found_as_a_bottom_left_hud(self):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        crop = recorded_tall_hud()[1055:1110, 85:190]
        frame[720:775, 1600:1705] = crop
        self.assertEqual(read_food_hud(frame), {'tea': 'unknown', 'meal': 'unknown'})


if __name__ == '__main__':
    unittest.main()
