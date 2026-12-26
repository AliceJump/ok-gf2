"""Replay the actual 09-28 OCR omissions through task flows, without game input."""

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import cv2
import numpy as np
from ok import Box

from src.tasks.LocalOcr import enlarged_region
from TestActivitySupplySynapse import SynapseFlow, full_sequence
from TestPassRewards import Frames, claimed, popup

FOLDER = Path(__file__).parent / 'fixtures/control_ocr_20260928'
RECORDS = json.loads((FOLDER / 'observations.json').read_text(encoding='utf-8'))


def boxes(records):
    return [Box(r['x'], r['y'], r['width'], r['height'], name=r['name']) for r in records]


def scene(*names):
    frame = np.zeros((1053, 1918, 3), dtype=np.uint8)
    for name in names:
        x, y = RECORDS[name]['origin']
        crop = cv2.imread(str(FOLDER / (name + '.png')))
        frame[y:y + crop.shape[0], x:x + crop.shape[1]] = crop
    return frame


def local_read(frame):
    for name in ('supply_header', 'supply_mode'):
        shape = RECORDS[name]['shape']
        if frame.shape[:2] == (shape[0] * 2, shape[1] * 2):
            return boxes(RECORDS[name]['local'])
    raise AssertionError('Unexpected enlarged crop: ' + str(frame.shape))


class TestRewardLocalOcr(unittest.TestCase):
    def test_actual_story_omissions_still_click_supply_and_finish_flow(self):
        frames = full_sequence()
        frames[2] = SimpleNamespace(name='failed_story', boxes=boxes(RECORDS['supply_full']),
                                    crops={}, frame=scene('supply_header', 'supply_mode'))
        flow = SynapseFlow(frames)
        original = flow.read_ocr
        flow.ocr.side_effect = lambda **kw: local_read(kw['frame']) if 'frame' in kw else original(**kw)
        self.assertTrue(flow.run())
        self.assertIn('物资', flow.clicks)
        self.assertIn('自律', flow.clicks)

    def test_actual_171_counter_does_not_block_visible_claim_button(self):
        initial = boxes(RECORDS['pass_full'])
        flow = Frames([initial] * 3 + [popup(), claimed(), claimed()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicked.count('一键领取'), 1)
        self.assertIn('点击空白处关闭', flow.clicked)

    def test_actual_page_without_bottom_button_is_skipped(self):
        initial = [b for b in boxes(RECORDS['pass_full']) if b.name != '一键领取']
        flow = Frames([initial])
        self.assertTrue(flow.run())
        self.assertNotIn('一键领取', flow.clicked)

    def test_crop_coordinates_are_restored_and_outside_boxes_rejected(self):
        task = SimpleNamespace(width=1918, height=1053, frame=scene('supply_mode'))
        task.ocr = Mock(return_value=boxes(RECORDS['supply_mode']['local']) + [
            Box(5000, 5000, 30, 30, name='物资')])
        result = enlarged_region(task, RECORDS['supply_mode']['region'])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].name, '物资')
        self.assertTrue(1760 < result[0].x < 1830)
        self.assertTrue(960 < result[0].y < 1000)


if __name__ == '__main__':
    unittest.main()
