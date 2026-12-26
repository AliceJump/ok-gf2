"""Real cultivation OCR and status crops in equally scaled UI layouts."""

import json
from pathlib import Path
import unittest
from unittest.mock import Mock

import cv2
import numpy as np
from ok import Box

from TestCultivation import CultivationFrames, planting_rewards, reward_popup


REFERENCE = (1918, 1053)
SIZES = ((1280, 720), (1918, 1053), (1918, 1173), (1600, 1200),
         (2560, 1080), (3440, 1440), (3840, 2160))
FIXTURES = Path(__file__).parent / 'fixtures/cultivation'
RECORDED = {record['kind']: record for record in json.loads(
    (FIXTURES / 'tall_20261008_ocr.json').read_text(encoding='utf-8'))}


def position(x, y, size, horizontal='center', vertical='center'):
    width, height = size
    scale = min(width / REFERENCE[0], height / REFERENCE[1])
    dx = (width - REFERENCE[0] * scale) * {'left': 0, 'center': .5, 'right': 1}[horizontal]
    dy = (height - REFERENCE[1] * scale) * {'top': 0, 'center': .5, 'bottom': 1}[vertical]
    return x * scale + dx, y * scale + dy


def scaled_boxes(boxes, size, horizontal='center', vertical='center'):
    scale = min(size[0] / REFERENCE[0], size[1] / REFERENCE[1])
    result = []
    for box in boxes:
        x, y = position(box.x, box.y, size, horizontal, vertical)
        result.append(Box(x, y, box.width * scale, box.height * scale, name=box.name))
    return result


def recorded_boxes(kind, size):
    boxes = [Box(**row) for row in RECORDED[kind]['records']]
    if kind.startswith('plant'):
        return scaled_boxes(boxes, size, 'right', 'top')
    # The source F2 panel is centered in 1918x1173: remove its extra 60 px.
    for box in boxes:
        box.y -= 60
    return scaled_boxes(boxes, size)


def status_frame(size, strip='done', face='done'):
    frame = np.full((size[1], size[0], 3), 40, np.uint8)
    scale = min(size[0] / REFERENCE[0], size[1] / REFERENCE[1])
    for name, state, x, y in [('strip', strip, .677, .735), ('face', face, .798, .532)]:
        path = (f'tall_done_{name}_20261008.png' if state == 'done' else f'available_{name}.png')
        crop = cv2.imread(str(FIXTURES / path))
        if crop is None:
            raise AssertionError('Missing recorded status crop')
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        x, y = position(round(x * REFERENCE[0]), round(y * REFERENCE[1]), size)
        x, y = round(x), round(y)
        frame[y:y + crop.shape[0], x:x + crop.shape[1]] = crop
    return frame


def popup(size):
    title, close = reward_popup()
    return (scaled_boxes([title], size, vertical='top')
            + scaled_boxes([close], size, vertical='bottom'))


def point_events(flow):
    width, height = flow.task.width, flow.task.height
    return [(value[0] * width, value[1] * height) for kind, value in flow.events
            if kind == 'click' and isinstance(value, tuple)]


class TestCultivationGeometry(unittest.TestCase):
    def assert_points(self, actual, expected):
        self.assertEqual(len(actual), len(expected))
        for actual_point, expected_point in zip(actual, expected):
            for value, wanted in zip(actual_point, expected_point):
                self.assertAlmostEqual(value, wanted, delta=1)

    def test_actual_tall_flower_panel_reads_watering_counter_not_fertilizer(self):
        for kind, count in [('plant_available', 0), ('plant_done', 1)]:
            flow = CultivationFrames([], size=(1918, 1173))
            boxes = recorded_boxes(kind, (1918, 1173))
            self.assertTrue(flow.task._cultivation_page(boxes))
            self.assertEqual(flow.task._cultivation_count(boxes), count)

    def test_recorded_unwatered_panel_reaches_water_then_bound_planting_rewards(self):
        for size in SIZES:
            with self.subTest(size=size):
                before, after = [recorded_boxes(kind, size) for kind in ('plant_available', 'plant_done')]
                rewards = scaled_boxes(planting_rewards(available=True), size)
                empty = scaled_boxes(planting_rewards(), size)
                flow = CultivationFrames([before, popup(size), after, rewards, popup(size),
                                          empty, empty, after], size=size)
                self.assertTrue(flow.run())
                self.assertEqual(flow.events.count(('click', '键领取')), 1)
                self.assertEqual(flow.events.count(('click', '点击空白处关闭')), 2)
                self.assert_points(point_events(flow), [
                    position(.812 * 1918, .508 * 1053, size, 'right', 'top'),
                    position(.036 * 1918, .934 * 1053, size, 'left', 'bottom'),
                    position(.783 * 1918, .184 * 1053, size),
                ])

    def test_real_one_of_one_still_checks_bound_rewards_without_watering(self):
        for size in SIZES:
            with self.subTest(size=size):
                plant = recorded_boxes('plant_done', size)
                empty = scaled_boxes(planting_rewards(), size)
                flow = CultivationFrames([plant, empty, empty, plant], size=size)
                self.assertTrue(flow.run())
                self.assert_points(point_events(flow), [
                    position(.036 * 1918, .934 * 1053, size, 'left', 'bottom'),
                    position(.783 * 1918, .184 * 1053, size),
                ])

    def test_real_f2_done_crops_close_after_two_frames_without_reopening(self):
        for size in SIZES:
            with self.subTest(size=size):
                flow = CultivationFrames([recorded_boxes('overlay_done', size)],
                                          pixels=status_frame(size), size=size)
                flow.task.back = Mock()
                flow.task.return_to_activity_world = Mock(return_value=True)
                self.assertTrue(flow.run())
                self.assertEqual(flow.task.next_frame.call_count, 2)
                self.assertEqual(flow.events, [])
                flow.task.back.assert_called_once_with(after_sleep=.4)
                flow.task.return_to_activity_world.assert_called_once()

    def test_f2_status_keeps_both_original_color_requirements(self):
        for size in SIZES:
            for strip, face in [('available', 'available'), ('available', 'done'), ('done', 'available')]:
                with self.subTest(size=size, strip=strip, face=face):
                    flow = CultivationFrames([], pixels=status_frame(size, strip, face), size=size)
                    flow.task.executor.frame = flow.pixels
                    self.assertEqual(flow.task._cultivation_overlay_status(
                        recorded_boxes('overlay_done', size)), 'unknown')

    def test_missing_or_conflicting_water_counter_never_borrows_fertilizer(self):
        for size in SIZES:
            for conflict in (False, True):
                with self.subTest(size=size, conflict=conflict):
                    boxes = recorded_boxes('plant_available', size)
                    counts = [box for box in boxes if box.name == '0/1']
                    water = min(counts, key=lambda box: box.x)
                    if conflict:
                        boxes.append(Box(water.x + 2, water.y, water.width, water.height, name='1/1'))
                    else:
                        boxes.remove(water)
                    flow = CultivationFrames([boxes], size=size)
                    self.assertFalse(flow.run())
                    self.assertEqual(flow.events, [])

    def test_visible_counter_without_all_plant_markers_never_authorizes_water(self):
        size = (1918, 1173)
        for missing in ('盛放值', '栽培天数', '生长阶段', '浇灌'):
            with self.subTest(missing=missing):
                boxes = [box for box in recorded_boxes('plant_available', size) if missing not in box.name]
                flow = CultivationFrames([boxes], size=size)
                self.assertFalse(flow.run())
                self.assertEqual(flow.events, [])

    def test_recorded_20261218_harvest_unplanted_and_seed_captures_complete_watering(self):
        records = {
            item['kind']: item
            for item in json.loads((FIXTURES / 'harvest_seed_20261218_ocr.json').read_text(encoding='utf-8'))
        }

        def capture_boxes(kind, size):
            entry = records[kind]
            src_w, src_h = entry['size']
            raw = [Box(row['x'], row['y'], row['width'], row['height'], name=row['name'])
                   for row in entry['records']]
            if kind == 'harvest_f2':
                return scaled_boxes(raw, size)
            # unplanted_f2 and seed_page are 1024x574 captures; rescale to reference first.
            ref_boxes = [
                Box(b.x / src_w * REFERENCE[0], b.y / src_h * REFERENCE[1],
                    b.width / src_w * REFERENCE[0], b.height / src_h * REFERENCE[1], name=b.name)
                for b in raw
            ]
            if kind == 'unplanted_f2':
                return scaled_boxes(ref_boxes, size)
            top = [b for b in ref_boxes if (b.y + b.height / 2) / REFERENCE[1] < 0.85]
            bot = [b for b in ref_boxes if (b.y + b.height / 2) / REFERENCE[1] >= 0.85]
            return scaled_boxes(top, size, 'right', 'top') + scaled_boxes(bot, size, 'right', 'bottom')

        def scaled_plant_harvest(size):
            from TestCultivation import plant_harvest
            top_items = [b for b in plant_harvest() if b.y < 1053 * 0.5]
            bottom_items = [b for b in plant_harvest() if b.y >= 1053 * 0.5]
            return (
                scaled_boxes(top_items, size, horizontal='right', vertical='top')
                + scaled_boxes(bottom_items, size, horizontal='right', vertical='bottom')
            )

        for size in ((1024, 574), *SIZES):
            with self.subTest(size=size):
                harvest_f2 = capture_boxes('harvest_f2', size)
                harvest_plant = scaled_plant_harvest(size)
                unplanted_f2 = capture_boxes('unplanted_f2', size)
                seed_page = capture_boxes('seed_page', size)
                before = recorded_boxes('plant_available', size)
                after = recorded_boxes('plant_done', size)
                empty = scaled_boxes(planting_rewards(), size)
                frames = [
                    harvest_f2,
                    harvest_plant,
                    popup(size),
                    unplanted_f2,
                    seed_page,
                    seed_page,
                    seed_page,
                    seed_page,
                    before,
                    popup(size),
                    after,
                    empty,
                    empty,
                    after,
                ]
                flow = CultivationFrames(frames, size=size)
                self.assertTrue(flow.run())
                self.assertNotIn(('click', '花朵可收获'), flow.events)
                self.assertEqual(flow.events.count(('click', '前往')), 2)
                self.assertIn(('click', '收获'), flow.events)
                self.assertIn(('click', '成熟后可收获【三色堇】'), flow.events)
                self.assertEqual(flow.events.count(('click', '确认')), 2)


if __name__ == '__main__':
    unittest.main()
