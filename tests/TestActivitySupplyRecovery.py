"""Bounded overlay recovery and page re-entry, with no real game inputs."""

from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from ok import Box
from ok.task.exceptions import TaskDisabledException

from src.tasks.ActivitySupplyMixin import OPEN_EVENT_CARD
from TestActivitySupplyDiscovery import DiscoveryFlow, recorded
from TestActivitySupplySynapse import HEIGHT, WIDTH, capture, full_sequence, synthetic_zero


def notice(background=None, title='公告'):
    frame = deepcopy(background) if background is not None else SimpleNamespace(
        name='notice', boxes=[], crops={}, frame=np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8))
    frame.boxes.append(Box(800, 160, 260, 60, name=title))
    return frame


def complete_sequence():
    return [recorded('home'), recorded('menu'), recorded('menu'), *full_sequence()[1:]]


def restart_sequence(*ending):
    return [recorded('home'), recorded('menu'), recorded('menu'), capture('event'), capture('chapter'), *ending]


class RecoveryFlow(DiscoveryFlow):
    def __init__(self, frames):
        super().__init__(frames)
        self.escape_events = []
        self.back = Mock(side_effect=lambda **kwargs: self.escape_events.append((self.index, kwargs['after_sleep'])))

    @property
    def blank_clicks(self):
        return self.clicks.count((.995, .005))


class TestActivitySupplyRecovery(unittest.TestCase):
    def test_menu_notice_escape_to_home_reopens_menu_and_completes(self):
        rounds = RecoveryFlow.popup_blank_rounds
        popup = notice(recorded('menu'))
        flow = RecoveryFlow([recorded('home'), *([popup] * (rounds + 1)),
                             *restart_sequence(*full_sequence()[3:])])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.blank_clicks, rounds * flow.popup_blank_clicks)
        self.assertEqual([(index, delay) for index, delay in flow.escape_events if delay >= 1],
                         [(rounds + 1, 1.0)])
        self.assertEqual(flow.clicks.count('限时开启'), 2)
        self.assertEqual(flow.clicks.count('确认'), 1)
        self.assertEqual(flow._supply_reentries, 1)

    def test_supply_notice_escape_to_home_reopens_same_activity(self):
        normal = complete_sequence()
        popup = notice(capture('list'))
        flow = RecoveryFlow([*normal[:5], *([popup] * (RecoveryFlow.popup_blank_rounds + 1)),
                             *restart_sequence(*full_sequence()[3:])])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks.count('限时开启'), 2)
        self.assertEqual(flow.clicks.count(OPEN_EVENT_CARD), 2)
        self.assertEqual(flow.clicks.count('确认'), 1)

    def test_escape_to_parent_chapter_resumes_navigation_before_submission(self):
        normal = complete_sequence()
        popup = notice(capture('selected'))
        flow = RecoveryFlow([*normal[:6], *([popup] * (RecoveryFlow.popup_blank_rounds + 1)),
                             capture('chapter'), *full_sequence()[3:]])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks.count('限时开启'), 1)
        self.assertEqual(flow.clicks.count('物资'), 2)
        self.assertEqual(flow.clicks.count('确认'), 1)

    def test_after_reward_escape_reentry_checks_zero_without_second_sweep(self):
        normal = complete_sequence()
        popup = notice(capture('selected'))
        flow = RecoveryFlow([*normal[:11], *([popup] * (RecoveryFlow.popup_blank_rounds + 1)),
                             *restart_sequence(synthetic_zero(), synthetic_zero())])
        self.assertIs(flow.run(), True)
        for target in ('AF-1-5', '自律', (.65, .517), '确认'):
            self.assertEqual(flow.clicks.count(target), 1)
        self.assertEqual(flow.clicks.count('限时开启'), 2)
        flow.info_set.assert_any_call('活动自律', '已使用现有活动票并确认余额0')

    def test_submitted_without_reward_proof_never_repeats_or_claims_success(self):
        normal = complete_sequence()
        flow = RecoveryFlow([*normal[:10], notice(),
                             *restart_sequence(synthetic_zero(), synthetic_zero())])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks.count('确认'), 1)
        self.assertEqual(flow.clicks.count('自律'), 1)

    def test_reentry_nonzero_tickets_after_submission_never_sweeps_again(self):
        normal = complete_sequence()
        flow = RecoveryFlow([*normal[:11], notice(), *restart_sequence(capture('list'))])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks.count('确认'), 1)
        self.assertEqual(flow.clicks.count('自律'), 1)

    def test_preparation_overlay_keeps_target_and_rechecks_twice_without_second_all(self):
        normal = complete_sequence()
        flow = RecoveryFlow([*normal[:9], notice(capture('max')), capture('max'), *normal[9:]])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks.count((.65, .517)), 1)
        self.assertEqual(flow.clicks.count('确认'), 1)
        self.assertNotIn((10, '确认'), flow.events)

    def test_payment_after_popup_recovery_only_cancels_and_never_confirms(self):
        payment = capture('modal')
        payment.boxes.append(Box(750, 520, 280, 50, name='购买活动票券'))
        normal = complete_sequence()
        flow = RecoveryFlow([*normal[:7], notice(), payment])
        self.assertIs(flow.run(), False)
        self.assertIn('取消', flow.clicks)
        self.assertNotIn('确认', flow.clicks)
        self.assertNotIn((.65, .517), flow.clicks)

    def test_generic_close_overlay_resumes_known_supply_page(self):
        popup = notice(title='点击任意位置继续')
        popup.boxes[0].y = round(HEIGHT * .88)
        normal = complete_sequence()
        flow = RecoveryFlow([*normal[:5], popup, *normal[5:]])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.blank_clicks, 0)
        self.assertEqual(flow.clicks.count('点击任意位置继续'), 1)
        self.assertEqual(flow.clicks.count('确认'), 1)

    def test_one_popup_budget_is_shared_by_menu_and_supply_pages(self):
        rounds = RecoveryFlow.popup_blank_rounds
        popup = notice()
        flow = RecoveryFlow([recorded('home'), *([popup] * rounds), recorded('menu'), recorded('menu'),
                             *([popup] * (RecoveryFlow.popup_recovery_limit - rounds + 1))])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow._supply_popup_attempts, flow.popup_recovery_limit)
        self.assertEqual(flow.blank_clicks, rounds * flow.popup_blank_clicks)
        self.assertEqual(len(flow.escape_events), flow.popup_recovery_limit - rounds)
        self.assertNotIn('确认', flow.clicks)

    def test_home_reentry_limit_is_not_reset_by_successful_menu_discovery(self):
        flow = RecoveryFlow([recorded('home'), recorded('menu'), recorded('menu'),
                             notice(), recorded('home'), recorded('menu'), recorded('menu'),
                             notice(), recorded('home'), recorded('menu'), recorded('menu'),
                             notice(), recorded('home')])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow._supply_reentries, 2)
        self.assertEqual(flow.clicks.count('限时开启'), 3)
        self.assertNotIn('确认', flow.clicks)

    def test_stuck_menu_popup_stops_at_shared_helper_limit(self):
        flow = RecoveryFlow([recorded('home'), notice()])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow._supply_popup_attempts, flow.popup_recovery_limit)
        self.assertEqual(flow.blank_clicks, flow.popup_blank_rounds * flow.popup_blank_clicks)
        self.assertEqual([delay for _, delay in flow.escape_events], [1.0, 2.0, 2.0, 2.0])
        self.assertNotIn(OPEN_EVENT_CARD, flow.clicks)

    def test_exit_confirmation_cancels_without_clicking_confirm(self):
        popup = notice(recorded('menu'), '是否退出游戏？')
        popup.boxes += [Box(700, 720, 100, 40, name='取消'), Box(1100, 720, 100, 40, name='确认')]
        flow = RecoveryFlow([recorded('home'), popup, recorded('menu'), recorded('menu'),
                             *full_sequence()[1:]])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.events[1], (1, '取消'))
        self.assertNotIn((1, '确认'), flow.events)
        self.assertEqual(flow.clicks.count('确认'), 1)

    def test_cancellation_during_escape_propagates_without_reopening(self):
        popup = notice()
        flow = RecoveryFlow([recorded('home'), popup])
        flow.back.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            flow.run()
        self.assertEqual(flow.blank_clicks, flow.popup_blank_rounds * flow.popup_blank_clicks)
        self.assertEqual(flow.clicks.count('限时开启'), 1)
        self.assertNotIn(OPEN_EVENT_CARD, flow.clicks)

    def test_deadline_after_popup_close_stops_before_reentry(self):
        flow = RecoveryFlow([recorded('home'), notice(), *restart_sequence(*full_sequence()[3:])])
        now = [0]
        original = flow.dismiss_popup_step

        def close(*args, **kwargs):
            result = original(*args, **kwargs)
            now[0] = 151
            return result

        flow.dismiss_popup_step = close
        with patch('src.tasks.ActivitySupplyMixin.time.monotonic', side_effect=lambda: now[0]):
            self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks.count('限时开启'), 1)
        self.assertNotIn(OPEN_EVENT_CARD, flow.clicks)


if __name__ == '__main__':
    unittest.main()
