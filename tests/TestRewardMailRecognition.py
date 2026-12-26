"""Mailbox graphics replay; no mail body, account information, or OCR."""

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np

from src.tasks.MailRecognition import mail_controls_visible, mail_page_visible


class TestRewardMailRecognition(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame = cv2.imread(str(Path(__file__).parent /
                                  'fixtures/reward_flows/mail_graphics.png'))

    def anchored_graphics(self, size):
        """Compose real recorded graphics at fixed corner offsets, not a UI run."""
        width, height = size
        scale = min(width / 1920, height / 1080)
        canvas_width, canvas_height = round(width / scale), round(height / scale)
        canvas = np.full((canvas_height, canvas_width, 3), 45, dtype=np.uint8)
        for rect, offset in (
                ((1730, 10, 1820, 85), (canvas_width - 1920, 0)),
                ((275, 968, 348, 1075), (0, canvas_height - 1080))):
            x1, y1, x2, y2 = rect
            dx, dy = offset
            canvas[y1 + dy:y2 + dy, x1 + dx:x2 + dx] = self.frame[y1:y2, x1:x2]
        return cv2.resize(canvas, size)

    def test_recorded_graphics_at_supported_resolutions(self):
        for size in ((1920, 1080), (3838, 2133), (1280, 720)):
            with self.subTest(size=size):
                self.assertTrue(mail_page_visible(cv2.resize(self.frame, size)))

    def test_real_graphics_composed_at_wide_and_tall_corner_anchors(self):
        # These composites preserve template shape; stretching the old whole
        # 16:9 screenshot would hide the aspect-ratio bug under test.
        for size in ((1920, 1080), (1280, 720), (2560, 1440),
                     (1920, 1200), (1600, 1000), (1918, 1173),
                     (2560, 1080), (3440, 1440)):
            with self.subTest(size=size):
                self.assertTrue(mail_page_visible(self.anchored_graphics(size)))

    def test_tall_and_wide_background_overlays_still_reject(self):
        for size in ((1920, 1200), (3440, 1440)):
            for multiplier in (.3, .5, .7):
                with self.subTest(size=size, multiplier=multiplier):
                    frame = self.anchored_graphics(size)
                    self.assertFalse(mail_page_visible((frame * multiplier).astype(np.uint8)))

    def test_only_one_corner_graphic_or_unanchored_graphics_still_reject(self):
        for size in ((1920, 1200), (2560, 1080)):
            frame = self.anchored_graphics(size)
            for area in ('envelope', 'claim'):
                with self.subTest(size=size, area=area):
                    altered = frame.copy()
                    if area == 'envelope':
                        altered[:100, -200:] = 0
                    else:
                        altered[-120:, :400] = 0
                    self.assertFalse(mail_page_visible(altered))
            # Leaving both controls at old 16:9 offsets is not sufficient.
            unanchored = np.full((size[1], size[0], 3), 45, dtype=np.uint8)
            unanchored[:1080, :1920] = self.frame
            self.assertFalse(mail_page_visible(unanchored))

    def test_graphic_shape_is_required_even_when_brightness_is_preserved(self):
        frame = self.anchored_graphics((1920, 1200))
        # Compress the recorded envelope vertically without dimming it. A
        # matching bright corner is insufficient when the shape is different.
        envelope = frame[10:85, 1730:1820].copy()
        frame[10:85, 1730:1820] = 45
        frame[10:47, 1730:1820] = cv2.resize(envelope, (90, 37))
        self.assertFalse(mail_page_visible(frame))

    def test_mail_content_does_not_affect_page_check(self):
        frame = self.frame.copy()
        frame[140:900, 600:1850] = np.random.default_rng(42).integers(
            0, 256, (760, 1250, 3), dtype=np.uint8)
        self.assertTrue(mail_page_visible(frame))

    def test_overlay_darkening_does_not_authorize_background_claim(self):
        for multiplier in (.3, .5, .7):
            with self.subTest(multiplier=multiplier):
                self.assertFalse(mail_page_visible((self.frame * multiplier).astype(np.uint8)))

    def test_each_graphic_is_required(self):
        for rect in ((1730, 10, 1820, 85), (275, 968, 348, 1075)):
            with self.subTest(rect=rect):
                frame = self.frame.copy()
                x1, y1, x2, y2 = rect
                frame[y1:y2, x1:x2] = 0
                self.assertFalse(mail_page_visible(frame))

    def test_blank_and_invalid_frames(self):
        for frame in (None, np.zeros((1080, 1920, 3), np.uint8),
                      np.zeros((100, 100, 3), np.uint8), np.zeros((1080, 1920), np.uint8)):
            self.assertFalse(mail_page_visible(frame))

    def test_changed_graphics_require_both_bright_controls_and_mail_header(self):
        # Widths and positions measured on the 2026-10-07 mailbox capture.
        buttons = [SimpleNamespace(name=name, x=x, y=1000, width=96, height=32)
                   for name, x in (('删除已读', 121), ('领取全部', 370))]
        header = [SimpleNamespace(name='超过邮件最大存放上限，早期邮件将会自动删除')]
        frame = np.full((1080, 1920, 3), 32, dtype=np.uint8)
        for box in buttons:
            frame[1000:1032:3, box.x:box.x + 96] = 238
        for footer, top, expected in ((buttons, header, True), (buttons[:1], header, False),
                                      (buttons * 2, header, False), (buttons, [], False)):
            ocr = Mock(side_effect=[footer, top])
            self.assertEqual(mail_controls_visible(frame, ocr), expected)
            self.assertTrue(all(call.kwargs['frame'] is frame for call in ocr.call_args_list))
        self.assertFalse(mail_controls_visible(frame // 2, Mock(side_effect=[buttons, header])))
        buttons[1].x = 120
        self.assertFalse(mail_controls_visible(frame, Mock(side_effect=[buttons, header])))

    def test_tabbed_mail_requires_selected_mail_and_unselected_favorites(self):
        # OCR geometry and colors from the 1918x1007 PC mailbox, 2026-12-16.
        footer = [SimpleNamespace(name=name, x=x, y=936, width=95, height=28)
                  for name, x in (('删除已读', 119), ('领取全部', 372))]
        header = [SimpleNamespace(name='邮件', x=1552, y=34, width=57, height=39),
                  SimpleNamespace(name='收藏', x=1758, y=40, width=52, height=31)]
        frame = np.full((1007, 1918, 3), 68, dtype=np.uint8)
        for box in [*footer, header[0]]:
            frame[box.y:box.y + box.height:3, box.x:box.x + box.width] = 238
        frame[40:71:2, 1758:1810] = 188
        frame[73:77, 1482:1680] = (28, 108, 242)

        def check(image, top=header):
            return mail_controls_visible(image, Mock(side_effect=[footer, top]))

        self.assertTrue(check(frame))
        self.assertFalse(check(frame // 2))
        self.assertFalse(check(frame, header[:1]))
        self.assertFalse(check(frame, header * 2))
        for region in (np.s_[73:77, 1482:1680], np.s_[34:73, 1552:1609],
                       np.s_[40:71, 1758:1810], np.s_[936:964, 372:467]):
            altered = frame.copy()
            altered[region] = 68
            self.assertFalse(check(altered))
        frame[73:77, 1685:1883] = (28, 108, 242)
        self.assertFalse(check(frame))
        frame[73:77, 1482:1680] = 68
        self.assertFalse(check(frame))


if __name__ == '__main__':
    unittest.main()
