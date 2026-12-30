import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
from ok import Box

from src.config import config
from src.tasks.TeaTask import Doll, TeaTask, cake_tasks, doll_details, level_rewards


def label(name, x, y):
    return Box(x - 10, y - 10, 20, 20, name=name)


class TeaTest(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((720, 1280, 3), np.uint8)
        self.headings = [label("获取蛋糕", 650, 91), label("进度将于任务刷新后重置", 800, 130)]
        self.batch = label("一键领取", 1095, 615)

    def progress(self, done, received):
        return [
            *self.headings,
            label("任务甲", 510, 187),
            label(f"蛋糕领取情况：{received}", 1150, 187),
            label(f"已完成{done}", 490, 250),
            self.batch,
        ]

    def test_claims_only_uncollected_progress(self):
        for done, got in [("3/5", "15/25"), ("1/1", "5/5"), ("0/6", "0/42")]:
            self.assertIsNone(cake_tasks(self.progress(done, got), self.frame).button)
        for done, got in [("3/5", "5/25"), ("1/1", "0/5"), ("2/6", "7/42")]:
            self.assertIs(cake_tasks(self.progress(done, got), self.frame).button, self.batch)

    def test_no_claim_without_bound_counters_or_button(self):
        for boxes in (
            self.progress("1/1", "0/1")[:-1],
            self.progress("2/1", "0/1"),
            self.progress("1/2", "1/0"),
            self.progress("1/2", "0/4")[2:],
            self.progress("1/2", "--/--"),
        ):
            self.assertIsNone(cake_tasks(boxes, self.frame))

    def test_level_menu_requires_current_doll_completed_level_and_button(self):
        doll = Doll("甲", 4, "100/200", None)
        header = [label("甲", 906, 100), label("美味等级满级奖励", 620, 159)]
        button = label("领取", 904, 221)
        for n in (2, 4, 5):
            row = [*header, label(f"美味等级Lv.{n}", 376, 221), button]
            self.assertEqual(bool(level_rewards(row, self.frame, doll).button), n < 4)
            self.assertIsNone(level_rewards([*row, label("未完成", 917, 221)], self.frame, doll).button)
            self.assertIsNone(level_rewards(row[1:], self.frame, doll))
        doll.progress = "满级"
        self.assertIs(
            level_rewards([*header, label("美味等级Lv.4", 376, 221), button], self.frame, doll).button, button
        )

    def test_max_is_not_inferred_from_level_or_rank(self):
        boxes = [
            label("甲", 906, 100),
            label("美味等级", 932, 305),
            label("查看完整排行", 1142, 104),
            label("Lv.8", 902, 341),
        ]
        cv2.circle(self.frame, (1176, 305), 18, (35, 191, 250), -1)
        self.assertIsNone(doll_details(boxes, self.frame))
        maxed = doll_details([*boxes, label("Max", 1183, 341), label("当前人形已满级", 1098, 675)], self.frame)
        self.assertEqual(maxed.progress, "满级")
        current = doll_details([*boxes, label("0/520", 1183, 341), label("为她助力", 1098, 675)], self.frame)
        self.assertEqual(current.progress, "0/520")

    def test_no_gift_or_draw_input_for_maxed_target(self):
        self.assertIn(["src.tasks.TeaTask", "TeaTask"], config["onetime_tasks"])
        task = TeaTask(executor=SimpleNamespace(scene=None, debug=False), app=None)
        task.config = {"定位助力人形": "甲"}
        task.overview = Mock(return_value="汇总")
        task.wait_until = lambda fn, **kwargs: fn()
        task.click = Mock()
        task.collect = Mock()
        task.return_to_cards = Mock()
        task.cards = Mock(return_value=["卡片"])
        task.detail = Mock(return_value=Doll("甲", 5, "满级", "等级礼盒"))
        task.log_info = Mock()
        task.back = Mock()
        task.returned_to_doll = Mock(return_value=True)
        task.balance = Mock()
        with self.assertRaises(RuntimeError):
            task.run()
        self.assertEqual([c.args[0] for c in task.click.call_args_list], ["汇总", "等级礼盒"])
