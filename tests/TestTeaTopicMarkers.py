"""Saved tea screenshots and explicit image edits; no game input or live OCR."""

import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from ok import Box

from src.tasks.TeaTopicRecognition import read_tea_topics
from src.tasks.FoodStatusMixin import FoodStatusMixin
from src.tasks.TeaDialogue import TeaDialogue


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "tea_topics"
CURRENT_NAMES = {'关于训练', '关于往事', '关于医疗', '关于伙伴', '关于收集', '关于仇恨'}
HISTORICAL_NAMES = {'关于作战', '关于铁血', '关于女仆', '关于力气', '关于指挥官', '关于个性'}


def fixture(name, width=None):
    record = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    frame = cv2.imread(str(FIXTURES / record['image']))
    if frame is None:
        raise RuntimeError('Fixture image is missing: ' + name)
    original_height, original_width = frame.shape[:2]
    scale = 1.0 if width is None else width / original_width
    if scale != 1:
        frame = cv2.resize(frame, (width, round(original_height * scale)),
                           interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    boxes = [Box(*(row[key] * scale for key in ('x', 'y', 'width', 'height')),
                 name=row['name'], confidence=row['confidence']) for row in record['raw_ocr']]
    return frame, boxes


def read(frame, boxes):
    height, width = frame.shape[:2]
    return read_tea_topics(frame, boxes, width, height)


def named(topics, text):
    matches = [topic for topic in topics if topic.text == text]
    if len(matches) != 1:
        raise AssertionError(f'Expected one {text!r}, found {len(matches)}')
    return matches[0]


def add_check(frame, left=1287, top=534):
    """Copy the real top-left green check onto a requested image location."""
    frame[top:top + 24, left:left + 24] = frame[252:276, 434:458].copy()


class ScreenshotTeaTask(FoodStatusMixin):
    """Run the real dialogue controller with recorded frames and a fake clock."""

    def __init__(self, frame):
        self.frame = frame
        self.height, self.width = frame.shape[:2]
        self.now = 0.
        self.frame_number = 0
        self.actions = []
        self.info_set = Mock()
        self.screenshot = Mock()

    def sleep(self, seconds):
        self.now += seconds

    def click(self, box, *, after_sleep=0):
        self.actions.append((box.name, box.x + box.width / 2,
                             box.y + box.height / 2, self.frame_number, self.now))
        self.sleep(after_sleep)

    def observe(self, dialogue, frame, boxes):
        self.frame = frame
        self.frame_number += 1
        with patch('src.tasks.TeaDialogue.time.monotonic', side_effect=lambda: self.now):
            return dialogue.step(boxes, self.now)


class TestTeaTopicMarkers(unittest.TestCase):
    def assert_current_topics(self, topics):
        self.assertEqual({topic.text for topic in topics}, CURRENT_NAMES)
        self.assertEqual(len(topics), 6)
        self.assertEqual(topics[0].text, '关于仇恨')
        self.assertEqual(topics[0].status, 'unread')
        self.assertTrue(topics[0].hidden)
        self.assertFalse(topics[0].checked)
        for topic in topics[1:]:
            self.assertEqual(topic.status, 'read', topic.text)
            self.assertTrue(topic.checked, topic.text)
            self.assertFalse(topic.hidden, topic.text)

    def test_current_six_options_prefer_unread_orange_bubble(self):
        self.assert_current_topics(read(*fixture('current_20261011')))

    def test_historical_six_options_recovered_and_checked_orange_is_not_preferred(self):
        topics = read(*fixture('historical_20261004'))
        self.assertEqual({topic.text for topic in topics}, HISTORICAL_NAMES)
        self.assertEqual(len(topics), 6)
        self.assertEqual(topics[0].text, '关于力气')
        self.assertEqual(topics[0].status, 'unread')
        self.assertFalse(topics[0].checked)
        self.assertFalse(topics[0].hidden)
        hidden = named(topics, '关于个性')
        self.assertTrue(hidden.hidden)
        self.assertTrue(hidden.checked)
        self.assertEqual(hidden.status, 'read')
        for topic in topics[1:]:
            self.assertTrue(topic.checked, topic.text)
            self.assertEqual(topic.status, 'read', topic.text)

    def test_light_wall_history_keeps_six_options_and_their_own_check_markers(self):
        topics = read(*fixture('historical_light_wall_20261004'))
        self.assertEqual({topic.text for topic in topics}, HISTORICAL_NAMES)
        self.assertEqual(len(topics), 6)
        for text in ('关于作战', '关于铁血', '关于女仆', '关于个性'):
            with self.subTest(text=text):
                used = named(topics, text)
                self.assertTrue(used.checked)
                self.assertEqual(used.status, 'read')
        for text in ('关于力气', '关于指挥官'):
            with self.subTest(text=text):
                unused = named(topics, text)
                self.assertFalse(unused.checked)
                self.assertEqual(unused.status, 'unread')
        self.assertIn(topics[0].text, ('关于力气', '关于指挥官'))
        self.assertTrue(named(topics, '关于个性').hidden)

    def test_real_pages_keep_all_six_and_marker_priority_after_uniform_resizing(self):
        for name, expected_first in [('current_20261011', '关于仇恨'),
                                     ('historical_20261004', '关于力气')]:
            for width in (1280, 1920, 2560):
                with self.subTest(fixture=name, width=width):
                    topics = read(*fixture(name, width))
                    self.assertEqual(len(topics), 6)
                    self.assertEqual(topics[0].text, expected_first)
                    self.assertEqual(topics[0].status, 'unread')
                    self.assertEqual(sum(topic.checked for topic in topics), 5)
                    self.assertEqual(sum(topic.hidden for topic in topics), 1)

    def test_hidden_label_ocr_miss_uses_its_complete_button_and_page_context(self):
        frame, boxes = fixture('current_20261011')
        boxes = [box for box in boxes if box.name != '关于仇恨']
        topics = read(frame, boxes)
        self.assertEqual(len(topics), 6)
        hidden = topics[0]
        self.assertTrue(hidden.hidden)
        self.assertFalse(hidden.checked)
        self.assertEqual(hidden.status, 'unread')
        self.assertIsNotNone(hidden.button)
        self.assertTrue(1008 <= hidden.box.x + hidden.box.width / 2 <= 1322)
        self.assertTrue(522 <= hidden.box.y + hidden.box.height / 2 <= 572)

    def test_orange_icon_does_not_make_gray_text_unread_without_a_check(self):
        frame, boxes = fixture('current_20261011')
        label_pixels = frame[533:561, 1049:1131]
        dark = cv2.cvtColor(label_pixels, cv2.COLOR_BGR2GRAY) < 140
        self.assertGreater(np.count_nonzero(dark), 100)
        label_pixels[dark] = (175, 175, 175)
        for observed in (boxes, [box for box in boxes if box.name != '关于仇恨']):
            hidden = [topic for topic in read(frame, observed) if topic.hidden]
            self.assertEqual(len(hidden), 1)
            self.assertFalse(hidden[0].checked)
            self.assertNotEqual(hidden[0].status, 'unread')

    def test_mild_dimming_keeps_the_historical_dark_unread_option(self):
        frame, boxes = fixture('historical_20261004')
        frame = np.clip(frame.astype(np.float32) * .9, 0, 255).astype(np.uint8)
        topics = read(frame, boxes)
        self.assertEqual(len(topics), 6)
        self.assertEqual(topics[0].text, '关于力气')
        self.assertEqual(topics[0].status, 'unread')

    def test_orange_graphic_without_other_recognized_topics_does_not_authorize_fallback(self):
        frame, boxes = fixture('current_20261011')
        controls_only = [box for box in boxes if box.name in ('自动', '跳过')]
        self.assertEqual(read(frame, controls_only), [])

    def test_added_check_overrides_unread_hidden_bubble(self):
        frame, boxes = fixture('current_20261011')
        add_check(frame)
        hidden = named(read(frame, boxes), '关于仇恨')
        self.assertTrue(hidden.hidden)
        self.assertTrue(hidden.checked)
        self.assertEqual(hidden.status, 'read')

    def test_ocr_missing_hidden_with_added_check_is_still_read(self):
        frame, boxes = fixture('current_20261011')
        add_check(frame)
        topics = read(frame, [box for box in boxes if box.name != '关于仇恨'])
        hidden = [topic for topic in topics if topic.hidden]
        self.assertEqual(len(hidden), 1)
        self.assertTrue(hidden[0].checked)
        self.assertEqual(hidden[0].status, 'read')

    def test_yellow_label_cannot_override_its_existing_right_hand_check(self):
        frame, boxes = fixture('current_20261011')
        text_pixels = frame[251:276, 194:278]
        neutral_ink = ((np.ptp(text_pixels.astype(np.int16), axis=2) < 20)
                       & (cv2.cvtColor(text_pixels, cv2.COLOR_BGR2GRAY) < 190))
        self.assertGreater(np.count_nonzero(neutral_ink), 100)
        text_pixels[neutral_ink] = (50, 190, 245)
        used = named(read(frame, boxes), '关于训练')
        self.assertTrue(used.checked)
        self.assertEqual(used.status, 'read')
        self.assertFalse(used.hidden, 'Yellow label text does not create an orange speech bubble')

    def test_green_marker_outside_the_capsule_does_not_mark_hidden_topic_read(self):
        frame, boxes = fixture('current_20261011')
        add_check(frame, left=1360, top=534)
        hidden = named(read(frame, boxes), '关于仇恨')
        self.assertFalse(hidden.checked)
        self.assertEqual(hidden.status, 'unread')

    def test_isolated_glyphs_bubble_and_check_without_capsule_are_not_read_options(self):
        real, boxes = fixture('current_20261011')
        frame = np.full_like(real, (75, 105, 135))
        frame[533:561, 1049:1131] = real[533:561, 1049:1131]  # label only
        frame[533:560, 1020:1048] = real[533:560, 1020:1048]  # orange bubble only
        frame[534:558, 1287:1311] = real[252:276, 434:458]  # separate check only
        hidden_box = [box for box in boxes if box.name == '关于仇恨']
        self.assertEqual(read(frame, hidden_box), [])


class TestTeaTopicMarkerDialogue(unittest.TestCase):
    def prepare(self, fixture_name='current_20261011'):
        frame, boxes = fixture(fixture_name)
        task = ScreenshotTeaTask(frame)
        dialogue = TeaDialogue(task, deadline=120)
        return task, dialogue, frame, boxes

    def assert_hidden_click(self, action):
        _, x, y, _, _ = action
        self.assertTrue(1008 <= x <= 1322, action)
        self.assertTrue(522 <= y <= 572, action)

    def test_real_six_options_need_two_frames_then_click_unchecked_hidden_topic(self):
        task, dialogue, frame, boxes = self.prepare()
        self.assertEqual(task.observe(dialogue, frame, boxes), 'handled')
        self.assertEqual(task.actions, [])
        self.assertEqual(task.observe(dialogue, frame, boxes), 'handled')
        self.assertEqual(len(task.actions), 1)
        self.assertEqual(task.actions[0][0], '关于仇恨')
        self.assert_hidden_click(task.actions[0])

    def test_missing_then_restored_hidden_ocr_has_stable_identity_and_selects_hidden(self):
        task, dialogue, frame, boxes = self.prepare()
        missing = [box for box in boxes if box.name != '关于仇恨']
        task.observe(dialogue, frame, missing)
        self.assertEqual(task.actions, [])
        task.observe(dialogue, frame, boxes)
        self.assertEqual(len(task.actions), 1)
        self.assertEqual(task.actions[0][0], '关于仇恨')
        self.assert_hidden_click(task.actions[0])

    def test_dropped_click_and_changed_ocr_retry_same_button_before_second_skip(self):
        task, dialogue, frame, boxes = self.prepare()
        animation = np.full_like(frame, (75, 105, 135))
        skip_boxes = [box for box in boxes if box.name in ('自动', '跳过')]
        task.observe(dialogue, animation, skip_boxes)
        self.assertEqual([action[0] for action in task.actions], ['跳过'])
        task.observe(dialogue, frame, boxes)
        task.observe(dialogue, frame, boxes)
        self.assertEqual([action[0] for action in task.actions], ['跳过', '关于仇恨'])

        changed = [Box(box.x, box.y, box.width, box.height,
                       name='关于仇很' if box.name == '关于仇恨' else box.name,
                       confidence=box.confidence) for box in boxes]
        for _ in range(4):
            task.observe(dialogue, frame, changed)
            if len(task.actions) >= 3:
                break
        self.assertEqual([action[0] for action in task.actions], ['跳过', '关于仇恨', '关于仇很'])
        self.assert_hidden_click(task.actions[1])
        self.assert_hidden_click(task.actions[2])
        self.assertEqual(task.actions[1][1:3], task.actions[2][1:3])
        self.assertGreaterEqual(task.actions[2][4] - task.actions[1][4], 1.5)

        # Only after the accepted choice has left the menu for two frames may
        # the second skip advance the dialogue.
        task.observe(dialogue, animation, skip_boxes)
        self.assertEqual(len(task.actions), 3)
        task.observe(dialogue, animation, skip_boxes)
        self.assertEqual([action[0] for action in task.actions],
                         ['跳过', '关于仇恨', '关于仇很', '跳过'])

    def test_checked_orange_option_cannot_beat_unchecked_regular_option(self):
        task, dialogue, frame, boxes = self.prepare('historical_20261004')
        task.observe(dialogue, frame, boxes)
        task.observe(dialogue, frame, boxes)
        self.assertEqual([action[0] for action in task.actions], ['关于力气'])
        _, x, y, _, _ = task.actions[0]
        self.assertTrue(1074 <= x <= 1390)
        self.assertTrue(379 <= y <= 430)


if __name__ == '__main__':
    unittest.main()
