"""The pass tile itself was missing on both 2026-12-14 home pages."""

import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np
from TestPassRewards import Frames, claimed, home, label, ready

from src.tasks.daily.PassRewardTask import PassRewardTask


def toolbar(active=False):
    # Keep just the shortcuts, at 1918x1053. The positive control is from the
    # 3840x2137 background-02 capture, downsampled before taking this crop.
    name = 'home_active_20260927' if active else 'home_empty_20261214'
    image = cv2.imread(str(Path(__file__).parent / 'fixtures/pass_rewards' / (name + '.png')))
    frame = np.zeros((1053, 1918, 3), np.uint8)
    frame[906:1032, 997:1573] = image
    return frame


def bottom():
    return [label('编队', .619, .942), label('活动', .674, .942),
            label('委托', .729, .942), label('班组', .783, .941)]


def empty_home():
    return [label('战役推进', .894, .126), label('限时开启', .921, .247), *bottom()]


class TestPassHomeEntry(unittest.TestCase):
    def test_empty_slot_skips_both_phases_without_clicks(self):
        flow = Frames([empty_home()], [toolbar()])
        flow.task.collect_pass_level_rewards = Mock()
        with patch('src.tasks.PassRewardMixin.enlarged_region', return_value=bottom()) as reread:
            self.assertEqual(PassRewardTask.execute_module(flow.task), 'skipped')
        self.assertEqual(reread.call_count, 5)
        self.assertEqual(flow.task.next_frame.call_count, 6)  # one choice probe, five fresh home frames
        self.assertEqual(flow.clicked, [])
        flow.task.collect_pass_level_rewards.assert_not_called()
        flow.task.log_error.assert_not_called()
        self.assertEqual(flow.task.info_set.call_args.args[0], '巡录领奖')
        self.assertIn('未显示巡录入口', flow.task.info_set.call_args.args[1])

    def test_missing_ocr_does_not_hide_visible_icon_or_skip_unknown_frames(self):
        for frame, boxes, local in (
                (toolbar(True), empty_home(), bottom()),
                (toolbar(), bottom(), bottom()),
                (None, empty_home(), bottom()),
                (toolbar(), empty_home(), []),
                (toolbar(), empty_home(), [*bottom(), label('未知', .562, .94)]),
                (toolbar(), empty_home(), [*bottom(), label('巡录', .562, .94), label('支付50元')]),
                (np.zeros((1053, 1918, 3), np.uint8), empty_home(), bottom())):
            with self.subTest(labels=[item.name for item in local]):
                flow = Frames([boxes], [frame])
                with patch('src.tasks.PassRewardMixin.enlarged_region', return_value=local):
                    self.assertIs(flow.run(), False)
                self.assertEqual(flow.clicked, [])

    def test_delayed_entry_and_interruption_reset_empty_streak(self):
        flow = Frames([empty_home()] * 4 + [[]] + [empty_home()] * 4 + [home(), claimed()], [toolbar()])
        flow.task.pass_reward_max_frames = 20
        with patch('src.tasks.PassRewardMixin.enlarged_region', return_value=bottom()):
            self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['巡录', '每日行动'])

    def test_local_ocr_recovers_real_target_without_clicking_by_offset(self):
        flow = Frames([empty_home(), claimed()], [toolbar(True)])
        target = label('巡录', .558, .941)
        with patch('src.tasks.PassRewardMixin.enlarged_region', return_value=[target, *bottom()]):
            self.assertIs(flow.run(), True)
        self.assertIs(flow.task.click.call_args_list[0].args[0], target)
        self.assertEqual(flow.clicked, ['巡录', '每日行动'])

    def test_no_skip_after_entering_pass_or_submitting_a_claim(self):
        for first in ([home()], [ready()] * 3):
            flow = Frames([*first, empty_home()], [toolbar()])
            with patch('src.tasks.PassRewardMixin.enlarged_region', return_value=bottom()):
                self.assertIs(flow.run(), False)

    def test_orders_objective_is_not_a_purchase_dialog_or_a_pass(self):
        flow = Frames([[label('每日订单', .594, .052), label('周期订单', .705, .053),
                        label('每日指标：情报购买', .357, .664), label('前往', .914, .678)]])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicked, [])
        self.assertIn('委托订单', flow.task.log_error.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
