"""Real November 5 title/clear evidence; flow actions below are simulated."""

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from ok import Box
from ok.task.exceptions import TaskDisabledException

from src.tasks.ActivitySupplyMixin import ActivitySupplyMixin, HEATDEATH_NAME, OPEN_EVENT_CARD
from src.tasks.daily.EventSupplyTask import EventSupplyTask
from TestActivitySupply import label, reward
from TestActivitySupplyControls import controls
from TestActivitySupplyHeatDeath import entry_pages, observed
from TestActivitySupplyRetry import TimedSupplyFlow
from TestActivitySupplyResult import settlement_sidebar


ROOT = Path(__file__).parent / 'fixtures/activity_supply/heatdeath_stages'
DATA = json.loads((ROOT / 'captures.json').read_text(encoding='utf-8'))['captures']
SELECTED = json.loads((ROOT / 'selected.json').read_text(encoding='utf-8'))
PREPARATIONS = json.loads((ROOT / 'preparations.json').read_text(encoding='utf-8'))['captures']


def box(item):
    return Box(item['x'], item['y'], item['width'], item['height'], name=item['name'])


def recorded_list(index=0):
    record = DATA[index]
    frame = np.zeros((record['source_height'], record['source_width'], 3), np.uint8)
    for part in (record, record['header']):
        x1, y1, x2, y2 = part['crop']
        frame[y1:y2, x1:x2] = cv2.imread(str(ROOT / part['path']))
    return SimpleNamespace(name='real_list', frame=frame,
                           boxes=[box(b) for b in record['full_boxes']], crops={}, record=record)


def recorded_controls(record, name):
    frame = np.zeros((record['height'], record['width'], 3), np.uint8)
    for part in ([record['strip']] if 'strip' in record else []) + list(record['regions'].values()):
        x1, y1, x2, y2 = part['crop']
        frame[y1:y2, x1:x2] = cv2.imread(str(ROOT / part['path']))
    return SimpleNamespace(name=name, frame=frame, boxes=[box(b) for b in record['full_boxes']],
                           crops={}, record={**record, 'header': record['regions']['header']})


class HeaderReader(ActivitySupplyMixin):
    def __init__(self, page):
        self.frame = page.frame
        self.height, self.width = self.frame.shape[:2]
        self._supply_skin = 'heatdeath'
        self.next_frame = Mock(side_effect=AssertionError('Only the current frame may be reread'))
        self.ocr = Mock(side_effect=self.read)
        self.page = page

    def box_of_screen(self, x1, y1, x2, y2):
        return Box(round(x1*self.width), round(y1*self.height),
                   round((x2-x1)*self.width), round((y2-y1)*self.height))

    def read(self, *, frame=None, box=None, **kwargs):
        if box is not None:
            return [Box(b['x'], b['y'], b['width'], b['height'], name=b['name'])
                    for b in self.page.record['regions']['tickets']['reads']['1']]
        record = self.page.record['header']
        x1, y1, x2, y2 = record['crop']
        np.testing.assert_array_equal(frame, cv2.resize(self.frame[y1:y2, x1:x2], None,
                                                       fx=2, fy=2, interpolation=cv2.INTER_CUBIC))
        return [Box((b['x']-x1)*2, (b['y']-y1)*2, b['width']*2, b['height']*2,
                    name=b['name']) for b in record['boxes']]


class HeatDeathStageFlow(TimedSupplyFlow):
    _supply_open_event = EventSupplyTask._supply_open_event

    def read_ocr(self, *, frame=None, **kwargs):
        if frame is not None and hasattr(self.current, 'record'):
            return HeaderReader(self.current).read(frame=frame)
        return super().read_ocr(**kwargs)


class TestHeatDeathStages(unittest.TestCase):
    def test_all_six_raw_lists_recover_title_and_choose_real_highest_cleared_stage(self):
        for index, record in enumerate(DATA):
            with self.subTest(source=record['source']):
                page = recorded_list(index)
                task = HeaderReader(page)
                self.assertEqual(task._supply_find(page.boxes, '物资模式', (.4, .04, .6, .11)), [])
                boxes = task._supply_read_mode_header(page.boxes)
                self.assertEqual(task._supply_known_page(boxes, HEATDEATH_NAME, None), 'list')
                self.assertEqual(task._supply_best_stage(boxes, page.frame).name, 'DF-1-5')
                self.assertEqual(task._supply_tickets(boxes), 3)
                task.ocr.assert_called_once()
                task.next_frame.assert_not_called()

    def test_readable_header_is_not_reread_or_duplicated(self):
        page = recorded_list()
        task = HeaderReader(page)
        boxes = page.boxes + [label('物资模式', .5, .074)]
        self.assertIs(task._supply_read_mode_header(boxes), boxes)
        task.ocr.assert_not_called()

    def test_story_or_duplicate_headers_are_never_overwritten_by_a_new_supply_read(self):
        for labels in (['剧情模式'], ['物资模式', '物资模式'], ['物资模式', '剧情模式']):
            page = recorded_list()
            task = HeaderReader(page)
            boxes = page.boxes + [label(text, .5, .074) for text in labels]
            self.assertIs(task._supply_read_mode_header(boxes), boxes)
            task.ocr.assert_not_called()

    def test_local_failure_or_duplicate_read_does_not_infer_a_mode(self):
        for local in ([], [Box(10, 10, 80, 20, name='模')],
                      [Box(100, 90, 100, 30, name='物资模式')]*2):
            page = recorded_list()
            task = HeaderReader(page)
            task.ocr = Mock(return_value=local)
            self.assertIs(task._supply_read_mode_header(page.boxes), page.boxes)

    def test_common_header_fallback_and_completion_do_not_depend_on_the_event_skin(self):
        for skin in ('synapse', 'legacy', None):
            page = recorded_list()
            task = HeaderReader(page)
            task._supply_skin = skin
            boxes = task._supply_read_mode_header(page.boxes)
            self.assertEqual(len(task._supply_find(boxes, '物资模式', (.4, .04, .6, .11))), 1)
            self.assertEqual(task._supply_best_stage(boxes, task.frame).name, 'DF-1-5')
            task.ocr.assert_called_once()

    def test_title_reread_preserves_modal_confirmation_and_blocks_background(self):
        page = recorded_list()
        task = HeaderReader(page)
        confirm = label('确定', .6, .7)
        boxes = task._supply_read_mode_header([*page.boxes, confirm])
        self.assertIn(confirm, boxes)
        self.assertIsNone(task._supply_known_page(boxes, HEATDEATH_NAME, None))
        flow = HeatDeathStageFlow([*entry_pages(), observed('event'),
                                  SimpleNamespace(**{**vars(page), 'boxes': [*page.boxes, confirm]})])
        flow.supply_max_frames = 8
        self.assertFalse(flow.run())
        self.assertNotIn('DF-1-5', flow.clicks)
        self.assertNotIn('自律', flow.clicks)

    def test_real_list_reaches_the_selected_stage_action_without_changing_the_capture(self):
        page = recorded_list()
        flow = HeatDeathStageFlow([*entry_pages(), observed('event'), page])
        original = flow.record_click
        def stop_at_stage(*args, **kwargs):
            original(*args, **kwargs)
            if isinstance(args[0], Box) and args[0].name == 'DF-1-5':
                raise TaskDisabledException()
        flow.click.side_effect = stop_at_stage
        with self.assertRaises(TaskDisabledException):
            flow.run()
        self.assertEqual(flow.clicks, ['限时开启', OPEN_EVENT_CARD, '物资模式', 'DF-1-5'])

    def test_missing_mode_retries_new_frames_then_reports_the_actual_failed_control(self):
        page = recorded_list()
        flow = HeatDeathStageFlow([*entry_pages(), observed('event'), page])
        with patch.object(flow, '_supply_read_mode_header', side_effect=lambda boxes: boxes):
            self.assertFalse(flow.run())
        self.assertNotIn('DF-1-5', flow.clicks)
        self.assertTrue(any('标题连续4次' in call.args[1] for call in flow.info_set.call_args_list
                            if len(call.args) > 1))
        self.assertGreaterEqual(flow.index, 7)

    def test_shared_settlement_sidebar_only_relaxes_selection_after_confirmed_reward(self):
        task = HeaderReader(recorded_list())
        sidebar = settlement_sidebar()
        for event in (HEATDEATH_NAME, '金翅雀与橄榄枝'):
            task.frame = sidebar.frame
            self.assertEqual(task._supply_known_page(sidebar.boxes, event, 'AF-1-5',
                                                     after_reward=True), 'detail')
            self.assertIsNone(task._supply_known_page(sidebar.boxes, event, 'AF-1-5'))
            for text in ('确定', '战斗中'):
                self.assertIsNone(task._supply_known_page(
                    [*sidebar.boxes, label(text, .5, .5)], event, 'AF-1-5', after_reward=True))

    def test_real_selected_sidebar_uses_shared_controls_and_only_marks_the_selected_card(self):
        page = recorded_controls(SELECTED, 'real_selected')
        task = HeaderReader(page)
        boxes = task._supply_read_mode_header(page.boxes)
        self.assertEqual(task._supply_known_page(boxes, HEATDEATH_NAME, 'DF-1-5'), 'detail')
        self.assertEqual(task._supply_detail_cost(boxes), 1)
        for stage in task._supply_stage_boxes(boxes):
            self.assertEqual(task._supply_selected(page.frame, stage), stage.name == 'DF-1-5')

    def test_both_real_preparations_reuse_the_same_labels_regions_and_numeric_guards(self):
        for record in PREPARATIONS:
            with self.subTest(source=record['source']):
                page = recorded_controls(record, record['name'])
                task = HeaderReader(page)
                boxes = task._supply_read_mode_header(page.boxes)
                self.assertEqual(task._supply_known_page(boxes, HEATDEATH_NAME, 'DF-1-5'), 'modal')
                self.assertEqual(task._supply_number(boxes, (.45,.39,.55,.455)), 1)
                self.assertEqual(task._supply_number(boxes, (.43,.55,.58,.64), cost=True), 1)
                self.assertEqual(task._supply_tickets(boxes), 3)
                if record['name'] == 'preparation-user':
                    self.assertIn('E3', [b.name for b in page.boxes])
                    self.assertEqual(task.ocr.call_count, 2)  # Header then ticket crop, not E3[-1].

    def test_real_entry_list_detail_and_preparation_can_share_the_existing_sweep_state_machine(self):
        selected = recorded_controls(SELECTED, 'real_selected')
        preparation = recorded_controls(PREPARATIONS[1], 'real_preparation')
        maximum = deepcopy(preparation)
        maximum.name = 'synthetic_max'
        # Simulate the filled slider too. Changing the numbers alone leaves
        # the real preparation at minimum and must not authorize confirmation.
        height, width = maximum.frame.shape[:2]
        row = slice(round(height * .475), round(height * .565))
        maximum.frame[row] = controls('max', width, height)[row]
        for b in maximum.boxes:
            if .39 < (b.y+b.height/2)/1053 < .455 and b.name == '1':
                b.name = '3'
            elif b.name == '消耗1' and b.x < 1200:
                b.name = '消耗3'
        zero = recorded_list()
        zero.name = 'synthetic_zero'
        for b in zero.boxes:
            if b.name == '3' and b.y < 100:
                b.name = '0'
        rewards = reward()
        flow = HeatDeathStageFlow([*entry_pages(), observed('event'), recorded_list(), selected,
                                  preparation, maximum, deepcopy(maximum),
                                  SimpleNamespace(name='synthetic_reward', boxes=rewards[0],
                                                  frame=rewards[1], crops={}), zero, deepcopy(zero)])
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks[:5], ['限时开启', OPEN_EVENT_CARD, '物资模式', 'DF-1-5', '自律'])
        self.assertAlmostEqual(flow.clicks[5][0], .65, delta=.002)
        self.assertAlmostEqual(flow.clicks[5][1], .517, delta=.002)
        self.assertEqual(flow.clicks[6:], ['确认', '点击空白处关闭'])
        flow.ensure_main.assert_called()


if __name__ == '__main__':
    unittest.main()
