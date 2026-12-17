"""离线验证地图追踪、拖动输入与结束条件，不连接游戏窗口。"""

import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock, patch

import win32con
from ok import Box
from ok.device.interaction_methods.genshin import GenshinInteraction

from src.tasks.ClearMapTask import ClearMapTask
from src.tasks.map_cards import Card, State, same_view
from src.tasks.map_progress import MapProgress, VisitResult


def stage(x=500, name="1-1", state=State.OPEN):
    return Card(name, state, x, 300, 100, 30)


class TestMapProgress(unittest.TestCase):
    def test_same_view_requires_distinct_matches(self):
        self.assertFalse(same_view([stage(500), stage(506)], [stage(503), stage(900)], 8))
        self.assertFalse(same_view([stage(503), stage(900)], [stage(500), stage(506)], 8))
        self.assertTrue(same_view([stage(500), stage(514)], [stage(507), stage(493)], 8))

    def test_disjoint_return_does_not_reuse_clicks(self):
        p = MapProgress()
        old, new = stage(), stage(name="1-12")
        p.observe([old])
        p.record(p.key(old), VisitResult.STARTED)
        p.observe([new], returning=True)
        self.assertEqual(p.target([new]), new)
        self.assertEqual(len(p.pending), 2)

    def test_jitter_cannot_reset_retries(self):
        p = MapProgress()
        for i in range(6):
            card = stage(500 + i, name=f"1-{i + 1}")
            p.observe([card])
            if target := p.target([card], verify=i >= 3):
                p.record(p.key(target), VisitResult.UNCERTAIN)
            self.assertEqual(bool(target), i in (0, 1, 3))
        self.assertEqual(len(p.pending), 1)
        self.assertFalse(p.completed)

    def test_locked_and_clipped_cards_are_not_targets(self):
        p = MapProgress()
        cards = [stage(state=State.LOCKED), replace(stage(900, "1-2"), edge="右")]
        p.observe(cards)
        self.assertIsNone(p.target(cards, verify=True))
        self.assertTrue(p.pending)

    def test_verification_is_bounded_and_never_counts_a_timeout_as_success(self):
        p = MapProgress()
        card = stage()
        p.observe([card])
        key = p.key(card)
        p.record(key, VisitResult.STARTED)
        for _ in range(2):
            self.assertIsNone(p.target([card]))
            self.assertIs(p.target([card], verify=True), card)
            p.record(key, VisitResult.UNCERTAIN)
        self.assertIsNone(p.target([card], verify=True))
        self.assertIn(key, p.pending)
        self.assertEqual(p.completed, 0)


class TestMapRun(unittest.TestCase):
    def setUp(self):
        executor = SimpleNamespace(scene=None, method=SimpleNamespace(width=1920, height=1080), reset_scene=Mock())
        self.task = ClearMapTask(executor, None)
        self.task._map_recognizer = Mock()
        self.task.log_info = Mock()
        self.task.log_warning = Mock()
        self.task.sleep = Mock()
        self.task.click = Mock()
        self.task.back = Mock()
        self.task.skip_dialogs = Mock()
        self.watch = Box(1600, 900, 60, 30, name="观看")
        self.reward = Box(1500, 300, 100, 30, name="特殊奖励")

    def test_interrupted_verification_retries_read_only(self):
        task = self.task
        task._wait_cards = Mock(return_value=[stage()])
        task.wait_ocr = Mock(side_effect=[[self.watch, self.reward], [], [self.watch], [self.watch]])
        task._move_map = Mock(side_effect=StopIteration)
        with self.assertRaises(StopIteration):
            task.run()
        self.assertEqual(task.wait_ocr.call_count, 4)
        task.skip_dialogs.assert_called_once()
        task.back.assert_called_once()

    def test_inconsistent_detail_does_not_trigger_or_skip(self):
        task = self.task
        challenge = Box(1600, 900, 60, 30, name="挑战")
        task.wait_ocr = Mock(side_effect=[[self.watch], [challenge]])
        self.assertEqual(task._enter(stage()), VisitResult.UNCERTAIN)
        task.click.assert_called_once()
        task.back.assert_called_once()

    def test_recheck_with_reward_does_not_restart(self):
        task = self.task
        task.wait_ocr = Mock(return_value=[self.watch, self.reward])
        self.assertEqual(task._enter(stage(), verify_only=True), VisitResult.UNCERTAIN)
        task.click.assert_called_once()
        task.skip_dialogs.assert_not_called()

    def test_stamina_refill_never_confirms(self):
        boxes = [Box(900, 400, 100, 30, name="情报拼图补充"), Box(900, 700, 100, 30, name="确认")]
        with self.assertRaisesRegex(RuntimeError, "未自动补充"):
            self.task.find_boxes(boxes, match="确认")
        self.task.click.assert_not_called()

    def test_detail_retries_only_once_after_region_check(self):
        task = self.task
        task._wait_cards = Mock(side_effect=[[stage()], [stage()], [stage()], [stage(900)], StopIteration])
        task.wait_ocr = Mock(side_effect=[[], [], [self.reward, self.watch]])
        task._move_map = Mock(side_effect=AssertionError("补试之前不应拖动"))
        with self.assertRaises(StopIteration):
            task.run()
        self.assertTrue(task._wait_cards.call_args_list[3].kwargs["recheck"])
        self.assertEqual(task.click.call_args_list[2].args[0].x, 900)
        task.skip_dialogs.assert_called_once()

    def test_two_misses_without_any_movement_cannot_finish(self):
        task = self.task
        task._wait_cards = Mock(return_value=[stage(state=State.PASSED)])
        task._move_map = Mock(return_value=True)
        with self.assertRaisesRegex(RuntimeError, "未观察到向右移动"):
            task.run()

    def test_right_boundary_requires_two_stationary_drags(self):
        task = self.task
        left, right = [stage(x, state=State.PASSED) for x in (950, 500)]
        task._wait_cards = Mock(side_effect=[[left], [left], [right], [right], [right]])
        task._move_map = Mock(return_value=True)
        task.run()
        self.assertEqual(task._move_map.call_count, 3)
        self.assertIn("推图完成", task.log_info.call_args.args[0])

    @patch("src.tasks.ClearMapTask.sleep")
    def test_post_message_drag_syncs_cursor_and_releases_on_failure(self, sleep):
        driver = Mock(spec=GenshinInteraction)
        driver.operate.side_effect = lambda drag: drag()
        self.task.executor.interaction = driver
        self.task._move_map([], 1, 0)
        self.assertEqual(driver.move.call_count, 24)
        for cursor, move in zip(driver.make_mouse_position.call_args_list, driver.move.call_args_list, strict=True):
            self.assertEqual(cursor.args, move.args)
            self.assertEqual(move.kwargs["down_btn"], win32con.MK_LBUTTON)
        driver.do_mouse_up.assert_called_once_with(*driver.move.call_args.args)
        driver.move.side_effect = ValueError("中断")
        with self.assertRaises(ValueError):
            self.task._move_map([], 1, 1)
        self.assertEqual(driver.do_mouse_up.call_count, 2)

    def test_session_mouse_and_other_drivers_use_framework(self):
        for driver, duration in [(Mock(spec=GenshinInteraction), 2.4), (Mock(), 0.45)]:
            driver.session_mouse_enabled = Mock(return_value=True)
            self.task.executor.interaction = driver
            self.task.swipe_relative = Mock()
            self.task._move_map([], 1, 0)
            self.assertEqual(self.task.swipe_relative.call_args.kwargs["duration"], duration)
            driver.operate.assert_not_called()
