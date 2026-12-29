"""Recorded PC toolbar shapes and their return-home integration."""

from pathlib import Path
import json
import unittest

import cv2
import numpy as np
from ok import Box

from src.tasks.HomeNavigationRecognition import (
    navigation_button, dialog_sample, dialog_unchanged, personal_information_page,
)
import TestHomeRecovery as recovery_fixture


def screen(name):
    crop = cv2.imread(str(Path(__file__).parent / 'fixtures/home_navigation' / (name + '.png')))
    frame = np.zeros((1053, 1918, 3), np.uint8)
    frame[:crop.shape[0], :crop.shape[1]] = crop
    return frame


def profile_boxes(width=3822, height=2131, *, labels=None, decorate=False):
    """Saved UI labels only: no player names, UID values or card contents."""
    path = Path(__file__).parent / 'fixtures/home_navigation/profile_labels_20261005.ocr.json'
    records = json.loads(path.read_text(encoding='utf-8'))
    boxes = []
    for record in records:
        text = record['text']
        if labels is not None and text not in labels:
            continue
        if decorate:
            text = '【' + ' '.join(text) + '】_'
        x, y = record['center']
        boxes.append(Box(round(x * width) - 10, round(y * height) - 5,
                         20, 10, name=text))
    return boxes


class TestPersonalInformationRecognition(unittest.TestCase):
    def test_recorded_generic_labels_identify_profile_at_multiple_resolutions(self):
        for width, height in ((3822, 2131), (1920, 1080), (1280, 720), (2560, 1440)):
            with self.subTest(width=width, height=height):
                self.assertTrue(personal_information_page(profile_boxes(width, height), width, height))

    def test_containment_matching_accepts_ocr_spaces_and_decoration(self):
        self.assertTrue(personal_information_page(profile_boxes(decorate=True), 3822, 2131))
        boxes = profile_boxes(labels={'个人信息', '设置', 'UID'})
        for box in boxes:
            if box.name == 'UID':
                box.name = '（ｕ ｉ ｄ）'
        self.assertTrue(personal_information_page(boxes, 3822, 2131))

    def test_either_secondary_tab_and_one_body_label_survive_missing_anchors(self):
        for tab in ('资源', '设置'):
            for body in ('UID', '人形展示', '助战人形', '更换名片'):
                with self.subTest(tab=tab, body=body):
                    boxes = profile_boxes(labels={'个人信息', tab, body})
                    self.assertTrue(personal_information_page(boxes, 3822, 2131))

    def test_missing_identity_header_secondary_tab_or_body_does_not_identify_profile(self):
        for labels in (
            {'资源', '设置', 'UID', '人形展示'},
            {'个人信息', 'UID', '助战人形'},
            {'个人信息', '资源', '设置'},
            {'个人信息', '设置', '加密'},
            {'UID'}, {'设置'}, {'UID', '设置'}, set(),
        ):
            with self.subTest(labels=labels):
                self.assertFalse(personal_information_page(profile_boxes(labels=labels), 3822, 2131))

    def test_correct_words_in_wrong_regions_are_not_profile(self):
        width, height = 1920, 1080
        for misplaced in ('个人信息', '设置', 'UID', '人形展示', '助战人形', '更换名片'):
            labels = {'个人信息', '设置', misplaced}
            if misplaced in ('个人信息', '设置'):
                labels.add('UID')
            boxes = profile_boxes(width, height, labels=labels)
            for box in boxes:
                if box.name == misplaced:
                    box.x, box.y = round(.48 * width), round(.48 * height)
            with self.subTest(misplaced=misplaced):
                self.assertFalse(personal_information_page(boxes, width, height))

    def test_announcement_body_mentioning_all_labels_does_not_identify_profile(self):
        width, height = 1920, 1080
        notice = [Box(500, 200, 800, 50, name='公告：个人信息、资源与设置功能说明'),
                  Box(500, 330, 800, 50, name='UID、人形展示、助战人形、更换名片功能更新')]
        self.assertFalse(personal_information_page(notice, width, height))
        # A generic settings label outside the notice still does not supply
        # the profile's required title in its upper-right tab strip.
        notice += profile_boxes(width, height, labels={'设置'})
        self.assertFalse(personal_information_page(notice, width, height))

    def test_invalid_dimensions_are_not_profile(self):
        for width, height in ((0, 1080), (1920, 0), (-1, 1080), (1920, -1)):
            with self.subTest(width=width, height=height):
                self.assertFalse(personal_information_page(profile_boxes(), width, height))


class TestHomeNavigation(unittest.TestCase):
    def test_recorded_black_and_white_toolbar_glyphs_at_multiple_sizes(self):
        for theme in ('light', 'dark'):
            for size in ((1918, 1053), (1280, 720), (3836, 2106)):
                with self.subTest(theme=theme, size=size):
                    frame = cv2.resize(screen(theme), size)
                    result = navigation_button(frame)
                    self.assertIsNotNone(result)
                    self.assertAlmostEqual((result.x + result.width / 2) / size[0], 142 / 1918, delta=.005)

    def test_inverted_and_dimmed_glyphs_still_match_by_shape(self):
        original = screen('light')
        for frame in (255 - original, (original * .3).astype(np.uint8)):
            self.assertIsNotNone(navigation_button(frame))

    def test_home_arrow_alone_blank_and_other_regions_are_not_shortcuts(self):
        only_arrow = screen('light')
        only_arrow[:, 90:] = 0
        relocated = np.zeros_like(only_arrow)
        relocated[400:526, 800:1107] = screen('light')[:126, :307]
        for frame in (None, screen('home'), only_arrow, relocated, np.zeros_like(only_arrow)):
            self.assertIsNone(navigation_button(frame))

    def test_shortcut_precedes_escape_then_falls_back_if_clicks_do_nothing(self):
        fixture = recovery_fixture.TestHomeRecovery()
        fixture.setUp()
        task = fixture.task
        task.executor.frame = screen('light')
        button = Box(1100, 700, 100, 40, name='确定')
        fixture.text_boxes = [button]
        for _ in range(3):
            self.assertFalse(task.is_main())
        self.assertEqual([c.args[0].name for c in task.click.call_args_list], ['返回导航'] * 3)
        task.back.assert_not_called()
        self.assertFalse(task.is_main())
        task.back.assert_called_once()
        self.assertEqual(task.next_frame.call_count, 4)

    def test_shortcut_respects_read_only_and_running_loop(self):
        fixture = recovery_fixture.TestHomeRecovery()
        fixture.setUp()
        task = fixture.task
        task.executor.frame = screen('light')
        task.is_main(esc=False)
        task.click.assert_not_called()
        fixture.text_boxes = [Box(500, 300, 300, 40, name='循环进行中——')]
        self.assertFalse(task.is_main())
        task.click.assert_not_called()
        task.back.assert_not_called()

    def test_changing_dialog_defers_confirmation_until_it_settles(self):
        fixture = recovery_fixture.TestHomeRecovery()
        fixture.setUp()
        task = fixture.task
        fixture.text_boxes = [Box(1100, 700, 100, 40, name='确认')]
        task.executor.frame = np.zeros((1080, 1920, 3), np.uint8)
        for _ in range(5):
            task.is_main()
        task.executor.frame[:] = 180
        task.is_main()
        self.assertFalse(any(isinstance(c.args[0], Box) for c in task.click.call_args_list))
        self.assertFalse(dialog_unchanged(dialog_sample(np.zeros_like(task.frame)), dialog_sample(task.frame)))


if __name__ == '__main__':
    unittest.main()
