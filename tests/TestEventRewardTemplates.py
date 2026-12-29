"""Sidebar calendar icon template matching and ambiguity guards; synthetic composites."""

import unittest

import cv2
import numpy as np

from src.tasks.ActivityCheckinScanMixin import _event_template, event_template_boxes


CALENDAR_TEMPLATES = ('seven_day_light', 'seven_day_dark')


class TestEventRewardTemplates(unittest.TestCase):
    def compose(self, name, size, positions, *, template_scale=1., green_background=True):
        """Place actual bundled calendar templates with uniform UI scale on a canvas."""
        width, height = size
        ui_scale = min(width / 1280, height / 720)
        template = _event_template(name).copy()
        if green_background:
            template[cv2.inRange(template, (0, 200, 0), (80, 255, 80)) > 0] = (42, 48, 45)
        target = cv2.resize(template, None, fx=ui_scale * template_scale,
                            fy=ui_scale * template_scale)
        th, tw = target.shape[:2]
        frame = np.full((height, width, 3), (42, 48, 45), dtype=np.uint8)
        locations = []
        for rx, ry in positions:
            x, y = round(width * rx), round(height * ry)
            frame[y:y + th, x:x + tw] = target
            locations.append((x, y, tw, th))
        return frame, locations

    def test_calendar_templates_exist_and_match_at_reference_resolution(self):
        for name in CALENDAR_TEMPLATES:
            with self.subTest(name=name):
                template = _event_template(name)
                self.assertIsNotNone(template)
                frame = np.full((720, 1280, 3), 45, dtype=np.uint8)
                h, w = template.shape[:2]
                frame[200:200 + h, 400:400 + w] = template
                found = event_template_boxes(frame, name, (0, 0, 1, 1), green_mask=True)
                self.assertEqual(len(found), 1)
                self.assertAlmostEqual(found[0].x, 400, delta=1)

    def test_retired_templates_are_removed(self):
        for retired in ('claim', 'seven_day_ticket'):
            with self.subTest(name=retired):
                self.assertIsNone(_event_template(retired))

    def test_plain_screen_and_missing_frames_do_not_match(self):
        for value in (0, 40, 128, 255):
            frame = np.full((720, 1280, 3), value, dtype=np.uint8)
            self.assertEqual(event_template_boxes(frame, 'seven_day_dark', (0, 0, 1, 1), green_mask=True), [])
        self.assertEqual(event_template_boxes(None, 'seven_day_light', (0, 0, 1, 1), green_mask=True), [])

    def test_template_outside_sidebar_region_is_rejected(self):
        frame, _ = self.compose('seven_day_light', (1280, 720), [(.04, .4)])
        self.assertEqual(event_template_boxes(frame, 'seven_day_light', (.3, 0, 1, 1), green_mask=True), [])

    def test_uniform_templates_at_normal_tall_and_ultrawide_resolutions(self):
        sizes = ((1280, 720), (1920, 1080), (1920, 1200),
                 (1600, 1000), (1918, 1173), (2560, 1080), (3440, 1440), (3840, 2160))
        for name in CALENDAR_TEMPLATES:
            for size in sizes:
                with self.subTest(name=name, size=size):
                    frame, [(x, y, w, h)] = self.compose(name, size, [(0.12, 0.4)], green_background=True)
                    found = event_template_boxes(frame, name, (0, .1, .35, .9), green_mask=True)
                    self.assertEqual(len(found), 1)
                    self.assertAlmostEqual(found[0].x, x, delta=4)
                    self.assertAlmostEqual(found[0].y, y, delta=4)
                    self.assertAlmostEqual(found[0].width, w, delta=4)
                    self.assertAlmostEqual(found[0].height, h, delta=4)

    def test_nearby_template_scales_deduplicate_only_the_same_control(self):
        for size in ((1920, 1200), (3440, 1440)):
            for scale in (.9, 1., 1.1):
                with self.subTest(size=size, scale=scale):
                    frame, expected = self.compose('seven_day_light', size,
                                                   [(.08, .35), (.20, .55)], template_scale=scale)
                    found = event_template_boxes(frame, 'seven_day_light', (0, .1, .35, .9), green_mask=True)
                    self.assertEqual(len(found), 2)
                    for box, (x, y, _, _) in zip(sorted(found, key=lambda b: b.x), expected):
                        self.assertAlmostEqual(box.x, x, delta=3)
                        self.assertAlmostEqual(box.y, y, delta=3)

    def test_two_small_masked_calendars_remain_separate_after_resampling(self):
        for name in CALENDAR_TEMPLATES:
            with self.subTest(name=name):
                frame, expected = self.compose(name, (3440, 1440),
                                               [(.1, .3), (.2, .5)], green_background=True)
                found = event_template_boxes(frame, name, (0, .1, .3, .9), green_mask=True)
                self.assertEqual(len(found), 2)
                for box, (x, y, _, _) in zip(sorted(found, key=lambda b: b.x), expected):
                    self.assertAlmostEqual(box.x, x, delta=3)
                    self.assertAlmostEqual(box.y, y, delta=3)

    def test_masked_calendar_filter_does_not_match_unrelated_shapes(self):
        for size in ((1920, 1200), (3440, 1440)):
            w, h = size
            frame = np.full((h, w, 3), (42, 48, 45), dtype=np.uint8)
            cv2.circle(frame, (round(w * 0.12), round(h * 0.42)), 24, (220, 220, 220), -1)
            cv2.rectangle(frame, (round(w * 0.10), round(h * 0.55)),
                          (round(w * 0.16), round(h * 0.62)), (30, 150, 240), -1)
            for calendar in CALENDAR_TEMPLATES:
                with self.subTest(size=size, calendar=calendar):
                    self.assertEqual(event_template_boxes(
                        frame, calendar, (0, 0, .4, 1), green_mask=True), [])

    def test_masked_calendar_requires_its_shape_not_only_similar_pixels(self):
        for name in CALENDAR_TEMPLATES:
            with self.subTest(name=name):
                template = _event_template(name).copy()
                template[cv2.inRange(template, (0, 200, 0), (80, 255, 80)) > 0] = (42, 48, 45)
                rotated = cv2.rotate(template, cv2.ROTATE_90_CLOCKWISE)
                rotated = cv2.resize(rotated, None, fx=2., fy=2.)
                h, w = rotated.shape[:2]
                frame = np.full((1440, 3440, 3), (42, 48, 45), dtype=np.uint8)
                frame[431:431 + h, 345:345 + w] = rotated
                self.assertEqual(event_template_boxes(frame, name, (0, .1, .3, .9), green_mask=True), [])

    def test_region_is_relative_to_extended_view_and_clipped(self):
        frame, [(x, y, _, _)] = self.compose('seven_day_dark', (2560, 1080), [(.82, .4)])
        found = event_template_boxes(frame, 'seven_day_dark', (.75, .2, 1.2, 1.3), green_mask=True)
        self.assertEqual(len(found), 1)
        self.assertAlmostEqual(found[0].x, x, delta=3)
        self.assertAlmostEqual(found[0].y, y, delta=3)
        self.assertEqual(event_template_boxes(frame, 'seven_day_dark', (0, 0, .75, 1), green_mask=True), [])
        self.assertEqual(event_template_boxes(frame, 'seven_day_dark', (.9, .2, .1, .8), green_mask=True), [])

    def test_malformed_frames_and_too_small_regions_do_not_match(self):
        for frame in (None, np.zeros((720, 1280), np.uint8),
                      np.zeros((720, 1280, 1), np.uint8), np.zeros((0, 1280, 3), np.uint8)):
            with self.subTest(shape=getattr(frame, 'shape', None)):
                self.assertEqual(event_template_boxes(frame, 'seven_day_light', (0, 0, 1, 1), green_mask=True), [])
        frame, _ = self.compose('seven_day_light', (1920, 1200), [(.12, .4)])
        self.assertEqual(event_template_boxes(frame, 'seven_day_light', (.12, .4, .13, .41), green_mask=True), [])

    def test_green_mask_calendar_on_real_background_after_scaling(self):
        for name in CALENDAR_TEMPLATES:
            with self.subTest(name=name):
                template = _event_template(name).copy()
                green = cv2.inRange(template, (0, 200, 0), (80, 255, 80))
                template[green > 0] = (42, 48, 45)
                h, w = template.shape[:2]
                frame = np.full((720, 1280, 3), (42, 48, 45), dtype=np.uint8)
                frame[240:240 + h, 100:100 + w] = template
                frame = cv2.resize(frame, (1920, 1080))
                found = event_template_boxes(frame, name, (0, 0, .3, 1), green_mask=True)
                self.assertEqual(len(found), 1)


if __name__ == '__main__':
    unittest.main()
