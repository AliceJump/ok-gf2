"""Four independent HUD icons, using small non-personal live-image crops."""

from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from ok import Box

from src.tasks.ActivityRewardMixin import ActivityRewardMixin
from src.tasks.ActivityWorldRecognition import has_activity_world_icons, has_dimmed_activity_world_icons
from src.tasks.FoodStatusMixin import FoodStatusMixin
from src.tasks.BaseGfTask import BaseGfTask


class WorldCallers(FoodStatusMixin, ActivityRewardMixin):
    width, height = 1920, 1080

    def __init__(self, frame):
        self.frame = frame


def retained_hotkeys():
    return [Box(40, 20, 50, 25, name='Esc')] + [
        Box(1150 + index * 100, 20, 50, 25, name=f'F{index + 1}')
        for index in range(3)]


class TestActivityWorldRecognition(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(__file__).parent / 'fixtures' / 'activity_world'
        left = cv2.imread(str(folder / 'left_hud.png'))
        right = cv2.imread(str(folder / 'right_hud.png'))
        if left is None or right is None:
            raise AssertionError('Recorded HUD crops missing')
        cls.world = np.zeros((1080, 1920, 3), dtype=np.uint8)
        cls.world[:88, :300] = left
        cls.world[:88, 1300:1600] = right
        aquarium_left = cv2.imread(str(folder / 'left_hud_aquarium.png'))
        aquarium_right = cv2.imread(str(folder / 'right_hud_aquarium.png'))
        if aquarium_left is None or aquarium_right is None:
            raise AssertionError('Recorded moving-background HUD crops missing')
        cls.aquarium = np.zeros_like(cls.world)
        cls.aquarium[:88, :300] = aquarium_left
        cls.aquarium[:88, 1300:1600] = aquarium_right
        cls.icon_areas = ((5, 0, 105, 88), (200, 0, 290, 88),
                          (1300, 0, 1405, 88), (1500, 0, 1600, 88))

    def test_current_live_hud_crops_are_recognized(self):
        self.assertTrue(has_activity_world_icons(self.world))

    def test_live_aquarium_background_does_not_hide_map_icon(self):
        self.assertTrue(has_activity_world_icons(self.aquarium))

    def test_aquarium_background_without_map_icon_is_not_sufficient(self):
        frame = self.aquarium.copy()
        frame[:88, 200:290] = 0
        self.assertFalse(has_activity_world_icons(frame))

    def test_aquarium_hud_still_rejects_dimming_and_blur(self):
        samples = (np.round(self.aquarium * .9).astype(np.uint8),
                   cv2.GaussianBlur(self.aquarium, (31, 31), 8))
        for index, frame in enumerate(samples):
            with self.subTest(sample=index):
                self.assertFalse(has_activity_world_icons(frame))

    def test_non_icon_background_changes_preserve_shape_evidence(self):
        frame = self.world.copy()
        rng = np.random.default_rng(24)
        for x1, y1, x2, y2 in self.icon_areas:
            patch = frame[y1:y2, x1:x2]
            background = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY) < 170
            replacement = rng.integers(30, 170, patch.shape[:2], dtype=np.uint8)
            patch[background] = replacement[background, None]
        self.assertTrue(has_activity_world_icons(frame))

    def test_normalized_resolution_retains_the_icon_combination(self):
        for size in ((1280, 720), (2560, 1440), (3840, 2160)):
            with self.subTest(size=size):
                frame = cv2.resize(self.world, size)
                self.assertTrue(has_activity_world_icons(frame))

    def test_missing_any_required_icon_rejects_world(self):
        for x1, y1, x2, y2 in self.icon_areas:
            with self.subTest(icon=(x1, x2)):
                frame = self.world.copy()
                frame[y1:y2, x1:x2] = 0
                self.assertFalse(has_activity_world_icons(frame))

    def test_icons_at_wrong_positions_do_not_match(self):
        for x1, y1, x2, y2 in self.icon_areas:
            with self.subTest(icon=(x1, x2)):
                frame = self.world.copy()
                icon = frame[y1:y2, x1:x2].copy()
                frame[y1:y2, x1:x2] = 0
                frame[220:220 + (y2 - y1), x1:x2] = icon
                self.assertFalse(has_activity_world_icons(frame))

    def test_dimmed_modal_background_is_rejected(self):
        for brightness in (.9, .7, .4):
            with self.subTest(brightness=brightness):
                frame = np.round(self.world * brightness).astype(np.uint8)
                self.assertFalse(has_activity_world_icons(frame))

    def test_one_dimmed_icon_does_not_pass_on_other_three(self):
        frame = self.world.copy()
        frame[:88, 1500:1600] = np.round(frame[:88, 1500:1600] * .7).astype(np.uint8)
        self.assertFalse(has_activity_world_icons(frame))

    def test_blurred_icons_do_not_prove_world(self):
        blurred = cv2.GaussianBlur(self.world, (31, 31), 8)
        self.assertFalse(has_activity_world_icons(blurred))

    def test_white_rectangles_cannot_replace_icon_shapes(self):
        frame = self.world.copy()
        for x1, y1, x2, y2 in self.icon_areas:
            frame[y1:y2, x1:x2] = 240
        self.assertFalse(has_activity_world_icons(frame))

    def test_invalid_or_featureless_frames_are_rejected(self):
        for frame in (None, np.empty((0, 0, 3), dtype=np.uint8),
                      np.zeros((1080, 1920), dtype=np.uint8),
                      np.zeros((180, 320, 3), dtype=np.uint8),
                      np.zeros((1080, 1920, 3), dtype=np.float32),
                      np.zeros_like(self.world), np.full_like(self.world, 255)):
            with self.subTest(shape=getattr(frame, 'shape', None)):
                self.assertFalse(has_activity_world_icons(frame))

    def test_missing_template_fails_closed(self):
        with patch('src.tasks.ActivityWorldRecognition._icon_template', return_value=None):
            self.assertFalse(has_activity_world_icons(self.world))

    def test_all_four_known_dimmed_icons_are_positive_overlay_evidence(self):
        for background in (self.world, self.aquarium):
            for brightness in (.9, .7, .4):
                with self.subTest(aquarium=background is self.aquarium, brightness=brightness):
                    frame = np.round(background * brightness).astype(np.uint8)
                    self.assertTrue(has_dimmed_activity_world_icons(frame))

    def test_bright_known_icons_are_not_dimmed_even_when_the_rest_of_scene_is_black(self):
        for frame in (self.world, self.aquarium):
            self.assertFalse(has_dimmed_activity_world_icons(frame))

    def test_partial_icon_dimming_does_not_claim_a_known_four_icon_overlay(self):
        for count in (1, 2, 3):
            with self.subTest(dimmed_icons=count):
                frame = self.world.copy()
                for x1, y1, x2, y2 in self.icon_areas[:count]:
                    frame[y1:y2, x1:x2] = np.round(frame[y1:y2, x1:x2] * .7).astype(np.uint8)
                self.assertFalse(has_dimmed_activity_world_icons(frame))
                callers = WorldCallers(frame)
                self.assertTrue(callers._food_is_world(retained_hotkeys()))
                self.assertTrue(callers._leisure_is_world(retained_hotkeys()))

    def test_missing_known_icon_does_not_turn_darkness_into_overlay_proof(self):
        for x1, y1, x2, y2 in self.icon_areas:
            with self.subTest(icon=(x1, x2)):
                frame = np.round(self.world * .7).astype(np.uint8)
                frame[y1:y2, x1:x2] = 0
                self.assertFalse(has_dimmed_activity_world_icons(frame))

    def test_dimmed_rectangles_or_blur_do_not_replace_known_icon_shapes(self):
        rectangles = np.zeros_like(self.world)
        for x1, y1, x2, y2 in self.icon_areas:
            rectangles[y1:y2, x1:x2] = 165
        blurred = cv2.GaussianBlur(np.round(self.world * .7).astype(np.uint8), (31, 31), 8)
        for frame in (rectangles, blurred, np.zeros_like(self.world)):
            self.assertFalse(has_dimmed_activity_world_icons(frame))

    def test_missing_dimmed_template_or_frame_cannot_veto_ocr_by_itself(self):
        self.assertFalse(has_dimmed_activity_world_icons(None))
        with patch('src.tasks.ActivityWorldRecognition._icon_template', return_value=None):
            self.assertFalse(has_dimmed_activity_world_icons(np.round(self.world * .7).astype(np.uint8)))

    def test_dimmed_known_hud_vetoes_retained_hotkeys_in_both_world_callers(self):
        callers = WorldCallers(np.round(self.world * .7).astype(np.uint8))
        boxes = retained_hotkeys()
        self.assertFalse(callers._food_is_world(boxes))
        self.assertFalse(callers._leisure_is_world(boxes))

    def test_normal_hud_and_hotkeys_remain_valid_in_both_world_callers(self):
        callers = WorldCallers(self.world)
        boxes = retained_hotkeys()
        self.assertTrue(callers._food_is_world(boxes))
        self.assertTrue(callers._leisure_is_world(boxes))

    def test_absent_frame_keeps_the_existing_hotkey_fallback(self):
        callers = WorldCallers(None)
        boxes = retained_hotkeys()
        self.assertTrue(callers._food_is_world(boxes))
        self.assertTrue(callers._leisure_is_world(boxes))

    def test_unrecognized_icon_layout_keeps_the_existing_hotkey_fallback(self):
        frame = np.zeros_like(self.world)
        for x1, y1, x2, y2 in self.icon_areas:
            frame[220:220 + y2 - y1, x1:x2] = self.world[y1:y2, x1:x2]
        self.assertFalse(has_dimmed_activity_world_icons(frame))
        callers = WorldCallers(frame)
        boxes = retained_hotkeys()
        self.assertTrue(callers._food_is_world(boxes))
        self.assertTrue(callers._leisure_is_world(boxes))

    @staticmethod
    def food_hud_frame(name='after_tea'):
        path = Path(__file__).parent / 'fixtures/food_status' / (name + '_hud_20260927.png')
        crop = cv2.imread(str(path))
        if crop is None:
            raise AssertionError('Recorded food HUD missing')
        frame = np.zeros((2133, 3838, 3), dtype=np.uint8)
        frame[1890:2010, 180:390] = crop
        return frame

    def test_food_pair_identifies_world_without_top_icons_or_hotkey_ocr(self):
        for name in ('before_tea', 'after_tea', 'next_entry'):
            for size in ((1280, 720), (1920, 1080), (3838, 2133)):
                with self.subTest(name=name, size=size):
                    frame = cv2.resize(self.food_hud_frame(name), size, interpolation=cv2.INTER_AREA)
                    self.assertTrue(has_activity_world_icons(frame))
                    self.assertTrue(WorldCallers(frame)._food_is_world([]))

    def test_food_pair_reaches_the_real_activity_entry_gate(self):
        callers = WorldCallers(self.food_hud_frame())
        task = SimpleNamespace(_food_is_world=callers._food_is_world,
                               is_adb=lambda: False, next_frame=Mock(), ocr=lambda: [],
                               sleep=Mock(side_effect=AssertionError('Ready world must not wait')))
        self.assertTrue(BaseGfTask.is_free_layer(task, time_out=0))
        task.next_frame.assert_called_once()

    def test_one_food_icon_cannot_prove_the_world(self):
        for left, right in ((180, 280), (285, 390)):
            frame = self.food_hud_frame()
            frame[1890:2010, left:right] = 0
            self.assertFalse(has_activity_world_icons(frame))

    def test_food_pair_does_not_override_known_popup_text(self):
        callers = WorldCallers(self.food_hud_frame())
        for title in ('系统公告', '菜品档案', '是否离开活动层', '确认', '当前饮品'):
            with self.subTest(title=title):
                boxes = [Box(850, 450, 200, 40, name=title)]
                self.assertFalse(callers._food_is_world(boxes))
                self.assertFalse(callers._leisure_is_world(boxes))

    def test_clear_food_pair_does_not_require_bright_top_icons(self):
        frame = np.round(self.world * .7).astype(np.uint8)
        food = cv2.resize(self.food_hud_frame(), (1920, 1080), interpolation=cv2.INTER_AREA)
        frame[900:] = food[900:]
        self.assertTrue(has_dimmed_activity_world_icons(frame))
        self.assertTrue(has_activity_world_icons(frame))
        self.assertTrue(WorldCallers(frame)._food_is_world(retained_hotkeys()))
        self.assertFalse(WorldCallers(frame)._food_is_world(
            retained_hotkeys() + [Box(850, 450, 200, 40, name='确认')]))


if __name__ == '__main__':
    unittest.main()
