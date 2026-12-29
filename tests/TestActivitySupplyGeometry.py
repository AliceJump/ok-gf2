"""Recorded supply graphics keep their shape on wider and taller canvases."""

import unittest

import cv2
import numpy as np
from ok import Box

from src.tasks.ActivitySupplyMixin import ActivitySupplyMixin, _supply_template
from TestActivitySupply import stages
from TestActivitySupplySynapse import recorded_boxes, recorded_frame


class SupplyGeometryHarness(ActivitySupplyMixin):
    def __init__(self, width, height, skin):
        self.width, self.height = width, height
        self._supply_skin = skin


def reframe(frame, boxes, size, *, edge=False):
    """Scale the whole recorded content uniformly; extra pixels are margins."""
    width, height = size
    old_height, old_width = frame.shape[:2]
    scale = min(width / old_width, height / old_height)
    content = cv2.resize(frame, (round(old_width * scale), round(old_height * scale)))
    left, top = width - content.shape[1], height - content.shape[0]
    if not edge:
        left, top = left // 2, top // 2
    canvas = np.zeros((height, width, 3), dtype=np.uint8)
    canvas[top:top + content.shape[0], left:left + content.shape[1]] = content
    moved = [Box(round(box.x * scale + left), round(box.y * scale + top),
                 round(box.width * scale), round(box.height * scale), name=box.name)
             for box in boxes]
    return canvas, moved


class TestActivitySupplyGeometry(unittest.TestCase):
    sizes = ((1280, 720), (1920, 1200), (2560, 1080), (3440, 1440), (3840, 1440))

    def test_recorded_cf_cleared_and_selected_graphics_survive_aspect_changes(self):
        for size in self.sizes:
            for selected in (False, True):
                for edge in (False, True):
                    with self.subTest(size=size, selected=selected, edge=edge):
                        boxes, original = stages(selected=selected)
                        frame, boxes = reframe(original, boxes, size, edge=edge)
                        task = SupplyGeometryHarness(*size, 'cf')
                        stage = next(box for box in boxes if box.name == 'CF-1-5')
                        self.assertIsNotNone(task._supply_star_group(frame, stage))
                        self.assertEqual(task._supply_selected(frame, stage), selected)
                        self.assertIsNone(task._supply_best_stage(boxes, frame))

    def test_recorded_synapse_graphics_survive_aspect_changes(self):
        for size in self.sizes:
            for capture in ('list', 'selected'):
                for edge in (False, True):
                    with self.subTest(size=size, capture=capture, edge=edge):
                        frame, boxes = reframe(recorded_frame(capture), recorded_boxes(capture),
                                               size, edge=edge)
                        task = SupplyGeometryHarness(*size, 'synapse')
                        stage = next(box for box in task._supply_stage_boxes(boxes)
                                     if box.name == 'AF-1-5')
                        self.assertIsNotNone(task._supply_star_group(frame, stage))
                        self.assertEqual(task._supply_selected(frame, stage), capture == 'selected')
                        # The selected card's check is covered by the detail sidebar.
                        self.assertEqual(task._supply_best_stage(boxes, frame).name,
                                         'AF-1-5' if capture == 'list' else 'AF-1-4')

    def test_synapse_pointer_and_gold_border_remain_required_after_uniform_scaling(self):
        for missing in ('pointer', 'border'):
            original = recorded_frame('selected').copy()
            region = ((410, 438, 1293, 1333) if missing == 'pointer'
                      else (483, 493, 1155, 1410))
            y1, y2, x1, x2 = region
            original[y1:y2, x1:x2] = recorded_frame('list')[y1:y2, x1:x2]
            for size in ((1280, 720), (1920, 1200), (3440, 1440)):
                with self.subTest(missing=missing, size=size):
                    frame, boxes = reframe(original, recorded_boxes('selected'), size, edge=True)
                    task = SupplyGeometryHarness(*size, 'synapse')
                    stage = next(box for box in task._supply_stage_boxes(boxes)
                                 if box.name == 'AF-1-5')
                    self.assertIsNotNone(task._supply_star_group(frame, stage))
                    self.assertFalse(task._supply_selected(frame, stage))

    def test_squashed_cf_star_silhouettes_cannot_be_stretched_into_clear_evidence(self):
        task = SupplyGeometryHarness(1918, 1053, 'cf')
        target = Box(980, 490, 40, 20, name='CF-1-5')
        template = _supply_template('cleared_star')
        for size in ((30, 10), (12, 25)):
            with self.subTest(size=size):
                frame = np.zeros((1053, 1918, 3), dtype=np.uint8)
                squashed = cv2.resize(template, size, interpolation=cv2.INTER_NEAREST)
                for x in (825, 861, 897):
                    patch = frame[500:500 + size[1], x:x + size[0]]
                    patch[squashed > 0] = (0, 0, 255)
                self.assertIsNone(task._supply_star_group(frame, target))


if __name__ == '__main__':
    unittest.main()
