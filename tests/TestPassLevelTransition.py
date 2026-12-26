"""Replay the 2026-10-01 level-up overlay and lost tab click, without game I/O."""

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ok import Box
from ok.task.exceptions import FinishedException, TaskDisabledException

from src.tasks.PopupRecoveryMixin import PopupRecoveryMixin
from TestPassRewards import Frames, header, home, label, level_page, ready


FIXTURES = Path(__file__).parent / 'fixtures/pass_rewards'


def observed(name):
    """Actual full-screen ONNX results, retaining original pixel coordinates."""
    record = json.loads((FIXTURES / (name + '.ocr.json')).read_text(encoding='utf-8'))
    return [Box(row['x'], row['y'], row['width'], row['height'], name=row['name'])
            for row in record['records']]


def upgrade():
    return observed('daily_level_up')


def clean_daily():
    return observed('daily_after_level_up')


class TestPassLevelTransition(unittest.TestCase):
    def test_recorded_upgrade_masks_an_otherwise_completed_daily_page(self):
        flow = Frames([upgrade()])
        self.assertTrue(flow.task._pass_is_level_up(upgrade()))
        self.assertFalse(flow.task._pass_is_level_up(clean_daily()))
        for boxes in (upgrade(), clean_daily()):
            self.assertTrue(flow.task._pass_has_header(boxes))
            self.assertEqual(len(flow.task._pass_find(boxes, '每日行动')), 1)
            self.assertEqual(flow.task._pass_find(boxes, '一键领取'), [])

    def test_normal_titles_and_levels_do_not_look_like_an_upgrade(self):
        flow = Frames([[]])
        for boxes in (header(), clean_daily(), level_page('level_empty'),
                      header() + [label('等级提升', .5, .12)],
                      [label('等级提升', .5, .49)]):
            with self.subTest(text=[box.name for box in boxes]):
                self.assertFalse(flow.task._pass_is_level_up(boxes))
        central = [box for box in upgrade()
                   if box.name in ('等级提升', '远航巡录') and box.y > 300]
        self.assertTrue(flow.task._pass_is_level_up(central))

    def test_daily_claim_waits_for_upgrade_before_handing_off_to_voyage(self):
        flow = Frames([ready()] * 3 + [upgrade()] * 4 + [clean_daily()] * 5)

        def voyage(**kwargs):
            self.assertEqual(flow.index, 11)
            return True

        flow.task.collect_pass_level_rewards = Mock(side_effect=voyage)
        self.assertTrue(flow.task.collect_pass_rewards())
        self.assertEqual(flow.clicked, ['每日行动', '一键领取'])
        flow.task.back.assert_not_called()
        flow.task.ensure_main.assert_not_called()
        flow.task.collect_pass_level_rewards.assert_called_once()

    def test_upgrade_resets_the_daily_empty_page_observations(self):
        flow = Frames([ready()] * 3 + [clean_daily()] + [upgrade()] * 2 + [clean_daily()] * 5)
        self.assertTrue(flow.task.collect_pass_daily_rewards(return_home=False))
        self.assertEqual(flow.index, 10)
        self.assertEqual(flow.clicked, ['每日行动', '一键领取'])

    def test_voyage_start_waits_for_existing_upgrade_then_clicks_clean_tab(self):
        flow = Frames([upgrade()] * 3 + [clean_daily()] + [level_page('level_empty')] * 3)
        click_frames = []
        flow.task.click.side_effect = lambda *args, **kwargs: click_frames.append(flow.index)
        self.assertTrue(flow.task.collect_pass_level_rewards())
        self.assertEqual(flow.clicked, ['远航巡录'])
        self.assertEqual(click_frames, [3])
        flow.task.back.assert_not_called()
        flow.task.ensure_main.assert_called_once()

    def test_upgrade_does_not_expose_a_background_empty_voyage_page(self):
        overlay = [box for box in upgrade()
                   if box.name in ('等级提升', '远航巡录') and box.y > 300]
        clean = level_page('level_empty')
        flow = Frames([clean] * 2 + [clean + overlay] * 3 + [clean] * 3)
        self.assertTrue(flow.task.collect_pass_level_rewards())
        self.assertEqual(flow.index, 7)
        self.assertEqual(flow.clicked, [])

    def test_lost_first_voyage_tab_click_retries_until_page_actually_changes(self):
        flow = Frames([clean_daily()])

        def screen():
            if flow.clicked.count('远航巡录') < 2:
                return clean_daily()
            return level_page('level_empty')

        flow.task.ocr.side_effect = screen
        self.assertTrue(flow.task.collect_pass_level_rewards())
        self.assertEqual(flow.clicked, ['远航巡录', '远航巡录'])
        self.assertEqual([call.kwargs['after_sleep'] for call in flow.task.click.call_args_list],
                         [.4, 1.5])
        flow.task.ensure_main.assert_called_once()

    def test_four_lost_tab_clicks_report_the_specific_transition_failure(self):
        flow = Frames([clean_daily()])
        self.assertFalse(flow.task.collect_pass_level_rewards())
        self.assertEqual(flow.clicked, ['远航巡录'] * 4)
        self.assertIn('页签点击4次仍未进入', flow.task.log_error.call_args.args[0])
        self.assertLess(flow.task.next_frame.call_count, flow.task.pass_reward_max_frames)
        flow.task.ensure_main.assert_not_called()

    def test_permanent_upgrade_is_bounded_without_input_or_false_success(self):
        for mode in ('daily', 'voyage'):
            with self.subTest(mode=mode):
                flow = Frames([upgrade()])
                operation = (flow.task.collect_pass_daily_rewards if mode == 'daily'
                             else flow.task.collect_pass_level_rewards)
                self.assertFalse(operation())
                self.assertEqual(flow.task.next_frame.call_count, flow.task.pass_reward_max_frames)
                self.assertEqual(flow.clicked, [])
                flow.task.back.assert_not_called()
                flow.task.ensure_main.assert_not_called()

    def test_notice_reentry_retries_lost_entry_and_tab_without_reclaiming(self):
        notice = [label('系统公告', .5, .2)]
        notices = [notice] * (PopupRecoveryMixin.popup_blank_rounds + 1)
        for mode in ('daily', 'voyage'):
            with self.subTest(mode=mode):
                before = [ready()] * 3 if mode == 'daily' else [level_page('level_ready')] * 2
                terminal = [clean_daily()] * 2 if mode == 'daily' else [level_page('level_empty')] * 3
                flow = Frames(before + notices + [home()] * 2 + [header()] * 2 + terminal)
                flow.task.pass_reward_max_frames = 20
                operation = (flow.task.collect_pass_daily_rewards if mode == 'daily'
                             else flow.task.collect_pass_level_rewards)
                self.assertTrue(operation())
                business_clicks = [name for name in flow.clicked if isinstance(name, str)]
                tab = '沿途行动' if mode == 'daily' else '远航巡录'
                expected = (['每日行动'] if mode == 'daily' else [])
                expected += ['一键领取', '巡录', '巡录', tab, tab]
                self.assertEqual(business_clicks, expected)
                self.assertEqual(flow.clicked.count('一键领取'), 1)

    def test_notice_reentry_stops_after_four_unresponsive_entry_clicks(self):
        notice = [label('系统公告', .5, .2)]
        notices = [notice] * (PopupRecoveryMixin.popup_blank_rounds + 1)
        flow = Frames(notices + [home()] * 5)
        self.assertFalse(flow.task.collect_pass_level_rewards())
        self.assertEqual([name for name in flow.clicked if isinstance(name, str)], ['巡录'] * 4)
        self.assertIn('恢复入口点击4次仍未进入', flow.task.log_error.call_args.args[0])
        self.assertNotIn('一键领取', flow.clicked)
        flow.task.ensure_main.assert_not_called()

    def test_upgrade_animation_cannot_extend_the_existing_deadline(self):
        for mode in ('daily', 'voyage'):
            with self.subTest(mode=mode):
                flow = Frames([upgrade()])
                flow.task.pass_reward_timeout = 1.2
                clock = SimpleNamespace(now=0)
                flow.task.sleep.side_effect = lambda seconds: setattr(clock, 'now', clock.now + seconds)
                operation = (flow.task.collect_pass_daily_rewards if mode == 'daily'
                             else flow.task.collect_pass_level_rewards)
                with patch('src.tasks.PassRewardMixin.time.monotonic', side_effect=lambda: clock.now):
                    self.assertFalse(operation())
                self.assertEqual(flow.task.next_frame.call_count, 3)
                self.assertEqual(flow.clicked, [])

    def test_deadline_during_preclick_cancels_tab_and_notice_reentry_input(self):
        for recovering in (False, True):
            with self.subTest(recovering=recovering):
                flow = Frames([home() if recovering else clean_daily()])
                clock = SimpleNamespace(now=0)
                flow.task.sleep.side_effect = lambda seconds: setattr(clock, 'now', 46)
                budget = {'attempts': 0}
                if recovering:
                    budget['route'] = {'steps': {}, 'counted': False}
                with patch('src.tasks.PassRewardMixin.time.monotonic', side_effect=lambda: clock.now):
                    self.assertFalse(flow.task.collect_pass_level_rewards(_notice_budget=budget))
                self.assertEqual(flow.clicked, [])
                flow.task.ensure_main.assert_not_called()

    def test_cancellation_during_upgrade_wait_propagates_without_failure_status(self):
        for mode in ('daily', 'voyage'):
            for exception_type in (TaskDisabledException, FinishedException):
                with self.subTest(mode=mode, error=exception_type.__name__):
                    flow = Frames([upgrade()])
                    cancellation = exception_type()
                    flow.task.sleep.side_effect = cancellation
                    operation = (flow.task.collect_pass_daily_rewards if mode == 'daily'
                                 else flow.task.collect_pass_level_rewards)
                    with self.assertRaises(exception_type) as caught:
                        operation()
                    self.assertIs(caught.exception, cancellation)
                    self.assertEqual(flow.clicked, [])
                    flow.task.log_error.assert_not_called()
                    flow.task.screenshot.assert_not_called()


if __name__ == '__main__':
    unittest.main()
