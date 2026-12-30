import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
from ok import Box

from src.config import config
from src.tasks.EventRewardTask import EventRewardTask, Rewards, echo, stage_rewards, summon


def label(name, x, y):
    return Box(x - 18, y - 10, 36, 20, name=name)


class RewardTest(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((720, 1280, 3), np.uint8)
        self.task = EventRewardTask(executor=SimpleNamespace(scene=None, debug=False), app=None)
        self.task.click = Mock()
        self.task.wait_until = lambda fn, **kwargs: fn()
        self.task.log_info = Mock()
        self.task.info_set = Mock()
        self.task.text_frame = Mock(return_value=([], self.frame))

    def test_registered(self):
        self.assertIn(["src.tasks.EventRewardTask", "EventRewardTask"], config["onetime_tasks"])

    def test_blocked_dialog_with_multiple_markers(self):
        self.task.text_frame.return_value = ([label("购买", 500, 460), label("取消", 630, 450)], self.frame)
        recognize = Mock()
        with self.assertRaises(RuntimeError):
            self.task.collect(recognize)
        recognize.assert_not_called()
        self.task.click.assert_not_called()

    def test_echo_requires_row_and_body_title(self):
        boxes = [label("回响计划", 485, 470), label("13", 767, 216), label("14", 767, 292)]
        for state in ("已领取", "未达成", "明日可领", "明日可领取", "不可领取", "前往"):
            result = echo([*boxes, label(state, 1060, 216), label("领取", 1060, 383)], self.frame)
            self.assertFalse(result and result.button)
        self.assertEqual(echo([*boxes, label("领取", 1060, 292)], self.frame).key, "14")
        self.assertIsNone(echo([*boxes[1:], label("回响计划", 130, 263), label("领取", 1060, 216)], self.frame))

    def summon_rows(self, value="4/4", score=870):
        return [
            label("前线召集令", 90, 91),
            label("POINTS", 60, 607),
            label(str(score), 60, 649),
            label("700", 300, 697),
            label("1100", 600, 697),
            label(value, 82, 150),
            label("其它任务", 201, 130),
        ]

    def test_complete_progress_must_match_clickable_row(self):
        claim = label("领取", 777, 151)
        self.assertIs(summon([*self.summon_rows(), claim], self.frame).button, claim)
        self.assertIsNone(summon([*self.summon_rows("3/4"), claim], self.frame).button)
        self.assertIsNone(summon([*self.summon_rows(), label("领取", 777, 250)], self.frame).button)
        self.assertIsNone(summon([*self.summon_rows(), label("奖励预览", 514, 240)], self.frame))
        cv2.circle(self.frame, (778, 150), 10, (80, 204, 80), -1)
        self.assertIsNone(summon([*self.summon_rows(), label("一键领取", 1060, 637)], self.frame).button)

    def test_threshold_is_dynamic_and_checkmark_overrides_red_dot(self):
        cv2.circle(self.frame, (622, 615), 6, (6, 86, 250), -1)
        result = summon(self.summon_rows(), self.frame)
        self.assertIn("230", result.status)
        self.assertIsNone(result.button)
        self.assertEqual(summon(self.summon_rows(score=1100), self.frame).key, "积分/1100")
        cv2.circle(self.frame, (600, 635), 7, (60, 210, 75), -1)
        self.assertIsNone(summon(self.summon_rows(score=1100), self.frame).button)

    def test_stage_stars_and_background_not_enough(self):
        panel = [label("关卡奖励", 640, 139), label("2星通关模拟习练IV", 500, 310), label("一键领取", 875, 520)]
        self.assertIsNone(stage_rewards(panel, self.frame))
        self.assertIs(stage_rewards([*panel, label("可领取", 980, 310)], self.frame).button, panel[-1])
        cv2.circle(self.frame, (981, 310), 10, (70, 210, 70), -1)
        self.assertIsNone(stage_rewards(panel, self.frame).button)

    def test_unchanged_result_or_missing_popup_does_not_repeat(self):
        button = label("领取", 776, 160)
        state = Rewards("已完成", button, "任务A")
        for popup in ([], [label("确认", 666, 560)], [label("点击空白处关闭", 611, 552)]):
            self.task.text_frame.side_effect = [([], self.frame), (popup, self.frame), ([], self.frame)]
            self.task.click.reset_mock()
            with self.assertRaises(RuntimeError):
                self.task.collect(lambda *_: state)
            self.assertEqual(sum(c.args[0] is button for c in self.task.click.call_args_list), 1)

    def test_rechecks_after_each_popup_and_scrolls_to_stop(self):
        button = label("领取", 776, 162)
        popup = label("点击空白处关闭", 550, 521)
        self.task.text_frame.side_effect = [([], self.frame), ([popup], self.frame), ([], self.frame), ([], self.frame)]
        done = Rewards("已领取", rows=("A",))
        self.task.scroll_relative = Mock()
        self.task.sleep = Mock()
        self.task.collect(Mock(side_effect=[Rewards("可领取", button, "A"), done, done]), (0.35, 0.45))
        self.assertEqual([c.args[0] for c in self.task.click.call_args_list], [button, popup])
        self.task.scroll_relative.assert_called_once()
