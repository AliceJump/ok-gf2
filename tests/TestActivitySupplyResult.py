"""Settlement/re-entry regressions; all page transitions and inputs are simulated."""

from copy import deepcopy
import unittest
from unittest.mock import patch

import numpy as np
from ok import Box
from ok.task.exceptions import TaskDisabledException

from TestActivitySupplyDiscovery import recorded
from TestActivitySupplyRecovery import RecoveryFlow, complete_sequence, restart_sequence, notice
from TestActivitySupplyRetry import AcknowledgedSupplyFlow, TimedSupplyFlow, blank_frame
from TestActivitySupplySynapse import HEIGHT, capture, full_sequence, synthetic_reward, synthetic_zero


def settlement_sidebar():
    frame = capture('selected')
    # A known chapter/sidebar remains actionable for closing even if the stage
    # label and selection pointer no longer match the pre-submission capture.
    frame.boxes = [box for box in frame.boxes if 'AF-1-5' not in box.name]
    frame.frame = np.zeros_like(frame.frame)
    next(box for box in frame.boxes if box.name == '挑战目标').y = round(HEIGHT * .295)
    return frame


class TestActivitySupplyResult(unittest.TestCase):
    def assert_one_sweep(self, flow):
        for target in ('AF-1-5', '自律', (.65, .517), '确认'):
            self.assertEqual(flow.clicks.count(target), 1, target)

    def test_close_sidebar_without_requiring_old_stage_pointer_or_narrow_goal_region(self):
        flow = AcknowledgedSupplyFlow({'ESC': 2})
        flow.pages[8] = (settlement_sidebar(), 'ESC')
        self.assertIs(flow.run(), True)
        self.assert_one_sweep(flow)
        self.assertEqual(flow.back.call_count, 2)
        self.assertLess(flow.now, 20)

    def test_sidebar_with_disabled_sweep_never_opens_preparation(self):
        flow = AcknowledgedSupplyFlow()
        sidebar = settlement_sidebar()
        next(box for box in sidebar.boxes if box.name == '自律').name = '不可自律'
        flow.pages[4] = (sidebar, '不可自律')
        self.assertIs(flow.run(), False)
        self.assertNotIn('自律', flow.clicks)
        self.assertNotIn('不可自律', flow.clicks)
        self.assertNotIn('确认', flow.clicks)
        self.assertEqual(flow.back.call_count, 4)

    def test_return_to_home_after_reward_without_notice_reenters_and_verifies_zero(self):
        flow = RecoveryFlow([*complete_sequence()[:11],
                             *restart_sequence(synthetic_zero(), synthetic_zero())])
        self.assertIs(flow.run(), True)
        self.assert_one_sweep(flow)
        self.assertEqual(flow.clicks.count('限时开启'), 2)
        self.assertEqual(flow._supply_reentries, 1)
        flow.screenshot.assert_any_call('activity_supply_result_home')
        flow.info_set.assert_any_call('活动自律', '已使用现有活动票并确认余额0')

    def test_missing_title_rechecks_current_frame_before_closing(self):
        frames = full_sequence()
        title = frames[8].boxes.pop(0)
        flow = TimedSupplyFlow(frames)
        with patch('src.tasks.ActivitySupplyMixin.enlarged_region', return_value=[title]) as crop:
            self.assertIs(flow.run(), True)
        crop.assert_any_call(flow, (.42, .055, .58, .17))
        flow.screenshot.assert_any_call('activity_supply_rewards')
        self.assert_one_sweep(flow)
        self.assertLess(flow.now, 20)

    def test_unreadable_title_with_centered_close_reopens_same_event_to_check_consumption(self):
        partial = synthetic_reward()
        partial.boxes.pop(0)
        flow = RecoveryFlow([*complete_sequence()[:10], partial,
                             *restart_sequence(synthetic_zero(), synthetic_zero())])
        self.assertIs(flow.run(), True)
        self.assert_one_sweep(flow)
        self.assertEqual(flow.clicks.count('点击空白处关闭'), 1)
        self.assertEqual(flow._supply_reentries, 1)
        flow.screenshot.assert_any_call('activity_supply_reward_title_missing')
        flow.screenshot.assert_any_call('activity_supply_zero_tickets')

    def test_partial_feedback_needs_matching_close_and_two_clean_zero_frames(self):
        for kind in ('continue', 'off_center', 'nonzero', 'one_zero', 'other_event', 'blocked'):
            with self.subTest(kind=kind):
                partial = synthetic_reward()
                partial.boxes.pop(0)
                ending = [synthetic_zero(), synthetic_zero()]
                if kind == 'continue':
                    partial.boxes[0].name = '点击任意位置继续'
                elif kind == 'off_center':
                    partial.boxes[0].x = 520
                elif kind == 'nonzero':
                    ending = [capture('list')]
                elif kind == 'one_zero':
                    ending[1] = blank_frame()
                elif kind == 'other_event':
                    for page in ending:
                        for box in page.boxes:
                            box.name = box.name.replace('AF-', 'ZX-')
                else:
                    partial.boxes.append(Box(900, 550, 100, 40, name='确定'))
                flow = TimedSupplyFlow([*full_sequence()[:8], partial, *ending])
                self.assertIs(flow.run(), False)
                self.assert_one_sweep(flow)
                self.assertLess(flow.now, 25)

    def test_missing_settlement_never_waits_for_whole_module_timeout(self):
        for page in (blank_frame(), capture('selected'), synthetic_zero()):
            with self.subTest(page=page.name):
                flow = TimedSupplyFlow([*full_sequence()[:8], page])
                self.assertIs(flow.run(), False)
                self.assert_one_sweep(flow)
                self.assertTrue(flow._supply_sweep_submitted)
                self.assertLess(flow.now, 25)

    def test_legacy_banner_home_reentry(self):
        home = capture('home')
        home.boxes += home.crops['banners']
        flow = TimedSupplyFlow([*full_sequence()[:9], home, capture('event'),
                                capture('chapter'), synthetic_zero(), synthetic_zero()])
        self.assertIs(flow.run(), True)
        self.assert_one_sweep(flow)
        self.assertEqual(flow.clicks.count('静默突触'), 2)

    def test_return_to_menu_event_or_chapter_without_notice_resumes_only_verification(self):
        paths = [
            [recorded('menu'), recorded('menu'), capture('event'), capture('chapter')],
            [capture('event'), capture('chapter')],
            [capture('chapter')],
        ]
        for path in paths:
            with self.subTest(page=path[0].name):
                flow = RecoveryFlow([*complete_sequence()[:11], *path,
                                     synthetic_zero(), synthetic_zero()])
                self.assertIs(flow.run(), True)
                self.assert_one_sweep(flow)

    def test_no_reward_proof_or_no_zero_balance_never_completes_on_home_return(self):
        for reward_seen, ending in ((False, synthetic_zero()), (True, capture('list')),
                                   (True, blank_frame())):
            with self.subTest(reward=reward_seen, ending=ending.name):
                prefix = complete_sequence()[:11 if reward_seen else 10]
                flow = RecoveryFlow([*prefix, *restart_sequence(ending)])
                self.assertIs(flow.run(), False)
                self.assert_one_sweep(flow)

    def test_reward_parent_or_home_overlay_never_clicks_background_controls(self):
        for background in (capture('event'), capture('chapter'), recorded('home'), recorded('menu')):
            for title in ('确定', '战斗中'):
                with self.subTest(page=background.name, title=title):
                    blocked = deepcopy(background)
                    blocked.boxes.append(Box(900, 550, 100, 40, name=title))
                    flow = RecoveryFlow([*complete_sequence()[:11], blocked])
                    self.assertIs(flow.run(), False)
                    self.assert_one_sweep(flow)
                    self.assertEqual(flow.clicks.count('限时开启'), 1)
                    self.assertEqual(flow.clicks.count('静默突触·初篇'), 1)
                    self.assertEqual(flow.clicks.count('物资'), 1)
                    flow.back.assert_not_called()

    def test_dropped_reentry_chapter_clicks_use_action_budget_not_extra_reentries(self):
        flow = RecoveryFlow([*complete_sequence()[:11], *restart_sequence()[:3],
                             capture('event'), capture('event'), capture('event'), capture('chapter'),
                             synthetic_zero(), synthetic_zero()])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks.count('静默突触·初篇'), 4)
        self.assertEqual(flow._supply_reentries, 1)
        self.assert_one_sweep(flow)

    def test_zero_ticket_list_does_not_require_previous_selected_stage_to_still_be_visible(self):
        zero = synthetic_zero()
        zero.boxes = [box for box in zero.boxes if 'AF-1-5' not in box.name]
        zero.frame = np.zeros_like(zero.frame)
        flow = TimedSupplyFlow([*full_sequence()[:9], zero, deepcopy(zero)])
        self.assertIs(flow.run(), True)
        self.assert_one_sweep(flow)

    def test_sidebar_with_dialog_combat_missing_or_duplicate_controls_is_not_closed(self):
        for kind in ('confirm', 'battle', 'missing', 'duplicate', 'wrong_chapter'):
            with self.subTest(kind=kind):
                sidebar = settlement_sidebar()
                if kind == 'confirm':
                    sidebar.boxes.append(Box(900, 550, 100, 40, name='确定'))
                elif kind == 'battle':
                    sidebar.boxes.append(Box(900, 550, 100, 40, name='战斗中'))
                elif kind == 'missing':
                    sidebar.boxes = [box for box in sidebar.boxes if box.name != '自律']
                elif kind == 'duplicate':
                    sidebar.boxes.append(deepcopy(next(b for b in sidebar.boxes if b.name == '挑战目标')))
                else:
                    sidebar.boxes = [box for box in sidebar.boxes if box.name != '静默突触·初篇']
                flow = TimedSupplyFlow([*full_sequence()[:9], sidebar])
                self.assertIs(flow.run(), False)
                flow.back.assert_not_called()
                self.assert_one_sweep(flow)

    def test_notice_between_zero_frames_requires_two_new_clean_frames(self):
        flow = TimedSupplyFlow([*full_sequence()[:9], synthetic_zero(), notice(),
                                synthetic_zero(), blank_frame()])
        self.assertIs(flow.run(), False)
        self.assert_one_sweep(flow)

    def test_home_reentry_budget_is_shared_across_reward_cleanup(self):
        restart = restart_sequence()
        flow = RecoveryFlow([*complete_sequence()[:11], *restart, *restart, *restart])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow._supply_reentries, 2)
        self.assert_one_sweep(flow)

    def test_ignored_reward_close_retries_without_resubmitting(self):
        flow = AcknowledgedSupplyFlow({'点击空白处关闭': 2})
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks.count('点击空白处关闭'), 2)
        self.assert_one_sweep(flow)

    def test_cancellation_during_settlement_propagates(self):
        flow = AcknowledgedSupplyFlow()
        flow.pages[8] = (settlement_sidebar(), 'ESC')
        flow.back.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            flow.run()
        self.assert_one_sweep(flow)
        flow.ensure_main.assert_called_once()


if __name__ == '__main__':
    unittest.main()
