"""December 16 LF-1-3 sweep row before/after A; no game or numeric OCR."""

import unittest
from pathlib import Path

import cv2
import numpy as np

from src.tasks.SupplySweepControls import sweep_controls


def controls(state, width=1918, height=1007):
    # The only saved pixels are the center strip from 11-click and
    # 12-activity_supply_max_verified. Keep its aspect ratio when reframed.
    path = Path(__file__).parent / 'images' / f'activity_supply_controls_{state}.png'
    strip = cv2.imread(str(path))
    scale = min(width / 1918, height / 1007)
    strip = cv2.resize(strip, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    x, y = round(width / 2 - 338 * scale), round(height / 2 - 17.5 * scale)
    image = np.zeros((height, width, 3), np.uint8)
    image[y:y+strip.shape[0], x:x+strip.shape[1]] = strip
    return image


class TestActivitySupplyControls(unittest.TestCase):
    def test_recorded_strip_identifies_state_and_actual_all_center(self):
        for state in ('available', 'max'):
            for width, height in ((1918, 1007), (1280, 720), (1918, 1173), (2560, 1080), (3838, 2133)):
                with self.subTest(state=state, width=width, height=height):
                    frame = controls(state, width, height)
                    self.assertEqual(sweep_controls(frame), state)
                    result, (x, y) = sweep_controls(frame, with_position=True)
                    self.assertEqual(result, state)
                    scale = min(width / 1918, height / 1007)
                    self.assertAlmostEqual(x * width, width / 2 + 274 * scale, delta=2)
                    self.assertAlmostEqual(y * height, height / 2 + 18 * scale, delta=2)

    def test_no_digits_are_required(self):
        for state in ('available', 'max'):
            image = controls(state)
            image[506:538, 700:732] = 207
            image[506:538, 1104:1135] = 207
            self.assertEqual(sweep_controls(cv2.cvtColor(image, cv2.COLOR_BGR2BGRA)), state)

    def test_missing_buttons_disk_or_track_never_prove_maximum(self):
        for start, end in ((650, 690), (1146, 1189), (1196, 1272), (1060, 1097), (850, 982)):
            with self.subTest(start=start):
                image = controls('max')
                image[498:545, start:end] = 207
                self.assertIsNone(sweep_controls(image, with_position=True))

    def test_mixed_frames_and_unobserved_double_disabled_are_unknown(self):
        initial, maximum = controls('available'), controls('max')
        for start, end in ((650, 690), (1145, 1192), (734, 1101), (734, 781)):
            with self.subTest(start=start):
                image = maximum.copy()
                image[:, start:end] = initial[:, start:end]
                self.assertIsNone(sweep_controls(image))

    def test_intermediate_slider_can_still_be_increased(self):
        initial, maximum = controls('available'), controls('max')
        image = initial.copy()
        image[:, 645:905] = maximum[:, 645:905]
        image[:, 904:938] = maximum[:, 1064:1098]
        self.assertEqual(sweep_controls(image), 'available')

    def test_empty_darkened_and_invalid_inputs_are_unknown(self):
        for image in (None, np.zeros((20, 30, 3), np.uint8), controls('max')[:, :, 0],
                      controls('max').astype(np.float32), controls('max') // 2):
            self.assertIsNone(sweep_controls(image))


if __name__ == '__main__':
    unittest.main()
