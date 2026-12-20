"""Movement ownership and cleanup with every native input operation mocked."""

import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import win32con

from src.interaction.Gf2Interaction import Gf2Interaction


class TestGf2MovementSession(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.held = set()
        self.cursor = (-423, 168)
        forbidden = AssertionError('A test must never emit native game or desktop input')
        for name in ('win32gui.PostMessage', 'win32gui.SetFocus',
                     'win32gui.SetForegroundWindow', 'win32gui.BringWindowToTop', 'SendInput'):
            self.enterContext(patch('ok.device.interaction_methods.genshin.' + name,
                                    side_effect=forbidden))
        self.clip = self.enterContext(patch(
            'ok.device.interaction_methods.genshin.win32api.ClipCursor',
            side_effect=forbidden, create=True))
        self.get_cursor = self.enterContext(patch(
            'src.interaction.Gf2Interaction.win32api.GetCursorPos',
            side_effect=lambda: self.record('save', self.cursor) or self.cursor))
        self.set_cursor = self.enterContext(patch(
            'src.interaction.Gf2Interaction.win32api.SetCursorPos',
            side_effect=lambda value: self.record('restore', value)))
        self.sleep = self.enterContext(patch(
            'src.interaction.Gf2Interaction.time.sleep',
            side_effect=lambda seconds: self.record('wait', seconds)))
        self.enterContext(patch('src.interaction.Gf2Interaction.win32api.MapVirtualKey',
                                side_effect=lambda key, _: {ord('W'): 0x11, ord('S'): 0x1f,
                                                          ord('D'): 0x20}.get(key, 0x21)))
        self.enterContext(patch('src.interaction.Gf2Interaction.win32api.VkKeyScan',
                                side_effect=lambda key: ord(key.upper())))
        self.window = SimpleNamespace(hwnd=12345, top_hwnd=0, visible_monitors=[],
                                      to_handle_mute=True,
                                      is_foreground=Mock(return_value=False),
                                      bring_to_front=Mock(side_effect=forbidden))
        self.backend = Gf2Interaction(SimpleNamespace(), self.window)
        self.backend.post = Mock(side_effect=self.post)
        self.backend.user32 = SimpleNamespace(BlockInput=Mock(side_effect=forbidden))
        # Movement uses focus messages only. SDK activation and pointer actions
        # are forbidden so a regression cannot hide behind a successful mock.
        for method in ('activate', 'deactivate', 'do_click', 'do_scroll',
                       'move', 'move_mouse_relative'):
            setattr(self.backend, method, Mock(side_effect=forbidden))

    def record(self, *event):
        self.events.append(event)

    def post(self, message, key=0, data=0):
        self.record('post', message, key)
        if message == win32con.WM_KEYDOWN:
            self.held.add(key)
        elif message == win32con.WM_KEYUP:
            self.held.discard(key)

    def messages(self):
        return [event[1:] for event in self.events if event[0] == 'post']

    def assert_no_mouse_lock_or_extra_action(self):
        self.backend.user32.BlockInput.assert_not_called()
        self.clip.assert_not_called()
        self.window.bring_to_front.assert_not_called()
        for method in ('activate', 'deactivate', 'do_click', 'do_scroll',
                       'move', 'move_mouse_relative'):
            getattr(self.backend, method).assert_not_called()

    def test_background_hold_activates_once_and_never_positions_desktop_pointer(self):
        session = self.backend.begin_activity_movement()
        self.backend.do_send_key_down('w')
        # Recognition and waiting keep the same session and never restore the
        # pointer into the game while W is still held.
        self.assertEqual(self.held, {ord('W'), win32con.VK_MENU})
        self.set_cursor.assert_not_called()
        self.get_cursor.assert_not_called()
        self.backend.do_send_key_up('w')
        self.backend.end_activity_movement(session)
        self.assertEqual(self.messages(), [
            (win32con.WM_ACTIVATE, win32con.WA_ACTIVE),
            (win32con.WM_ACTIVATEAPP, 1), (win32con.WM_SETFOCUS, 0),
            (win32con.WM_KEYDOWN, win32con.VK_MENU),
            (win32con.WM_KEYDOWN, ord('W')), (win32con.WM_KEYUP, ord('W')),
            (win32con.WM_KEYUP, win32con.VK_MENU),
            (win32con.WM_KILLFOCUS, 0), (win32con.WM_ACTIVATEAPP, 0),
            (win32con.WM_ACTIVATE, win32con.WA_INACTIVE),
        ])
        self.assertEqual(self.messages()[-1], (win32con.WM_ACTIVATE, win32con.WA_INACTIVE))
        self.set_cursor.assert_not_called()
        self.assertFalse(self.held)
        self.assertTrue(self.window.to_handle_mute)
        self.assert_no_mouse_lock_or_extra_action()

    def test_foreground_hold_uses_only_direction_key_without_pointer_or_activation(self):
        self.window.is_foreground.return_value = True
        session = self.backend.begin_activity_movement()
        self.backend.do_send_key_down('s')
        self.backend.do_send_key_up('s')
        self.backend.end_activity_movement(session)
        self.assertEqual(self.messages(), [(win32con.WM_KEYDOWN, ord('S')),
                                          (win32con.WM_KEYUP, ord('S'))])
        self.get_cursor.assert_not_called()
        self.set_cursor.assert_not_called()
        self.sleep.assert_not_called()
        self.assert_no_mouse_lock_or_extra_action()

    def test_partial_activation_failure_cleans_every_delivered_focus_stage(self):
        for stage in (win32con.WM_ACTIVATE, win32con.WM_ACTIVATEAPP, win32con.WM_SETFOCUS):
            with self.subTest(stage=stage):
                self.events.clear()
                self.set_cursor.reset_mock()
                failure = RuntimeError('activation rejected after delivery')

                def failed_post(message, key=0, data=0):
                    self.post(message, key, data)
                    if message == stage and (message == win32con.WM_SETFOCUS or key == 1):
                        raise failure

                self.backend.post.side_effect = failed_post
                with self.assertRaises(RuntimeError) as caught:
                    self.backend.begin_activity_movement()
                self.assertIs(caught.exception, failure)
                self.assertEqual(self.messages()[-3:], [
                    (win32con.WM_KILLFOCUS, 0), (win32con.WM_ACTIVATEAPP, 0),
                    (win32con.WM_ACTIVATE, win32con.WA_INACTIVE)])
                self.assertFalse(any(message == win32con.WM_KEYDOWN for message, _ in self.messages()))
                self.set_cursor.assert_not_called()
                self.assertIsNone(self.backend._activity_movement)
                self.assertTrue(self.window.to_handle_mute)

    def test_activation_wait_failure_still_deactivates_without_pointer_restore(self):
        failure = RuntimeError('activation wait failed')
        self.sleep.side_effect = failure
        with self.assertRaises(RuntimeError) as caught:
            self.backend.begin_activity_movement()
        self.assertIs(caught.exception, failure)
        self.assertIn((win32con.WM_KILLFOCUS, 0), self.messages())
        self.set_cursor.assert_not_called()
        self.assertIsNone(self.backend._activity_movement)

    def test_activation_error_never_attempts_a_desktop_pointer_restore(self):
        primary = RuntimeError('focus delivery failed')
        restore_error = RuntimeError('pointer restore failed')

        def failed_post(message, key=0, data=0):
            self.post(message, key, data)
            if message == win32con.WM_SETFOCUS:
                raise primary

        self.backend.post.side_effect = failed_post
        self.set_cursor.side_effect = restore_error
        with self.assertRaises(RuntimeError) as caught:
            self.backend.begin_activity_movement()
        self.assertIs(caught.exception, primary)
        self.set_cursor.assert_not_called()
        self.assertIsNone(self.backend._activity_movement)

    def test_deactivation_failure_never_rewinds_pointer_or_repeats_cleanup(self):
        session = self.backend.begin_activity_movement()
        failure = RuntimeError('deactivation failed')

        def failed_post(message, key=0, data=0):
            self.post(message, key, data)
            if message == win32con.WM_KILLFOCUS:
                raise failure

        self.backend.post.side_effect = failed_post
        with self.assertRaises(RuntimeError) as caught:
            self.backend.end_activity_movement(session)
        self.assertIs(caught.exception, failure)
        self.assertEqual(self.messages()[-4:], [(win32con.WM_KEYUP, win32con.VK_MENU),
                                              (win32con.WM_KILLFOCUS, 0),
                                              (win32con.WM_ACTIVATEAPP, 0),
                                              (win32con.WM_ACTIVATE, win32con.WA_INACTIVE)])
        self.set_cursor.assert_not_called()
        before = list(self.events)
        self.backend.end_activity_movement(session)
        self.assertEqual(self.events, before)

    def test_movement_cleanup_does_not_need_a_pointer_setter(self):
        session = self.backend.begin_activity_movement()
        failure = RuntimeError('pointer restore failed')
        self.set_cursor.side_effect = failure
        self.backend.end_activity_movement(session)
        self.assertEqual(self.messages()[-4:], [(win32con.WM_KEYUP, win32con.VK_MENU),
                                              (win32con.WM_KILLFOCUS, 0),
                                              (win32con.WM_ACTIVATEAPP, 0),
                                              (win32con.WM_ACTIVATE, win32con.WA_INACTIVE)])
        self.assertTrue(self.window.to_handle_mute)
        self.assertIsNone(self.backend._activity_movement)
        self.backend.end_activity_movement(session)
        self.set_cursor.assert_not_called()

    def test_nested_and_unrelated_tokens_cannot_steal_ownership(self):
        session = self.backend.begin_activity_movement()
        before = list(self.events)
        with self.assertRaises(RuntimeError):
            self.backend.begin_activity_movement()
        self.backend.end_activity_movement(None)
        self.backend.end_activity_movement(object())
        self.backend.end_activity_movement((object(), self.cursor))
        self.assertEqual(self.events, before)
        self.assertIs(self.backend._activity_movement, session)
        self.backend.end_activity_movement(session)
        self.set_cursor.assert_not_called()

    def test_existing_raw_key_blocks_new_session_before_any_pointer_action(self):
        self.backend.do_send_key_down('d')
        before = list(self.events)
        with self.assertRaises(RuntimeError):
            self.backend.begin_activity_movement()
        self.assertEqual(self.events, before)
        self.get_cursor.assert_not_called()
        self.backend.do_send_key_up('d')

    def test_movement_session_does_not_snapshot_the_desktop_pointer(self):
        self.get_cursor.side_effect = RuntimeError('desktop pointer unavailable')
        session = self.backend.begin_activity_movement()
        self.backend.end_activity_movement(session)
        self.get_cursor.assert_not_called()
        self.set_cursor.assert_not_called()
        self.assertIsNone(self.backend._activity_movement)

    def test_active_movement_rejects_menu_and_public_key_before_any_action(self):
        session = self.backend.begin_activity_movement()
        before = list(self.events)
        action = Mock()
        with self.assertRaises(RuntimeError):
            self.backend.operate(action, block=True)
        action.assert_not_called()
        for key in ('w', 'f2'):
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                self.backend.send_key_down(key)
        self.assertEqual(self.events, before)
        self.backend.end_activity_movement(session)

    def test_destroy_releases_direction_then_alt_before_focus_without_pointer_write(self):
        session = self.backend.begin_activity_movement()
        self.backend.do_send_key_down('w')
        self.backend.do_send_key_down('d')
        self.events.clear()
        self.backend.on_destroy()
        self.assertEqual(self.messages()[:2], [(win32con.WM_KEYUP, ord('D')),
                                              (win32con.WM_KEYUP, ord('W'))])
        self.assertEqual(self.messages()[-4:], [(win32con.WM_KEYUP, win32con.VK_MENU),
                                              (win32con.WM_KILLFOCUS, 0),
                                              (win32con.WM_ACTIVATEAPP, 0),
                                              (win32con.WM_ACTIVATE, win32con.WA_INACTIVE)])
        self.assertFalse(self.held)
        before = list(self.events)
        self.backend.end_activity_movement(session)
        self.backend.on_destroy()
        self.assertEqual(self.events, before)
        self.set_cursor.assert_not_called()
        with self.assertRaises(RuntimeError):
            self.backend.begin_activity_movement()
        self.assertEqual(self.events, before)

    def test_destroy_cleanup_survives_keyup_failure_and_keeps_original_error(self):
        session = self.backend.begin_activity_movement()
        self.backend.do_send_key_down('w')
        key_error = RuntimeError('key release failed')

        def failed_post(message, key=0, data=0):
            self.post(message, key, data)
            if message == win32con.WM_KEYUP:
                raise key_error

        self.backend.post.side_effect = failed_post
        self.set_cursor.side_effect = RuntimeError('restore failed too')
        with self.assertRaises(RuntimeError) as caught:
            self.backend.on_destroy()
        self.assertIs(caught.exception, key_error)
        self.assertEqual(self.messages()[-3:], [(win32con.WM_ACTIVATE, win32con.WA_INACTIVE),
                                              (win32con.WM_KEYUP, win32con.VK_MENU),
                                              (win32con.WM_KEYUP, win32con.VK_MENU)])
        self.set_cursor.assert_not_called()
        self.assertFalse(any('restore failed too' in note for note in getattr(key_error, '__notes__', ())))
        self.assertIsNone(self.backend._activity_movement)
        self.backend.end_activity_movement(session)
        self.set_cursor.assert_not_called()

    def test_user_foregrounds_game_during_hold_prevents_stale_pointer_restore(self):
        session = self.backend.begin_activity_movement()
        self.backend.do_send_key_down('w')
        self.window.is_foreground.return_value = True
        self.backend.do_send_key_up('w')
        self.events.clear()
        self.backend.end_activity_movement(session)
        self.assertEqual(self.events, [('post', win32con.WM_KEYUP, win32con.VK_MENU)])
        self.set_cursor.assert_not_called()
        self.assertIsNone(self.backend._activity_movement)

    def test_user_keeps_game_background_and_moves_mouse_during_hold(self):
        session = self.backend.begin_activity_movement()
        self.backend.do_send_key_down('w')
        self.cursor = (1800, 960)
        self.backend.do_send_key_up('w')
        self.backend.end_activity_movement(session)
        self.get_cursor.assert_not_called()
        self.set_cursor.assert_not_called()
        self.assertEqual(self.cursor, (1800, 960))
        self.assertFalse(self.held)

    def test_shutdown_during_background_hold_does_not_rewind_users_new_position(self):
        self.backend.begin_activity_movement()
        self.backend.do_send_key_down('s')
        self.backend.do_send_key_down('alt')
        self.cursor = (1800, 960)
        self.backend.on_destroy()
        self.set_cursor.assert_not_called()
        self.assertEqual(self.cursor, (1800, 960))
        self.assertFalse(self.held)
        self.assertIsNone(self.backend._activity_movement)

    def test_unknown_current_focus_revokes_activation_without_guessing_pointer_position(self):
        session = self.backend.begin_activity_movement()
        failure = RuntimeError('window state unavailable')
        self.window.is_foreground.side_effect = failure
        with self.assertRaises(RuntimeError) as caught:
            self.backend.end_activity_movement(session)
        self.assertIs(caught.exception, failure)
        self.assertEqual(self.messages()[-4:], [
            (win32con.WM_KEYUP, win32con.VK_MENU),
            (win32con.WM_KILLFOCUS, 0), (win32con.WM_ACTIVATEAPP, 0),
            (win32con.WM_ACTIVATE, win32con.WA_INACTIVE)])
        self.set_cursor.assert_not_called()
        self.assertIsNone(self.backend._activity_movement)

    def test_foreground_session_moved_to_background_never_restores_unsaved_pointer(self):
        self.window.is_foreground.return_value = True
        session = self.backend.begin_activity_movement()
        self.backend.do_send_key_down('s')
        self.window.is_foreground.return_value = False
        self.backend.do_send_key_up('s')
        self.backend.end_activity_movement(session)
        self.assertEqual(self.messages(), [(win32con.WM_KEYDOWN, ord('S')),
                                          (win32con.WM_KEYUP, ord('S'))])
        self.get_cursor.assert_not_called()
        self.set_cursor.assert_not_called()

    def test_hold_does_not_keep_backend_lock_from_shutdown_thread(self):
        session = self.backend.begin_activity_movement()
        self.backend.do_send_key_down('w')
        completed = threading.Event()
        errors = []

        def shutdown():
            try:
                self.backend.on_destroy()
            except BaseException as error:
                errors.append(error)
            finally:
                completed.set()

        worker = threading.Thread(target=shutdown, daemon=True)
        worker.start()
        self.assertTrue(completed.wait(1), 'A hold must not own the backend lock throughout travel')
        worker.join(1)
        self.assertEqual(errors, [])
        self.assertFalse(self.held)
        self.backend.end_activity_movement(session)
        self.set_cursor.assert_not_called()

    def test_menu_and_new_movement_cannot_interleave_pointer_transactions(self):
        menu_started = threading.Event()
        release_menu = threading.Event()
        begin_started = threading.Event()
        begin_finished = threading.Event()
        sessions = []
        errors = []
        # Retain real operate locking and cleanup, with all native actions
        # mocked. The foreground menu needs no cursor save of its own.
        self.window.is_foreground.return_value = True

        def menu_action():
            menu_started.set()
            if not release_menu.wait(2):
                raise AssertionError('Test menu release was not signalled')

        def menu():
            try:
                self.backend.operate(menu_action)
            except BaseException as error:
                errors.append(error)

        def begin():
            begin_started.set()
            try:
                sessions.append(self.backend.begin_activity_movement())
            except BaseException as error:
                errors.append(error)
            finally:
                begin_finished.set()

        menu_worker = threading.Thread(target=menu, daemon=True)
        begin_worker = threading.Thread(target=begin, daemon=True)
        menu_worker.start()
        try:
            self.assertTrue(menu_started.wait(1))
            begin_worker.start()
            self.assertTrue(begin_started.wait(1))
            self.assertFalse(begin_finished.wait(.05), 'Movement began inside an unfinished menu transaction')
        finally:
            release_menu.set()
            menu_worker.join(1)
            if begin_worker.ident is not None:
                begin_worker.join(1)
        self.assertTrue(begin_finished.is_set())
        self.assertEqual(errors, [])
        self.assertEqual(len(sessions), 1)
        self.backend.end_activity_movement(sessions[0])


if __name__ == '__main__':
    unittest.main()
