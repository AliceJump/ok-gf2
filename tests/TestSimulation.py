import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
from ok import Box

from src.config import config
from src.tasks.SimulationTask import SimulationTask, manual_button, stage_row


class SimulationTest(unittest.TestCase):
    def setUp(self):
        self.assertIn(["src.tasks.SimulationTask", "SimulationTask"], config["onetime_tasks"])
        self.task = SimulationTask(executor=SimpleNamespace(scene=None, debug=False), app=None)
        self.task.click = Mock()
        self.task.stage_page = Mock(return_value=(object(), True, None))
        self.task.log_info = Mock()
        self.task.wait_until = lambda fn, **kwargs: next((v for _ in range(5) if (v := fn())), None)

    def test_roman_numerals_and_missing_suffix(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        rows = [Box(60, 200, 90, 20, name="模拟习练" + suffix) for suffix in ("Ⅲ", "IV", "V")]
        for i, stage in enumerate(("III", "IV", "V")):
            self.assertIs(stage_row(rows, stage, frame), rows[i])
        self.assertIsNone(stage_row(rows[:2], "V", frame))
        self.assertIsNone(stage_row(rows * 2, "IV", frame))
        rows[0].name = "模拟习练"
        for x in [135, 140, 145]:
            frame[204:217, x : x + 3] = 225
        self.assertIs(stage_row(rows, "III", frame), rows[0])
        frame[:, 145:148] = 0
        self.assertIsNone(stage_row(rows, "III", frame))

    def test_colored_or_missing_button_never_toggles(self):
        for color in [(220, 220, 220), (0, 170, 255)]:
            frame = np.zeros((720, 1280, 3), np.uint8)
            self.assertIsNone(manual_button(frame))
            for points in (
                [(1080, 43), (1080, 38), (1100, 38), (1098, 36)],
                [(1100, 44), (1100, 49), (1080, 49), (1082, 51)],
            ):
                cv2.polylines(frame, [np.array(points)], False, color, 2)
            self.assertEqual(manual_button(frame) is not None, color[0] > 0)

    def test_opening_kill_or_one_auto_click_and_two_result_pages(self):
        for steps in [["继续", "确认"], ["自动", "自动", "继续", "继续", "确认"]]:
            self.task.click.reset_mock()
            self.task.battle_page = Mock(side_effect=[None, *[(s, s) for s in steps]])
            self.task.finish_battle("V")
            self.assertEqual([c.args[0] for c in self.task.click.call_args_list], list(dict.fromkeys(steps)))

    def test_unknown_page_does_not_click(self):
        self.task.battle_page = Mock(return_value=None)
        with self.assertRaises(RuntimeError):
            self.task.finish_battle("III")
        self.task.click.assert_not_called()

    def test_must_return_to_target_list(self):
        self.task.battle_page = Mock(return_value=("确认", "确认"))
        self.task.stage_page.return_value = None
        with self.assertRaises(RuntimeError):
            self.task.finish_battle("IV")

    def test_never_challenges_unselected_row(self):
        self.task.stage_page.return_value = (Box(60, 200, 90, 20), False, object())
        self.task.executor.method = SimpleNamespace(width=1280)
        with self.assertRaises(RuntimeError):
            self.task.choose_stage("IV")
        self.task.click.assert_called_once()
