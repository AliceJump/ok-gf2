"""Low-contrast PC mode tabs: saved observations and bounded flow simulation."""

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from ok import Box
from ok.task.exceptions import TaskDisabledException

from src.tasks.ActivitySupplyMixin import ActivitySupplyMixin
from src.tasks.PopupRecoveryMixin import PopupRecoveryMixin
from src.tasks.SupplyModeNavigation import adjacent_supply_tab
from TestActivitySupplySynapse import WIDTH, HEIGHT, capture, full_sequence
from TestActivitySupplyRetry import AcknowledgedSupplyFlow, TimedSupplyFlow


FIXTURES = Path(__file__).parent / 'fixtures/activity_supply/mode_tabs'
RECORDS = json.loads((FIXTURES / 'captures.json').read_text(encoding='utf-8'))['captures']
NEIGHBOUR = '物资（剧情相邻页签）'


def boxes(name, record):
    return [Box(item['x'], item['y'], item['width'], item['height'], name=item['name'])
            for item in RECORDS[name][record]]


def saved_frame(name):
    data = RECORDS[name]
    frame = np.zeros((data['height'], data['width'], 3), np.uint8)
    for crop in data['crops'].values():
        image = cv2.imread(str(FIXTURES / crop['path']))
        assert image.shape[:2] == (crop['height'], crop['width'])
        frame[crop['y']:crop['y'] + crop['height'], crop['x']:crop['x'] + crop['width']] = image
    return frame


class TabReader(ActivitySupplyMixin, PopupRecoveryMixin):
    def __init__(self, name='story'):
        data = RECORDS[name]
        self.width, self.height = data['width'], data['height']
        self.frame = saved_frame(name)
        self._supply_chapter_name = '静默突触·转篇'
        self.ocr = Mock(return_value=boxes(name, 'tabs_boxes'))
        self.box_of_screen = Mock(return_value=Box(0, 0, 1, 1))


def hidden_story():
    page = capture('chapter')
    # Keep the selected initial chapter of the legacy flow; substitute only
    # the saved unreadable tab observations, re-anchored to its client edges.
    data = RECORDS['story']
    anchors = boxes('story', 'tabs_boxes')
    for box in anchors:
        box.x += WIDTH - data['width']
        box.y += HEIGHT - data['height']
    page.boxes = [box for box in page.boxes if box.y < HEIGHT * .90] + anchors
    page.crops['tabs'] = anchors
    return page


def hidden_flow(accept_after=None):
    flow = AcknowledgedSupplyFlow(accept_after)
    flow.pages[2] = (hidden_story(), NEIGHBOUR)
    return flow


class TestSupplyTabGeometry(unittest.TestCase):
    def test_saved_story_predicts_inside_actual_supply_tab(self):
        for name in ('story', 'supply'):
            data = RECORDS[name]
            anchors = [b for b in boxes(name, 'tabs_boxes') if b.name == '剧情']
            target = adjacent_supply_tab(anchors, data['width'], data['height'])
            self.assertIsNotNone(target)
            self.assertTrue(1723 < target.x + target.width / 2 < 1890)
            self.assertTrue(971 < target.y + target.height / 2 < 1018)

    def test_uniform_ui_scaling_and_edge_anchoring_across_window_aspects(self):
        for width, height in ((1280, 720), (1600, 900), (2560, 1440), (3840, 2160),
                              (3440, 1440), (2560, 1600), (1600, 1200)):
            with self.subTest(size=(width, height)):
                scale = min(width / 1918, height / 1053)
                anchor = Box(width - 319 * scale, height - 76 * scale,
                             54 * scale, 30 * scale, name='【剧 情】')
                target = adjacent_supply_tab([anchor], width, height)
                self.assertIsNotNone(target)
                self.assertAlmostEqual((width - target.x - target.width / 2) / scale,
                                       292 * .37, delta=2 / scale)  # Box rounds to pixels.
                self.assertGreater(target.x, anchor.x + anchor.width)

    def test_title_progress_ambiguous_missing_and_offscreen_are_not_anchors(self):
        good = Box(1597, 976, 53, 30, name='剧情')
        cases = ([], [Box(890, 58, 124, 36, name='剧情模式')],
                 [Box(1597, 976, 53, 30, name='剧情100%')],
                 [good, Box(1660, 976, 53, 30, name='剧情')],
                 [Box(1895, 976, 53, 30, name='剧情')],
                 [Box(600, 976, 53, 30, name='剧情')])
        for candidates in cases:
            with self.subTest(candidates=[b.name for b in candidates]):
                self.assertIsNone(adjacent_supply_tab(candidates, 1913, 1040))

    def test_visible_or_closed_supply_tab_never_uses_inference(self):
        for label in ('物资', '未开放', '物资未开启', '未解锁', '已结束'):
            self.assertIsNone(adjacent_supply_tab(
                [Box(1597, 976, 53, 30, name='剧情'), Box(1776, 970, 80, 30, name=label)],
                1913, 1040))


class TestSupplyTabReadings(unittest.TestCase):
    def test_december_chapter_recovers_duplicate_radical_from_same_frame(self):
        task = TabReader()
        task._supply_chapter_name = '天命终轨·上篇'
        # PP-OCRv6 observations at 1918x1053. The full-frame title is incomplete.
        full = [Box(955, 31, 60, 22, name='轨·上篇'),
                Box(891, 54, 132, 40, name='剧情模式'),
                Box(1782, 975, 58, 37, name='物资')]
        header = [Box(898, 32, 120, 22, name='天命终车轨·上篇'),
                  Box(896, 60, 126, 35, name='剧情模式')]
        self.assertIsNone(task._supply_chapter_mode_entry(full))
        with patch('src.tasks.ActivitySupplyMixin.enlarged_region', return_value=header):
            observed = task._supply_read_chapter_header(full)
        self.assertIs(task._supply_chapter_mode_entry(observed), full[-1])
        for other in ('天命终车轨·下篇', '天命终轨·下篇', '上篇', '终车轨·上篇', '天命终轨'):
            with self.subTest(title=other):
                header[0].name = other
                self.assertIsNone(task._supply_chapter_mode_entry(observed))

    def test_december_chapter_reentry_keeps_the_selected_chapter(self):
        task = TabReader()
        task._supply_chapter_name = '天命终轨·上篇'
        chapter = Box(348, 937, 160, 23, name='天命终车轨·上篇')
        progress = Box(420, 966, 75, 20, name='物资60%')
        self.assertIs(task._supply_synapse_entry([chapter, progress]), chapter)
        chapter.name = '天命终车轨·下篇'
        self.assertIsNone(task._supply_synapse_entry([chapter, progress]))

    def read(self, task, observed=None):
        if observed is None:
            observed = boxes('story', 'header_boxes') + boxes('story', 'full_boxes')
        with patch('src.tasks.ActivitySupplyMixin.enlarged_region', return_value=[]):
            return task._supply_chapter_mode_entry(observed)

    def test_actual_full_header_omission_is_restored_before_neighbour_fallback(self):
        task = TabReader()
        with patch('src.tasks.ActivitySupplyMixin.enlarged_region',
                   return_value=boxes('story', 'header_boxes')):
            observed = task._supply_read_chapter_header(boxes('story', 'full_boxes'))
        self.assertEqual(self.read(task, observed).name, NEIGHBOUR)

    def test_no_colour_requirement_on_story_tab_or_background(self):
        task = TabReader()
        original = task.frame.copy()
        for frame in (original, cv2.cvtColor(cv2.cvtColor(original, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR),
                      np.full_like(original, (45, 120, 220))):
            task.frame = frame
            self.assertEqual(self.read(task).name, NEIGHBOUR)

    def test_direct_readable_supply_remains_first_choice(self):
        task = TabReader()
        direct = Box(1776, 973, 58, 39, name='物资')
        result = self.read(task, boxes('story', 'header_boxes') + [direct])
        self.assertIs(result, direct)
        task.ocr.assert_not_called()

    def test_already_supply_wrong_chapter_and_modal_never_infer(self):
        for extra in ('物资模式', '错误章节', '公告', '确认', '取消'):
            task = TabReader()
            observed = boxes('story', 'header_boxes') + boxes('story', 'full_boxes')
            if extra == '物资模式':
                observed = boxes('supply', 'header_boxes') + boxes('story', 'full_boxes')
            elif extra == '错误章节':
                task._supply_chapter_name = extra
            else:
                observed.append(Box(800, 500, 100, 30, name=extra))
            self.assertIsNone(self.read(task, observed))
            task.ocr.assert_not_called()

    def test_full_frame_only_closed_badge_cannot_be_erased_by_crop(self):
        for y in (916, 960):
            for label in ('未开放', '未解锁', '已结束'):
                task = TabReader()
                task.ocr.return_value = [Box(1776, 976, 58, 30, name='物资')]
                observed = (boxes('story', 'header_boxes') + boxes('story', 'full_boxes')
                            + [Box(1760, y, 90, 25, name=label)])
                with patch('src.tasks.ActivitySupplyMixin.enlarged_region', return_value=task.ocr.return_value):
                    self.assertIsNone(task._supply_chapter_mode_entry(observed))

    def test_cropped_closed_badge_cannot_be_erased_by_enlargement(self):
        task = TabReader()
        task.ocr.return_value = [Box(1760, 960, 90, 25, name='未开放')]
        self.assertIsNone(self.read(task))

    def test_wider_crop_recovers_missing_story_anchor_only_after_supply_reads_fail(self):
        task = TabReader()
        task.ocr.return_value = []
        with patch('src.tasks.ActivitySupplyMixin.enlarged_region',
                   side_effect=[[], boxes('story', 'tabs_boxes')]) as local:
            target = task._supply_chapter_mode_entry(boxes('story', 'header_boxes'))
        self.assertEqual(target.name, NEIGHBOUR)
        self.assertEqual(local.call_count, 2)


class TestSupplyTabTransition(unittest.TestCase):
    def test_fourth_neighbour_click_can_advance_and_complete_the_existing_flow(self):
        flow = hidden_flow({NEIGHBOUR: 4})
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks.count(NEIGHBOUR), 4)
        self.assertEqual(flow.clicks.count('AF-1-5'), 1)
        self.assertEqual(flow.clicks.count('确认'), 1)
        self.assertEqual([i for i, name in flow.events if name == NEIGHBOUR], [2, 3, 4, 5])

    def test_no_mode_change_exhausts_four_clicks_without_selecting_or_spending(self):
        flow = hidden_flow({NEIGHBOUR: None})
        self.assertFalse(flow.run())
        self.assertEqual(flow.clicks.count(NEIGHBOUR), 4)
        self.assertNotIn('AF-1-5', flow.clicks)
        self.assertNotIn('确认', flow.clicks)

    def test_unknown_frame_after_click_does_not_authorize_another_click(self):
        unknown = SimpleNamespace(name='unknown', boxes=[], crops={},
                                  frame=np.zeros((HEIGHT, WIDTH, 3), np.uint8))
        flow = TimedSupplyFlow([capture('home'), capture('event'), hidden_story(), unknown,
                                hidden_story(), *full_sequence()[3:]])
        self.assertTrue(flow.run())
        self.assertEqual([i for i, name in flow.events if name == NEIGHBOUR], [2, 4])

    def test_already_supply_never_clicks_visible_story_tab(self):
        frames = full_sequence()
        frames[2] = capture('list')
        frames[2].boxes.append(Box(1597, 976, 53, 30, name='剧情'))
        flow = TimedSupplyFlow(frames)
        self.assertTrue(flow.run())
        self.assertNotIn(NEIGHBOUR, flow.clicks)
        self.assertNotIn('物资', flow.clicks)

    def test_cancel_during_pre_click_check_propagates(self):
        flow = hidden_flow()
        original = flow.sleep.side_effect
        def sleeping(seconds):
            if flow.current.name == 'chapter' and seconds == .01:
                raise TaskDisabledException()
            original(seconds)
        flow.sleep.side_effect = sleeping
        with self.assertRaises(TaskDisabledException):
            flow.run()
        self.assertNotIn(NEIGHBOUR, flow.clicks)

    def test_local_read_exceeding_deadline_sends_no_click(self):
        flow = hidden_flow()
        original = flow.ocr.side_effect
        def reading(**kwargs):
            if flow.current.name == 'chapter' and kwargs.get('box') is not None:
                flow.now += flow.supply_timeout
            return original(**kwargs)
        flow.ocr.side_effect = reading
        self.assertFalse(flow.run())
        self.assertNotIn(NEIGHBOUR, flow.clicks)


if __name__ == '__main__':
    unittest.main()
