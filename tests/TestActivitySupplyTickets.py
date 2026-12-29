"""Native ticket OCR failure and bounded fresh-frame recovery; no game inputs."""

import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from ok import Box
from ok.task.exceptions import TaskDisabledException

from src.tasks.ActivitySupplyMixin import ActivitySupplyMixin
from TestActivitySupply import SupplyFrames, event, home, label, modal, reward, sequence, stages
from TestActivitySupplyControls import controls


FIXTURES = Path(__file__).parent


def box(record):
    return Box(record['x'], record['y'], record['width'], record['height'],
               name=record['name'], confidence=record.get('confidence', 1))


class TicketHarness(ActivitySupplyMixin):
    def __init__(self):
        data = json.loads((FIXTURES / 'fixtures/activity_supply/tickets_20261002.ocr.json')
                          .read_text(encoding='utf-8'))
        self.width, self.height = data['width'], data['height']
        self.boxes = [box(record) for record in data['records']]
        self.local = [box(record) for record in data['enlarged_records']]
        self.frame = np.zeros((self.height, self.width, 3), dtype=np.uint8)
        self.header = cv2.imread(str(FIXTURES / 'images/activity_supply_tickets_20261002.png'))
        x1, y1, x2, y2 = [round(value * size) for value, size in zip(
            data['region'], (self.width, self.height, self.width, self.height))]
        self.frame[y1:y2, x1:x2] = self.header
        self.ocr = Mock(side_effect=self.read)
        self.next_frame = Mock(side_effect=AssertionError('Local OCR must use the same frame'))

    def box_of_screen(self, left, top, right, bottom):
        return Box(round(left * self.width), round(top * self.height),
                   round((right - left) * self.width), round((bottom - top) * self.height))

    def read(self, *, frame=None, **kwargs):
        if frame is None:
            return []
        scale = frame.shape[0] // self.header.shape[0]
        expected = cv2.resize(self.header, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        np.testing.assert_array_equal(frame, expected)
        return self.local


class TestActivitySupplyTickets(unittest.TestCase):
    @staticmethod
    def slider(state, *, extra=()):
        # No balance, selected count, or cost digits in the preparation OCR.
        boxes, frame = modal(None, None, None, extra=extra)
        return boxes, controls(state, frame.shape[1], frame.shape[0])

    def test_positive_list_uses_graphical_maximum_without_modal_numbers(self):
        for tickets in ('1', '7'):
            with self.subTest(tickets=tickets):
                before = self.slider('available')
                maximum = self.slider('max')
                flow = SupplyFrames([*sequence(balance=tickets)[:4], before, maximum, maximum,
                                     reward(), stages(balance='0'), stages(balance='0')])
                flow.task._supply_preparation_cost = Mock(side_effect=AssertionError('No cost OCR'))
                self.assertTrue(flow.run())
                self.assertEqual(flow.events[4][0], 4)
                x, y = flow.events[4][1]
                self.assertAlmostEqual(x, .643, places=2)
                self.assertAlmostEqual(y, .517, places=2)
                self.assertEqual(flow.events[5], (6, '确认'))
                flow.task.info_set.assert_any_call('活动自律次数', '最大')

    def test_positive_does_not_require_a_unique_quantity_but_zero_must_be_clear(self):
        flow = SupplyFrames([stages()])
        flow.advance()
        first = label('2', .962, .044)
        self.assertTrue(flow.task._supply_has_tickets([first, label('7', .965, .044)]))
        self.assertIsNone(flow.task._supply_has_tickets([first, label('0', .965, .044)]))
        self.assertFalse(flow.task._supply_has_tickets([label('0', .965, .044)]))

    def test_slider_requires_two_fresh_max_frames_and_no_blind_retry_after_submit(self):
        available = self.slider('available')
        maximum = self.slider('max')
        flow = SupplyFrames([*sequence()[:4], available, maximum, modal('3', '3'),
                             maximum, maximum, maximum, maximum, reward(), stages(balance='0')])
        self.assertTrue(flow.run())
        self.assertEqual([i for i, action in flow.events if action == '确认'], [8])

    def test_slider_never_confirms_a_lost_max_click_or_top_up(self):
        available = self.slider('available')
        for last in (available, self.slider('max', extra=[label('购买活动票券', .5, .5)])):
            flow = SupplyFrames([*sequence()[:4], available, last])
            self.assertFalse(flow.run())
            self.assertNotIn('确认', flow.clicks)
            self.assertLessEqual(sum(isinstance(action, tuple) for action in flow.clicks), 4)

    def dec16_preparation(self, *, count='1', cost='1'):
        # Actual LF-1-3 ticket header. Only the control strip is retained.
        boxes, frame = modal(count, cost, balance=None)
        frame = frame.copy()
        frame[11:84, 1784:1899] = cv2.imread(str(FIXTURES / 'images/activity_supply_tickets_20261216.png'))
        return boxes, frame

    def test_dec16_icon_is_misread_as_two_beside_the_three_tickets(self):
        frames = sequence()
        # Only the first header and its two crop readings are recorded.
        # Subsequent MAX, reward, and settlement transitions are simulated.
        frames[4] = self.dec16_preparation()
        flow = SupplyFrames(frames)
        reads = []

        def read(*, frame=None, box=None, **kwargs):
            if flow.index != 4 or (frame is None and box is None):
                return flow.ocr(box=box, **kwargs)
            if frame is None:
                reads.append('header')
                return [Box(1784, 34, 26, 25, name='2', confidence=.67),
                        Box(1839, 35, 17, 22, name='3', confidence=1)]
            reads.append('digits')
            crop = frames[4][1][11:84, 1812:1899]
            np.testing.assert_array_equal(frame, cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC))
            return [Box(49, 50, 42, 44, name='3', confidence=1)]

        flow.task.ocr.side_effect = read
        self.assertIs(flow.run(), True)
        self.assertEqual(reads, ['header', 'digits'])
        self.assertEqual(flow.events[4:6], [(4, (.65, .517)), (6, '确认')])

    def test_icon_exception_needs_artwork_and_a_unique_agreeing_amount(self):
        icon = Box(1784, 34, 26, 25, name='2')
        amount = Box(1839, 35, 17, 22, name='3')
        flow = SupplyFrames([self.dec16_preparation()])
        flow.advance()
        for names in ([], ['2'], ['3', '3'], ['3', '7'], ['100']):
            with self.subTest(names=names):
                flow.task.ocr.side_effect = None
                flow.task.ocr.return_value = [Box(49, 50, 42, 44, name=n) for n in names]
                self.assertIsNone(flow.task._supply_tickets([amount, icon]))
        flow.task.ocr.reset_mock()
        flow.task.ocr.return_value = [Box(49, 50, 42, 44, name='3')]
        flow.task.frame[34:59, 1784:1810] = 100
        self.assertIsNone(flow.task._supply_tickets([icon, amount]))
        flow.task.ocr.assert_not_called()

    def test_icon_alone_does_not_authorize_a_balance(self):
        flow = SupplyFrames([self.dec16_preparation()])
        flow.advance()
        with patch('src.tasks.ActivitySupplyMixin.enlarged_region', return_value=[]):
            self.assertIsNone(flow.task._supply_tickets([Box(1784, 34, 26, 25, name='2')]))

    def test_ppocrv6_missing_cost_on_dec14_preparation_uses_same_frame_before_all(self):
        # KF-1-5, 1918x1053. Only the cost strip and its actual OCR readings
        # are recorded here. Other controls and subsequent frames are simulated.
        strip = cv2.imread(str(FIXTURES / 'images/activity_supply_cost_20261214.png'))
        boxes, image = modal(cost=None, extra=[Box(891, 609, 66, 31, name='消耗')])
        image = image.copy()
        image[579:674, 825:1112] = strip
        frames = sequence()
        frames[4] = (boxes, image)
        flow = SupplyFrames(frames)
        reads = []

        def read(*, frame=None, **kwargs):
            if frame is None:
                return flow.ocr(**kwargs)
            self.assertEqual(flow.index, 4)
            reads.append(frame.shape[:2])
            if frame.shape == strip.shape:
                np.testing.assert_array_equal(frame, strip)
                return [Box(68, 30, 58, 33, name='消耗')]
            np.testing.assert_array_equal(frame, cv2.resize(strip, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC))
            return [Box(139, 59, 108, 65, name='消耗'), Box(359, 74, 26, 38, name='1', confidence=.97)]

        flow.task.ocr.side_effect = read
        self.assertIs(flow.run(), True)
        self.assertEqual(reads, [(95, 287), (190, 574)])
        self.assertEqual(flow.events[4:6], [(4, (.65, .517)), (6, '确认')])

    def test_malformed_or_ambiguous_cost_is_never_replaced_with_a_crop(self):
        task = SupplyFrames([]).task
        for names in ([], ['1'], ['消耗100'], ['消耗', '1', '2'], ['消耗1', '2'],
                      ['消耗', '消耗1'], ['消耗', 'E 1'], ['消耗', '消耗']):
            with self.subTest(names=names):
                boxes = [label(name, .5, .59) for name in names]
                self.assertIsNone(task._supply_preparation_cost(boxes))
        task.ocr.assert_not_called()

    def test_crop_must_show_unique_cost_and_match_the_current_count(self):
        missing = modal(cost=None, extra=[label('消耗', .48, .59)])
        for names in (['1'], ['消耗', '1', '2'], ['消耗1', '2'], ['消耗2'], ['消耗100']):
            with self.subTest(names=names):
                flow = SupplyFrames([*sequence()[:4], missing])
                crop = [label(name, .5, .59) for name in names]
                with patch('src.tasks.ActivitySupplyMixin.enlarged_region', return_value=crop) as read:
                    self.assertIs(flow.run(), False)
                self.assertEqual(read.call_count, 4)
                self.assertNotIn((.65, .517), flow.clicks)
                self.assertNotIn('确认', flow.clicks)

    def test_max_cost_crop_is_checked_again_before_confirmation(self):
        missing = modal('3', None, extra=[label('消耗', .48, .59)])
        flow = SupplyFrames([*sequence()[:5], missing, missing, modal('3', '3', '2')])
        with patch('src.tasks.ActivitySupplyMixin.enlarged_region',
                   side_effect=[[label('消耗3', .5, .59)], [label('消耗2', .5, .59)]]) as read:
            self.assertIs(flow.run(), False)
        self.assertEqual(read.call_count, 2)
        self.assertEqual(flow.clicks.count((.65, .517)), 1)
        self.assertNotIn('确认', flow.clicks)

    def test_real_full_113_recovers_three_from_same_header_at_double_size(self):
        task = TicketHarness()
        self.assertEqual([b.name for b in task._supply_find(task.boxes, r'\d+', (.93, .01, .99, .08))],
                         ['113'])
        self.assertEqual(task._supply_tickets(task.boxes), 3)
        self.assertEqual(task.ocr.call_count, 1)
        task.next_frame.assert_not_called()

    def test_missing_full_and_ordinary_crop_use_enlarged_header(self):
        task = TicketHarness()
        self.assertEqual(task._supply_tickets([]), 3)
        self.assertEqual(task.ocr.call_count, 2)

    def test_valid_balance_needs_no_additional_ocr(self):
        task = TicketHarness()
        b = box(dict(x=3680, y=70, width=40, height=45, name='7'))
        self.assertEqual(task._supply_tickets([b]), 7)
        task.ocr.assert_not_called()

    def test_two_full_numbers_remain_ambiguous(self):
        task = TicketHarness()
        second = box(dict(x=3700, y=70, width=30, height=45, name='3'))
        self.assertIsNone(task._supply_tickets([*task.boxes, second]))
        task.ocr.assert_not_called()

    def test_two_crop_numbers_cannot_be_replaced_by_enlargement(self):
        task = TicketHarness()
        task.ocr.side_effect = None
        task.ocr.return_value = [box(dict(x=x, y=70, width=30, height=45, name='3'))
                                 for x in (3600, 3700)]
        self.assertIsNone(task._supply_tickets([]))
        self.assertEqual(task.ocr.call_count, 1)

    def test_enlarged_missing_invalid_or_ambiguous_balance_is_not_a_value(self):
        for names in ([], ['100'], ['3', '9']):
            with self.subTest(names=names):
                task = TicketHarness()
                task.local = [Box(227, 106, 64, 76, name=name) for name in names]
                self.assertIsNone(task._supply_tickets(task.boxes))

    def test_cancelled_local_ocr_propagates(self):
        task = TicketHarness()
        task.ocr.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            task._supply_tickets(task.boxes)

    def test_list_retries_fresh_frames_then_continues_once_ticket_recovers(self):
        normal = sequence()
        flow = SupplyFrames([home(), event(), stages(balance=None), stages(balance=None), *normal[2:]])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks.count('CF-1-5'), 1)
        self.assertEqual(flow.clicks.count('确认'), 1)
        flow.task.sleep.assert_any_call(1.0)
        flow.task.sleep.assert_any_call(1.5)

    def test_list_after_four_failed_reads_reports_specific_failure_without_input(self):
        flow = SupplyFrames([home(), event(), stages(balance=None)])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.index, 5)
        self.assertEqual(flow.clicks, ['金翅雀与橄榄枝', '物资模式'])
        flow.task.log_error.assert_any_call('活动自律：列表活动票数连续4次无法核实，未选择自律关卡')

    def test_transient_preparation_numeric_gap_retries_before_all_and_confirmation(self):
        normal = sequence()
        flow = SupplyFrames([*normal[:4], modal(count=None), modal(balance=None), *normal[4:]])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks.count((.65, .517)), 1)
        self.assertEqual(flow.clicks.count('确认'), 1)

    def test_slow_enlargement_does_not_click_stage_after_deadline(self):
        flow = SupplyFrames([home(), event(), stages(balance='113')])
        now = [0]

        def enlarge(*_):
            now[0] = 151
            return [label('3', .964, .044)]

        with patch('src.tasks.ActivitySupplyMixin.enlarged_region', side_effect=enlarge), \
                patch('src.tasks.ActivitySupplyMixin.time.monotonic', side_effect=lambda: now[0]):
            self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, ['金翅雀与橄榄枝', '物资模式'])


if __name__ == '__main__':
    unittest.main()
