"""Recorded 2026-10-01 NPC occlusion must not become meal completion."""

from pathlib import Path
import unittest

import cv2
import numpy as np

from src.tasks.ActivityFoodHudRecognition import has_food_hud, read_food_hud
from src.tasks.ActivityWorldRecognition import has_activity_world_icons


class TestActivityHudOcclusion(unittest.TestCase):
    def frame(self):
        folder = Path(__file__).parent / 'fixtures/activity_world'
        frame = np.zeros((1053, 1918, 3), dtype=np.uint8)
        frame[935:990, 85:190] = cv2.imread(str(folder / 'occluded_meal_hud.png'))
        frame[:90, :300] = cv2.imread(str(folder / 'occluded_world_left.png'))
        frame[:90, 1300:1600] = cv2.imread(str(folder / 'occluded_world_right.png'))
        return frame

    def test_top_icons_confirm_world_without_guessing_occluded_meal_state(self):
        frame = self.frame()
        self.assertEqual(read_food_hud(frame), {'tea': 'done', 'meal': 'unknown'})
        self.assertFalse(has_food_hud(frame))
        self.assertTrue(has_activity_world_icons(frame))

    def test_single_blue_cup_does_not_replace_missing_world_evidence(self):
        frame = self.frame()
        frame[:90] = 0
        self.assertFalse(has_activity_world_icons(frame))

    def test_modal_darkening_does_not_authorize_world_or_completed_meal(self):
        frame = np.round(self.frame() * .7).astype(np.uint8)
        self.assertFalse(has_activity_world_icons(frame))
        self.assertNotEqual(read_food_hud(frame)['meal'], 'done')


if __name__ == '__main__':
    unittest.main()
