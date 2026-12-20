"""Actual missing-prefix OCR and delayed daily-button regressions, without game I/O."""

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ok import Box
from ok.task.exceptions import TaskDisabledException

from TestPassRewards import Frames, claimed, header, label, level_page, popup, ready


def recorded(section='records'):
    path = Path(__file__).parent / 'fixtures/pass_rewards/daily_missed_prefix_20261002.ocr.json'
    evidence = json.loads(path.read_text(encoding='utf-8'))
    scale_x, scale_y = 1918 / evidence['width'], 1053 / evidence['height']
    return [Box(row['x'] * scale_x, row['y'] * scale_y,
                row['width'] * scale_x, row['height'] * scale_y,
                name=row['name'], confidence=row['confidence']) for row in evidence[section]]


class TestPassClaimRecognition(unittest.TestCase):
    def test_real_skipped_frame_claims_the_missing_prefix_button(self):
        before = recorded()
        self.assertNotIn('一键领取', [box.name for box in before])
        self.assertIn('键领取', [box.name for box in before])
        flow = Frames([before] * 3 + [popup()] + [claimed()] * 5)
        flow.task.collect_pass_level_rewards = Mock(return_value=True)
        self.assertTrue(flow.task.collect_pass_rewards())
        self.assertEqual(flow.clicked, ['每日行动', '键领取', '点击空白处关闭'])
        self.assertNotIn('pass_daily_skipped', [call.args[0] for call in flow.task.screenshot.call_args_list])
        flow.task.collect_pass_level_rewards.assert_called_once()

    def test_split_first_character_does_not_create_two_actions(self):
        before = [box for box in recorded() if box.name != '键领取'] + recorded('crop_records')
        flow = Frames([before] * 3 + [claimed()] * 5)
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicked, ['每日行动', '键领取'])

    def test_voyage_also_recognizes_the_same_bottom_button_prefix_omission(self):
        before = level_page('level_ready')
        next(box for box in before if box.name == '一键领取').name = '键领取'
        flow = Frames([before] * 2 + [popup()] + [level_page('level_empty')] * 3)
        self.assertTrue(flow.task.collect_pass_level_rewards())
        self.assertEqual(flow.clicked, ['键领取', '点击空白处关闭'])

    def test_four_initial_missing_frames_do_not_skip_a_delayed_button(self):
        flow = Frames([claimed()] * 5 + [ready()] * 2 + [popup()] + [claimed()] * 5)
        flow.task.pass_reward_max_frames = 20
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicked, ['每日行动', '一键领取', '点击空白处关闭'])
        self.assertNotIn('pass_daily_skipped', [call.args[0] for call in flow.task.screenshot.call_args_list])

    def test_empty_page_requires_five_fresh_reads_over_two_seconds(self):
        flow = Frames([claimed()])
        clock = SimpleNamespace(now=0)
        flow.task.sleep.side_effect = lambda seconds: setattr(clock, 'now', clock.now + seconds)
        with patch('src.tasks.PassRewardMixin.time.monotonic', side_effect=lambda: clock.now):
            self.assertTrue(flow.run())
        self.assertEqual(flow.task.next_frame.call_count, 6)  # tab, then five observations
        self.assertGreaterEqual(clock.now, 2)
        self.assertEqual(flow.clicked, ['每日行动'])

    def test_missing_daily_page_or_unknown_frame_resets_empty_observations(self):
        for interruption in (header(), []):
            with self.subTest(words=[box.name for box in interruption]):
                flow = Frames([claimed()] * 5 + [interruption] + [ready()] * 2 + [claimed()] * 5)
                flow.task.pass_reward_max_frames = 20
                self.assertTrue(flow.run())
                self.assertEqual(flow.clicked.count('一键领取'), 1)

    def test_same_frame_crop_recovers_a_completely_missing_bottom_label(self):
        flow = Frames([claimed()])
        local = recorded('crop_records')
        with patch('src.tasks.PassRewardMixin.enlarged_region', return_value=local) as reread:
            controls = flow.task._pass_claim_buttons(claimed(), reread=True)
        self.assertEqual([box.name for box in controls], ['键领取'])
        reread.assert_called_once_with(flow.task, (.76, .87, .98, .99))

    def test_visible_control_and_blocked_page_do_not_request_crop_ocr(self):
        for boxes in (recorded(), ready() + [label('确认')]):
            flow = Frames([boxes])
            with patch('src.tasks.PassRewardMixin.enlarged_region') as reread:
                self.assertFalse(flow.run())
            reread.assert_not_called()

    def test_local_reward_or_confirmation_blocks_background_claim_and_empty_success(self):
        for text in ('确认', '点击空白处关闭', '获得奖励', '支付50元'):
            with self.subTest(text=text):
                flow = Frames([claimed()])
                with patch('src.tasks.PassRewardMixin.enlarged_region',
                           return_value=[label(text, .86, .93), label('键领取', .87, .94)]):
                    self.assertFalse(flow.run())
                self.assertEqual(flow.clicked, ['每日行动'])
                flow.task.ensure_main.assert_not_called()

    def test_partial_name_outside_bottom_region_is_not_a_claim(self):
        for text, position in (('一', (.87, .94)), ('领取', (.87, .94)),
                               ('键领取', (.88, .6)), ('键领取', (.5, .94))):
            with self.subTest(text=text, position=position):
                flow = Frames([claimed() + [label(text, *position)]])
                self.assertTrue(flow.run())
                self.assertEqual(flow.clicked, ['每日行动'])

    def test_two_distinct_bottom_controls_are_ambiguous(self):
        flow = Frames([recorded() + [label('一键领取', .94, .94)]])
        self.assertFalse(flow.run())
        self.assertEqual(flow.clicked, ['每日行动'])

    def test_local_read_cancellation_propagates_without_reporting_success(self):
        flow = Frames([claimed()])
        with patch('src.tasks.PassRewardMixin.enlarged_region', side_effect=TaskDisabledException):
            with self.assertRaises(TaskDisabledException):
                flow.run()
        flow.task.ensure_main.assert_not_called()
        flow.task.log_error.assert_not_called()

    def test_fifth_empty_crop_crossing_deadline_cannot_skip_to_voyage(self):
        flow = Frames([claimed()])
        flow.task.collect_pass_level_rewards = Mock(return_value=True)
        clock = SimpleNamespace(now=0, reads=0)

        def reread(*args):
            clock.reads += 1
            if clock.reads == 5:
                clock.now = 46
            return []

        with patch('src.tasks.PassRewardMixin.enlarged_region', side_effect=reread), \
                patch('src.tasks.PassRewardMixin.time.monotonic', side_effect=lambda: clock.now):
            self.assertFalse(flow.task.collect_pass_rewards())
        self.assertEqual(clock.reads, 5)
        self.assertEqual(flow.clicked, ['每日行动'])
        flow.task.collect_pass_level_rewards.assert_not_called()
        flow.task.ensure_main.assert_not_called()
        self.assertEqual([call.args[0] for call in flow.task.screenshot.call_args_list],
                         ['pass_daily_rewards_failed'])


if __name__ == '__main__':
    unittest.main()
