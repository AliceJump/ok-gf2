"""Supply actions advance only after an observed acknowledgement, never a sent click."""

from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from ok import Box
from ok.task.exceptions import FinishedException, TaskDisabledException

from TestActivitySupplySynapse import (
    HEIGHT, WIDTH, SynapseFlow, capture, full_sequence, synthetic_reward, synthetic_zero,
)


ALL = (.65, .517)
SWEEP_ACTIONS = ('AF-1-5', '自律', ALL, '确认')


def blank_frame():
    return SimpleNamespace(name='unknown', boxes=[], crops={},
                           frame=np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8))


def changed_max(*, count='3', cost='3', balance='3'):
    frame = capture('max')
    for box in frame.boxes:
        if box.y < HEIGHT * .08 and box.name == '3':
            box.name = balance
        elif .39 < box.y / HEIGHT < .455 and box.name == '3':
            box.name = count
        elif box.name == '消耗3':
            box.name = '消耗' + cost
    return frame


def recorded_failed_preparation():
    data = json.loads((Path(__file__).parent / 'fixtures/activity_supply/confirm_count.ocr.json')
                      .read_text(encoding='utf-8'))
    boxes = []
    for item in data['records']:
        x, y, width, height = item['rect']
        boxes.append(Box(round(x * WIDTH / data['width']), round(y * HEIGHT / data['height']),
                         round(width * WIDTH / data['width']), round(height * HEIGHT / data['height']),
                         name=item['text']))
    return SimpleNamespace(name='recorded_failed_preparation', boxes=boxes, crops={},
                           frame=np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8))


class TimedSupplyFlow(SynapseFlow):
    """Advance a virtual clock through capture, waits and input settling."""

    def __init__(self, frames):
        self.now = 0
        super().__init__(frames)
        self.sleep.side_effect = self.elapse

    def elapse(self, seconds):
        self.now += seconds

    def advance(self):
        self.elapse(.05)
        return super().advance()

    def record_click(self, *args, **kwargs):
        super().record_click(*args, **kwargs)
        self.elapse(kwargs.get('after_sleep', 0))

    def run(self):
        with patch('src.tasks.ActivitySupplyMixin.time.monotonic', side_effect=lambda: self.now):
            return super().run()


class AcknowledgedSupplyFlow(TimedSupplyFlow):
    """Hold the same recorded page until its expected input is accepted."""

    def __init__(self, accept_after=None):
        self.pages = [
            (capture('home'), '静默突触'),
            (capture('event'), '静默突触·初篇'),
            (capture('chapter'), '物资'),
            (capture('list'), 'AF-1-5'),
            (capture('selected'), '自律'),
            (capture('modal'), ALL),
            (capture('max'), '确认'),
            (synthetic_reward(), '点击空白处关闭'),
            (capture('selected'), 'ESC'),
            (synthetic_zero(), None),
        ]
        self.page_index = 0
        self.pending_page = None
        self.accept_after = accept_after or {}
        self.attempts = Counter()
        self.back_events = []
        super().__init__([item[0] for item in self.pages])
        self.back = Mock(side_effect=self.record_back)

    @property
    def current(self):
        return self.pages[self.page_index][0]

    def advance(self):
        if self.pending_page is not None:
            self.page_index = self.pending_page
            self.pending_page = None
        return super().advance()

    def acknowledge(self, target):
        if target != self.pages[self.page_index][1]:
            return
        self.attempts[target] += 1
        threshold = self.accept_after.get(target, 1)
        if threshold is not None and self.attempts[target] >= threshold:
            self.pending_page = self.page_index + 1

    def record_click(self, *args, **kwargs):
        super().record_click(*args, **kwargs)
        target = args[0].name if isinstance(args[0], Box) else args
        self.acknowledge(target)

    def record_back(self, **kwargs):
        self.back_events.append((self.index, self.current.name))
        self.elapse(kwargs.get('after_sleep', 0))
        self.acknowledge('ESC')


class TestActivitySupplyRetry(unittest.TestCase):
    def assert_no_second_sweep(self, flow, *, confirmations=1):
        for target in SWEEP_ACTIONS:
            self.assertEqual(flow.clicks.count(target), confirmations if target == '确认' else 1)

    def test_ignored_first_stage_sweep_all_or_confirmation_retries_only_that_action(self):
        for target in SWEEP_ACTIONS:
            with self.subTest(target=target):
                flow = AcknowledgedSupplyFlow({target: 2})
                self.assertIs(flow.run(), True)
                for action in SWEEP_ACTIONS:
                    self.assertEqual(flow.clicks.count(action), 2 if action == target else 1)
                self.assertEqual(flow.clicks.count('点击空白处关闭'), 1)
                self.assertEqual(flow.clicks.count((.995, .005)), 0)
                self.assertEqual(flow.back_events[-1][1], 'selected')
                self.assertEqual(flow.back.call_count, 1)

    def test_recorded_failed_preparation_retries_its_right_confirmation_then_observes_rewards_and_zero(self):
        flow = AcknowledgedSupplyFlow({'确认': 2})
        frame = recorded_failed_preparation()
        flow.pages[6] = (frame, '确认')
        confirm = next(box for box in frame.boxes if box.name == '确认')
        self.assertIs(flow.run(), True)
        self.assert_no_second_sweep(flow, confirmations=2)
        confirms = [call.args[0] for call in flow.click.call_args_list
                    if isinstance(call.args[0], Box) and call.args[0].name == '确认']
        self.assertEqual(confirms, [confirm, confirm])
        self.assertAlmostEqual((confirm.x + confirm.width / 2) / WIDTH, .616206, places=3)
        self.assertAlmostEqual((confirm.y + confirm.height / 2) / HEIGHT, .733474, places=3)
        flow.screenshot.assert_any_call('activity_supply_rewards')
        flow.screenshot.assert_any_call('activity_supply_zero_tickets')

    def test_fourth_attempt_can_complete_each_explicit_action(self):
        flow = AcknowledgedSupplyFlow({target: 4 for target in SWEEP_ACTIONS})
        self.assertIs(flow.run(), True)
        for target in SWEEP_ACTIONS:
            self.assertEqual(flow.clicks.count(target), 4)
        self.assertLess(flow.now, flow.supply_timeout)

    def test_four_ignored_actions_fail_without_fifth_click_or_later_consumption(self):
        for target in SWEEP_ACTIONS:
            with self.subTest(target=target):
                flow = AcknowledgedSupplyFlow({target: None})
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.clicks.count(target), 4)
                for later in SWEEP_ACTIONS[SWEEP_ACTIONS.index(target) + 1:]:
                    self.assertNotIn(later, flow.clicks)
                self.assertEqual(flow.clicks.count((.995, .005)), 0)
                if target == '自律':
                    self.assertEqual(flow.back.call_count, 4)
                else:
                    flow.back.assert_not_called()
                flow.ensure_main.assert_called_once()

    def test_result_sidebar_escape_retries_are_bounded_and_never_restart_sweep(self):
        for threshold, successful, attempts in ((2, True, 2), (None, False, 4)):
            with self.subTest(accept_after=threshold):
                flow = AcknowledgedSupplyFlow({'ESC': threshold})
                self.assertIs(flow.run(), successful)
                self.assertEqual(flow.back.call_count, attempts)
                self.assert_no_second_sweep(flow)

    def test_one_late_preparation_frame_before_rewards_does_not_repeat_confirmation(self):
        frames = full_sequence()
        flow = TimedSupplyFlow([*frames[:8], capture('max'), *frames[8:]])
        self.assertIs(flow.run(), True)
        self.assert_no_second_sweep(flow)

    def test_ocr_gap_breaks_consecutive_retry_evidence(self):
        flow = TimedSupplyFlow([*full_sequence()[:8], capture('max'), blank_frame(),
                                capture('max'), blank_frame()])
        self.assertIs(flow.run(), False)
        self.assert_no_second_sweep(flow)
        flow.back.assert_not_called()

    def test_ocr_gap_is_not_consumption_but_retry_needs_two_later_matching_frames(self):
        frames = full_sequence()
        flow = TimedSupplyFlow([*frames[:8], capture('max'), blank_frame(),
                                capture('max'), capture('max'), *frames[8:]])
        self.assertIs(flow.run(), True)
        self.assert_no_second_sweep(flow, confirmations=2)
        self.assertEqual([index for index, target in flow.events if target == '确认'], [7, 11])

    def test_changed_count_cost_or_ticket_balance_after_submit_never_authorizes_retry(self):
        for values in ({'count': '2'}, {'cost': '2'}, {'balance': '2'}, {'balance': '4'},
                       {'count': '2', 'cost': '2'}, {'count': '2', 'cost': '2', 'balance': '2'},
                       {'count': '4', 'cost': '4', 'balance': '4'}):
            with self.subTest(values=values):
                flow = TimedSupplyFlow([*full_sequence()[:8], changed_max(**values)])
                self.assertIs(flow.run(), False)
                self.assert_no_second_sweep(flow)
                flow.back.assert_not_called()

    def test_missing_or_duplicate_confirmation_after_submit_is_not_retried(self):
        for duplicate in (False, True):
            with self.subTest(duplicate=duplicate):
                blocked = capture('max')
                if duplicate:
                    blocked.boxes.append(Box(1180, 755, 62, 35, name='确认'))
                else:
                    blocked.boxes = [box for box in blocked.boxes if box.name != '确认']
                flow = TimedSupplyFlow([*full_sequence()[:8], blocked])
                self.assertIs(flow.run(), False)
                self.assert_no_second_sweep(flow)

    def test_payment_after_first_confirmation_only_cancels_without_retry_or_refill(self):
        payment = capture('max')
        payment.boxes.append(Box(760, 520, 300, 50, name='购买活动票券'))
        flow = TimedSupplyFlow([*full_sequence()[:8], payment])
        self.assertIs(flow.run(), False)
        self.assert_no_second_sweep(flow)
        self.assertEqual(flow.clicks[-1], '取消')
        self.assertEqual(flow.clicks.count('取消'), 1)
        flow.back.assert_not_called()

    def test_observed_reward_or_departure_permanently_blocks_another_sweep(self):
        progressed_pages = (synthetic_reward(), capture('selected'), capture('list'),
                            capture('event'), capture('chapter'))
        for page in progressed_pages:
            with self.subTest(page=page.name):
                flow = TimedSupplyFlow([*full_sequence()[:8], page, capture('max')])
                self.assertIs(flow.run(), False)
                self.assert_no_second_sweep(flow)

    def test_zero_balance_without_reward_evidence_does_not_report_success(self):
        flow = TimedSupplyFlow([*full_sequence()[:8], synthetic_zero(), synthetic_zero()])
        self.assertIs(flow.run(), False)
        self.assert_no_second_sweep(flow)

    def test_cancellation_at_retry_checkpoint_propagates_before_second_confirmation(self):
        for exception_type in (TaskDisabledException, FinishedException):
            with self.subTest(exception=exception_type.__name__):
                flow = AcknowledgedSupplyFlow({'确认': None})
                cancelled = exception_type()

                def checkpoint(seconds):
                    if seconds == .01 and flow.clicks.count('确认') == 1:
                        raise cancelled
                    flow.elapse(seconds)

                flow.sleep.side_effect = checkpoint
                with self.assertRaises(exception_type) as raised:
                    flow.run()
                self.assertIs(raised.exception, cancelled)
                self.assert_no_second_sweep(flow)
                flow.back.assert_not_called()

    def test_slow_ocr_after_submit_cannot_authorize_a_late_confirmation(self):
        flow = AcknowledgedSupplyFlow({'确认': None})
        original = flow.read_ocr

        def read(**kwargs):
            boxes = original(**kwargs)
            if flow.clicks.count('确认') == 1:
                flow.now = flow.supply_timeout + 1
            return boxes

        flow.ocr.side_effect = read
        self.assertIs(flow.run(), False)
        self.assert_no_second_sweep(flow)
        flow.back.assert_not_called()

    def test_deadline_during_retry_checkpoint_prevents_second_confirmation(self):
        flow = AcknowledgedSupplyFlow({'确认': None})

        def checkpoint(seconds):
            if seconds == .01 and flow.clicks.count('确认') == 1:
                flow.now = flow.supply_timeout + 1
            else:
                flow.elapse(seconds)

        flow.sleep.side_effect = checkpoint
        self.assertIs(flow.run(), False)
        self.assert_no_second_sweep(flow)
        flow.back.assert_not_called()


if __name__ == '__main__':
    unittest.main()
