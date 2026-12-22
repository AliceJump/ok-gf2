"""Home recovery decisions with real task/Box types and simulated game I/O."""

from types import SimpleNamespace
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from ok import Box, find_boxes_by_name
from ok.task.exceptions import FinishedException, TaskDisabledException

from src.core.exceptions import SessionStopException
from src.tasks.BaseGfTask import BaseGfTask
from src.tasks.HomeNavigationRecognition import resource_download_page
from src.tasks.daily.ActivityAreaTask import ActivityAreaTask


class TestHomeRecovery(unittest.TestCase):
    def setUp(self, task_class=BaseGfTask):
        executor = SimpleNamespace(scene=None, method=SimpleNamespace(width=1920, height=1080))
        self.task = task_class(executor, None)
        self.text_boxes = []
        self.task.ocr = Mock(side_effect=self.read_text)
        self.task.find_one = Mock(return_value=None)
        for name in ('click', 'click_box', 'wait_click_ocr', 'back', 'next_frame', 'log_info', 'sleep', 'screenshot'):
            setattr(self.task, name, Mock())

    def read_text(self, *, match=None, box=None, **kwargs):
        candidates = self.text_boxes
        if box == 'right':
            candidates = [item for item in candidates if item.x >= 960]
        elif isinstance(box, Box):
            candidates = [item for item in candidates
                          if box.x <= item.x and box.y <= item.y
                          and item.x + item.width <= box.x + box.width
                          and item.y + item.height <= box.y + box.height]
        return find_boxes_by_name(candidates, match) if match is not None else candidates

    def home_labels(self):
        return [Box(1600, 200, 200, 40, name='整备室'),
                Box(1600, 300, 200, 40, name='公共区')]

    def download_labels(self):
        # PP-OCRv6 on the 1918x1053 December 15 timeout capture.
        return [Box(58, 51, 308, 21, name='Ver:4.0.5136.15428.29758.3390'),
                Box(881, 882, 206, 27, name='资源 [3.57GB/3.84GB]'),
                Box(1341, 911, 84, 25, name='36MB/S')]

    def profile_labels(self):
        # Fixed UI labels only; never store a player's UID or nickname.
        return [Box(1280, 40, 130, 40, name='个人信息'),
                Box(1690, 40, 100, 40, name='设置'),
                Box(1280, 210, 140, 40, name='人形展示')]

    def saved_login_labels(self):
        def label(name, x, y, width=.12):
            return Box((x-width/2)*1920, (y-.02)*1080, width*1920, .04*1080, name=name)
        return [label('SUNBORN散爆', .52, .245),
                label('100****0001', .37, .385),
                label('上次登录1小时前', .38, .425),
                label('登录', .50, .595),
                label('其他账号登录', .50, .71)]

    def assert_no_clicks(self):
        self.task.click.assert_not_called()
        self.task.click_box.assert_not_called()
        self.task.wait_click_ocr.assert_not_called()

    def show_activity_world(self):
        # Actual lower-left HUD at the original capture coordinates; hotkey
        # text is absent, matching the white blocks in the failed PC run.
        path = Path(__file__).parent / 'fixtures/food_status/next_entry_hud_20260927.png'
        frame = np.zeros((2133, 3838, 3), np.uint8)
        frame[1890:2010, 180:390] = cv2.imread(str(path))
        self.task.executor.frame = frame

    def test_stuck_modal_rechecks_confirmation_on_each_new_frame(self):
        for name in ('确认', '确定', '退出作战', '离开', '退出'):
            with self.subTest(name=name):
                self.setUp()
                button = Box(1100, 700, 100, 40, name=name)
                self.text_boxes = self.home_labels() + [button]
                for _ in range(7):
                    self.assertIs(self.task.is_main(), False)
                clicks = self.task.click.call_args_list
                self.assertEqual([c.args for c in clicks[:8]], [(.995, .005)] * 8)
                self.assertEqual([c.args for c in clicks[8:]], [(button,), (button,)])
                self.assertEqual([c.kwargs['after_sleep'] for c in self.task.back.call_args_list], [1., 2., 2., 2.])
                self.text_boxes = self.home_labels()
                self.assertTrue(self.task.is_main())

    def test_popup_without_button_keeps_escaping_instead_of_trusting_background_home(self):
        button = Box(1100, 700, 100, 40, name='确定')
        self.text_boxes = [button]
        for _ in range(6):
            self.task.is_main()
        self.text_boxes = self.home_labels() + [Box(850, 300, 150, 40, name='提示')]
        self.assertFalse(self.task.is_main())
        self.assertEqual(self.task.back.call_count, 5)
        self.text_boxes = self.home_labels()
        self.assertTrue(self.task.is_main())

    def test_changed_confirmation_uses_fresh_control_not_previous_coordinates(self):
        old = Box(1100, 700, 100, 40, name='确认')
        new = Box(950, 750, 100, 40, name='退出作战')
        self.text_boxes = [old]
        for _ in range(6):
            self.task.is_main()
        self.text_boxes = [new]
        self.task.is_main()
        buttons = [c.args[0] for c in self.task.click.call_args_list if isinstance(c.args[0], Box)]
        self.assertEqual(buttons, [old, new])
        self.text_boxes = []
        self.task.is_main()
        self.assertEqual(self.task.back.call_count, 5)

    def test_activity_modal_tries_four_esc_then_confirm_without_edge_click(self):
        self.setUp(task_class=ActivityAreaTask)
        self.show_activity_world()
        button = Box(1100, 700, 100, 40, name='确定')
        self.text_boxes = [button]
        for _ in range(5):
            self.task.is_main()
        self.task.click.assert_called_once_with(button, after_sleep=1.5)
        self.assertEqual(self.task.back.call_count, 4)

    def test_recovery_never_confirms_payment_choice_or_ambiguous_controls(self):
        for extra in ('支付50元', '请选择奖励', '确认'):
            with self.subTest(extra=extra):
                self.setUp()
                button = Box(1100, 700, 100, 40, name='确定')
                self.text_boxes = [button, Box(700, 550, 180, 40, name=extra)]
                for _ in range(8):
                    self.task.is_main()
                self.assertFalse(any(isinstance(c.args[0], Box) for c in self.task.click.call_args_list))

    def test_running_native_loop_blocks_all_home_recovery_inputs(self):
        self.text_boxes = self.home_labels() + [Box(500, 300, 300, 40, name='循环进行中——'),
                                               Box(48, 98, 130, 24, name='101/12 回合'),
                                               Box(1100, 700, 100, 40, name='退出作战')]
        self.assertFalse(self.task.is_main())
        self.assert_no_clicks()
        self.task.back.assert_not_called()

    def test_battle_turn_counter_stops_active_navigation_and_rejects_readonly_home(self):
        # Full-frame OCR of the upper-left turn counter, including the blue bar.
        for label in ('101/12 回合', 'I01/12 回合', '01/12 回合', '｜０１／１２ 回合'):
            with self.subTest(label=label):
                self.setUp()
                self.text_boxes = self.home_labels() + [Box(48, 98, 130, 24, name=label),
                                                       Box(1100, 700, 100, 40, name='退出作战')]
                self.task.info_set = Mock()
                self.task.wait_until = Mock(side_effect=lambda condition, **kwargs: condition())
                with patch('src.tasks.BaseGfTask.navigation_button', return_value=Box(118, 28, 48, 45)):
                    self.assertIs(self.task.is_main(esc=False), False)
                    with self.assertRaisesRegex(SessionStopException, '战斗回合'):
                        self.task.ensure_main()
                self.assert_no_clicks()
                self.task.back.assert_not_called()
                self.task.next_frame.assert_not_called()
                self.task.screenshot.assert_not_called()
                self.assertIsNone(self.task._home_return_deadline)

    def test_battle_guard_requires_complete_counter_in_hud(self):
        for label, x, y in (('回合', 48, 98), ('01/12', 48, 98), ('任务01/12回合', 48, 98),
                            ('01/12回合内完成', 48, 98), ('01/12回合', 800, 98), ('01/12回合', 48, 500)):
            with self.subTest(label=label, x=x, y=y):
                self.text_boxes = self.home_labels() + [Box(x, y, 130, 24, name=label)]
                self.assertIs(self.task.is_main(), True)

    def test_return_home_timeout_is_capped_and_clears_recovery_context(self):
        self.task.info_set = Mock()
        self.task.wait_until = Mock(return_value=False)
        for timeout in (120, 999):
            with self.subTest(timeout=timeout):
                with self.assertRaisesRegex(RuntimeError, '返回导航页超时（120秒）'):
                    self.task.ensure_main(time_out=timeout)
                self.assertEqual(self.task.wait_until.call_args.kwargs['time_out'], 120)
                self.assertIsNone(self.task._home_return_deadline)
                self.task.screenshot.assert_called_with('return_home_timeout')

    def test_download_requires_two_layout_anchors_not_a_resource_label(self):
        labels = self.download_labels()
        for index in range(3):
            self.assertTrue(resource_download_page(labels[:index] + labels[index + 1:], 1918, 1053))
            self.assertFalse(resource_download_page([labels[index], Box(860, 880, 60, 22, name='资源')],
                                                    1918, 1053))
        for item in labels:
            item.y = 350
        self.assertFalse(resource_download_page(labels, 1918, 1053))

    def test_download_precedes_shortcuts_and_does_not_consume_login_probes(self):
        self.text_boxes = self.download_labels() + self.home_labels()
        self.task._home_login_probe_remaining = 4
        with patch('src.tasks.BaseGfTask.navigation_button', return_value=Box(40, 20, 30, 30)):
            self.assertFalse(self.task.is_main())
            self.assertFalse(self.task.is_main(esc=False))
        self.assertEqual(self.task._home_login_probe_remaining, 4)
        self.assertEqual(self.task.next_frame.call_count, 2)
        self.assert_no_clicks()
        self.task.back.assert_not_called()

    def test_download_keeps_first_login_time_after_sdk_timeout(self):
        self.task.info_set = Mock()
        self.task._home_login_session = {'pending': True}
        self.text_boxes = self.download_labels()
        clock = SimpleNamespace(now=0.)

        def wait(condition, *, time_out):
            if clock.now == 0:
                self.assertEqual(time_out, 120)
                clock.now = 118
                self.assertFalse(condition())
                clock.now = 121
                return False
            self.assertEqual(time_out, 117)
            clock.now = 150
            self.assertFalse(condition())
            self.assertEqual(self.task._home_return_deadline, 270)
            self.text_boxes = self.home_labels()
            return condition()

        self.task.wait_until = Mock(side_effect=wait)
        with patch('src.tasks.BaseGfTask.time.monotonic', side_effect=lambda: clock.now):
            self.assertTrue(self.task.ensure_main())
        self.assert_no_clicks()
        self.task.back.assert_not_called()
        self.assertFalse(self.task._home_login_session['pending'])
        self.assertIsNone(self.task._home_download_limit)

    def test_download_cap_and_no_extension_for_normal_return_or_short_deadline(self):
        for probe, timeout, cap in ((True, 120, 720), (False, 120, 120), (True, 90, 90)):
            with self.subTest(probe=probe, timeout=timeout):
                self.setUp()
                self.task.info_set = Mock()
                self.text_boxes = self.download_labels()
                clock = SimpleNamespace(now=0.)

                def wait(condition, *, time_out):
                    clock.now += time_out - .5
                    self.assertLess(clock.now, cap)
                    self.assertFalse(condition())
                    clock.now += .5
                    return False

                self.task.wait_until = Mock(side_effect=wait)
                with patch('src.tasks.BaseGfTask.time.monotonic', side_effect=lambda: clock.now):
                    with self.assertRaisesRegex(SessionStopException, '资源仍在下载'):
                        self.task.ensure_main(login_probe=probe, time_out=timeout)
                self.assertEqual(clock.now, cap)
                self.assert_no_clicks()
                self.task.back.assert_not_called()
                self.task.screenshot.assert_called_once_with('return_home_timeout')

    def test_download_wait_cancellation_propagates_without_inputs(self):
        self.task.info_set = Mock()
        self.text_boxes = self.download_labels()
        self.task.wait_until = Mock(side_effect=lambda condition, **kwargs: condition())
        self.task.sleep.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            self.task.ensure_main(login_probe=True)
        self.assert_no_clicks()
        self.task.back.assert_not_called()
        self.task.screenshot.assert_not_called()
        self.assertIsNone(self.task._home_download_limit)
        self.assertIsNone(self.task._home_return_deadline)

    def test_return_home_continues_escape_past_old_budget_until_deadline(self):
        self.task.info_set = Mock()
        def wait(condition, **kwargs):
            for _ in range(10):
                self.assertFalse(condition())
            self.text_boxes = self.home_labels()
            return condition()
        self.task.wait_until = Mock(side_effect=wait)
        self.assertTrue(self.task.ensure_main())
        self.assertEqual(self.task.back.call_count, 8)
        self.assertEqual(self.task.click.call_count, 16)
        self.assertEqual(self.task.wait_until.call_args.kwargs['time_out'], 120)

    def test_login_edge_input_does_not_depend_on_animated_prompt_text(self):
        for title in ('', '点…戏', '点击进入游戏', '点击开始'):
            with self.subTest(title=title):
                self.setUp(task_class=ActivityAreaTask)
                self.task._home_login_probe_remaining = 4
                self.text_boxes = [Box(700, 700, 500, 40, name=title)] if title else []
                self.assertIsNone(self.task.is_main())
                self.assertEqual([c.args for c in self.task.click.call_args_list], [(.995, .005)] * 8)
                self.task.back.assert_not_called()
                self.task.next_frame.assert_called_once()
                self.assertTrue(self.task._home_login_pending)

    def test_saved_login_precedes_home_shortcut_and_generic_escape(self):
        self.text_boxes = self.saved_login_labels() + self.home_labels()
        shortcut = Box(40, 20, 30, 30, name='返回导航')
        with patch('src.tasks.BaseGfTask.navigation_button', return_value=shortcut):
            self.assertIs(self.task.is_main(), False)
        login = next(box for box in self.text_boxes if box.name == '登录')
        self.task.click.assert_called_once_with(login, after_sleep=1.)
        self.task.back.assert_not_called()
        self.task.next_frame.assert_called_once()
        self.assertTrue(self.task._home_login_pending)

    def test_readonly_saved_login_blocks_background_navigation_without_input(self):
        self.text_boxes = self.saved_login_labels() + self.home_labels()
        self.assertIs(self.task.is_main(esc=False), False)
        self.assert_no_clicks()
        self.task.back.assert_not_called()

    def test_saved_login_then_unreadable_animation_still_advances_to_signin(self):
        self.text_boxes = self.saved_login_labels()
        self.assertFalse(self.task.is_main())
        self.task.click.reset_mock()
        self.text_boxes = []  # Animation has no legible start prompt.
        self.task.is_main()
        self.assertEqual([c.args for c in self.task.click.call_args_list], [(.995, .005)] * 8)
        self.text_boxes = [Box(700, 300, 300, 40, name='每日签到')]
        self.assertFalse(self.task.is_main())
        self.task.back.assert_called_once_with(after_sleep=1.)

    def test_account_labels_in_normal_game_content_do_not_trigger_login(self):
        self.text_boxes = self.home_labels() + [Box(100, 700, 400, 40, name='上次登录1小时前'),
                                               Box(100, 800, 400, 40, name='其他账号登录')]
        self.assertTrue(self.task.is_main())
        self.assert_no_clicks()

    def test_readonly_probe_does_not_close_rewards_or_confirm_leaving(self):
        overlays = [
            [Box(600, 950, 600, 40, name='点击空白处关闭')],
            [Box(650, 300, 500, 40, name='是否离开活动层'),
             Box(1100, 700, 160, 40, name='确认')],
            [Box(650, 300, 500, 40, name='是否离开活动层 派对'),
             Box(600, 700, 160, 40, name='离开派对'),
             Box(1100, 700, 160, 40, name='离开活动层')],
        ]
        for overlay in overlays:
            with self.subTest(labels=[box.name for box in overlay]):
                self.setUp()
                self.text_boxes = self.home_labels() + overlay
                self.assertFalse(self.task.is_main(esc=False))
                self.assert_no_clicks()
                self.task.back.assert_not_called()

    def test_unreadable_login_probes_then_escapes_without_waiting_for_navigation(self):
        self.task._home_login_probe_remaining = 4
        for _ in range(5):
            self.assertIsNone(self.task.is_main())
        self.assertEqual(self.task.click.call_count, 32)
        self.task.back.assert_called_once_with(after_sleep=1.)

    def test_animated_login_signin_and_promotion_are_closed_before_navigation_success(self):
        self.setUp(task_class=ActivityAreaTask)
        self.task.info_set = Mock()
        state = dict(page='login', edges=0, escapes=0)
        events = []
        def capture():
            page = state['page']
            self.text_boxes = {'login': [],
                               'signin': [Box(700, 300, 300, 40, name='每日签到')],
                               'promotion': [Box(600, 200, 500, 40, name='金秋臻礼')],
                               'profile': self.profile_labels(),
                               'home': self.home_labels()}[page]
            shade = {'login': 20, 'signin': 60, 'promotion': 100,
                     'profile': 230, 'home': 180}[page]
            self.task.executor.frame = np.full((1080, 1920, 3), shade, np.uint8)
        def click(*args, **kwargs):
            events.append((state['page'], 'edge'))
            self.assertEqual(args, (.995, .005))
            state['edges'] += 1
            if state['page'] == 'login' and state['edges'] >= 16:
                state['page'] = 'signin'
            elif state['page'] == 'promotion':
                state['page'] = 'home'
        def back(**kwargs):
            events.append((state['page'], 'esc'))
            if state['page'] == 'signin':
                state['escapes'] += 1
                if state['escapes'] >= 2:
                    state['page'] = 'promotion'
            elif state['page'] == 'home':
                state['page'] = 'profile'
            elif state['page'] == 'profile':
                state['page'] = 'home'
        def wait(condition, **kwargs):
            for _ in range(25):
                if condition():
                    self.assertEqual(state['page'], 'home')
                    return True
            return False
        self.task.click.side_effect = click
        self.task.back.side_effect = back
        self.task.next_frame.side_effect = capture
        self.task.wait_until = Mock(side_effect=wait)
        capture()
        self.assertTrue(self.task.ensure_main(login_probe=True))
        self.assertIn(('login', 'edge'), events)
        self.assertIn(('signin', 'esc'), events)
        self.assertIn(('promotion', 'edge'), events)
        self.assertEqual(events.count(('home', 'esc')), 1)
        self.assertEqual(events.count(('profile', 'esc')), 1)
        self.assertEqual(self.task._home_login_probe_remaining, 0)

    def test_profile_returns_once_then_accepts_fresh_home_with_no_more_input(self):
        for use_shortcut in (False, True):
            with self.subTest(use_shortcut=use_shortcut):
                self.setUp()
                self.task._home_login_pending = True
                self.text_boxes = self.home_labels()
                self.assertFalse(self.task.is_main())
                self.task.back.assert_called_once()
                self.text_boxes = self.profile_labels() + self.home_labels()
                shortcut = Box(100, 30, 50, 50) if use_shortcut else None
                with patch('src.tasks.BaseGfTask.navigation_button', return_value=shortcut):
                    self.assertFalse(self.task.is_main())
                self.assertTrue(self.task._home_profile_return_pending)
                self.text_boxes = self.home_labels()
                self.assertTrue(self.task.is_main())
                self.assertEqual(self.task.back.call_count, 1 if use_shortcut else 2)
                if use_shortcut:
                    self.task.click.assert_called_once_with(shortcut, after_sleep=1.0)
                else:
                    self.assert_no_clicks()
                self.assertFalse(self.task._home_login_pending)
                self.assertFalse(self.task._home_profile_return_pending)
                self.assertIsNone(self.task._home_confirm_state)

    def test_profile_lost_return_input_rechecks_page_and_retries(self):
        for use_shortcut in (False, True):
            with self.subTest(use_shortcut=use_shortcut):
                self.setUp()
                self.text_boxes = self.profile_labels()
                shortcut = Box(100, 30, 50, 50) if use_shortcut else None
                with patch('src.tasks.BaseGfTask.navigation_button', return_value=shortcut):
                    for _ in range(4):
                        self.assertFalse(self.task.is_main())
                # Repeated unchanged shortcut clicks fall back to ESC.
                self.assertEqual(self.task.click.call_count, 3 if use_shortcut else 0)
                self.assertEqual(self.task.back.call_count, 1 if use_shortcut else 4)
                self.assertEqual(self.task.next_frame.call_count, 4)
                self.text_boxes = self.home_labels()
                self.assertTrue(self.task.is_main())

    def test_profile_readonly_check_does_not_consume_login_probe_or_input(self):
        self.text_boxes = self.profile_labels() + self.home_labels()
        self.task._home_login_probe_remaining = 4
        self.assertFalse(self.task.is_main(esc=False))
        self.assertEqual(self.task._home_login_probe_remaining, 4)
        self.assertFalse(getattr(self.task, '_home_profile_return_pending', False))
        self.task.back.assert_not_called()
        self.assert_no_clicks()

    def test_profile_return_loading_waits_then_accepts_navigation(self):
        self.text_boxes = self.profile_labels()
        self.assertFalse(self.task.is_main())
        self.text_boxes = [Box(800, 500, 300, 40, name='资源加载中')]
        self.assertFalse(self.task.is_main())
        self.assertTrue(self.task._home_profile_return_pending)
        self.text_boxes = self.home_labels()
        self.assertTrue(self.task.is_main())
        self.task.back.assert_called_once()
        self.assert_no_clicks()

    def test_profile_shortcut_fade_frames_wait_without_esc_or_reopening_profile(self):
        shortcut = Box(142, 51, 50, 50)
        clock = SimpleNamespace(now=100.0)
        with patch('src.tasks.BaseGfTask.time.monotonic', side_effect=lambda: clock.now):
            self.text_boxes = self.profile_labels()
            with patch('src.tasks.BaseGfTask.navigation_button', return_value=shortcut):
                self.assertIs(self.task.is_main(), False)
            self.assertTrue(self.task._home_profile_return_pending)
            # Brief blank and sparse corner-text transition frames during fade to home.
            clock.now = 101.0
            self.text_boxes = []
            with patch('src.tasks.BaseGfTask.navigation_button', return_value=None):
                self.assertIs(self.task.is_main(), False)
            self.assertTrue(self.task._home_profile_return_pending)
            clock.now = 101.5
            self.text_boxes = [Box(1820, 40, 60, 30, name='1')]
            with patch('src.tasks.BaseGfTask.navigation_button', return_value=None):
                self.assertIs(self.task.is_main(), False)
            self.assertTrue(self.task._home_profile_return_pending)
            # Home screen finishes fading in: must return True immediately without ESC.
            clock.now = 101.8
            self.text_boxes = self.home_labels()
            with patch('src.tasks.BaseGfTask.navigation_button', return_value=None):
                self.assertIs(self.task.is_main(), True)
        self.task.click.assert_called_once_with(shortcut, after_sleep=1.0)
        self.task.back.assert_not_called()

    def test_shortcut_fade_frame_waits_then_resumes_esc_after_settle_window(self):
        shortcut = Box(142, 51, 50, 50)
        clock = SimpleNamespace(now=200.0)
        with patch('src.tasks.BaseGfTask.time.monotonic', side_effect=lambda: clock.now):
            self.text_boxes = [Box(180, 400, 120, 40, name='回响计划')]
            with patch('src.tasks.BaseGfTask.navigation_button', return_value=shortcut):
                self.assertIs(self.task.is_main(), False)
            # Within settle window, blank fade frame waits quietly without ESC.
            clock.now = 201.0
            self.text_boxes = []
            with patch('src.tasks.BaseGfTask.navigation_button', return_value=None):
                self.assertIs(self.task.is_main(), False)
            self.task.back.assert_not_called()
            # After settle window expires on persistent blank screen, ESC recovery resumes.
            clock.now = 202.5
            with patch('src.tasks.BaseGfTask.navigation_button', return_value=None):
                self.assertIsNone(self.task.is_main())
            self.task.back.assert_called_once()

    def test_profile_background_does_not_bypass_known_popups_or_running_loop(self):
        for text in ('每日签到', '活动公告', '确认', '是否退出游戏', '循环进行中——'):
            with self.subTest(text=text):
                self.setUp()
                self.task._home_profile_return_pending = True
                self.text_boxes = self.profile_labels() + [Box(800, 600, 300, 40, name=text)]
                with patch('src.tasks.BaseGfTask.navigation_button', return_value=Box(100, 30, 50, 50)):
                    self.assertFalse(self.task.is_main())
                self.assertFalse(self.task._home_profile_return_pending)
                self.task.click.assert_not_called()
                if text == '循环进行中——':
                    self.task.back.assert_not_called()

    def test_new_overlay_after_profile_invalidates_return_even_when_readonly(self):
        for text in ('每日签到', '活动公告', '确认', '是否退出游戏'):
            for readonly in (False, True):
                with self.subTest(text=text, readonly=readonly):
                    self.setUp()
                    self.text_boxes = self.profile_labels()
                    self.assertFalse(self.task.is_main())
                    self.task.back.reset_mock()
                    self.text_boxes = self.home_labels() + [Box(800, 600, 300, 40, name=text)]
                    self.assertFalse(self.task.is_main(esc=not readonly))
                    self.assertFalse(self.task._home_profile_return_pending)
                    if readonly:
                        self.task.back.assert_not_called()
                        self.assert_no_clicks()
                    self.text_boxes = self.home_labels()
                    # Removing known text alone does not verify the next ad.
                    self.assertFalse(self.task.is_main())

    def test_unknown_page_breaks_profile_return_evidence(self):
        self.text_boxes = self.profile_labels()
        self.assertFalse(self.task.is_main())
        self.text_boxes = [Box(800, 200, 300, 40, name='金秋臻礼')]
        self.assertIsNone(self.task.is_main())
        self.assertFalse(self.task._home_profile_return_pending)
        self.text_boxes += self.home_labels()
        self.assertFalse(self.task.is_main())
        self.assertTrue(self.task._home_login_pending)

    def test_profile_shortcut_cancellation_or_deadline_prevents_input(self):
        for cancel in (False, True):
            with self.subTest(cancel=cancel):
                self.setUp()
                self.text_boxes = self.profile_labels()
                clock = SimpleNamespace(now=99.)
                self.task._home_return_deadline = 100.
                if cancel:
                    self.task.sleep.side_effect = TaskDisabledException()
                else:
                    self.task.sleep.side_effect = lambda seconds: setattr(clock, 'now', 101.)
                with patch('src.tasks.BaseGfTask.time.monotonic', side_effect=lambda: clock.now), \
                        patch('src.tasks.BaseGfTask.navigation_button', return_value=Box(100, 30, 50, 50)):
                    if cancel:
                        with self.assertRaises(TaskDisabledException):
                            self.task.is_main()
                    else:
                        self.assertFalse(self.task.is_main())
                self.assertFalse(getattr(self.task, '_home_profile_return_pending', False))
                self.assert_no_clicks()
                self.task.back.assert_not_called()

    def test_profile_return_evidence_cleared_at_start_and_end_of_ensure_main(self):
        for result in (True, False, TaskDisabledException()):
            with self.subTest(result=result):
                self.setUp()
                self.task.info_set = Mock()
                self.task._home_profile_return_pending = True
                def wait(condition, **kwargs):
                    self.assertFalse(self.task._home_profile_return_pending)
                    self.task._home_profile_return_pending = True
                    if isinstance(result, BaseException):
                        raise result
                    return result
                self.task.wait_until = Mock(side_effect=wait)
                if result is True:
                    self.assertTrue(self.task.ensure_main())
                else:
                    with self.assertRaises(TaskDisabledException if isinstance(result, BaseException) else RuntimeError):
                        self.task.ensure_main()
                self.assertFalse(self.task._home_profile_return_pending)

    def test_signin_to_anonymous_promotion_gets_its_own_navigation_probe(self):
        for login_already_clicked in (False, True):
            with self.subTest(login_already_clicked=login_already_clicked):
                self.setUp(task_class=ActivityAreaTask)
                self.task._home_login_probe_remaining = 4
                self.task._home_login_pending = login_already_clicked
                self.text_boxes = [Box(700, 300, 300, 40, name='每日签到')]
                self.task.executor.frame = np.full((1080, 1920, 3), 40, np.uint8)
                for _ in range(5):
                    self.assertFalse(self.task.is_main())
                self.assertTrue(self.task._home_login_pending)
                self.task.back.reset_mock()
                self.task.click.reset_mock()
                self.text_boxes = self.home_labels() + [
                    Box(600, 200, 500, 40, name='金秋臻礼')]
                self.task.executor.frame[:] = 100
                # The transition from sign-in to a second popup is not proof
                # that the navigation underneath it is already usable.
                for _ in range(5):
                    self.assertFalse(self.task.is_main())
                self.assertEqual(self.task.back.call_count, 4)
                self.assertEqual(self.task.click.call_count, 8)
                self.text_boxes = self.home_labels()
                self.task.executor.frame[:] = 200
                self.assertTrue(self.task.is_main())

    def test_following_known_popup_invalidates_earlier_navigation_change(self):
        self.task._home_login_probe_remaining = 4
        self.task._home_login_pending = True
        self.text_boxes = self.home_labels()
        self.task.executor.frame = np.full((1080, 1920, 3), 40, np.uint8)
        self.assertFalse(self.task.is_main())
        self.task.executor.frame[:] = 80
        self.assertFalse(self.task.is_main())
        self.assertTrue(self.task._home_confirm_state['changed'])
        self.text_boxes += [Box(700, 300, 300, 40, name='每日签到')]
        for _ in range(5):
            self.assertFalse(self.task.is_main())
        self.text_boxes = self.home_labels()
        self.task.executor.frame[:] = 120
        self.assertFalse(self.task.is_main())
        self.assertEqual(self.task._home_confirm_state['step'], 1)
        self.assertFalse(self.task._home_confirm_state['changed'])

    def test_starting_during_loading_still_probes_following_navigation_background(self):
        self.task._home_login_probe_remaining = 4
        self.text_boxes = [Box(800, 500, 300, 40, name='资源加载中')]
        self.assertFalse(self.task.is_main())
        self.assertTrue(self.task._home_login_pending)
        self.assert_no_clicks()
        self.task.back.assert_not_called()
        self.text_boxes = self.home_labels()
        self.assertFalse(self.task.is_main())
        self.task.back.assert_called_once_with(after_sleep=1.)

    def test_startup_probe_does_not_add_input_on_already_clean_navigation(self):
        self.task.info_set = Mock()
        self.text_boxes = self.home_labels()
        self.task.wait_until = Mock(side_effect=lambda condition, **kwargs: condition())
        self.assertTrue(self.task.ensure_main(login_probe=True))
        self.assert_no_clicks()
        self.task.back.assert_not_called()

    def test_login_probe_never_clicks_through_activity_or_running_loop(self):
        for world in (False, True):
            with self.subTest(world=world):
                self.setUp()
                self.task._home_login_probe_remaining = 4
                if world:
                    self.show_activity_world()
                else:
                    self.text_boxes = [Box(500, 300, 300, 40, name='循环进行中——')]
                self.task.is_main()
                self.task.click.assert_not_called()
                # The observed activity world/running queue already proves
                # login completed, including before the first ensure_main.
                self.assertEqual(self.task._home_login_probe_remaining, 0)

    def test_login_flag_only_applies_to_first_navigation_and_clears_on_failure(self):
        self.task.info_set = Mock()
        self.task._home_startup_pending = True
        def wait(condition, **kwargs):
            self.assertIsNone(condition())
            return False
        self.task.wait_until = Mock(side_effect=wait)
        with self.assertRaises(RuntimeError):
            self.task.ensure_main()
        self.assertFalse(self.task._home_startup_pending)
        self.assertEqual(self.task._home_login_probe_remaining, 0)
        self.task.click.reset_mock()
        with self.assertRaises(RuntimeError):
            self.task.ensure_main()
        self.task.click.assert_not_called()
        self.task.back.assert_called_once()

    def test_signin_without_confirmation_probes_escape_then_blank_before_home(self):
        self.setUp(task_class=ActivityAreaTask)
        self.text_boxes = self.home_labels() + [Box(700, 300, 300, 40, name='每日签到')]
        for _ in range(5):
            self.assertFalse(self.task.is_main())
        self.assertEqual([c.kwargs['after_sleep'] for c in self.task.back.call_args_list], [1., 2., 2., 2.])
        self.assertEqual([c.args for c in self.task.click.call_args_list], [(.995, .005)] * 8)
        self.text_boxes = self.home_labels()
        self.assertTrue(self.task.is_main())

    def test_login_checks_anonymous_overlay_before_accepting_background_home(self):
        self.setUp(task_class=ActivityAreaTask)
        self.task._home_login_probe_remaining = 4
        self.assertIsNone(self.task.is_main())
        self.task.click.reset_mock()
        self.text_boxes = self.home_labels()
        self.task.executor.frame = np.full((1080, 1920, 3), 40, np.uint8)
        for _ in range(5):
            self.assertFalse(self.task.is_main())
        self.assertEqual(self.task.back.call_count, 4)
        self.assertEqual(self.task.click.call_count, 8)
        self.task.executor.frame[:] = 200  # The overlay has visibly left.
        self.assertTrue(self.task.is_main())
        self.assertFalse(self.task._home_login_pending)

    def test_login_does_not_accept_unchanged_popup_after_ineffective_inputs(self):
        self.setUp(task_class=ActivityAreaTask)
        self.task._home_login_probe_remaining = 4
        self.assertIsNone(self.task.is_main())
        self.text_boxes = self.home_labels()
        self.task.executor.frame = np.full((1080, 1920, 3), 40, np.uint8)
        for _ in range(11):
            self.assertFalse(self.task.is_main())
        self.assertTrue(self.task._home_login_pending)

    def test_unknown_popup_retry_budget_is_bounded_without_ensure_main(self):
        for _ in range(20):
            self.task.is_main()
        self.assertEqual(self.task._home_confirm_state['attempts'], 12)
        self.assertEqual(self.task.back.call_count, 10)
        self.assertEqual(self.task.click.call_count, 16)

    def test_unknown_x_only_popup_gets_blank_even_without_recognized_title(self):
        self.setUp(task_class=ActivityAreaTask)
        self.text_boxes = [Box(600, 220, 500, 40, name='金秋臻礼')]
        for _ in range(5):
            self.assertIsNone(self.task.is_main())
        self.assertEqual(self.task.back.call_count, 4)
        self.assertEqual(self.task.click.call_count, 8)

    def test_notice_without_close_follows_escape_then_blank_for_activity_task(self):
        self.setUp(task_class=ActivityAreaTask)
        self.text_boxes = [Box(600, 220, 500, 40, name='活动公告')]
        for _ in range(5):
            self.assertFalse(self.task.is_main())
        self.assertEqual(self.task.back.call_count, 4)
        self.assertEqual(self.task.click.call_count, 8)

    def test_expected_reward_without_close_never_uses_unexpected_blank_burst(self):
        self.text_boxes = [Box(700, 200, 300, 40, name='获得奖励')]
        for _ in range(6):
            self.assertFalse(self.task.is_main())
        self.task.click.assert_not_called()
        self.assertEqual(self.task.back.call_count, 4)

    def test_buttonless_next_modal_restarts_escape_and_blank_sequence(self):
        first = Box(1100, 700, 100, 40, name='确定')
        self.text_boxes = [first]
        for _ in range(6):
            self.task.is_main()
        self.task.click.assert_called_with(first, after_sleep=1.5)
        self.text_boxes = self.home_labels() + [Box(700, 300, 300, 40, name='签到奖励')]
        self.task.click.reset_mock()
        self.task.back.reset_mock()
        for _ in range(5):
            self.assertFalse(self.task.is_main())
        self.assertEqual(self.task.back.call_count, 4)
        self.assertEqual([c.args for c in self.task.click.call_args_list], [(.995, .005)] * 8)

    def test_activity_context_clears_at_navigation_before_next_login_popup(self):
        self.setUp(task_class=ActivityAreaTask)
        self.show_activity_world()
        self.task.is_main()
        self.task.executor.frame = None
        self.text_boxes = self.home_labels()
        self.assertTrue(self.task.is_main())
        self.text_boxes += [Box(700, 300, 300, 40, name='每日签到')]
        self.task.click.reset_mock()
        for _ in range(5):
            self.assertFalse(self.task.is_main())
        self.assertEqual(self.task.click.call_count, 8)

    def test_navigation_blank_burst_stops_at_shared_deadline(self):
        clock = SimpleNamespace(now=99.)
        self.task._home_return_deadline = 100
        self.task.click.side_effect = lambda *a, **k: setattr(clock, 'now', 101.)
        with patch('src.tasks.BaseGfTask.time.monotonic', side_effect=lambda: clock.now):
            self.task._home_blank_step()
        self.task.click.assert_called_once_with(.995, .005, after_sleep=.08)

    def test_navigation_blank_burst_propagates_cancel(self):
        self.task.sleep.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            self.task._home_blank_step()
        self.task.click.assert_not_called()

    def test_recovery_checkpoint_expiry_prevents_escape_and_confirmation(self):
        for step in (0, 5):
            with self.subTest(step=step):
                self.setUp()
                clock = SimpleNamespace(now=99.)
                self.task._home_return_deadline = 100.
                self.task._home_confirm_state = dict(signature=(), step=step, attempts=step,
                                                     confirming=step > 0, sample=None)
                self.task.sleep.side_effect = lambda seconds: setattr(clock, 'now', 101.)
                with patch('src.tasks.BaseGfTask.time.monotonic', side_effect=lambda: clock.now):
                    self.task._home_confirm_fallback([], [Box(1100, 700, 100, 40, name='确定')])
                self.assert_no_clicks()
                self.task.back.assert_not_called()

    def test_recovery_checkpoint_cancellation_prevents_escape(self):
        self.task.sleep.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            self.task._home_confirm_fallback([], [])
        self.assert_no_clicks()
        self.task.back.assert_not_called()

    def test_return_home_deadline_during_ocr_prevents_confirmation(self):
        self.task._home_return_deadline = 120
        clock = SimpleNamespace(now=119)
        self.task.ocr = Mock(side_effect=lambda: (setattr(clock, 'now', 121) or [Box(1100, 700, 100, 40, name='确认')]))
        with patch('src.tasks.BaseGfTask.time.monotonic', side_effect=lambda: clock.now):
            self.assertFalse(self.task.is_main())
        self.assert_no_clicks()
        self.task.back.assert_not_called()

    def test_cancel_during_return_home_propagates_and_clears_deadline(self):
        self.task.info_set = Mock()
        self.task._home_activity_context = True
        self.task.wait_until = Mock(side_effect=TaskDisabledException())
        with self.assertRaises(TaskDisabledException):
            self.task.ensure_main()
        self.assertIsNone(self.task._home_return_deadline)
        self.assertFalse(self.task._home_activity_context)
        self.task.screenshot.assert_not_called()

    def test_verified_activity_world_uses_escape_without_blank_bursts(self):
        self.show_activity_world()
        self.assertIsNone(self.task.is_main())
        self.task.back.assert_called_once_with(after_sleep=1.0)
        self.assert_no_clicks()
        self.assertEqual(self.task._home_world_escape_attempts, 1)
        self.task.ocr.assert_called_once_with()

    def test_activity_world_escape_budget_is_four_delayed_fresh_attempts(self):
        self.show_activity_world()
        for _ in range(6):
            self.assertIsNone(self.task.is_main())
        self.assertEqual([call.kwargs['after_sleep'] for call in self.task.back.call_args_list],
                         [1, 2, 2, 2])
        self.assert_no_clicks()
        self.assertEqual(self.task.next_frame.call_count, 6)

    def f2_labels(self):
        return [Box(320, 180, 150, 30, name='逸趣事件'),
                Box(620, 180, 150, 30, name='栽培')]

    def test_known_f2_menu_uses_escape_without_blank_clicks(self):
        self.text_boxes = self.f2_labels()
        self.assertIsNone(self.task.is_main())
        self.task.back.assert_called_once_with(after_sleep=1.0)
        self.assert_no_clicks()
        self.task.ocr.assert_called_once_with()

    def test_activity_world_f2_map_unknown_and_notice_share_eight_escape_budget(self):
        self.setUp(task_class=ActivityAreaTask)
        self.show_activity_world()
        self.task.is_main()
        self.task.executor.frame = None
        self.text_boxes = self.f2_labels()
        self.task.is_main()
        self.text_boxes = [Box(100, 80, 150, 40, name='//地图')]
        for _ in range(2):
            self.task.is_main()
        self.text_boxes = []
        for _ in range(2):
            self.task.is_main()
        self.text_boxes = [Box(600, 200, 300, 40, name='系统公告')]
        for _ in range(4):
            self.task.is_main()
        self.assertEqual([call.kwargs['after_sleep'] for call in self.task.back.call_args_list],
                         [1] + [2] * 7)
        self.assert_no_clicks()
        self.assertEqual(self.task._home_recovery_attempts, 8)
        self.assertEqual(self.task.ocr.call_count, 10)

    def test_partial_or_misplaced_f2_labels_use_escape_fallback(self):
        for boxes in (self.f2_labels()[:1], self.f2_labels()[1:],
                      [Box(50, 600, 150, 30, name='逸趣事件'),
                       Box(300, 600, 150, 30, name='栽培')]):
            with self.subTest(labels=[box.name for box in boxes]):
                self.setUp()
                self.text_boxes = boxes
                self.assertIsNone(self.task.is_main())
                self.task.click.assert_not_called()
                self.task.back.assert_called_once_with(after_sleep=1.)

    def test_known_map_uses_real_map_parser_before_direct_escape(self):
        self.setUp(task_class=ActivityAreaTask)
        self.text_boxes = [Box(100, 80, 150, 40, name='//地图')]
        self.assertIsNone(self.task.is_main())
        self.task.back.assert_called_once_with(after_sleep=1.0)
        self.assert_no_clicks()
        self.task.ocr.assert_called_once_with()

    def test_activity_unknown_page_uses_escape_without_edge_clicks(self):
        self.setUp(task_class=ActivityAreaTask)
        self.text_boxes = [Box(1500, 700, 150, 40, name='地图')]
        self.assertIsNone(self.task.is_main())
        self.task.back.assert_called_once_with(after_sleep=1.0)
        self.assert_no_clicks()

    def test_activity_unknown_bottom_cancel_does_not_authorize_a_click(self):
        self.setUp(task_class=ActivityAreaTask)
        self.text_boxes = [Box(700, 940, 500, 40, name='取消')]
        self.assertIsNone(self.task.is_main())
        self.task.back.assert_called_once_with(after_sleep=1.0)
        self.assert_no_clicks()

    def test_notice_and_reward_over_known_f2_still_take_popup_priority(self):
        for popup in (Box(600, 200, 300, 40, name='系统公告'),
                      Box(700, 940, 500, 40, name='点击空白处关闭')):
            with self.subTest(popup=popup.name):
                self.setUp()
                self.text_boxes = self.f2_labels() + [popup]
                self.assertIs(self.task.is_main(), False)
                if popup.name == '系统公告':
                    self.task.click.assert_not_called()
                    self.task.back.assert_called_once_with(after_sleep=1.)
                else:
                    self.task.click.assert_called_once_with(popup, after_sleep=.5)
                    self.task.back.assert_not_called()

    def test_loading_over_known_map_never_sends_escape(self):
        self.setUp(task_class=ActivityAreaTask)
        self.text_boxes = [Box(100, 80, 150, 40, name='//地图'),
                           Box(600, 200, 300, 40, name='移动中...')]
        self.assertIs(self.task.is_main(), False)
        self.assert_no_clicks()
        self.task.back.assert_not_called()

    def test_unknown_page_and_known_world_return_without_any_edge_clicks(self):
        self.task.is_main()
        self.task.click.assert_not_called()
        self.show_activity_world()
        self.task.is_main()
        self.task.click.assert_not_called()
        self.assertEqual(self.task.back.call_count, 2)

    def test_known_world_with_escape_disabled_is_read_only(self):
        self.show_activity_world()
        self.assertIsNone(self.task.is_main(esc=False))
        self.assert_no_clicks()
        self.task.back.assert_not_called()

    def test_announcement_over_activity_world_does_not_use_edge_clicks(self):
        self.show_activity_world()
        self.text_boxes = [Box(600, 200, 300, 40, name='系统公告')]
        self.assertIs(self.task.is_main(), False)
        self.task.click.assert_not_called()
        self.task.back.assert_called_once_with(after_sleep=1.)

    def test_loading_over_visible_world_never_sends_escape(self):
        self.show_activity_world()
        self.text_boxes = [Box(600, 200, 300, 40, name='移动中...')]
        self.assertIs(self.task.is_main(), False)
        self.assert_no_clicks()
        self.task.back.assert_not_called()

    def test_leave_confirmation_has_priority_over_background_home_labels(self):
        confirm = Box(1100, 700, 100, 40, name='确认')
        self.text_boxes = self.home_labels() + [Box(600, 400, 500, 40, name='是否离开活动区？'), confirm]
        self.assertIs(self.task.is_main(), False)
        self.task.click.assert_called_once_with(confirm, after_sleep=2)
        self.task.wait_click_ocr.assert_not_called()
        self.task.back.assert_not_called()
        self.task.ocr.assert_called_once_with()

    def test_leave_transition_waits_for_home_without_extra_escape(self):
        confirm = Box(1100, 700, 100, 40, name='确认')
        self.text_boxes = [Box(600, 400, 500, 40, name='是否离开活动层？'), confirm]
        with patch('src.tasks.BaseGfTask.time.monotonic', return_value=100):
            self.assertIs(self.task.is_main(), False)
        self.text_boxes = []
        with patch('src.tasks.BaseGfTask.time.monotonic', return_value=103):
            self.assertIs(self.task.is_main(), False)
        self.task.back.assert_not_called()
        self.task.click.assert_called_once_with(confirm, after_sleep=2)
        self.text_boxes = self.home_labels()
        self.assertIs(self.task.is_main(), True)
        self.task.back.assert_not_called()

    def test_observed_navigation_labels_recognize_home_during_menu_fade_in(self):
        self.text_boxes = [Box(1600, 200 + i * 100, 200, 40, name=name)
                           for i, name in enumerate(('战役推进', '限时开启', '巡录'))]
        self.assertIs(self.task.is_main(), True)
        self.assert_no_clicks()
        self.task.back.assert_not_called()
        self.task.ocr.assert_called_once_with()

    def test_merged_navigation_row_uses_the_same_full_frame_ocr(self):
        self.text_boxes = [Box(1600, 200, 200, 40, name='战役推进'),
                           Box(1600, 300, 200, 40, name='限时开启'),
                           Box(1000, 900, 800, 40, name='巡录编队活动委托班组')]
        self.assertIs(self.task.is_main(), True)
        self.task.ocr.assert_called_once_with()
        self.assert_no_clicks()

    def test_navigation_words_outside_right_half_do_not_prove_home(self):
        self.text_boxes = [Box(100, 200 + i * 100, 200, 40, name=name)
                           for i, name in enumerate(('战役推进', '限时开启', '巡录'))]
        self.assertIsNone(self.task.is_main(esc=False))
        self.task.ocr.assert_called_once_with()
        self.assert_no_clicks()

    def test_two_new_navigation_labels_need_a_home_icon(self):
        self.text_boxes = [Box(1600, 200 + i * 100, 200, 40, name=name)
                           for i, name in enumerate(('战役推进', '限时开启'))]
        self.assertIsNone(self.task.is_main(esc=False))
        self.task.find_one.side_effect = [Box(50, 50, 30, 30), None]
        self.assertIs(self.task.is_main(), True)
        self.assert_no_clicks()

    def test_duplicate_navigation_text_does_not_supply_three_distinct_labels(self):
        self.text_boxes = [Box(1600, 200 + i * 100, 200, 40, name='限时开启') for i in range(3)]
        self.assertIsNone(self.task.is_main(esc=False))
        self.assert_no_clicks()

    def test_exit_without_readable_cancel_uses_escape_and_never_confirms(self):
        self.show_activity_world()
        self.text_boxes = [Box(700, 400, 500, 40, name='是否退出游戏？'),
                           Box(1100, 700, 100, 40, name='确认')]
        self.assertIs(self.task.is_main(), False)
        self.task.back.assert_called_once_with(after_sleep=1.0)
        self.assert_no_clicks()

    def test_cancel_during_direct_world_escape_stops_without_capture_or_click(self):
        self.show_activity_world()
        cancellation = TaskDisabledException()
        self.task.back.side_effect = cancellation
        with self.assertRaises(TaskDisabledException) as raised:
            self.task.is_main()
        self.assertIs(raised.exception, cancellation)
        self.assert_no_clicks()
        self.task.next_frame.assert_not_called()

    def test_ensure_main_requires_positive_wait_and_resets_per_call_budgets(self):
        self.task.info_set = Mock()
        self.task.wait_until = Mock(return_value=True)
        self.task._home_recovery_attempts = 8
        self.task._home_world_escape_attempts = 4
        self.assertIs(self.task.ensure_main(time_out=12), True)
        self.assertEqual(self.task._home_recovery_attempts, 0)
        self.assertEqual(self.task._home_world_escape_attempts, 0)
        self.task.wait_until.assert_called_once()
        self.assertEqual(self.task.wait_until.call_args.kwargs['time_out'], 12)
        self.task.wait_until.return_value = False
        with self.assertRaisesRegex(Exception, '请从游戏主页进入'):
            self.task.ensure_main(time_out=12)

    def test_reward_overlay_precedes_visible_home_labels_and_icons(self):
        for prompt in ('点击空白处关闭', '点击屏幕任意位置继续', '点击任意位置继续'):
            with self.subTest(prompt=prompt):
                self.setUp()
                popup = Box(700, 940, 500, 40, name=prompt)
                self.text_boxes = self.home_labels() + [popup]
                self.task.find_one.return_value = Box(50, 50, 30, 30)

                self.assertIs(self.task.is_main(), False)

                self.task.click.assert_called_once_with(self.text_boxes[-1], after_sleep=.5)
                self.task.next_frame.assert_called_once()
                self.task.find_one.assert_not_called()
                self.task.back.assert_not_called()

    def test_popup_needs_a_fresh_home_check_after_dismissal(self):
        self.text_boxes = self.home_labels() + [Box(700, 940, 500, 40, name='点击空白处关闭')]

        def advance_frame():
            self.text_boxes = self.home_labels()

        self.task.next_frame.side_effect = advance_frame
        self.assertIs(self.task.is_main(esc=True), False)
        self.assertIs(self.task.is_main(esc=False), True)
        self.assertEqual(self.task.click.call_count, 1)
        self.task.back.assert_not_called()

    def test_unrecognized_page_with_esc_disabled_has_no_input(self):
        self.assertIsNone(self.task.is_main(esc=False))
        self.assert_no_clicks()
        self.task.back.assert_not_called()
        self.task.next_frame.assert_called_once()

    def test_unknown_page_does_not_imply_an_unexpected_popup(self):
        self.assertIsNone(self.task.is_main(esc=True))
        self.task.click.assert_not_called()
        self.task.back.assert_called_once_with(after_sleep=1.)
        self.task.next_frame.assert_called_once()

    def test_unrelated_labels_are_not_reward_dismissal_actions(self):
        self.text_boxes = [Box(700, 940, 200, 40, name=name)
                           for name in ('确认', '新周期开启', '周期已重置')]
        self.assertIs(self.task.is_main(esc=False), False)
        self.assert_no_clicks()
        self.task.back.assert_not_called()

    def test_close_text_outside_bottom_region_is_not_clicked(self):
        self.text_boxes = self.home_labels() + [Box(600, 100, 500, 40, name='点击空白处关闭')]
        self.assertIs(self.task.is_main(esc=False), True)
        self.assert_no_clicks()
        self.task.back.assert_not_called()

    def test_normal_home_labels_need_no_recovery(self):
        self.text_boxes = self.home_labels()
        self.assertIs(self.task.is_main(), True)
        self.assert_no_clicks()
        self.task.back.assert_not_called()

    def test_loading_never_queues_escape_for_the_destination_screen(self):
        for title in ('移动中..63%', '资源加载中', 'NOW LOADING...'):
            with self.subTest(title=title):
                self.setUp()
                self.task._home_recovery_attempts = 4
                self.text_boxes = [Box(100, 100, 500, 40, name=title)]
                self.assertIs(self.task.is_main(), False)
                self.assert_no_clicks()
                self.task.back.assert_not_called()
                self.assertEqual(self.task._home_recovery_attempts, 4)

    def test_confirm_leave_activity_does_not_also_send_escape(self):
        self.task._home_recovery_attempts = 4
        confirm = Box(1100, 700, 100, 40, name='确认')
        self.text_boxes = [Box(600, 400, 500, 40, name='是否离开活动层？'), confirm]
        self.assertIs(self.task.is_main(), False)
        self.task.click.assert_called_once_with(confirm, after_sleep=2)
        self.task.wait_click_ocr.assert_not_called()
        self.task.back.assert_not_called()

    def test_party_prompt_leaves_party_before_returning_to_home(self):
        leave = Box(1080, 738, 180, 40, name='离开活动层')
        party = Box(640, 738, 180, 40, name='离开派对')
        self.text_boxes = self.home_labels() + [
            Box(600, 400, 800, 70,
                name='当前处于派对中，是否离开活动层？离开派对后回顾进度将不会保存'),
            party, leave,
            Box(1100, 850, 100, 40, name='确认')]
        self.assertIs(self.task.is_main(), False)
        self.task.click.assert_called_once_with(party, after_sleep=2)
        self.task.back.assert_not_called()
        self.task.wait_click_ocr.assert_not_called()
        self.task.ocr.assert_called_once_with()

    def test_unreadable_ambiguous_or_wrong_party_button_waits_without_input(self):
        for buttons in ([], [Box(1080, 738, 180, 40, name='离开派对')],
                        [Box(640, 738, 180, 40, name='离开活动层')],
                        [Box(640, 738, 180, 40, name='离开派对')] * 2,
                        [Box(1080, 738, 180, 40, name='离开活动层')] * 2):
            with self.subTest(buttons=[box.name for box in buttons]):
                self.setUp()
                self.text_boxes = [Box(600, 400, 800, 70,
                                       name='当前处于派对中，是否离开活动层？')] + buttons
                self.assertIs(self.task.is_main(), False)
                self.assert_no_clicks()
                self.task.back.assert_not_called()

    def test_leaving_party_waits_then_resumes_escape_to_navigation(self):
        self.setUp(task_class=ActivityAreaTask)
        party = Box(640, 738, 180, 40, name='离开派对')
        self.text_boxes = [Box(600, 400, 800, 70, name='当前处于派对中，是否离开活动层？'), party,
                           Box(1080, 738, 180, 40, name='离开活动层')]
        with patch('src.tasks.BaseGfTask.time.monotonic', return_value=100):
            self.assertIs(self.task.is_main(), False)
        self.task.click.assert_called_once_with(party, after_sleep=2)
        self.show_activity_world()
        self.text_boxes = []
        with patch('src.tasks.BaseGfTask.time.monotonic', return_value=103):
            self.assertIs(self.task.is_main(), False)
        self.task.back.assert_not_called()
        with patch('src.tasks.BaseGfTask.time.monotonic', return_value=105):
            self.assertIsNone(self.task.is_main())
        self.task.back.assert_called_once_with(after_sleep=1.)
        confirm = Box(1100, 700, 100, 40, name='确认')
        self.text_boxes = [Box(600, 400, 500, 40, name='是否离开活动层？'), confirm]
        with patch('src.tasks.BaseGfTask.time.monotonic', return_value=107):
            self.assertIs(self.task.is_main(), False)
        self.task.click.assert_called_with(confirm, after_sleep=2)
        self.text_boxes = self.home_labels()
        self.assertIs(self.task.is_main(), True)

    def test_leave_prompt_lingering_after_confirm_is_not_clicked_again(self):
        confirm = Box(1100, 700, 100, 40, name='确认')
        self.text_boxes = [Box(600, 400, 500, 40, name='是否离开活动层？'), confirm]
        with patch('src.tasks.BaseGfTask.time.monotonic', return_value=100):
            self.task.is_main()
        with patch('src.tasks.BaseGfTask.time.monotonic', return_value=103):
            self.task.is_main()
        self.task.click.assert_called_once_with(confirm, after_sleep=2)
        self.task.back.assert_not_called()

    def test_exit_game_prompt_takes_priority_over_party_leave(self):
        cancel = Box(700, 700, 100, 40, name='取消')
        self.text_boxes = [Box(600, 400, 800, 70, name='当前处于派对中，是否离开活动层？'),
                           Box(1080, 738, 180, 40, name='离开活动层'), cancel,
                           Box(700, 400, 500, 40, name='是否退出游戏？')]
        self.assertIs(self.task.is_main(), False)
        self.task.click.assert_called_once_with(cancel, after_sleep=.5)
        self.task.back.assert_not_called()

    def test_exit_confirmation_blocks_background_home_and_only_cancels(self):
        cancel = Box(700, 700, 100, 40, name='取消')
        self.text_boxes = self.home_labels() + [
            Box(700, 400, 500, 40, name='是否退出游戏？'), cancel,
            Box(1100, 700, 100, 40, name='确认')]
        self.assertIs(self.task.is_main(), False)
        self.task.click.assert_called_once_with(cancel, after_sleep=.5)
        self.task.find_one.assert_not_called()
        self.task.wait_click_ocr.assert_not_called()
        self.task.back.assert_not_called()

    def test_normal_home_icons_still_recognized(self):
        self.task.find_one.return_value = Box(50, 50, 30, 30)
        self.assertIs(self.task.is_main(), True)
        self.assert_no_clicks()
        self.task.back.assert_not_called()

    def test_cancellation_propagates_from_recognition_click_and_capture(self):
        for exception_type in (TaskDisabledException, FinishedException):
            for operation in ('ocr', 'click', 'next_frame'):
                with self.subTest(exception=exception_type.__name__, operation=operation):
                    self.setUp()
                    self.text_boxes = [Box(700, 940, 500, 40, name='点击空白处关闭')]
                    cancellation = exception_type()
                    getattr(self.task, operation).side_effect = cancellation
                    with self.assertRaises(exception_type) as raised:
                        self.task.is_main()
                    self.assertIs(raised.exception, cancellation)
                    self.task.back.assert_not_called()


class TestStartGameAuthentication(unittest.TestCase):
    def test_interrupted_startup_keeps_client_open(self):
        from src.tasks.TestStartGame import TestStartGame
        task = TestStartGame(SimpleNamespace(scene=None, method=SimpleNamespace(width=1920, height=1080)), None)
        task.kill_all_related_processes = Mock()
        for reason in ('战斗回合', '资源仍在下载'):
            with self.subTest(reason=reason):
                pending = SessionStopException(reason)
                task.ensure_main = Mock(side_effect=pending)
                with self.assertRaises(SessionStopException) as caught:
                    task.run()
                self.assertIs(caught.exception, pending)
                task.kill_all_related_processes.assert_not_called()

    def test_manual_authentication_keeps_client_open(self):
        from src.tasks.SavedAccountMixin import SavedAccountLoginRequired
        from src.tasks.TestStartGame import TestStartGame
        task = TestStartGame(SimpleNamespace(scene=None, method=SimpleNamespace(width=1920, height=1080)), None)
        pending = SavedAccountLoginRequired('需要手动验证')
        task.ensure_main = Mock(side_effect=pending)
        task.kill_all_related_processes = Mock()
        with self.assertRaises(SavedAccountLoginRequired) as caught:
            task.run()
        self.assertIs(caught.exception, pending)
        task.kill_all_related_processes.assert_not_called()


if __name__ == '__main__':
    unittest.main()
