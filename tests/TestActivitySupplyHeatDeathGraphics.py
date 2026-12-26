"""Recorded Heat Death completion marks; transformations below are synthetic."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

import cv2
import numpy as np
from ok import Box

from src.tasks.SupplyStageRecognition import completed_check, selected_pointer


FIXTURES = Path(__file__).parent / 'fixtures/activity_supply'
ROOT = FIXTURES / 'heatdeath_stages'
CAPTURES = json.loads((ROOT / 'captures.json').read_text(encoding='utf-8'))['captures']


def capture(index=0):
    record = CAPTURES[index]
    frame = cv2.imread(str(ROOT / record['path']))
    boxes = [Box(b['x'], b['y'], b['width'], b['height'], name=b['name'])
             for b in record['boxes']]
    return frame, boxes


def moved(frame, boxes, scale, size):
    """Uniformly resize the original strip; change only the surrounding canvas."""
    content = cv2.resize(frame, None, fx=scale, fy=scale,
                         interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    width, height = size
    left, top = (width - content.shape[1]) // 2, (height - content.shape[0]) // 2
    assert min(left, top) >= 0
    result = np.full((height, width, 3), 24, np.uint8)
    result[top:top + content.shape[0], left:left + content.shape[1]] = content
    transformed = [Box(round(b.x * scale + left), round(b.y * scale + top),
                       round(b.width * scale), round(b.height * scale), name=b.name)
                   for b in boxes]
    return result, transformed


class TestHeatDeathStageGraphics(unittest.TestCase):
    def test_all_six_recorded_strips_have_three_real_completed_stages(self):
        for index, record in enumerate(CAPTURES):
            frame, boxes = capture(index)
            self.assertEqual([b.name for b in boxes], ['DF-1-3', 'DF-1-4', 'DF-1-5'])
            for box, x in zip(boxes, (290, 740, 1189)):
                with self.subTest(source=record['source'], stage=box.name):
                    found = completed_check(frame, box, skin='heatdeath')
                    self.assertIsNotNone(found)
                    self.assertAlmostEqual(found[0], x, delta=1)
                    self.assertAlmostEqual(found[1], 32, delta=1)

    def test_recorded_strips_have_exact_declared_content(self):
        for record in CAPTURES:
            with self.subTest(source=record['source']):
                self.assertEqual(hashlib.sha256((ROOT / record['path']).read_bytes()).hexdigest(),
                                 record['sha256'])

    def test_removed_highest_check_does_not_borrow_a_lower_stages_check(self):
        frame, boxes = capture()
        frame[10:53, 1167:1211] = 20
        self.assertIsNotNone(completed_check(frame, boxes[0], skin='heatdeath'))
        self.assertIsNotNone(completed_check(frame, boxes[1], skin='heatdeath'))
        self.assertIsNone(completed_check(frame, boxes[2], skin='heatdeath'))

    def test_orange_disc_without_white_tick_is_not_completion(self):
        frame, boxes = capture()
        for x in (290, 740, 1189):
            frame[10:53, x-23:x+23] = 20
            cv2.circle(frame, (x, 32), 16, (245, 245, 245), -1)
            cv2.circle(frame, (x, 32), 14, (10, 100, 245), -1)
        for box in boxes:
            self.assertIsNone(completed_check(frame, box, skin='heatdeath'))

    def test_checkmark_survives_greyscale_and_reversed_contrast(self):
        frame, boxes = capture()
        frame = cv2.cvtColor(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
        for variant in (frame, 255 - frame):
            for box in boxes:
                self.assertIsNotNone(completed_check(variant, box, skin='heatdeath'))

    def test_old_red_star_graphics_do_not_satisfy_new_tick_signal(self):
        frame = cv2.imread(str(Path(__file__).parent / 'images/activity_supply_list.png'))
        for x in (412, 862, 1311):
            self.assertIsNone(completed_check(frame, Box(x-30, 127, 60, 20), skin='heatdeath'))

    def test_grey_unfilled_synapse_stars_do_not_satisfy_new_tick_signal(self):
        frame = cv2.imread(str(FIXTURES / 'new_chapter_20261013.png'))
        self.assertIsNone(completed_check(frame, Box(929, 476, 84, 28, name='IF-1-4'),
                                         skin='heatdeath'))

    def test_default_synapse_behavior_keeps_its_own_recorded_glyph(self):
        frame = cv2.imread(str(FIXTURES / 'new_chapter_20261013.png'))
        box = Box(74, 480, 76, 22, name='IF-1-2')
        self.assertEqual(completed_check(frame, box), completed_check(frame, box, skin='synapse'))
        self.assertIsNotNone(completed_check(frame, box))

    def test_default_skin_does_not_silently_use_the_heatdeath_template(self):
        frame, boxes = capture()
        for box in boxes:
            self.assertIsNone(completed_check(frame, box))

    def test_auto_recognizes_both_recorded_white_tick_appearances(self):
        for index in range(len(CAPTURES)):
            frame, boxes = capture(index)
            for box in boxes:
                self.assertIsNotNone(completed_check(frame, box, skin='auto'))
        frame = cv2.imread(str(FIXTURES / 'new_chapter_20261013.png'))
        self.assertIsNotNone(completed_check(frame, Box(74, 480, 76, 22), skin='auto'))

    def test_uniform_glyphs_survive_independent_canvas_aspect_and_size_changes(self):
        frame, boxes = capture()
        for scale, size in ((.6, (1280, 720)), (.8, (1920, 1200)),
                            (1., (2560, 1080)), (1.5, (2560, 1440)),
                            (2., (3440, 1440))):
            resized, transformed = moved(frame, boxes, scale, size)
            for box in transformed:
                with self.subTest(scale=scale, size=size, stage=box.name):
                    self.assertIsNotNone(completed_check(resized, box, skin='heatdeath'))

    def test_empty_invalid_or_offscreen_inputs_do_not_authorize_a_stage(self):
        frame, boxes = capture()
        for bad in (None, np.zeros((10, 10), np.uint8), frame.astype(np.float32)):
            self.assertIsNone(completed_check(bad, boxes[0], skin='heatdeath'))
        for box in (SimpleNamespace(x=0, y=0, width=0, height=0), Box(1800, 1000, 50, 20)):
            self.assertIsNone(completed_check(frame, box, skin='heatdeath'))


def selected_capture():
    data = json.loads((ROOT / 'selected.json').read_text(encoding='utf-8'))
    frame = cv2.imread(str(ROOT / data['strip']['path']))
    left, top = data['strip']['crop'][:2]
    boxes = [Box(b['x'] - left, b['y'] - top, b['width'], b['height'], name=b['name'])
             for b in data['full_boxes'] if b['name'] in ('DF-1-3', 'DF-1-4', 'DF-1-5')]
    return frame, boxes


class TestSharedStageSelection(unittest.TestCase):
    def test_real_double_chevron_selects_only_its_own_gold_card(self):
        frame, boxes = selected_capture()
        self.assertEqual({b.name: selected_pointer(frame, b) for b in boxes},
                         {'DF-1-3': False, 'DF-1-4': False, 'DF-1-5': True})

    def test_all_six_real_unselected_lists_have_no_selection_pointer(self):
        for index in range(len(CAPTURES)):
            frame, boxes = capture(index)
            for box in boxes:
                self.assertFalse(selected_pointer(frame, box))

    def test_pointer_without_card_border_is_not_selection(self):
        frame, boxes = selected_capture()
        frame[80:125, 870:] = 20
        self.assertFalse(selected_pointer(frame, boxes[-1]))

    def test_card_border_without_pointer_is_not_selection(self):
        frame, boxes = selected_capture()
        frame[20:80, 1030:1080] = 20
        self.assertFalse(selected_pointer(frame, boxes[-1]))

    def test_darkened_background_below_a_modal_is_not_selected(self):
        frame, boxes = selected_capture()
        dark = (frame.astype(np.float32) * .40).astype(np.uint8)
        self.assertFalse(selected_pointer(dark, boxes[-1]))

    def test_blurred_pointer_and_border_are_not_selection_evidence(self):
        frame, boxes = selected_capture()
        blurred = cv2.GaussianBlur(frame, (11, 11), 4)
        self.assertFalse(selected_pointer(blurred, boxes[-1]))

    def test_uniform_size_and_canvas_changes_keep_only_the_selected_card(self):
        frame, boxes = selected_capture()
        for scale, size in ((.6, (1280, 720)), (.8, (1920, 1200)),
                            (1., (2560, 1080)), (1.5, (2560, 1440)),
                            (2., (3440, 1440))):
            resized, transformed = moved(frame, boxes, scale, size)
            for box in transformed:
                with self.subTest(scale=scale, size=size, stage=box.name):
                    self.assertEqual(selected_pointer(resized, box), box.name == 'DF-1-5')

    def test_grey_pointer_and_border_do_not_count_as_gold_selection(self):
        frame, boxes = selected_capture()
        grey = cv2.cvtColor(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
        self.assertFalse(selected_pointer(grey, boxes[-1]))

    def test_invalid_frames_or_labels_do_not_authorize_selection(self):
        frame, boxes = selected_capture()
        for bad in (None, np.zeros((10, 10), np.uint8), frame.astype(np.float32)):
            self.assertFalse(selected_pointer(bad, boxes[-1]))
        self.assertFalse(selected_pointer(frame, SimpleNamespace(x=0, y=0, width=0, height=0)))


if __name__ == '__main__':
    unittest.main()
