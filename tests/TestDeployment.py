import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
from ok import Box

from src.config import config
from src.tasks.DeploymentTask import Deployment, DeploymentTask, occupied_slots, replacements


def state(count=2, action="撤回人形", name="甲", preset=True, level="Lv.48"):
    return Deployment(count, 2, Box(1, 1, 2, 2, name="作战开始"), Box(2, 2, 2, 2, name=action), name, preset, level)


class DeploymentTest(unittest.TestCase):
    def setUp(self):
        self.assertIn(["src.tasks.DeploymentTask", "DeploymentTask"], config["onetime_tasks"])
        self.task = DeploymentTask(
            executor=SimpleNamespace(scene=None, debug=False, method=SimpleNamespace(height=720)), app=None
        )
        self.task.wait_until = lambda condition, **options: condition()
        self.task.click = Mock()
        self.task.log_info = Mock()
        self.task.slots = Mock(return_value=[(100, 250), (450, 400)])
        self.task.visible_candidates = Mock(side_effect=[[(900, 150)], [(800, 200)]])

    def test_pairs(self):
        self.assertEqual(replacements(" A=A，乙=丙 "), {"A": "A", "乙": "丙"})
        for invalid in ("=", "A", "A=B,C=B", "A=B,A=C", "a=b=c", "A="):
            with self.assertRaises(ValueError):
                replacements(invalid)

    def test_badges_move_with_resolution_and_map(self):
        for k in (1, 2):
            frame = np.zeros((720 * k, 1280 * k, 3), dtype=np.uint8)
            for x, y in [(245, 270), (510, 350), (1100, 410)]:
                cv2.rectangle(frame, (x * k, y * k), ((x + 17) * k, (y + 17) * k), (230, 230, 230), k)
                cv2.line(frame, ((x + 8) * k, (y + 5) * k), ((x + 8) * k, (y + 12) * k), (240, 240, 240), k + 1)
            self.assertEqual(len(occupied_slots(frame)), 2)

    def test_relocates_cards_and_checks_count_after_each_click(self):
        self.task.read_deployment = Mock(
            side_effect=[
                state(),
                state(),
                state(name="乙"),
                state(action="编入队伍", preset=False),
                state(),
                state(1),
                state(1, "部署人形", preset=False),
                state(preset=False),
                state(preset=False),
            ]
        )
        self.task.prepare_team({"甲": "甲"})
        clicks = [c.args for c in self.task.click.call_args_list]
        self.assertEqual([c[0].name for c in clicks if len(c) == 1], ["撤回人形", "部署人形"])
        self.assertIn((900, 150), clicks)
        self.assertIn((800, 200), clicks)

    def test_no_removal_if_not_preset_or_wrong_target_or_empty_plan(self):
        for plan, first in [({"甲": "丙"}, state(preset=False)), ({"甲": "丙"}, state()), ({}, state())]:
            self.task.visible_candidates = Mock(return_value=[])
            self.task.read_deployment = Mock(side_effect=[state(), first, state(name="乙"), state()])
            if plan:
                with self.assertRaises(RuntimeError):
                    self.task.prepare_team(plan)
            else:
                self.task.prepare_team(plan)
            self.assertTrue(all(len(c.args) == 2 for c in self.task.click.call_args_list))

    def test_stale_count_stops_after_one_withdrawal(self):
        self.task.read_deployment = Mock(
            side_effect=[state(), state(), state(name="乙"), state(action="编入队伍", preset=False), state(), state()]
        )
        with self.assertRaises(RuntimeError):
            self.task.prepare_team({"甲": "甲"})
        self.assertEqual(self.task.click.call_args.args[0].name, "撤回人形")

    def test_missing_deployment_and_incomplete_team_do_nothing(self):
        for page in (None, state(1)):
            self.task.read_deployment = Mock(return_value=page)
            with self.assertRaises(RuntimeError):
                self.task.prepare_team({"甲": "甲"})
        self.task.click.assert_not_called()
