"""Real fork input methods with every OS input API blocked or recorded."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import win32con

from src.interaction.Gf2Interaction import Gf2Interaction


class TestConfiguredGf2Interaction(unittest.TestCase):
    """Exercise SDK window-selection handlers without constructing any GUI."""

    def manager(self, *, saved='Gf2Interaction'):
        from ok.device.DeviceManager import DeviceManager
        from src.config import config

        manager = SimpleNamespace(
            windows_capture_config=config['windows'],
            child_session_config=None,
            in_child_session=False,
            config={'interaction': saved, 'capture': 'WGC'},
            get_preferred_device=Mock(return_value={'device': 'windows'}),
            start=Mock(side_effect=AssertionError('Tests must not start capture or game input')),
        )
        manager.available_interaction_methods = lambda device=None: DeviceManager.available_interaction_methods(manager, device)
        manager._active_interaction = lambda: manager.config.get('interaction')
        manager._active_capture = lambda: manager.config.get('capture')
        return manager

    def test_sdk_window_refresh_lists_the_configured_custom_backend(self):
        manager = self.manager()
        methods = manager.available_interaction_methods({'device': 'windows'})
        self.assertIn('Gf2Interaction', methods)
        self.assertEqual(methods[0], 'Gf2Interaction')
        manager.start.assert_not_called()

    def test_sdk_selection_callback_passes_the_custom_class_unchanged(self):
        from ok.device.DeviceManager import DeviceManager

        manager = self.manager(saved='Genshin')
        manager.start = Mock()
        DeviceManager.set_interaction(manager, Gf2Interaction)
        self.assertIs(manager.win_interaction_class, Gf2Interaction)
        self.assertEqual(manager.config['interaction'], 'Gf2Interaction')
        manager.start.assert_called_once_with()

    def test_sdk_saved_backend_name_resolves_to_custom_class_from_the_list(self):
        from ok.device.DeviceManager import DeviceManager

        manager = self.manager(saved='Genshin')
        # Replace only the scheduling endpoint, never start a real device.
        manager.start = Mock()
        DeviceManager.set_interaction(manager, 'Gf2Interaction')
        self.assertIs(manager.win_interaction_class, Gf2Interaction)
        self.assertEqual(manager.config['interaction'], 'Gf2Interaction')
        manager.start.assert_called_once_with()
        manager.start.reset_mock()
        DeviceManager.set_interaction(manager, Gf2Interaction)
        manager.start.assert_not_called()


class TestGf2Interaction(unittest.TestCase):
    def setUp(self):
        forbidden = AssertionError('Tests must not send real mouse or keyboard input')
        for name in ('win32api.GetCursorPos', 'win32api.SetCursorPos',
                     'win32gui.PostMessage', 'win32gui.SetFocus',
                     'win32gui.SetForegroundWindow', 'win32gui.BringWindowToTop', 'SendInput'):
            self.enterContext(patch('ok.device.interaction_methods.genshin.' + name,
                                    side_effect=forbidden))
        self.events = []
        self.held = set()
        self.window = SimpleNamespace(
            hwnd=12345, top_hwnd=0, visible_monitors=[], to_handle_mute=True,
            is_foreground=Mock(return_value=False),
            bring_to_front=Mock(side_effect=forbidden))
        self.backend = Gf2Interaction(SimpleNamespace(), self.window)
        self.backend.user32 = SimpleNamespace(BlockInput=Mock(side_effect=forbidden))
        self.backend.operate = Mock(side_effect=forbidden)
        self.backend.post = Mock(side_effect=self.record_post)
        self.sleep = self.enterContext(patch('src.interaction.Gf2Interaction.time.sleep',
                                             side_effect=self.record_sleep))

    def record_post(self, message, key=0, data=0):
        self.events.append((message, key, data))
        if message == win32con.WM_KEYDOWN:
            self.held.add(key)
        elif message == win32con.WM_KEYUP:
            self.held.discard(key)

    def record_sleep(self, seconds):
        self.events.append(('wait', seconds, frozenset(self.held)))

    def key_events(self):
        return [event for event in self.events
                if event[0] in (win32con.WM_KEYDOWN, win32con.WM_KEYUP)]

    def activations(self):
        return [event[1] for event in self.events if event[0] == win32con.WM_ACTIVATE]

    def test_foreground_and_background_keys_never_move_pointer_and_hold_before_release(self):
        for foreground in (False, True):
            for key, vk in (('f', ord('F')), ('F2', win32con.VK_F2),
                            ('esc', win32con.VK_ESCAPE), ('m', ord('M')),
                            ('w', ord('W')), ('s', ord('S')), ('d', ord('D')),
                            ('space', win32con.VK_SPACE),
                            ('enter', win32con.VK_RETURN), ('tab', win32con.VK_TAB)):
                with self.subTest(foreground=foreground, key=key):
                    self.events.clear()
                    self.window.is_foreground.return_value = foreground
                    self.backend.send_key(key, down_time=.02)
                    duration = .2 if vk in self.backend.ui_keys else .02
                    activates = not foreground and vk not in self.backend.movement_keys
                    self.assertIn(('wait', duration, frozenset((vk,))), self.events)
                    self.assertEqual([event[0] for event in self.key_events()],
                                     [win32con.WM_KEYDOWN, win32con.WM_KEYUP])
                    self.assertFalse(any(event[0] == win32con.WM_CHAR for event in self.events))
                    self.assertEqual(self.activations(), [] if not activates else
                                     [win32con.WA_ACTIVE, win32con.WA_INACTIVE])
                    keys = self.key_events()
                    self.assertEqual(self.events, [
                        *([] if not activates else [
                            (win32con.WM_ACTIVATE, win32con.WA_ACTIVE, 0),
                            (win32con.WM_ACTIVATEAPP, 1, 0),
                            (win32con.WM_SETFOCUS, 0, 0), ('wait', .15, frozenset()),
                        ]),
                        keys[0], ('wait', duration, frozenset((vk,))), keys[1],
                        *([] if not activates else [
                            ('wait', .15, frozenset()),
                            (win32con.WM_KILLFOCUS, 0, 0),
                            (win32con.WM_ACTIVATEAPP, 0, 0),
                            (win32con.WM_ACTIVATE, win32con.WA_INACTIVE, 0),
                        ]),
                    ])
                    self.assertFalse(self.held)
                    self.assertFalse(self.backend._held_keys)
        self.backend.operate.assert_not_called()
        self.backend.user32.BlockInput.assert_not_called()
        self.window.bring_to_front.assert_not_called()

    def test_ui_minimum_preserves_longer_requested_duration(self):
        self.backend.send_key('f2', down_time=.35)
        self.assertIn(('wait', .35, frozenset((win32con.VK_F2,))), self.events)

    def test_movement_does_not_activate_or_keep_ui_focus_alive(self):
        self.backend.send_key_down('w')
        self.assertEqual([event[0] for event in self.events], [win32con.WM_KEYDOWN])
        self.window.is_foreground.assert_not_called()
        self.backend.send_key_down('f2')
        self.assertEqual(self.activations(), [win32con.WA_ACTIVE])
        self.backend.send_key_up('f2')
        self.assertEqual(self.activations(), [win32con.WA_ACTIVE, win32con.WA_INACTIVE])
        self.assertEqual(self.held, {ord('W')})
        self.events.clear()
        self.backend.send_key_up('w')
        self.assertEqual([event[0] for event in self.events], [win32con.WM_KEYUP])

    def test_movement_wait_failure_releases_without_focus_cleanup(self):
        for key in ('w', 's', 'd'):
            with self.subTest(key=key):
                self.events.clear()
                error = RuntimeError('movement wait failed')
                self.sleep.side_effect = error
                with self.assertRaises(RuntimeError) as raised:
                    self.backend.send_key(key, .15)
                self.assertIs(raised.exception, error)
                self.assertEqual([event[0] for event in self.events],
                                 [win32con.WM_KEYDOWN, win32con.WM_KEYUP])
                self.assertFalse(self.held)
                self.assertFalse(self.backend._public_keys)
        self.window.is_foreground.assert_not_called()

    def test_scan_codes_match_each_key_and_releases_preserve_the_scan(self):
        for key, vk, scan in (('esc', 0x1b, 0x01), ('m', 0x4d, 0x32),
                              ('f', 0x46, 0x21), ('F', 0x46, 0x21),
                              ('f2', 0x71, 0x3c), ('w', 0x57, 0x11),
                              ('s', 0x53, 0x1f), ('d', 0x44, 0x20)):
            with self.subTest(key=key):
                self.events.clear()
                self.backend.send_key(key)
                down = 1 | (scan << 16)
                self.assertEqual(self.key_events(), [
                    (win32con.WM_KEYDOWN, vk, down),
                    (win32con.WM_KEYUP, vk, down | 0xc0000000),
                ])

    def test_extended_scan_prefix_sets_separate_extended_bit(self):
        with patch('src.interaction.Gf2Interaction.win32api.MapVirtualKey', return_value=0xe04d) as map_key:
            self.backend.send_key('right')
        map_key.assert_called_once_with(win32con.VK_RIGHT, 4)
        self.assertEqual(self.key_events(), [
            (win32con.WM_KEYDOWN, win32con.VK_RIGHT, 0x014d0001),
            (win32con.WM_KEYUP, win32con.VK_RIGHT, 0xc14d0001),
        ])

    def test_public_down_up_supports_chords_and_sends_real_keyup(self):
        self.backend.send_key_down('alt')
        self.backend.send_key_down('f')
        self.assertEqual(self.held, {win32con.VK_MENU, ord('F')})
        self.backend.send_key_up('f')
        self.assertEqual(self.held, {win32con.VK_MENU})
        self.assertEqual(self.activations(), [win32con.WA_ACTIVE])
        self.backend.send_key_up('alt')
        self.assertFalse(self.held)
        self.assertEqual(self.activations(), [win32con.WA_ACTIVE, win32con.WA_INACTIVE])
        self.assertEqual(self.sleep.call_args_list, [call(.15), call(.15)])

    def test_wait_exception_releases_key_and_deactivates_without_swallowing(self):
        for error in (RuntimeError('wait failed'), SystemExit('shutdown')):
            with self.subTest(error=type(error).__name__):
                self.events.clear()
                def wait(seconds):
                    if self.held:
                        raise error
                    self.record_sleep(seconds)
                self.sleep.side_effect = wait
                with self.assertRaises(type(error)) as raised:
                    self.backend.send_key('f')
                self.assertIs(raised.exception, error)
                self.assertFalse(self.held)
                self.assertEqual(self.events[-1], (win32con.WM_ACTIVATE, win32con.WA_INACTIVE, 0))

    def test_partial_keydown_failure_still_releases_and_deactivates(self):
        error = RuntimeError('keydown failed after delivery')
        def post(message, key=0, data=0):
            self.record_post(message, key, data)
            if message == win32con.WM_KEYDOWN:
                raise error
        self.backend.post.side_effect = post
        with self.assertRaises(RuntimeError) as raised:
            self.backend.send_key('m')
        self.assertIs(raised.exception, error)
        self.assertFalse(self.held)
        self.assertEqual([event[0] for event in self.key_events()],
                         [win32con.WM_KEYDOWN, win32con.WM_KEYUP])
        self.assertEqual(self.activations(), [win32con.WA_ACTIVE, win32con.WA_INACTIVE])
        self.assertEqual(self.sleep.call_args_list, [call(.15), call(.15)])

    def test_partial_activation_failure_deactivates_without_pressing_key(self):
        error = RuntimeError('activation failed after delivery')
        def post(message, key=0, data=0):
            self.record_post(message, key, data)
            if message == win32con.WM_ACTIVATE and key == win32con.WA_ACTIVE:
                raise error
        self.backend.post.side_effect = post
        with self.assertRaises(RuntimeError) as raised:
            self.backend.send_key('f2')
        self.assertIs(raised.exception, error)
        self.assertEqual(self.key_events(), [])
        self.assertEqual(self.activations(), [win32con.WA_ACTIVE, win32con.WA_INACTIVE])
        self.assertTrue(self.window.to_handle_mute)

    def test_failure_of_each_activation_message_or_settle_cleans_entire_sequence(self):
        for failure in (win32con.WM_ACTIVATE, win32con.WM_ACTIVATEAPP,
                        win32con.WM_SETFOCUS, 'settle'):
            with self.subTest(failure=failure):
                self.events.clear()
                error = RuntimeError('background activation failed')
                def post(message, key=0, data=0):
                    self.record_post(message, key, data)
                    if message == failure and (message == win32con.WM_SETFOCUS or key == 1):
                        raise error
                self.backend.post.side_effect = post
                self.sleep.side_effect = error if failure == 'settle' else self.record_sleep
                with self.assertRaises(RuntimeError) as raised:
                    self.backend.send_key('f2')
                self.assertIs(raised.exception, error)
                self.assertEqual(self.key_events(), [])
                self.assertEqual(self.events[-3:], [
                    (win32con.WM_KILLFOCUS, 0, 0),
                    (win32con.WM_ACTIVATEAPP, 0, 0),
                    (win32con.WM_ACTIVATE, win32con.WA_INACTIVE, 0),
                ])
                self.assertTrue(self.window.to_handle_mute)

    def test_early_deactivation_error_does_not_skip_remaining_cleanup(self):
        for failure in (win32con.WM_KILLFOCUS, win32con.WM_ACTIVATEAPP):
            with self.subTest(failure=failure):
                self.events.clear()
                error = RuntimeError('background deactivation failed')
                def post(message, key=0, data=0):
                    self.record_post(message, key, data)
                    if message == failure and key == 0:
                        raise error
                self.backend.post.side_effect = post
                with self.assertRaises(RuntimeError) as raised:
                    self.backend.send_key('f2')
                self.assertIs(raised.exception, error)
                self.assertFalse(self.held)
                self.assertEqual(self.events[-3:], [
                    (win32con.WM_KILLFOCUS, 0, 0),
                    (win32con.WM_ACTIVATEAPP, 0, 0),
                    (win32con.WM_ACTIVATE, win32con.WA_INACTIVE, 0),
                ])
                self.assertTrue(self.window.to_handle_mute)

    def test_release_settle_failure_still_posts_all_cleanup_after_keyup(self):
        error = RuntimeError('keyup settle failed')
        def wait(seconds):
            self.record_sleep(seconds)
            if any(event[0] == win32con.WM_KEYUP for event in self.events):
                self.assertFalse(self.held)
                raise error
        self.sleep.side_effect = wait
        with self.assertRaises(RuntimeError) as raised:
            self.backend.send_key('esc')
        self.assertIs(raised.exception, error)
        self.assertEqual(self.events[-4:], [
            ('wait', .15, frozenset()),
            (win32con.WM_KILLFOCUS, 0, 0),
            (win32con.WM_ACTIVATEAPP, 0, 0),
            (win32con.WM_ACTIVATE, win32con.WA_INACTIVE, 0),
        ])
        self.assertEqual(self.events[-5][0], win32con.WM_KEYUP)
        self.assertTrue(self.window.to_handle_mute)

    def test_keyup_failure_still_deactivates_and_propagates_error(self):
        error = RuntimeError('keyup failed')
        def post(message, key=0, data=0):
            self.record_post(message, key, data)
            if message == win32con.WM_KEYUP:
                raise error
        self.backend.post.side_effect = post
        with self.assertRaises(RuntimeError) as raised:
            self.backend.send_key('esc')
        self.assertIs(raised.exception, error)
        self.assertEqual(self.events[-1], (win32con.WM_ACTIVATE, win32con.WA_INACTIVE, 0))
        self.assertFalse(self.backend._public_keys)

    def test_deactivation_failure_propagates_after_key_release(self):
        error = RuntimeError('deactivation failed')
        def post(message, key=0, data=0):
            self.record_post(message, key, data)
            if message == win32con.WM_ACTIVATE and key == win32con.WA_INACTIVE:
                raise error
        self.backend.post.side_effect = post
        with self.assertRaises(RuntimeError) as raised:
            self.backend.send_key('f2')
        self.assertIs(raised.exception, error)
        self.assertFalse(self.held)
        self.assertTrue(self.window.to_handle_mute)

    def test_keyup_failure_before_delivery_is_retained_for_shutdown_retry(self):
        error = RuntimeError('keyup rejected before delivery')
        reject_release = True
        def post(message, key=0, data=0):
            if message == win32con.WM_KEYUP and reject_release:
                raise error
            self.record_post(message, key, data)
        self.backend.post.side_effect = post
        with self.assertRaises(RuntimeError) as raised:
            self.backend.send_key('f2')
        self.assertIs(raised.exception, error)
        self.assertEqual(self.held, {win32con.VK_F2})
        self.assertIn(win32con.VK_F2, self.backend._held_keys)
        self.assertEqual([event[0] for event in self.key_events()], [win32con.WM_KEYDOWN])
        reject_release = False
        self.events.clear()
        self.backend.on_destroy()
        self.assertEqual([event[:2] for event in self.events], [(win32con.WM_KEYUP, win32con.VK_F2)])
        self.assertFalse(self.held)
        self.assertFalse(self.backend._held_keys)
        self.events.clear()
        self.backend.on_destroy()
        self.assertEqual(self.events, [])

    def test_direct_tap_releases_after_exception_without_extra_activation(self):
        error = RuntimeError('direct wait failed')
        self.sleep.side_effect = error
        with self.assertRaises(RuntimeError) as raised:
            self.backend.do_send_key('w', .25)
        self.assertIs(raised.exception, error)
        self.assertFalse(self.held)
        self.assertEqual(self.activations(), [])

    def test_direct_held_movement_uses_no_sleep_or_duration_floor(self):
        self.backend.do_send_key_down('w')
        self.assertEqual(self.held, {ord('W')})
        self.sleep.assert_not_called()
        self.backend.do_send_key_up('w')
        self.assertFalse(self.held)
        self.assertEqual(self.activations(), [])

    def test_destroy_releases_only_recorded_keys_without_focus_or_reactivation(self):
        self.backend.send_key_down('w')
        self.backend.send_key_down('f2')
        self.events.clear()
        self.window.is_foreground.reset_mock()
        self.backend.on_destroy()
        self.assertEqual([event[:2] for event in self.events], [
            (win32con.WM_KEYUP, win32con.VK_F2), (win32con.WM_KEYUP, ord('W')),
        ])
        self.assertFalse(self.held)
        self.events.clear()
        self.backend.on_destroy()
        self.backend.do_send_key_up('w')
        self.backend.send_key_up('f2')
        self.assertEqual(self.events, [])
        self.window.is_foreground.assert_not_called()
        self.window.bring_to_front.assert_not_called()
        with self.assertRaisesRegex(RuntimeError, '输入已关闭'):
            self.backend.send_key_down('m')
        self.assertEqual(self.events, [])

    def test_destroy_during_public_hold_does_not_send_extra_input_afterward(self):
        self.sleep.side_effect = lambda seconds: (self.backend.on_destroy()
                                                  if self.held else self.record_sleep(seconds))
        self.backend.send_key('f2')
        self.assertEqual(self.activations(), [win32con.WA_ACTIVE])
        self.assertEqual([event[0] for event in self.key_events()],
                         [win32con.WM_KEYDOWN, win32con.WM_KEYUP])
        self.assertFalse(self.held)

    def test_destroy_attempts_every_release_even_if_one_fails(self):
        self.backend.do_send_key_down('w')
        self.backend.do_send_key_down('d')
        error = RuntimeError('D release failed')
        def post(message, key=0, data=0):
            self.record_post(message, key, data)
            if key == ord('D'):
                raise error
        self.backend.post.side_effect = post
        self.events.clear()
        with self.assertRaises(RuntimeError) as raised:
            self.backend.on_destroy()
        self.assertIs(raised.exception, error)
        self.assertEqual([event[1] for event in self.events], [ord('D'), ord('W')])
        self.assertFalse(self.held)

    def test_invalid_duration_or_scan_cannot_press_key(self):
        for duration in (-1, float('nan'), float('inf'), '0.1'):
            with self.subTest(duration=duration):
                with self.assertRaises(ValueError):
                    self.backend.send_key('f', duration)
                self.assertEqual(self.events, [])
        with patch('src.interaction.Gf2Interaction.win32api.MapVirtualKey', return_value=0):
            with self.assertRaisesRegex(ValueError, '扫描码'):
                self.backend.send_key('m')
        self.assertEqual(self.key_events(), [])
        self.assertEqual(self.activations(), [win32con.WA_ACTIVE, win32con.WA_INACTIVE])


class TestGf2MouseClick(unittest.TestCase):
    """Exercise the actual click body, not a mocked do_click endpoint."""

    def setUp(self):
        forbidden = AssertionError('Tests must not send real mouse or keyboard input')
        for name in ('win32gui.PostMessage', 'win32gui.SetFocus',
                     'win32gui.SetForegroundWindow', 'win32gui.BringWindowToTop', 'SendInput'):
            self.enterContext(patch('ok.device.interaction_methods.genshin.' + name,
                                    side_effect=forbidden))
        self.events = []
        self.held = set()
        self.post_errors = {}
        self.sleep_errors = {}
        self.window = SimpleNamespace(
            hwnd=12345, top_hwnd=0, visible_monitors=[], to_handle_mute=True,
            is_foreground=Mock(return_value=False),
            bring_to_front=Mock(side_effect=forbidden))
        self.capture = SimpleNamespace(width=3838, height=2133,
                                       get_abs_cords=Mock(side_effect=lambda x, y: (x + 1, y + 24)))
        self.backend = Gf2Interaction(self.capture, self.window)
        self.backend.user32 = SimpleNamespace(BlockInput=Mock(side_effect=forbidden))
        self.backend.post = Mock(side_effect=self.record_post)
        self.backend.activate = Mock(side_effect=lambda: self.events.append(('activate',)))
        self.backend.deactivate = Mock(side_effect=lambda: self.events.append(('deactivate',)))
        self.cursor = (25, 60)
        self.get_cursor = self.enterContext(patch(
            'src.interaction.Gf2Interaction.win32api.GetCursorPos', side_effect=lambda: self.cursor))
        self.set_cursor = self.enterContext(patch(
            'src.interaction.Gf2Interaction.win32api.SetCursorPos',
            side_effect=self.position_cursor))
        self.enterContext(patch('src.interaction.Gf2Interaction.time.sleep', side_effect=self.record_sleep))

    def record_post(self, message, key=0, data=0):
        self.events.append(('post', message, key, data))
        if message in (win32con.WM_LBUTTONDOWN, win32con.WM_RBUTTONDOWN, win32con.WM_MBUTTONDOWN):
            self.held.add(message)
        elif message in (win32con.WM_LBUTTONUP, win32con.WM_RBUTTONUP, win32con.WM_MBUTTONUP):
            self.held.discard(message - 1)
        if message in self.post_errors:
            raise self.post_errors[message]

    def position_cursor(self, pos):
        self.events.append(('cursor', pos))
        self.cursor = pos

    def record_sleep(self, seconds):
        self.events.append(('wait', seconds, frozenset(self.held)))
        if seconds in self.sleep_errors:
            raise self.sleep_errors[seconds]

    def test_background_result_button_keeps_client_and_screen_coordinates_distinct(self):
        self.backend.click(1957, 1945, down_time=.04)
        packed = (1945 << 16) | 1957
        self.assertEqual(self.events, [
            ('activate',), ('cursor', (1958, 1969)), ('wait', .001, frozenset()),
            ('post', win32con.WM_MOUSEMOVE, 0, packed), ('wait', .05, frozenset()),
            ('post', win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, packed),
            ('wait', .12, frozenset((win32con.WM_LBUTTONDOWN,))),
            ('post', win32con.WM_LBUTTONUP, 0, packed), ('wait', .08, frozenset()),
            ('deactivate',), ('wait', .02, frozenset()), ('cursor', (25, 60)),
        ])
        self.assertEqual(self.capture.get_abs_cords.call_args_list,
                         [call(1957, 1945), call(1957, 1945)])
        self.backend.user32.BlockInput.assert_not_called()

    def test_foreground_uses_same_real_hold_without_activation_or_pointer_restore(self):
        self.window.is_foreground.return_value = True
        self.backend.click(120, 240, down_time=.04)
        self.assertIn(('wait', .12, frozenset((win32con.WM_LBUTTONDOWN,))), self.events)
        self.assertEqual(self.events[-1], ('wait', .08, frozenset()))
        self.set_cursor.assert_called_once_with((121, 264))
        self.get_cursor.assert_not_called()
        self.backend.activate.assert_not_called()
        self.backend.deactivate.assert_not_called()

    def test_all_three_buttons_hold_and_release_their_own_message(self):
        for name, down, mask, up in (
                ('left', win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, win32con.WM_LBUTTONUP),
                ('right', win32con.WM_RBUTTONDOWN, win32con.MK_RBUTTON, win32con.WM_RBUTTONUP),
                ('middle', win32con.WM_MBUTTONDOWN, win32con.MK_MBUTTON, win32con.WM_MBUTTONUP)):
            with self.subTest(button=name):
                self.events.clear()
                self.backend.do_click(120, 240, key=name)
                self.assertEqual(self.events[4:7], [
                    ('post', down, mask, (240 << 16) | 120),
                    ('wait', .12, frozenset((down,))),
                    ('post', up, 0, (240 << 16) | 120),
                ])
                self.assertFalse(self.held)

    def test_longer_requested_hold_is_preserved(self):
        self.backend.do_click(120, 240, down_time=.35)
        self.assertIn(('wait', .35, frozenset((win32con.WM_LBUTTONDOWN,))), self.events)

    def test_default_center_remains_a_client_coordinate(self):
        self.backend.do_click()
        packed = (round(2133 * .5) << 16) | round(3838 * .5)
        self.backend.post.assert_any_call(win32con.WM_MOUSEMOVE, 0, packed)
        self.capture.get_abs_cords.assert_not_called()
        self.set_cursor.assert_not_called()

    def test_invalid_duration_is_rejected_before_any_pointer_or_button_input(self):
        for duration in (-1, float('inf'), float('nan'), '0.2', None, True):
            with self.subTest(duration=duration):
                with self.assertRaises(ValueError):
                    self.backend.do_click(120, 240, down_time=duration)
        self.assertEqual(self.events, [])

    def test_unknown_button_is_rejected_before_input(self):
        for button in ('LEFT', 'other', None, []):
            with self.subTest(button=button):
                with self.assertRaises(ValueError):
                    self.backend.do_click(120, 240, key=button)
        self.assertEqual(self.events, [])

    def test_down_failure_still_releases_and_restores_background_pointer(self):
        error = RuntimeError('down delivery uncertain')
        self.post_errors[win32con.WM_LBUTTONDOWN] = error
        with self.assertRaises(RuntimeError) as caught:
            self.backend.click(120, 240)
        self.assertIs(caught.exception, error)
        self.backend.post.assert_any_call(win32con.WM_LBUTTONUP, 0, (240 << 16) | 120)
        self.assertEqual(self.events[-1], ('cursor', (25, 60)))

    def test_cancel_during_hold_releases_and_keeps_primary_despite_cleanup_failures(self):
        from ok.task.exceptions import TaskDisabledException
        error = TaskDisabledException()
        self.sleep_errors[.12] = error
        self.post_errors[win32con.WM_LBUTTONUP] = RuntimeError('up failed')
        self.sleep_errors[.08] = RuntimeError('release wait failed')
        self.backend.deactivate.side_effect = RuntimeError('deactivate failed')
        with self.assertRaises(TaskDisabledException) as caught:
            self.backend.click(120, 240)
        self.assertIs(caught.exception, error)
        self.backend.post.assert_any_call(win32con.WM_LBUTTONUP, 0, (240 << 16) | 120)
        self.assertTrue(any(note.startswith('Mouse cleanup') for note in error.__notes__))
        self.assertTrue(any(note.startswith('Input cleanup') for note in error.__notes__))
        self.assertEqual(self.events[-1], ('cursor', (25, 60)))

    def test_release_failure_propagates_after_pointer_cleanup(self):
        error = RuntimeError('up failed')
        self.post_errors[win32con.WM_LBUTTONUP] = error
        with self.assertRaises(RuntimeError) as caught:
            self.backend.click(120, 240)
        self.assertIs(caught.exception, error)
        self.assertIn(('wait', .08, frozenset()), self.events)
        self.assertEqual(self.events[-1], ('cursor', (25, 60)))

    def test_move_wait_failure_never_presses_and_still_restores_pointer(self):
        error = RuntimeError('move wait interrupted')
        self.sleep_errors[.05] = error
        with self.assertRaises(RuntimeError) as caught:
            self.backend.click(120, 240)
        self.assertIs(caught.exception, error)
        self.assertEqual(self.backend.post.call_args_list,
                         [call(win32con.WM_MOUSEMOVE, 0, (240 << 16) | 120)])
        self.assertEqual(self.events[-1], ('cursor', (25, 60)))

    def test_background_pointer_moved_by_user_during_click_is_not_rewound(self):
        for phase in (.12, .08, .02):
            with self.subTest(phase=phase):
                self.set_cursor.reset_mock()
                self.cursor = (25, 60)
                original_sleep = self.record_sleep
                def move_during_action(seconds):
                    original_sleep(seconds)
                    if seconds == phase:
                        self.cursor = (-820, 540)
                with patch('src.interaction.Gf2Interaction.time.sleep', side_effect=move_during_action):
                    self.backend.click(120, 240)
                self.set_cursor.assert_called_once_with((121, 264))
                self.assertEqual(self.cursor, (-820, 540))
                self.assertIsNone(self.backend._menu_pointer)

    def test_user_move_during_activation_becomes_the_immediate_click_return_position(self):
        self.backend.activate.side_effect = lambda: setattr(self, 'cursor', (-820, 540))
        self.backend.click(120, 240)
        self.assertEqual(self.set_cursor.call_args_list, [call((121, 264)), call((-820, 540))])

    def test_cancel_after_user_pointer_takeover_releases_without_rewinding(self):
        from ok.task.exceptions import TaskDisabledException
        cancelled = TaskDisabledException()
        original_sleep = self.record_sleep
        def cancel_during_hold(seconds):
            original_sleep(seconds)
            if seconds == .12:
                self.cursor = (-820, 540)
                raise cancelled
        with patch('src.interaction.Gf2Interaction.time.sleep', side_effect=cancel_during_hold):
            with self.assertRaises(TaskDisabledException) as caught:
                self.backend.click(120, 240)
        self.assertIs(caught.exception, cancelled)
        self.assertFalse(self.held)
        self.set_cursor.assert_called_once_with((121, 264))
        self.assertEqual(self.cursor, (-820, 540))
        self.assertIsNone(self.backend._menu_pointer)

    def test_background_default_center_click_does_not_claim_or_restore_desktop_pointer(self):
        self.backend.click()
        self.set_cursor.assert_not_called()
        self.assertIsNone(self.backend._menu_pointer)

    def test_partially_failed_pointer_positioning_preserves_error_and_releases_ownership(self):
        failure = RuntimeError('positioning failed after delivery')
        def position_then_fail(pos):
            self.position_cursor(pos)
            if pos == (121, 264):
                raise failure
        self.set_cursor.side_effect = position_then_fail
        with self.assertRaises(RuntimeError) as caught:
            self.backend.click(120, 240)
        self.assertIs(caught.exception, failure)
        self.assertEqual(self.cursor, (25, 60))
        self.assertFalse(self.held)
        self.assertIsNone(self.backend._menu_pointer)

    def test_scroll_keeps_sdk_action_but_does_not_restore_after_user_pointer_takeover(self):
        self.window.hwnd = 54321
        with patch('src.interaction.Gf2Interaction.scroll_in_foreground', return_value=None) as fg_scroll:
            self.backend.scroll(120, 240, -1)
        fg_scroll.assert_called_once_with(54321, 120, 240, -1)
        self.set_cursor.assert_not_called()
        self.assertIsNone(self.backend._menu_pointer)


class TestGf2PointerCleanup(unittest.TestCase):
    def setUp(self):
        self.window = SimpleNamespace(is_foreground=Mock(return_value=False), visible_monitors=[])
        self.backend = Gf2Interaction(SimpleNamespace(), self.window)
        self.backend.activate = Mock()
        self.backend.deactivate = Mock()
        self.backend.block_input = Mock()
        self.backend.unblock_input = Mock()
        self.backend.do_click = Mock(return_value='clicked')
        self.get_cursor = self.enterContext(patch(
            'src.interaction.Gf2Interaction.win32api.GetCursorPos', return_value=(25, 60)))
        self.set_cursor = self.enterContext(patch('src.interaction.Gf2Interaction.win32api.SetCursorPos'))
        self.enterContext(patch('src.interaction.Gf2Interaction.time.sleep'))

    def test_window_visibility_never_activates_game_or_moves_pointer(self):
        self.backend.post_interaction.activate = Mock(side_effect=AssertionError('Unexpected activation'))
        for visible in (True, False, True):
            self.backend.on_visible(visible)
        self.backend.activate.assert_not_called()
        self.backend.post_interaction.activate.assert_not_called()
        self.get_cursor.assert_not_called()
        self.set_cursor.assert_not_called()
        self.backend.block_input.assert_not_called()

    def test_foreground_menu_click_never_blocks_or_restores_pointer(self):
        self.window.is_foreground.return_value = True
        self.backend.click(120, 240)
        self.backend.do_click.assert_called_once()
        self.backend.activate.assert_not_called()
        self.backend.block_input.assert_not_called()
        self.get_cursor.assert_not_called()
        self.set_cursor.assert_not_called()

    def test_background_action_without_pointer_positioning_never_claims_pointer(self):
        self.backend.click(120, 240)
        self.backend.block_input.assert_not_called()
        self.backend.do_click.assert_called_once()
        self.backend.deactivate.assert_called_once()
        self.set_cursor.assert_not_called()
        self.backend.unblock_input.assert_not_called()

    def test_unpositioned_click_or_activation_failure_cleans_focus_without_pointer_write(self):
        for stage in ('activate', 'do_click', 'deactivate'):
            with self.subTest(stage=stage):
                error = RuntimeError(stage)
                failing = getattr(self.backend, stage)
                failing.side_effect = error
                with self.assertRaises(RuntimeError) as caught:
                    self.backend.click(120, 240)
                self.assertIs(caught.exception, error)
                self.set_cursor.assert_not_called()
                self.backend.block_input.assert_not_called()
                self.backend.unblock_input.assert_not_called()
                failing.side_effect = None
                self.set_cursor.reset_mock()
                self.backend.unblock_input.reset_mock()

    def test_unpositioned_action_does_not_access_pointer_setter(self):
        self.set_cursor.side_effect = RuntimeError('restore failed')
        self.backend.click(120, 240)
        self.set_cursor.assert_not_called()
        self.backend.block_input.assert_not_called()
        self.backend.unblock_input.assert_not_called()

    def test_sdk_block_request_is_ignored(self):
        self.backend.block_input.side_effect = AssertionError('must never lock input')
        self.backend.unblock_input.side_effect = AssertionError('no lock to release')
        action = Mock(return_value='done')
        self.assertEqual(self.backend.operate(action, block=True), 'done')
        action.assert_called_once()
        self.backend.block_input.assert_not_called()
        self.backend.unblock_input.assert_not_called()

    def test_cancel_before_pointer_positioning_never_rewinds_desktop(self):
        from ok.task.exceptions import TaskDisabledException
        self.backend.do_click.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            self.backend.click(120, 240)
        self.set_cursor.assert_not_called()
        self.backend.block_input.assert_not_called()
        self.backend.unblock_input.assert_not_called()

    def test_cleanup_errors_do_not_replace_task_cancellation(self):
        from ok.task.exceptions import TaskDisabledException
        cancelled = TaskDisabledException()
        self.backend.do_click.side_effect = cancelled
        self.backend.deactivate.side_effect = RuntimeError('deactivate failed')
        self.set_cursor.side_effect = RuntimeError('restore failed')
        with self.assertRaises(TaskDisabledException) as caught:
            self.backend.click(120, 240)
        self.assertIs(caught.exception, cancelled)
        self.set_cursor.assert_not_called()
        self.backend.block_input.assert_not_called()
        self.backend.unblock_input.assert_not_called()


if __name__ == '__main__':
    unittest.main()
