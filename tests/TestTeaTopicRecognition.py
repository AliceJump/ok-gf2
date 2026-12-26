"""Synthetic contrast/layout checks; these are not live tea screenshot tests."""

import unittest

import cv2
import numpy as np
from ok import Box

from src.tasks.TeaTopicRecognition import read_tea_topics


WIDTH, HEIGHT = 1920, 1080


def topic(frame, x, y, *, color=(80, 80, 80), name='任意话题', background=(232, 232, 232)):
    """Make a capsule with legible synthetic glyphs, not a mock classifier."""
    left, top, w, h = round(x * WIDTH), round(y * HEIGHT), 145, 30
    cv2.rectangle(frame, (left - 30, top - 14), (left + 275, top + h + 14), background, -1)
    cv2.circle(frame, (left - 30, top + h // 2), h // 2 + 14, background, -1)
    cv2.putText(frame, 'TOPIC', (left + 1, top + h - 5), cv2.FONT_HERSHEY_SIMPLEX,
                .85, color, 2, cv2.LINE_AA)
    return Box(left, top, w, h, name=name)


def blank():
    return np.full((HEIGHT, WIDTH, 3), (75, 105, 135), dtype=np.uint8)


class TestTeaTopicRecognition(unittest.TestCase):
    def test_deep_gray_unused_is_not_misclassified_as_read(self):
        frame = blank()
        boxes = [topic(frame, .14, .30, color=(85, 85, 85))]
        result = read_tea_topics(frame, boxes, WIDTH, HEIGHT)
        self.assertEqual([r.status for r in result], ['unread'])
        self.assertIs(result[0].box, boxes[0])

    def test_yellow_then_dark_then_ambiguous_then_light_gray(self):
        frame = blank()
        boxes = [topic(frame, .14, .30, color=(180, 180, 180), name='以前聊过'),
                 topic(frame, .72, .30, color=(65, 180, 220), name='特殊故事'),
                 topic(frame, .14, .47, color=(85, 85, 85), name='新的故事'),
                 topic(frame, .72, .47, color=(140, 140, 140), name='暂不确定')]
        result = read_tea_topics(frame, boxes, WIDTH, HEIGHT)
        self.assertEqual([r.text for r in result], ['特殊故事', '新的故事', '暂不确定', '以前聊过'])
        self.assertEqual([r.status for r in result], ['unread', 'unread', 'unknown', 'read'])

    def test_bright_yellow_needs_no_dark_luminance_contrast(self):
        frame = blank()
        box = topic(frame, .14, .30, color=(110, 235, 250), name='隐秘故事')
        result = read_tea_topics(frame, [box], WIDTH, HEIGHT)
        self.assertEqual(result[0].status, 'unread')
        self.assertLess(result[0].contrast, 18)
        self.assertGreater(result[0].yellow_fraction, .025)

    def test_any_number_of_options_and_no_fixed_title_prefix(self):
        for count in (1, 2, 5, 6, 7):
            with self.subTest(count=count):
                frame = blank()
                boxes = [topic(frame, .14 if n % 2 == 0 else .72, .25 + .12 * (n // 2),
                               name=f'新的故事{n}') for n in range(count)]
                self.assertEqual(len(read_tea_topics(frame, boxes, WIDTH, HEIGHT)), count)

    def test_speaker_subtitles_center_and_skip_are_excluded(self):
        frame = blank()
        boxes = [topic(frame, .14, .30),
                 Box(1730, 30, 130, 40, name='跳过'),
                 Box(820, 865, 240, 40, name='代理人'),
                 Box(210, 940, 1450, 40, name='主人，您是否有新指令？'),
                 Box(820, 330, 240, 40, name='角色中心的文字')]
        self.assertEqual(len(read_tea_topics(frame, boxes, WIDTH, HEIGHT)), 1)

    def test_plain_ocr_over_scene_does_not_become_button(self):
        frame = blank()
        box = Box(210, 330, 145, 30, name='场景中的海报')
        self.assertEqual(read_tea_topics(frame, [box], WIDTH, HEIGHT), [])

    def test_empty_pale_capsule_without_glyph_pixels_is_rejected(self):
        frame = np.full((HEIGHT, WIDTH, 3), 232, dtype=np.uint8)
        box = Box(210, 330, 145, 30, name='OCR幻觉')
        self.assertEqual(read_tea_topics(frame, [box], WIDTH, HEIGHT), [])

    def test_all_previously_used_remain_valid_but_low_rank(self):
        frame = blank()
        boxes = [topic(frame, .14, .30, color=(170, 170, 170)),
                 topic(frame, .72, .30, color=(180, 180, 180))]
        result = read_tea_topics(frame, boxes, WIDTH, HEIGHT)
        self.assertEqual([r.status for r in result], ['read', 'read'])

    def test_missing_image_yields_unknown_not_unread(self):
        box = Box(210, 330, 145, 30, name='关于作战')
        result = read_tea_topics(None, [box], WIDTH, HEIGHT)
        self.assertEqual(result[0].status, 'unknown')
        self.assertIsNone(result[0].contrast)

    def test_mismatched_image_does_not_sample_wrong_coordinates(self):
        box = Box(210, 330, 145, 30, name='关于作战')
        result = read_tea_topics(np.zeros((100, 100, 3), np.uint8), [box], WIDTH, HEIGHT)
        self.assertEqual(result[0].status, 'unknown')

    def test_explicit_lock_is_excluded_from_usable_ranking(self):
        frame = blank()
        boxes = [topic(frame, .14, .30, color=(65, 180, 220), name='未解锁话题'),
                 topic(frame, .72, .30, color=(180, 180, 180), name='已聊过的故事')]
        result = read_tea_topics(frame, boxes, WIDTH, HEIGHT)
        self.assertEqual([r.status for r in result], ['read', 'locked'])

    def test_explicit_unmet_condition_text_is_locked(self):
        frame = blank()
        box = topic(frame, .14, .30, name='条件未达成')
        result = read_tea_topics(frame, [box], WIDTH, HEIGHT)
        self.assertEqual(result[0].status, 'locked')

    def test_lock_condition_directly_below_label_does_not_lock_other_row(self):
        frame = blank()
        first = topic(frame, .14, .30, name='隐藏故事')
        second = topic(frame, .14, .47, name='普通故事')
        condition = Box(first.x, first.y + 43, 130, 18, name='条件未达成')
        result = read_tea_topics(frame, [first, second, condition], WIDTH, HEIGHT)
        self.assertEqual([(r.text, r.status) for r in result],
                         [('普通故事', 'unread'), ('隐藏故事', 'locked')])

    def test_scales_to_common_client_sizes(self):
        frame = blank()
        boxes = [topic(frame, .14, .30, color=(80, 80, 80)),
                 topic(frame, .72, .30, color=(65, 180, 220))]
        for width in (1280, 1600, 2560):
            with self.subTest(width=width):
                scale = width / WIDTH
                height = round(HEIGHT * scale)
                resized = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
                scaled = [Box(b.x * scale, b.y * scale, b.width * scale, b.height * scale,
                              name=b.name) for b in boxes]
                result = read_tea_topics(resized, scaled, width, height)
                self.assertEqual(len(result), 2)
                self.assertEqual([r.status for r in result], ['unread', 'unread'])
                self.assertGreater(result[0].yellow_fraction, 0)

    def test_duplicate_ocr_keeps_one_current_target(self):
        frame = blank()
        box = topic(frame, .14, .30)
        duplicate = Box(box.x + 1, box.y, box.width, box.height,
                        name='任意话题', confidence=.99)
        result = read_tea_topics(frame, [box, duplicate], WIDTH, HEIGHT)
        self.assertEqual(len(result), 1)

    def test_invalid_geometry_is_rejected(self):
        boxes = [Box(-50, 330, 300, 30, name='框越界了'),
                 Box(210, 330, 500, 130, name='大块文字不是按钮')]
        self.assertEqual(read_tea_topics(None, boxes, WIDTH, HEIGHT), [])
        self.assertEqual(read_tea_topics(None, boxes, 0, HEIGHT), [])

    def test_expected_interaction_controls_are_not_topics(self):
        frame = blank()
        boxes = [topic(frame, .14, .30, name='享用'),
                 topic(frame, .72, .30, name='确认')]
        self.assertEqual(read_tea_topics(frame, boxes, WIDTH, HEIGHT), [])


if __name__ == '__main__':
    unittest.main()
