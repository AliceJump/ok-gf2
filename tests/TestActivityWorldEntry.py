"""Exercise the module's actual entry gate with recorded white-hotkey HUDs."""

from pathlib import Path
from contextlib import contextmanager
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from ok import Box
from ok.task.exceptions import TaskDisabledException

from src.tasks.daily.ActivityAreaTask import ActivityAreaTask
from src.tasks.FoodStatusMixin import FoodStatusMixin


class TestActivityWorldEntry(unittest.TestCase):
    def test_activity_input_scope_covers_f2_work_and_unwinds_on_cancel(self):
        task = self.task(frames=[np.zeros_like(self.world)])
        task.config = {'栽培与浇水': True}
        events = []

        @contextmanager
        def scope():
            events.append('scope_enter')
            try:
                yield
            finally:
                events.append('scope_exit')

        task.executor.interaction = SimpleNamespace(activity_input_scope=scope)
        task.ensure_main.side_effect = lambda **_: events.append('home')
        error = TaskDisabledException()

        def activity(*args, **kwargs):
            events.append('activity')
            raise error

        task.run_activity_area = Mock(side_effect=activity)
        with self.assertRaises(TaskDisabledException) as caught:
            task.execute_module()
        self.assertIs(caught.exception, error)
        self.assertEqual(events, ['home', 'scope_enter', 'activity', 'scope_exit'])
        self.assertFalse(task._home_activity_context)

    def test_new_login_does_not_inherit_cancelled_activity_recovery_context(self):
        task = self.task(frames=[np.zeros_like(self.world)], boxes=[
            Box(700, 300, 300, 40, name='每日签到')])
        task.config = {'美味烹调': True}
        task._home_activity_context = True
        def check_entry(**kwargs):
            self.assertFalse(task._home_activity_context)
            return True
        task.ensure_main.side_effect = check_entry
        task.run_activity_area = Mock(return_value=True)
        self.assertTrue(task.execute_module())
        task.ensure_main.assert_called_once_with(recheck_time=2)
        self.assertFalse(task._home_activity_context)

    def test_activity_description_does_not_skip_home_recovery(self):
        task = self.task(frames=[np.zeros_like(self.world)], boxes=[
            Box(800, 400, 600, 40, name='活动更新：栽培、逸趣、宜居功能说明')])
        task.config = {'美味烹调': True}
        task.run_activity_area = Mock(return_value=True)
        self.assertTrue(task.execute_module())
        task.ensure_main.assert_called_once_with(recheck_time=2)
        task.run_activity_area.assert_called_once_with(['meal'], max_retries=3, start_in_world=False)

    def test_known_food_menu_recovers_locally_before_resuming(self):
        task = self.task(frames=[np.zeros_like(self.world)], boxes=[
            Box(120, 60, 250, 40, name='常规菜品'), Box(1450, 900, 120, 40, name='下一步')])
        task.config = {'美味烹调': True}
        task.run_activity_area = Mock(return_value=True)
        self.assertTrue(task.execute_module())
        task.ensure_main.assert_not_called()
        task.run_activity_area.assert_called_once_with(['meal'], max_retries=3, start_in_world=True)

    def test_existing_food_hud_continues_meal_then_f2_without_reentry(self):
        from TestFoodStatus import hud_frame
        task = self.task(frames=[cv2.resize(hud_frame(tea='active', meal='active'), (1920, 1080))])
        task.config = {'美味烹调': True, '栽培与浇水': True, '逸趣奖励': True}
        del task.return_to_activity_world
        events = []
        task.do_food_flow = Mock(side_effect=lambda **kw: events.append('meal') or True)
        task.daily_cultivation = Mock(side_effect=lambda: events.append('f2_cultivation') or True)
        task.collect_activity_leisure_rewards = Mock(side_effect=lambda: events.append('f2_leisure') or True)
        task.ensure_main.side_effect = lambda **kw: events.append('home') or True
        self.assertTrue(task.execute_module())
        self.assertEqual(events, ['meal', 'f2_cultivation', 'f2_leisure', 'home'])
        task.wait_click_ocr.assert_not_called()
        task.back.assert_not_called()
        task.click.assert_not_called()
        self.assertFalse(task._tea_entry_ready)

    @classmethod
    def setUpClass(cls):
        folder = Path(__file__).parent / 'fixtures' / 'activity_world'
        cls.world = np.zeros((1080, 1920, 3), dtype=np.uint8)
        cls.world[:88, :300] = cv2.imread(str(folder / 'left_hud.png'))
        cls.world[:88, 1300:1600] = cv2.imread(str(folder / 'right_hud.png'))

    def task(self, frames=None, boxes=None):
        executor = SimpleNamespace(scene=None, method=SimpleNamespace(width=1920, height=1080),
                                   frame=None, device_manager=SimpleNamespace(supported_ratio=None))
        task = ActivityAreaTask(executor, None)
        samples = iter(frames if frames is not None else [self.world])

        def advance():
            executor.frame = next(samples, executor.frame)

        task.next_frame = Mock(side_effect=advance)
        task.ocr = Mock(return_value=boxes or [])
        task.is_adb = Mock(return_value=False)
        for name in ('sleep', 'info_set', 'log_error', 'log_info', 'screenshot', 'ensure_main',
                     'click', 'send_key', 'back'):
            setattr(task, name, Mock())
        task.wait_ocr = Mock(side_effect=AssertionError('Must not rely on white hotkey OCR'))
        task.wait_click_ocr = Mock(return_value=True)
        task.return_to_activity_world = Mock(return_value=True)
        task.collect_activity_leisure_rewards = Mock(return_value=True)
        return task

    def tea_task(self, counter):
        task = self.task()
        # Keep the real world recovery, entry hook and food flow. Navigation's
        # W/D inputs have their own route tests; this verifies its entry flag.
        del task.return_to_activity_world
        task.navigate_activity_station = Mock(return_value=True)
        prompt = Box(1000, 500, 200, 40, name='茶歇一刻 ' + counter)

        def read_food(*, match, **_):
            if getattr(match, 'pattern', None) == '茶歇一刻':
                return [prompt]
            if match == '今日已饮用':
                return [Box(900, 400, 200, 40, name='今日已饮用')]
            return []

        task.wait_ocr = Mock(side_effect=read_food)
        return task

    def test_new_activity_module_reaches_action_through_actual_entry_gate(self):
        task = self.task()
        self.assertIs(task.run_activity_area(['leisure']), True)
        task.return_to_activity_world.assert_called_once()
        task.collect_activity_leisure_rewards.assert_called_once()
        task.next_frame.assert_called_once()
        task.wait_ocr.assert_not_called()

    def test_load_frame_is_retried_before_accepting_fresh_world(self):
        task = self.task(frames=[np.zeros_like(self.world), self.world])
        self.assertTrue(task.is_free_layer(time_out=3, every_time=.1))
        self.assertEqual(task.next_frame.call_count, 2)
        task.sleep.assert_called_once()
        self.assertGreater(task.sleep.call_args.args[0], 0)

    def test_slow_ocr_cannot_report_success_after_positive_deadline(self):
        task = self.task()
        with patch('src.tasks.BaseGfTask.time.monotonic', side_effect=[0, 21]):
            self.assertFalse(task.is_free_layer(time_out=20))
        task.sleep.assert_not_called()

    def test_zero_timeout_still_allows_one_immediate_probe(self):
        task = self.task()
        self.assertTrue(task.is_free_layer(time_out=0))
        task.next_frame.assert_called_once()
        task.sleep.assert_not_called()

    def test_unrecognized_frames_do_not_start_activity_actions(self):
        for frame in (np.zeros_like(self.world), np.round(self.world * .7).astype(np.uint8)):
            with self.subTest(dimmed=bool(frame.any())):
                task = self.task(frames=[frame])
                self.assertFalse(task.run_activity_area(['leisure']))
                task.collect_activity_leisure_rewards.assert_not_called()
                task.return_to_activity_world.assert_not_called()
                self.assertLessEqual(task.next_frame.call_count, 21)

    def test_menu_evidence_overrides_world_icons_in_both_callers(self):
        for title in ('确认', '确定', '获得奖励', '逸趣事件', '菜品档案', '是否离开', '版本更新内容'):
            with self.subTest(title=title):
                # The F2 tab is panel evidence at its actual tab position;
                # the same text floating in the world is not a foreground UI.
                x, y = (285, 174) if title == '逸趣事件' else (850, 450)
                task = self.task(boxes=[Box(x, y, 200, 40, name=title)])
                self.assertFalse(task.is_free_layer(time_out=0))
                self.assertFalse(task._leisure_is_world(task.ocr()))

    def test_leisure_recognizes_white_hotkeys_but_rejects_dimmed_background(self):
        task = self.task()
        task.next_frame()
        self.assertTrue(task._leisure_is_world([]))
        task.executor.frame = np.round(self.world * .7).astype(np.uint8)
        self.assertFalse(task._leisure_is_world([]))

    def test_cancellation_during_world_wait_propagates_without_recovery_input(self):
        task = self.task(frames=[np.zeros_like(self.world)])
        task.sleep.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            task.run_activity_area(['leisure'])
        task.ensure_main.assert_not_called()
        task.collect_activity_leisure_rewards.assert_not_called()

    def test_fresh_gray_tea_reads_hud_before_walk_and_consumes_entry_permission(self):
        task = self.tea_task('0/1')
        with patch.object(FoodStatusMixin, '_food_hud_state',
                          side_effect=['available', 'available', 'done', 'done']) as hud:
            def arrive(*_, **__):
                self.assertEqual(hud.call_count, 2)
                for observed in hud.call_args_list:
                    self.assertIs(observed.args[0], self.world)
                    self.assertEqual(observed.kwargs, {'is_drink': True})
                task.send_key.assert_not_called()
                task.click.assert_not_called()
                task.back.assert_not_called()
                return True

            task.navigate_activity_station.side_effect = arrive
            self.assertTrue(task.run_activity_area(['tea']))
        self.assertEqual(hud.call_count, 4)
        task.navigate_activity_station.assert_called_once_with('茶歇一刻', from_entry=True)
        task.send_key.assert_called_once_with('f', after_sleep=.5)
        task.click.assert_not_called()
        self.assertFalse(task._tea_entry_ready)
        task.navigate_activity_station.side_effect = None
        task.go_drink()
        self.assertEqual(task.navigate_activity_station.call_args.kwargs, {'from_entry': False})

    def test_blue_tea_hud_finishes_without_navigation_or_interaction(self):
        task = self.tea_task('0/1')
        with patch.object(FoodStatusMixin, '_food_hud_state', return_value='done') as hud:
            self.assertTrue(task.run_activity_area(['tea']))
        self.assertEqual(hud.call_count, 2)
        task.navigate_activity_station.assert_not_called()
        task.wait_ocr.assert_not_called()
        task.send_key.assert_not_called()
        task.click.assert_not_called()
        task.back.assert_not_called()

    def test_used_tea_counter_finishes_without_interaction(self):
        task = self.tea_task('1/1')
        with patch.object(FoodStatusMixin, '_food_hud_state',
                          side_effect=['available', 'available', 'done', 'done']) as hud:
            self.assertTrue(task.run_activity_area(['tea']))
        self.assertEqual(hud.call_count, 4)
        task.navigate_activity_station.assert_called_once_with('茶歇一刻', from_entry=True)
        task.send_key.assert_not_called()
        task.click.assert_not_called()
        self.assertEqual(task.wait_ocr.call_count, 1)
        self.assertFalse(task._tea_entry_ready)

    def test_used_tea_text_with_gray_hud_does_not_finish_activity_module(self):
        for counter in ('0/1', '1/1'):
            with self.subTest(counter=counter):
                task = self.tea_task(counter)
                with patch.object(FoodStatusMixin, '_food_hud_state', return_value='available') as hud:
                    self.assertFalse(task.run_activity_area(['tea']))
                self.assertEqual(hud.call_count, 4)
                task.navigate_activity_station.assert_called_once_with('茶歇一刻', from_entry=True)
                if counter == '1/1':
                    task.send_key.assert_not_called()
                else:
                    task.send_key.assert_called_once_with('f', after_sleep=.5)
                task.click.assert_not_called()

    def test_unknown_tea_counter_never_authorizes_f(self):
        for counter in ('', 'O/1', '0/0'):
            with self.subTest(counter=counter):
                task = self.tea_task(counter)
                with patch.object(FoodStatusMixin, '_food_hud_state', return_value='available'):
                    self.assertFalse(task.run_activity_area(['tea']))
                task.send_key.assert_not_called()
                self.assertFalse(task._tea_entry_ready)

    def test_recovery_input_invalidates_existing_and_next_entry_permission(self):
        task = self.task()
        del task.return_to_activity_world
        task._activity_area_entered()
        self.assertTrue(task._tea_entry_ready)
        notice = [Box(850, 450, 200, 40, name='游戏公告')]
        task.ocr.side_effect = [notice, notice, [], []]
        self.assertTrue(task.return_to_activity_world())
        self.assertTrue(task._activity_world_recovery_used_input)
        task.back.assert_called_once_with(after_sleep=1.0)
        task.click.assert_not_called()
        self.assertFalse(task._tea_entry_ready)
        task._activity_area_entered()
        self.assertFalse(task._tea_entry_ready)
        task.navigate_activity_station = Mock(return_value=True)
        task.go_drink()
        task.navigate_activity_station.assert_called_once_with('茶歇一刻', from_entry=False)

    def test_non_tea_action_invalidates_entry_permission_before_its_work(self):
        task = self.task()
        permission_during_action = []
        task.collect_activity_leisure_rewards.side_effect = (
            lambda: permission_during_action.append(task._tea_entry_ready) or True)
        self.assertTrue(task.run_activity_area(['leisure']))
        self.assertEqual(permission_during_action, [False])

    def test_read_only_food_status_preserves_entry_permission(self):
        for is_drink in (False, True):
            for state in ('available', 'done'):
                with self.subTest(is_drink=is_drink, state=state):
                    task = self.task()
                    task._activity_area_entered()
                    with patch.object(FoodStatusMixin, '_food_hud_state', return_value=state) as hud:
                        self.assertEqual(task.food_daily_status(is_drink=is_drink), state)
                    self.assertEqual(hud.call_count, 2)
                    self.assertEqual(task.next_frame.call_count, 2)
                    self.assertEqual(task.ocr.call_count, 2)
                    for observed in hud.call_args_list:
                        self.assertIs(observed.args[0], self.world)
                        self.assertEqual(observed.kwargs, {'is_drink': is_drink})
                    task.send_key.assert_not_called()
                    task.click.assert_not_called()
                    task.back.assert_not_called()
                    task.wait_click_ocr.assert_not_called()
                    self.assertTrue(task._tea_entry_ready)

    def test_cancelled_module_clears_permission_without_recovery_input(self):
        task = self.task()
        task.config = {option: key == 'tea' for option, key in task.actions}
        cancelled = TaskDisabledException()

        def cancel_at_food():
            # Starting in an existing world does not prove a fresh walk anchor.
            self.assertFalse(task._tea_entry_ready)
            raise cancelled

        task.do_food_flow = Mock(side_effect=lambda **_: cancel_at_food())
        with self.assertRaises(TaskDisabledException) as raised:
            task.execute_module()
        self.assertIs(raised.exception, cancelled)
        self.assertFalse(task._tea_entry_ready)
        task.ensure_main.assert_not_called()
        task.click.assert_not_called()
        task.send_key.assert_not_called()


if __name__ == '__main__':
    unittest.main()
