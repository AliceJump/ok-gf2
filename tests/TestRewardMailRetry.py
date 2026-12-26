"""Bounded mailbox input and fresh post-claim feedback; no game input."""

import unittest
from unittest.mock import Mock, patch

import numpy as np
from ok.task.exceptions import FinishedException, TaskDisabledException
from TestRewardFlows import RewardFrames, text_box

CLAIM = (.218, .944)
BLANK = (.985, .05)


class MailHarness(RewardFrames):
    def __init__(self, visible=(True,), frames=None):
        super().__init__(frames or [[]])
        self.now = 0
        self.positions = []
        self.visible = visible
        self.task.ocr = Mock(side_effect=lambda **_: self.read())
        self.task._mail_is_page = Mock(side_effect=self.mail_visible)
        self.task.sleep.side_effect = self.wait
        self.task.click.side_effect = self.click

    def mail_visible(self):
        return self.visible[min(self.index, len(self.visible) - 1)]

    def wait(self, seconds):
        self.now += seconds

    def click(self, x, y, **kwargs):
        self.events.append(('click', self.index, x, y))
        self.positions.append((x, y))
        self.wait(kwargs.get('after_sleep', 0))

    def run(self):
        with patch('src.tasks.RewardMixin.time.monotonic', side_effect=lambda: self.now):
            return self.task.collect_mail_rewards()


class TestRewardMailRetry(unittest.TestCase):
    def test_unresponsive_mailbox_stops_after_three_claims_then_returns_home(self):
        flow = MailHarness()
        self.assertTrue(flow.run())
        self.assertEqual(flow.positions, [CLAIM, BLANK] * 3)
        self.assertEqual(flow.task.next_frame.call_count, 15)
        self.assertEqual(flow.task.ensure_main.call_count, 2)
        self.assertIn('已尝试领取3次', flow.task.info_set.call_args.args[1])
        self.assertIn('跳过', flow.task.info_set.call_args.args[1])
        self.assertTrue(all('match' in call.kwargs and call.kwargs.get('x') == .2
                            for call in flow.task.ocr.call_args_list))
        flow.task.log_error.assert_not_called()
        flow.task.screenshot.assert_not_called()

    def test_new_empty_toast_stops_after_first_claim_without_blank_click(self):
        for message in ('无可领取物品', '暂无可领取物品，请稍后再试', '已无可领取物品……'):
            with self.subTest(message=message):
                flow = MailHarness(frames=[[], [text_box(message)]])
                self.assertTrue(flow.run())
                self.assertEqual(flow.positions, [CLAIM])
                self.assertEqual(flow.task.info_set.call_args.args[1], '已确认无可领取物品')

    def test_combined_toast_stops_on_first_response_without_guessing_the_cause(self):
        for text in ('无可领取物品或有道具库存达到上限', '无可领取物品，或有道具库存达到上限。'):
            with self.subTest(text=text):
                flow = MailHarness(frames=[[], [text_box(text, .499, .487)]])
                self.assertTrue(flow.run())
                self.assertEqual(flow.positions, [CLAIM])
                self.assertEqual(flow.task._mail_skip_reason, '邮件提示“无可领取物品或有道具库存达到上限”，未确认领取')
                self.assertEqual(flow.task.info_set.call_args.args[1], flow.task._mail_skip_reason)

    def test_combined_toast_requires_new_centered_feedback(self):
        text = '无可领取物品或有道具库存达到上限'
        for before, after in (([], text_box(text, .65, .49)), ([], text_box(text, .5, .3)),
                              ([text_box(text)], text_box(text)), ([text_box('无可领取物品')], text_box(text)),
                              ([], text_box('说明：' + text)), ([], text_box('无可领取物品，或有道具库存…'))):
            flow = MailHarness(frames=[before, [after]])
            self.assertTrue(flow.run())
            self.assertEqual(flow.positions.count(CLAIM), 3)
            self.assertIn('无响应', flow.task._mail_skip_reason)

    def test_new_reward_popup_closes_and_finishes_without_another_claim(self):
        flow = MailHarness(frames=[[], [text_box('获得道具', .5, .15)]])
        self.assertTrue(flow.run())
        self.assertEqual(flow.positions, [CLAIM, BLANK])
        self.assertEqual(flow.task.info_set.call_args.args[1], '已领取邮件奖励')

    def test_delayed_toast_is_observed_on_fresh_frames(self):
        flow = MailHarness(frames=[[], [], [], [text_box('无可领取物品')]])
        self.assertTrue(flow.run())
        self.assertEqual(flow.positions, [CLAIM])
        self.assertEqual(flow.task.next_frame.call_count, 4)

    def test_existing_body_phrase_is_not_new_feedback(self):
        for text in ('本次邮件说明：无可领取物品时请退出', '获得奖励'):
            with self.subTest(text=text):
                flow = MailHarness(frames=[[text_box(text)]])
                self.assertTrue(flow.run())
                self.assertEqual(flow.positions.count(CLAIM), 3)
                self.assertIn('跳过', flow.task.info_set.call_args.args[1])

    def test_existing_phrase_with_ocr_suffix_changes_is_still_not_feedback(self):
        flow = MailHarness(frames=[[text_box('无可领取物品时')],
                                   [text_box('无可领取物品时请退出')]])
        self.assertTrue(flow.run())
        self.assertEqual(flow.positions.count(CLAIM), 3)

    def test_body_reward_word_does_not_hide_a_new_reward_title(self):
        body = text_box('邮件正文：获得奖励', .65, .5)
        flow = MailHarness(frames=[[body], [body, text_box('获得道具', .5, .15)]])
        self.assertTrue(flow.run())
        self.assertEqual(flow.positions, [CLAIM, BLANK])
        self.assertEqual(flow.task.info_set.call_args.args[1], '已领取邮件奖励')

    def test_ocr_missed_body_reward_prose_is_not_a_popup(self):
        flow = MailHarness(frames=[[], [text_box('参与活动可获得奖励', .65, .5)]])
        self.assertTrue(flow.run())
        self.assertEqual(flow.positions.count(CLAIM), 3)
        self.assertIn('跳过', flow.task.info_set.call_args.args[1])

    def test_same_empty_text_at_a_different_position_is_new_toast(self):
        body = text_box('无可领取物品', .65, .5)
        flow = MailHarness(frames=[[body], [body, text_box('无可领取物品', .5, .4)]])
        self.assertTrue(flow.run())
        self.assertEqual(flow.positions, [CLAIM])
        self.assertEqual(flow.task.info_set.call_args.args[1], '已确认无可领取物品')

    def test_ocr_punctuation_or_width_changes_at_same_position_are_not_new(self):
        before = text_box('无可领取物品', .5, .4)
        after = text_box('无可领取物品……', .508, .403)
        after.width += 15
        flow = MailHarness(frames=[[before], [after]])
        self.assertTrue(flow.run())
        self.assertEqual(flow.positions.count(CLAIM), 3)

    def test_unchanged_pixels_do_not_turn_an_ocr_miss_into_new_feedback(self):
        for text, y in (('获得道具', .15), ('无可领取物品', .4)):
            with self.subTest(text=text):
                flow = MailHarness(frames=[[], [text_box(text, .5, y)]])
                flow.task.executor._frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
                self.assertTrue(flow.run())
                self.assertEqual(flow.positions.count(CLAIM), 3)

    def test_new_visible_popup_pixels_and_title_end_claims(self):
        flow = MailHarness(frames=[[], [text_box('获得道具', .5, .15)]])
        before = np.zeros((1080, 1920, 3), dtype=np.uint8)
        after = before.copy()
        after[135:180, 900:1030] = 230

        def capture():
            flow.advance()
            flow.task.executor._frame = before if flow.index == 0 else after

        flow.task.next_frame.side_effect = capture
        self.assertTrue(flow.run())
        self.assertEqual(flow.positions, [CLAIM, BLANK])

    def test_unrelated_new_body_or_inventory_text_does_not_finish(self):
        for text in ('邮件奖励已发放到邮箱', '物品上限', '领取全部'):
            with self.subTest(text=text):
                flow = MailHarness(frames=[[], [text_box(text)]])
                self.assertTrue(flow.run())
                self.assertEqual(flow.positions.count(CLAIM), 3)

    def test_loading_waits_for_mailbox_before_any_claim(self):
        flow = MailHarness([False, False, True])
        self.assertTrue(flow.run())
        self.assertEqual(flow.positions.count(CLAIM), 3)
        self.assertEqual(next(event for event in flow.events if event[0] == 'click')[1], 2)

    def test_unknown_page_is_skipped_without_clicking_claim_coordinates(self):
        flow = MailHarness([False])
        flow.task.screenshot.side_effect = lambda name: flow.events.append((name, flow.index))
        self.assertTrue(flow.run())
        self.assertEqual(flow.positions, [])
        self.assertEqual(flow.task.next_frame.call_count, 4)
        self.assertEqual(flow.task.ensure_main.call_count, 2)
        flow.task.screenshot.assert_called_once_with('mail_page_unconfirmed')
        self.assertEqual(flow.events[-2:], [('mail_page_unconfirmed', 3), ('home', 3)])
        self.assertEqual(flow.task.info_set.call_args.args[1], '未确认邮箱页面，按设置跳过')

    def test_slow_reward_animation_gets_blank_retries_before_next_claim(self):
        flow = MailHarness([True] * 5 + [False, False, True])
        self.assertTrue(flow.run())
        self.assertEqual(flow.positions.count(CLAIM), 3)
        self.assertEqual(flow.positions[:5], [CLAIM, BLANK, BLANK, BLANK, CLAIM])
        self.assertTrue(all('match' in call.kwargs and call.kwargs.get('x') == .2
                            for call in flow.task.ocr.call_args_list))

    def test_leaving_mailbox_never_repeats_claim_on_another_page(self):
        flow = MailHarness([True] * 5 + [False])
        self.assertTrue(flow.run())
        self.assertEqual(flow.positions.count(CLAIM), 1)
        self.assertEqual(flow.positions.count(BLANK), 4)
        self.assertEqual(flow.task.ensure_main.call_count, 2)

    def test_cancellation_before_claim_or_blank_propagates(self):
        for error_type in (TaskDisabledException, FinishedException):
            for after_claim in (False, True):
                with self.subTest(error=error_type.__name__, after_claim=after_claim):
                    flow = MailHarness()
                    error = error_type()

                    def wait(seconds):
                        if seconds == .01 and flow.index >= 0 and bool(flow.positions) == after_claim:
                            raise error
                        flow.now += seconds

                    flow.task.sleep.side_effect = wait
                    with self.assertRaises(error_type) as caught:
                        flow.run()
                    self.assertIs(caught.exception, error)
                    self.assertEqual(flow.positions, [CLAIM] if after_claim else [])
                    self.assertEqual(flow.task.ensure_main.call_count, 1)
                    flow.task.log_error.assert_not_called()

    def test_cancellation_during_capture_or_return_home_propagates(self):
        for operation in ('next_frame', 'ensure_main'):
            with self.subTest(operation=operation):
                flow = MailHarness()
                error = TaskDisabledException()
                getattr(flow.task, operation).side_effect = [None, error] if operation == 'ensure_main' else error
                with self.assertRaises(TaskDisabledException) as caught:
                    flow.run()
                self.assertIs(caught.exception, error)
                flow.task.log_error.assert_not_called()

    def test_failed_return_home_is_not_reported_as_completed(self):
        flow = MailHarness()
        error = RuntimeError('Home recovery failed')
        flow.task.ensure_main.side_effect = [None, error]
        with self.assertRaises(RuntimeError) as caught:
            flow.run()
        self.assertIs(caught.exception, error)
        self.assertEqual(flow.task.info_set.call_args.args, ('current_task', '邮件'))

    def test_slow_capture_expiring_budget_prevents_claim_and_still_returns_home(self):
        flow = MailHarness()

        def capture():
            flow.now = 36
            flow.advance()

        flow.task.next_frame.side_effect = capture
        self.assertTrue(flow.run())
        self.assertEqual(flow.positions, [])
        self.assertEqual(flow.task.next_frame.call_count, 1)
        self.assertEqual(flow.task.ensure_main.call_count, 2)


if __name__ == '__main__':
    unittest.main()
