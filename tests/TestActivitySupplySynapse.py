"""Synapse supplies against the 2026-09-27 PC images and recorded OCR.

Fixtures retain the relevant controls only. Cropped OCR is kept separately
from full-frame OCR so a test cannot accidentally authorize stale evidence.
"""

from functools import lru_cache
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from ok import Box

from src.tasks.ActivitySupplyMixin import ActivitySupplyMixin
from src.tasks.PopupRecoveryMixin import PopupRecoveryMixin


WIDTH, HEIGHT = 1918, 1053
FIXTURES = Path(__file__).parent / 'images'


@lru_cache(maxsize=1)
def observations():
    return json.loads((FIXTURES / 'activity_supply_synapse_ocr.json').read_text(encoding='utf-8'))['captures']


def recorded_boxes(capture, record='full'):
    return [Box(box['x'], box['y'], box['width'], box['height'], name=box['name'])
            for box in observations()[capture]['records'].get(record, [])]


@lru_cache(maxsize=2)
def recorded_frame(capture):
    frame = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
    strip = cv2.imread(str(FIXTURES / f'activity_supply_synapse_{capture}.png'))
    if strip is None or strip.shape != (150, WIDTH, 3):
        raise AssertionError('Recorded Synapse stage strip is missing or has changed size')
    frame[400:550] = strip
    return frame


class RecognitionHarness(ActivitySupplyMixin):
    width, height = WIDTH, HEIGHT

    def __init__(self):
        self._supply_skin = 'synapse'
        self.ocr = Mock(side_effect=AssertionError('Image checks must not request new OCR'))


def capture(name):
    records = observations()[name]['records']
    return SimpleNamespace(
        name=name,
        boxes=recorded_boxes(name),
        crops={record: recorded_boxes(name, record) for record in records if record != 'full'},
        frame=(recorded_frame(name) if name in ('list', 'selected')
               else np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)),
    )


def synthetic_zero():
    result = capture('list')
    for boxes in (result.boxes, result.crops['tickets']):
        for box in boxes:
            if box.name == '3' and box.y < HEIGHT * .08:
                box.name = '0'
    result.name = 'synthetic_zero'
    return result


def synthetic_reward():
    return SimpleNamespace(
        name='synthetic_reward', crops={},
        boxes=[Box(880, 95, 160, 30, name='获得道具'),
               Box(805, 920, 300, 30, name='点击空白处关闭')],
        frame=np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8),
    )


def full_sequence():
    # Navigation, detail and preparation are real observations. The reward
    # and zero balance are explicitly synthetic: inspection did not consume
    # the user's three tickets or provide an actual completed-sweep capture.
    return [capture('home'), capture('event'), capture('chapter'), capture('list'),
            capture('selected'), capture('modal'), capture('max'), capture('max'),
            synthetic_reward(), capture('selected'), synthetic_zero(), synthetic_zero()]


class SynapseFlow(ActivitySupplyMixin, PopupRecoveryMixin):
    width, height = WIDTH, HEIGHT
    crop_regions = {
        'banners': (.025, .10, .18, .30),
        'tabs': (.80, .90, .99, .99),
        'tickets': (.93, .01, .99, .08),
        'detail_cost': (.75, .84, .88, .91),
    }

    def __init__(self, frames):
        self.frames = frames
        self.index = -1
        self.events = []
        self.crop_reads = []
        self.config = {}
        self.ensure_main = Mock()
        self.is_main = Mock(return_value=True)
        self.next_frame = Mock(side_effect=self.advance)
        self.ocr = Mock(side_effect=self.read_ocr)
        self.click = Mock(side_effect=self.record_click)
        self.back = Mock()
        for name in ('sleep', 'info_set', 'log_error', 'log_info', 'screenshot'):
            setattr(self, name, Mock())

    @property
    def current(self):
        return self.frames[min(self.index, len(self.frames) - 1)]

    def advance(self):
        self.index += 1
        self.frame = self.current.frame
        return self.frame

    def box_of_screen(self, left, top, right, bottom):
        return Box(round(left * WIDTH), round(top * HEIGHT),
                   round((right - left) * WIDTH), round((bottom - top) * HEIGHT))

    def read_ocr(self, *, box=None, **_):
        if self.index < 0:
            raise AssertionError('A fresh frame must precede OCR')
        if box is None:
            return self.current.boxes
        for name, region in self.crop_regions.items():
            target = self.box_of_screen(*region)
            if all(abs(getattr(box, field) - getattr(target, field)) <= 1
                   for field in ('x', 'y', 'width', 'height')):
                self.crop_reads.append((self.index, name))
                return self.current.crops.get(name, [])
        raise AssertionError('Unrecorded crop region')

    def record_click(self, *args, **_):
        target = args[0].name if isinstance(args[0], Box) else args
        self.events.append((self.index, target))

    @property
    def clicks(self):
        return [target for _, target in self.events]

    def run(self):
        return self.collect_current_activity_supplies()


class TestSynapseStageRecognition(unittest.TestCase):
    def setUp(self):
        self.task = RecognitionHarness()

    def stage(self, name='AF-1-5', capture='list'):
        return next(box for box in self.task._supply_stage_boxes(recorded_boxes(capture)) if box.name == name)

    def test_actual_white_star_groups_are_cleared_and_highest_visible_stage_is_selected(self):
        boxes, frame = recorded_boxes('list'), recorded_frame('list')
        for name in ('AF-1-3', 'AF-1-4', 'AF-1-5'):
            with self.subTest(stage=name):
                self.assertIsNotNone(self.task._supply_star_group(frame, self.stage(name)))
        self.assertEqual(self.task._supply_best_stage(boxes, frame).name, 'AF-1-5')
        # Actual OCR joins the middle card's stars to its name; preserve that
        # noise rather than rewriting the fixture into a cleaner observation.
        self.assertIn('*** AF-1-4', [box.name for box in boxes])
        self.task.ocr.assert_not_called()

    def test_missing_star_does_not_override_visible_completion_check(self):
        frame = recorded_frame('list').copy()
        frame[499:530, 1259:1288] = 14
        self.assertEqual(self.task._supply_best_stage(recorded_boxes('list'), frame).name, 'AF-1-5')

    def test_only_exact_three_star_prefix_is_normalized_without_mutating_ocr(self):
        for text in ('*** AF-1-4', '★★★AF-1-4', '☆☆☆AF-1-4', '米米米 AF-1-4'):
            with self.subTest(text=text):
                box = Box(742, 493, 222, 39, name=text)
                stages = self.task._supply_stage_boxes([box])
                self.assertEqual([stage.name for stage in stages], ['AF-1-4'])
                self.assertEqual(box.name, text)
        for text in ('** AF-1-4', '**** AF-1-4', '奖励AF-1-4', '*** AF-1-4已完成'):
            with self.subTest(text=text):
                self.assertEqual(self.task._supply_stage_boxes([Box(742, 493, 222, 39, name=text)]), [])

    def test_orange_completion_checks_do_not_mark_any_list_card_selected(self):
        for name in ('AF-1-3', 'AF-1-4', 'AF-1-5'):
            with self.subTest(stage=name):
                self.assertFalse(self.task._supply_selected(recorded_frame('list'), self.stage(name)))

    def test_actual_detail_white_pointer_and_gold_line_select_only_af_1_5(self):
        frame = recorded_frame('selected')
        self.assertTrue(self.task._supply_selected(frame, self.stage(capture='selected')))
        self.assertFalse(self.task._supply_selected(frame, self.stage('AF-1-3', 'selected')))
        self.assertFalse(self.task._supply_selected(frame, self.stage('AF-1-4', 'selected')))

    def test_gold_line_without_white_pointer_is_not_selected(self):
        frame = recorded_frame('selected').copy()
        frame[410:438, 1293:1333] = recorded_frame('list')[410:438, 1293:1333]
        self.assertFalse(self.task._supply_selected(frame, self.stage(capture='selected')))

    def test_white_pointer_without_gold_line_is_not_selected(self):
        frame = recorded_frame('selected').copy()
        frame[483:493, 1155:1410] = recorded_frame('list')[483:493, 1155:1410]
        self.assertFalse(self.task._supply_selected(frame, self.stage(capture='selected')))

    def test_selection_pointer_and_border_do_not_require_three_stars(self):
        frame = recorded_frame('selected').copy()
        frame[499:530, 1259:1288] = 14
        stage = self.stage(capture='selected')
        self.assertIsNone(self.task._supply_star_group(frame, stage))
        self.assertTrue(self.task._supply_selected(frame, stage))

    def test_missing_templates_fail_without_image_fallback(self):
        with patch('src.tasks.ActivitySupplyMixin._supply_template', return_value=None):
            self.assertIsNone(self.task._supply_star_group(recorded_frame('list'), self.stage()))
            self.assertFalse(self.task._supply_selected(recorded_frame('selected'), self.stage(capture='selected')))

    def test_actual_white_stars_do_not_pass_the_old_cf_skin(self):
        self.task._supply_skin = 'cf'
        self.assertIsNone(self.task._supply_star_group(recorded_frame('list'), self.stage()))

    def test_native_capture_size_preserves_star_and_selected_evidence(self):
        self.task.width, self.task.height = 3838, 2133
        stage = self.stage(capture='selected')
        native = Box(round(stage.x * 3838 / WIDTH), round(stage.y * 2133 / HEIGHT),
                     round(stage.width * 3838 / WIDTH), round(stage.height * 2133 / HEIGHT), name=stage.name)
        frame = cv2.resize(recorded_frame('selected'), (3838, 2133))
        self.assertIsNotNone(self.task._supply_star_group(frame, native))
        self.assertTrue(self.task._supply_selected(frame, native))


class TestSynapseSupplyFlow(unittest.TestCase):
    def test_real_navigation_and_max_count_then_synthetic_reward_and_zero_complete(self):
        flow = SynapseFlow(full_sequence())
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks, ['静默突触', '静默突触·初篇', '物资', 'AF-1-5',
                                       '自律', (.65, .517), '确认', '点击空白处关闭'])
        self.assertEqual([index for index, target in flow.events if target == '确认'], [7])
        self.assertEqual(flow.crop_reads, [(0, 'banners'), (2, 'tabs')])
        flow.back.assert_called_once()
        flow.info_set.assert_any_call('活动自律次数', 3)
        flow.info_set.assert_any_call('活动自律', '已使用现有活动票并确认余额0')

    def test_unknown_home_banner_never_enters_an_activity(self):
        home = capture('home')
        home.crops['banners'] = [box for box in home.crops['banners'] if box.name != '静默突触']
        flow = SynapseFlow([home])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, [])

    def test_two_known_banners_are_ambiguous_without_any_entry_click(self):
        home = capture('home')
        home.boxes = recorded_boxes('home', 'banners')
        home.boxes.append(Box(75, 165, 150, 28, name='金翅雀与橄榄枝'))
        flow = SynapseFlow([home])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, [])
        self.assertEqual(flow.crop_reads, [])

    def test_wrapped_known_banner_accepts_adjacent_lines_and_spaces(self):
        home = capture('home')
        home.boxes = [Box(75, 235, 50, 14, name='静 默'), Box(75, 252, 50, 14, name='突 触')]
        flow = SynapseFlow([home, *full_sequence()[1:]])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks[0], '静默突触')
        self.assertNotIn((0, 'banners'), flow.crop_reads)

    def test_overview_without_initial_chapter_never_enters_other_chapters(self):
        event = capture('event')
        event.boxes = [box for box in event.boxes if box.name != '静默突触·初篇']
        flow = SynapseFlow([capture('home'), event])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, ['静默突触'])

    def test_story_of_wrong_chapter_never_clicks_its_supplies_tab(self):
        chapter = capture('chapter')
        next(box for box in chapter.boxes if box.name == '静默突触·初篇').name = '静默突触·转篇'
        flow = SynapseFlow([capture('home'), capture('event'), chapter])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, ['静默突触', '静默突触·初篇'])
        self.assertNotIn((2, 'tabs'), flow.crop_reads)

    def test_sidebar_without_a_preparation_response_never_confirms(self):
        detail = capture('selected')
        detail.frame = recorded_frame('list')
        flow = SynapseFlow([*full_sequence()[:4], detail])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks.count('自律'), 4)
        self.assertNotIn('确认', flow.clicks)

    def test_list_from_wrong_chapter_never_selects_af_stage(self):
        stage_list = capture('list')
        next(box for box in stage_list.boxes if box.name == '静默突触·初篇').name = '静默突触·转篇'
        flow = SynapseFlow([*full_sequence()[:3], stage_list])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, ['静默突触', '静默突触·初篇', '物资'])

    def test_one_matching_max_frame_followed_by_initial_count_never_confirms(self):
        flow = SynapseFlow([*full_sequence()[:7], capture('modal')])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks.count((.65, .517)), 4)
        self.assertNotIn('确认', flow.clicks)

    def test_unknown_page_between_matching_max_frames_breaks_consecutive_verification(self):
        unknown = SimpleNamespace(name='unknown', boxes=[], crops={},
                                  frame=np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8))
        flow = SynapseFlow([*full_sequence()[:7], unknown, capture('max'), capture('modal')])
        self.assertIs(flow.run(), False)
        self.assertNotIn('确认', flow.clicks)

    def test_unexpected_reward_between_matching_max_frames_breaks_verification(self):
        flow = SynapseFlow([*full_sequence()[:7], synthetic_reward(), capture('max'), capture('modal')])
        self.assertIs(flow.run(), False)
        self.assertNotIn('确认', flow.clicks)
        self.assertNotIn('点击空白处关闭', flow.clicks)

    def test_changed_ticket_balance_after_max_never_confirms(self):
        maximum = capture('max')
        next(box for box in maximum.boxes if box.name == '3' and box.y < HEIGHT * .08).name = '2'
        flow = SynapseFlow([*full_sequence()[:7], maximum])
        self.assertIs(flow.run(), False)
        self.assertNotIn('确认', flow.clicks)

    def test_ambiguous_sidebar_cost_opens_preparation_but_unreadable_modal_cost_blocks_confirmation(self):
        detail = capture('selected')
        detail.boxes.extend([Box(1520, 920, 22, 20, name='1'), Box(1570, 920, 22, 20, name='2')])
        modal = capture('modal')
        modal.boxes = [box for box in modal.boxes if '消耗' not in box.name]
        flow = SynapseFlow([*full_sequence()[:4], detail, modal])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks.count('自律'), 1)
        self.assertNotIn((.65, .517), flow.clicks)
        self.assertNotIn('确认', flow.clicks)
        self.assertFalse(any(kind == 'detail_cost' for _, kind in flow.crop_reads))


if __name__ == '__main__':
    unittest.main()
