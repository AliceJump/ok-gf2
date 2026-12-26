"""Focus races and bounded menu recovery; all native input is mocked."""

import unittest
from unittest.mock import patch

import win32con

from src.interaction.Gf2Interaction import Gf2Interaction
from tests import TestGf2Interaction as input_fixtures


class TestGf2FocusRecovery(unittest.TestCase):
    def setUp(self):
        self.fixture = input_fixtures.TestGf2MouseClick()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.backend = self.fixture.backend
        self.window = self.fixture.window
        self.events = self.fixture.events
        # Unlike the pointer-ownership fixture, exercise the actual complete
        # activation and deactivation implementations, including their waits.
        self.backend.activate = Gf2Interaction.activate.__get__(self.backend)
        self.backend.deactivate = Gf2Interaction.deactivate.__get__(self.backend)
        self.post_hook = lambda *_: None
        self.sleep_hook = lambda *_: None
        self.backend.post.side_effect = self.post
        self.enterContext(patch('src.interaction.Gf2Interaction.time.sleep', side_effect=self.sleep))
        self.enterContext(patch('src.interaction.Gf2Interaction.win32api.MapVirtualKey',
                                side_effect=lambda key, _: key))

    def post(self, message, key=0, data=0):
        self.fixture.record_post(message, key, data)
        self.post_hook(message, key, data)

    def sleep(self, seconds):
        self.fixture.record_sleep(seconds)
        self.sleep_hook(seconds)

    def messages(self):
        return [event[1:3] for event in self.events if event[0] == 'post']

    @staticmethod
    def active():
        return [(win32con.WM_ACTIVATEAPP, 1),
                (win32con.WM_ACTIVATE, win32con.WA_ACTIVE), (win32con.WM_SETFOCUS, 0)]

    @staticmethod
    def inactive():
        return [(win32con.WM_ACTIVATE, win32con.WA_INACTIVE),
                (win32con.WM_ACTIVATEAPP, 0), (win32con.WM_KILLFOCUS, 0)]

    def test_normal_background_menu_uses_complete_symmetric_focus_messages(self):
        self.backend.click(120, 240)
        self.assertEqual(self.messages()[:3], self.active())
        self.assertEqual(self.messages()[-3:], self.inactive())
        self.assertEqual(self.events[-1], ('cursor', (25, 60)))
        self.backend.user32.BlockInput.assert_not_called()

    def test_activity_scope_is_idle_nested_and_cleared_after_cancellation(self):
        from ok.task.exceptions import TaskDisabledException
        with self.assertRaises(TaskDisabledException):
            with self.backend.activity_input_scope():
                with self.backend.activity_input_scope():
                    self.assertEqual(self.backend._activity_input_depth, 2)
                    self.assertFalse(self.backend.has_pending_input())
                    self.assertEqual(self.events, [])
                self.assertEqual(self.backend._activity_input_depth, 1)
                raise TaskDisabledException()
        self.assertEqual(self.backend._activity_input_depth, 0)
        self.assertEqual(self.events, [])
        self.backend.send_key('f2')
        self.assertNotIn((win32con.WM_KEYDOWN, win32con.VK_MENU), self.messages())

    def test_pending_input_includes_each_owned_state_but_not_idle_scope(self):
        self.assertFalse(self.backend.has_pending_input())
        for field, value in (('_held_keys', {ord('F'): 1}), ('_public_keys', {ord('F')}),
                             ('_activity_movement', object()), ('_keyboard_active', True),
                             ('_activity_alt_owned', True), ('_menu_pointer', {})):
            with self.subTest(field=field):
                previous = getattr(self.backend, field)
                setattr(self.backend, field, value)
                self.assertTrue(self.backend.has_pending_input())
                setattr(self.backend, field, previous)
        with self.backend.activity_input_scope():
            self.assertFalse(self.backend.has_pending_input())
            self.backend.send_key_down('f2')
            self.assertTrue(self.backend.has_pending_input())
            self.backend.send_key_up('f2')
            self.assertFalse(self.backend.has_pending_input())

    def test_activity_inputs_release_alt_before_blur_without_an_unlocked_active_wait(self):
        for action in ('f', 'f2', 'esc', 'click', 'movement'):
            with self.subTest(action=action):
                self.events.clear()
                self.fixture.cursor = (25, 60)
                active = False
                captured = []

                def post(message, key, _):
                    nonlocal active
                    if message == win32con.WM_ACTIVATE:
                        active = key != win32con.WA_INACTIVE

                def settle(seconds):
                    if active and win32con.VK_MENU not in self.backend._held_keys:
                        captured.append(('active wait without Alt', seconds))
                        # Model the reported Unity recentering during an
                        # unprotected activation wait; never use a real cursor.
                        self.fixture.cursor = (960, 540)

                self.post_hook, self.sleep_hook = post, settle
                with self.backend.activity_input_scope():
                    if action == 'click':
                        self.backend.click(120, 240)
                    elif action == 'movement':
                        token = self.backend.begin_activity_movement()
                        self.backend.do_send_key_down('w')
                        self.backend.do_send_key_up('w')
                        self.backend.end_activity_movement(token)
                    else:
                        self.backend.send_key(action)
                self.assertEqual(captured, [])
                self.assertEqual(self.fixture.cursor, (25, 60))
                messages = self.messages()
                self.assertEqual(messages[:4], self.active() + [(win32con.WM_KEYDOWN, win32con.VK_MENU)])
                self.assertEqual(messages[-4:], [(win32con.WM_KEYUP, win32con.VK_MENU)] + self.inactive())
                release_at = next(i for i, event in enumerate(self.events)
                                  if event[:3] == ('post', win32con.WM_KEYUP, win32con.VK_MENU))
                # No wait, pointer reposition or new input in the window that
                # can make Unity recapture the desktop mouse.
                self.assertEqual(self.events[release_at + 1][:3],
                                 ('post', win32con.WM_ACTIVATE, win32con.WA_INACTIVE))
                self.assertFalse(self.backend._held_keys)
                self.assertFalse(self.backend._activity_alt_owned)

    def test_activity_foreground_ui_does_not_add_alt_or_synthetic_focus(self):
        self.window.is_foreground.return_value = True
        with self.backend.activity_input_scope():
            self.backend.send_key('f2')
            self.backend.send_key('esc')
            self.backend.click(120, 240)
        self.assertNotIn((win32con.WM_KEYDOWN, win32con.VK_MENU), self.messages())
        self.assertFalse(any(msg == win32con.WM_ACTIVATE for msg, _ in self.messages()))

    def test_game_that_ignores_inactive_keyup_does_not_keep_synthetic_alt(self):
        # Model the relevant transport gap, not Unity's unobserved runtime:
        # posted UP after focus loss can be ignored even though PostMessage
        # returns successfully. Local ownership alone cannot detect that.
        focused = False
        game_keys = set()

        def receive(message, key, _):
            nonlocal focused
            if message == win32con.WM_SETFOCUS:
                focused = True
            elif message == win32con.WM_KILLFOCUS:
                focused = False
            elif focused and message == win32con.WM_KEYDOWN:
                game_keys.add(key)
            elif focused and message == win32con.WM_KEYUP:
                game_keys.discard(key)

        self.post_hook = receive
        with self.backend.activity_input_scope():
            self.backend.send_key('f2')
            self.backend.click(120, 240)
        self.assertEqual(game_keys, set())
        self.assertFalse(self.backend.has_pending_input())

    def test_activity_background_public_key_and_nested_menu_share_one_guard(self):
        with self.backend.activity_input_scope():
            self.backend.send_key_down('alt')
            self.backend.click(120, 240)
            self.assertIn(win32con.VK_MENU, self.backend._held_keys)
            self.assertNotIn((win32con.WM_KILLFOCUS, 0), self.messages())
            self.backend.send_key_up('alt')
        self.assertEqual(self.messages().count((win32con.WM_KEYDOWN, win32con.VK_MENU)), 1)
        self.assertEqual(self.messages().count((win32con.WM_SETFOCUS, 0)), 1)
        self.assertEqual(self.messages()[-4:], [(win32con.WM_KEYUP, win32con.VK_MENU)] + self.inactive())
        self.assertFalse(self.backend._held_keys)

    def test_activity_guard_does_not_release_a_borrowed_public_alt(self):
        self.backend.send_key_down('alt')
        with self.backend.activity_input_scope():
            self.backend.send_key('f2')
        self.assertIn(win32con.VK_MENU, self.backend._held_keys)
        self.assertNotIn((win32con.WM_KEYUP, win32con.VK_MENU), self.messages())
        self.backend.send_key_up('alt')

    def test_failed_key_release_blocks_recovery_input_before_scope_exit(self):
        for key in (win32con.VK_F2, win32con.VK_MENU):
            with self.subTest(key=key):
                self.events.clear()
                failure = RuntimeError('KEYUP rejected before delivery')

                def post(message, vk=0, data=0):
                    if message == win32con.WM_KEYUP and vk == key:
                        raise failure
                    self.post(message, vk, data)

                self.backend.post.side_effect = post
                with self.backend.activity_input_scope():
                    with self.assertRaises(RuntimeError) as caught:
                        self.backend.send_key('f2')
                    self.assertIs(caught.exception, failure)
                    before = list(self.events)
                    for retry in (lambda: self.backend.send_key('esc'),
                                  lambda: self.backend.click(120, 240),
                                  self.backend.recover_stalled_menu,
                                  self.backend.begin_activity_movement):
                        with self.assertRaises(RuntimeError):
                            retry()
                        self.assertEqual(self.events, before)
                    self.assertTrue(self.backend.has_pending_input())
                    # Restore the mocked transport before leaving the scope.
                    # F2 is not owned by the Alt guard and needs its own retry.
                    self.backend.post.side_effect = self.post
                    if key == win32con.VK_F2:
                        self.backend.do_send_key_up('f2')
                self.assertFalse(self.backend.has_pending_input())

    def test_activity_cancel_and_focus_cleanup_failure_still_release_alt(self):
        from ok.task.exceptions import TaskDisabledException
        error = TaskDisabledException()
        self.fixture.sleep_errors[.2] = error
        self.fixture.post_errors[win32con.WM_KILLFOCUS] = RuntimeError('focus cleanup failed')
        with self.backend.activity_input_scope(), self.assertRaises(TaskDisabledException) as caught:
            self.backend.send_key('f2')
        self.assertIs(caught.exception, error)
        self.assertFalse(self.backend._held_keys)
        self.assertEqual(self.messages()[-4:], [(win32con.WM_KEYUP, win32con.VK_MENU)] + self.inactive())

    def test_activity_menu_failure_releases_button_focus_and_alt(self):
        error = RuntimeError('button down failed after delivery')
        self.fixture.post_errors[win32con.WM_LBUTTONDOWN] = error
        with self.backend.activity_input_scope(), self.assertRaises(RuntimeError) as caught:
            self.backend.click(120, 240)
        self.assertIs(caught.exception, error)
        self.assertIn((win32con.WM_LBUTTONUP, 0), self.messages())
        self.assertEqual(self.messages()[-4:], [(win32con.WM_KEYUP, win32con.VK_MENU)] + self.inactive())
        self.assertFalse(self.backend._held_keys)
        self.assertEqual(self.fixture.cursor, (25, 60))

    def test_activity_takeover_keeps_real_focus_and_releases_owned_alt(self):
        for action in ('f2', 'click', 'recovery'):
            with self.subTest(action=action):
                self.events.clear()
                self.window.is_foreground.return_value = False
                self.sleep_hook = lambda sec: setattr(self.window.is_foreground, 'return_value', True) if sec == .15 else None
                with self.backend.activity_input_scope():
                    if action == 'click':
                        self.backend.click(120, 240)
                    elif action == 'recovery':
                        self.backend.recover_stalled_menu()
                    else:
                        self.backend.send_key(action)
                messages = self.messages()
                active_at = messages.index((win32con.WM_SETFOCUS, 0))
                self.assertNotIn((win32con.WM_KILLFOCUS, 0), messages[active_at:])
                self.assertEqual(messages[-1], (win32con.WM_KEYUP, win32con.VK_MENU))
                self.assertFalse(self.backend._held_keys)
                self.assertFalse(self.backend._activity_alt_owned)

    def test_activity_shutdown_releases_ui_key_then_alt_then_focus(self):
        with self.backend.activity_input_scope():
            self.backend.send_key_down('f2')
            self.events.clear()
            self.backend.on_destroy()
        self.assertEqual(self.messages(), [(win32con.WM_KEYUP, win32con.VK_F2),
                                          (win32con.WM_KEYUP, win32con.VK_MENU)] + self.inactive())
        self.assertFalse(self.backend._held_keys)

    def test_activity_scope_retries_failed_alt_release_without_hiding_original_error(self):
        for persistent in (False, True):
            with self.subTest(persistent=persistent):
                self.events.clear()
                attempts = 0
                failure = RuntimeError('Alt KEYUP rejected before delivery')

                def post(message, key=0, data=0):
                    nonlocal attempts
                    if message == win32con.WM_KEYUP and key == win32con.VK_MENU:
                        attempts += 1
                        if persistent or attempts == 1:
                            raise failure
                    self.post(message, key, data)

                self.backend.post.side_effect = post
                with self.assertRaises(RuntimeError) as caught:
                    with self.backend.activity_input_scope():
                        self.backend.send_key('f2')
                self.assertIs(caught.exception, failure)
                self.assertEqual(attempts, 3 if persistent else 2)
                self.assertEqual(self.backend._activity_alt_owned, persistent)
                self.assertEqual(win32con.VK_MENU in self.backend._held_keys, persistent)
                self.assertEqual(self.backend.has_pending_input(), persistent)
                self.assertEqual(self.backend._activity_input_depth, 0)
                if persistent:
                    self.assertTrue(failure.__notes__)
                    self.backend.post.side_effect = self.post
                    self.backend._release_activity_alt()
                self.assertFalse(self.backend._held_keys)

    def test_menu_foreground_takeover_during_hold_skips_blur_and_restore(self):
        self.sleep_hook = lambda sec: setattr(self.window.is_foreground, 'return_value', True) if sec == .12 else None
        self.backend.click(120, 240)
        self.assertNotIn((win32con.WM_KILLFOCUS, 0), self.messages())
        self.fixture.set_cursor.assert_called_once_with((121, 264))

    def test_menu_takeover_during_release_delay_skips_blur(self):
        def takeover(seconds):
            if seconds == .15 and (win32con.WM_LBUTTONUP, 0) in self.messages():
                self.window.is_foreground.return_value = True
        self.sleep_hook = takeover
        self.backend.click(120, 240)
        self.assertNotIn((win32con.WM_KILLFOCUS, 0), self.messages())
        self.fixture.set_cursor.assert_called_once_with((121, 264))

    def test_takeover_after_deactivation_but_before_pointer_restore_skips_restore(self):
        self.sleep_hook = lambda sec: setattr(self.window.is_foreground, 'return_value', True) if sec == .02 else None
        self.backend.click(120, 240)
        self.assertEqual(self.messages()[-3:], self.inactive())
        self.fixture.set_cursor.assert_called_once_with((121, 264))

    def test_ui_key_takeover_during_hold_or_release_never_blurs_real_foreground(self):
        for phase in ('hold', 'release'):
            with self.subTest(phase=phase):
                self.events.clear()
                self.window.is_foreground.return_value = False
                def takeover(seconds):
                    released = (win32con.WM_KEYUP, win32con.VK_F2) in self.messages()
                    if (phase == 'hold' and seconds == .2) or (phase == 'release' and released and seconds == .15):
                        self.window.is_foreground.return_value = True
                self.sleep_hook = takeover
                self.backend.send_key('f2')
                self.assertNotIn((win32con.WM_KILLFOCUS, 0), self.messages())
                self.assertFalse(self.backend._held_keys)
                self.assertFalse(self.backend._keyboard_active)

    def test_activity_takeover_during_release_delay_skips_old_pointer_restore(self):
        session = self.backend.begin_activity_movement()
        self.backend.do_send_key_down('w')
        self.backend.do_send_key_up('w')
        self.sleep_hook = lambda _: setattr(self.window.is_foreground, 'return_value', True)
        self.backend.end_activity_movement(session)
        self.assertNotIn((win32con.WM_KILLFOCUS, 0), self.messages())
        self.fixture.set_cursor.assert_not_called()
        self.assertIsNone(self.backend._activity_movement)

    def test_takeover_inside_inactive_sequence_gets_one_complete_reactivation(self):
        self.post_hook = lambda message, *_: setattr(self.window.is_foreground, 'return_value', True) if message == win32con.WM_KILLFOCUS else None
        self.backend.click(120, 240)
        self.assertEqual(self.messages()[-6:], self.inactive() + self.active())
        self.fixture.set_cursor.assert_called_once_with((121, 264))

    def test_switching_back_during_corrective_activation_ends_inactive_without_loop(self):
        self.post_hook = lambda message, *_: setattr(self.window.is_foreground, 'return_value', True) if message == win32con.WM_KILLFOCUS else None
        def switch_back(seconds):
            if seconds == .15 and self.messages().count((win32con.WM_SETFOCUS, 0)) == 2:
                self.window.is_foreground.return_value = False
                self.post_hook = lambda *_: None
        self.sleep_hook = switch_back
        self.backend.click(120, 240)
        self.assertEqual(self.messages()[-9:], self.inactive() + self.active() + self.inactive())
        self.assertEqual(self.messages().count((win32con.WM_SETFOCUS, 0)), 2)
        self.assertEqual(self.events[-1], ('cursor', (25, 60)))

    def test_activity_corrective_activation_releases_new_alt_before_second_blur(self):
        kills = 0

        def switch(message, key, _):
            nonlocal kills
            if message == win32con.WM_KILLFOCUS:
                kills += 1
                if kills == 1:
                    self.window.is_foreground.return_value = True
            elif message == win32con.WM_SETFOCUS and kills == 1:
                # User switches away before corrective focus settles; the
                # activity guard acquires Alt again during that activation.
                self.window.is_foreground.return_value = False

        self.post_hook = switch
        with self.backend.activity_input_scope():
            self.backend.send_key('f2')
        messages = self.messages()
        self.assertEqual(kills, 2)
        self.assertEqual(messages.count((win32con.WM_KEYDOWN, win32con.VK_MENU)), 2)
        for index, message in enumerate(messages):
            if message == (win32con.WM_ACTIVATE, win32con.WA_INACTIVE):
                self.assertEqual(messages[index - 1], (win32con.WM_KEYUP, win32con.VK_MENU))
        self.assertFalse(self.backend.has_pending_input())

    def test_background_recovery_releases_only_game_inputs_and_finishes_inactive(self):
        self.assertTrue(self.backend.recover_stalled_menu())
        expected_keys = sorted(self.backend.ui_keys | self.backend.movement_keys) + [win32con.VK_MENU]
        releases = [(win32con.WM_KEYUP, key) for key in expected_keys]
        releases += [(msg, 0) for msg in (win32con.WM_LBUTTONUP, win32con.WM_RBUTTONUP, win32con.WM_MBUTTONUP)]
        self.assertEqual(self.messages(), releases + self.inactive() + self.active() + self.inactive())
        self.assertEqual([e[1] for e in self.events if e[0] == 'wait'], [.08, .05, .15, .15])
        self.fixture.set_cursor.assert_not_called()
        self.fixture.get_cursor.assert_not_called()
        self.backend.user32.BlockInput.assert_not_called()
        self.assertTrue(self.window.to_handle_mute)

    def test_foreground_recovery_preserves_real_active_state_without_pointer_movement(self):
        self.window.is_foreground.return_value = True
        self.assertTrue(self.backend.recover_stalled_menu())
        self.assertEqual(self.messages()[-6:], self.inactive() + self.active())
        self.fixture.set_cursor.assert_not_called()
        self.fixture.get_cursor.assert_not_called()
        self.assertTrue(self.window.to_handle_mute)

    def test_recovery_refuses_closed_movement_and_any_owned_key_session(self):
        for field, value in (('_keyboard_closed', True), ('_activity_movement', object()),
                             ('_held_keys', {ord('W'): 1}), ('_public_keys', {ord('F')}),
                             ('_keyboard_active', True)):
            with self.subTest(field=field):
                previous = getattr(self.backend, field)
                setattr(self.backend, field, value)
                with self.assertRaises(RuntimeError):
                    self.backend.recover_stalled_menu()
                setattr(self.backend, field, previous)
        self.assertEqual(self.events, [])
        self.fixture.get_cursor.assert_not_called()

    def test_recovery_includes_previously_sent_additional_key_and_last_mouse_coordinate(self):
        self.backend.do_send_key_down('e')
        self.backend.do_send_key_up('e')
        self.backend._last_mouse_position = (240 << 16) | 120
        self.events.clear()
        self.backend.recover_stalled_menu()
        self.assertIn((win32con.WM_KEYUP, ord('E')), self.messages())
        self.backend.post.assert_any_call(win32con.WM_LBUTTONUP, 0, (240 << 16) | 120)

    def test_failed_release_still_attempts_all_other_releases_and_background_cleanup(self):
        error = RuntimeError('uncertain keyup delivery')
        self.fixture.post_errors[win32con.WM_KEYUP] = error
        with self.assertRaises(RuntimeError) as caught:
            self.backend.recover_stalled_menu()
        self.assertIs(caught.exception, error)
        self.assertEqual(sum(msg == win32con.WM_KEYUP for msg, _ in self.messages()), 8)
        self.assertIn((win32con.WM_MBUTTONUP, 0), self.messages())
        self.assertEqual(self.messages()[-3:], self.inactive())
        self.fixture.set_cursor.assert_not_called()

    def test_cancel_in_reset_gap_reactivates_real_foreground_and_preserves_cancel(self):
        from ok.task.exceptions import TaskDisabledException
        self.window.is_foreground.return_value = True
        error = TaskDisabledException()
        self.fixture.sleep_errors[.05] = error
        with self.assertRaises(TaskDisabledException) as caught:
            self.backend.recover_stalled_menu()
        self.assertIs(caught.exception, error)
        self.assertEqual(self.messages()[-6:], self.inactive() + self.active())
        self.fixture.set_cursor.assert_not_called()
        self.assertTrue(self.window.to_handle_mute)

    def test_failed_activation_still_attempts_every_stage_and_restores_foreground(self):
        self.window.is_foreground.return_value = True
        error = RuntimeError('activation failed')
        self.post_hook = lambda msg, key, _: (_ for _ in ()).throw(error) if msg == win32con.WM_ACTIVATE and key == 1 else None
        with self.assertRaises(RuntimeError) as caught:
            self.backend.recover_stalled_menu()
        self.assertIs(caught.exception, error)
        self.assertEqual(self.messages()[-6:], self.active() + self.active())
        self.assertTrue(self.window.to_handle_mute)

    def test_unknown_focus_after_activation_still_revokes_background_state_without_cursor_guess(self):
        error = RuntimeError('window focus unavailable')
        def lose_query(seconds):
            if seconds == .15:
                self.window.is_foreground.side_effect = error
        self.sleep_hook = lose_query
        with self.assertRaises(RuntimeError) as caught:
            self.backend.recover_stalled_menu()
        self.assertIs(caught.exception, error)
        self.assertEqual(self.messages()[-3:], self.inactive())
        self.fixture.set_cursor.assert_not_called()
        self.assertTrue(self.window.to_handle_mute)

    def test_background_recovery_becoming_foreground_leaves_active_without_old_restore(self):
        self.sleep_hook = lambda sec: setattr(self.window.is_foreground, 'return_value', True) if sec == .05 else None
        self.backend.recover_stalled_menu()
        self.assertEqual(self.messages()[-3:], self.active())
        self.fixture.set_cursor.assert_not_called()

    def test_foreground_recovery_becoming_background_finishes_inactive(self):
        self.window.is_foreground.return_value = True
        self.sleep_hook = lambda sec: setattr(self.window.is_foreground, 'return_value', False) if sec == .15 else None
        self.backend.recover_stalled_menu()
        self.assertEqual(self.messages()[-3:], self.inactive())
        self.fixture.set_cursor.assert_not_called()

    def test_recovery_cancel_and_cleanup_failure_preserve_original_exception(self):
        from ok.task.exceptions import TaskDisabledException
        error = TaskDisabledException()
        self.fixture.sleep_errors[.08] = error
        self.fixture.post_errors[win32con.WM_KILLFOCUS] = RuntimeError('deactivation failed')
        self.fixture.set_cursor.side_effect = RuntimeError('restore failed')
        with self.assertRaises(TaskDisabledException) as caught:
            self.backend.recover_stalled_menu()
        self.assertIs(caught.exception, error)
        self.assertEqual(self.messages()[-3:], self.inactive())
        self.assertTrue(any('Menu recovery cleanup' in note for note in error.__notes__))
        self.assertTrue(self.window.to_handle_mute)

    def test_background_focus_then_visible_resyncs_foreground_once_after_alt_release(self):
        alt_states = iter([True, True, False, False])
        with patch.object(self.backend, '_physical_alt_down', side_effect=lambda: next(alt_states, False)):
            self.backend.click(120, 240)
            self.assertTrue(self.backend._synthetic_focus_dirty)
            self.events.clear()
            self.fixture.set_cursor.reset_mock()
            self.window.is_foreground.return_value = True
            self.backend._run_foreground_resync()
        messages = self.messages()
        self.assertIn((win32con.WM_KEYUP, win32con.VK_MENU), messages)
        self.assertEqual(messages[-6:], self.inactive() + self.active())
        self.assertFalse(self.backend._synthetic_focus_dirty)
        self.fixture.set_cursor.assert_not_called()
        # A subsequent foreground visibility event is a no-op once clean.
        self.events.clear()
        self.backend.on_visible(True)
        self.backend._run_foreground_resync()
        self.assertEqual(self.events, [])

    def test_background_focus_then_foreground_click_resyncs_once_before_clicking(self):
        with patch.object(self.backend, '_physical_alt_down', return_value=False):
            self.backend.click(120, 240)
            self.assertTrue(self.backend._synthetic_focus_dirty)
            self.events.clear()
            self.window.is_foreground.return_value = True
            self.backend.click(200, 300)
            messages = self.messages()
            self.assertIn((win32con.WM_KEYUP, win32con.VK_MENU), messages)
            down_at = messages.index((win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON))
            self.assertEqual(messages[down_at - 7:down_at - 1], self.inactive() + self.active())
            self.assertFalse(self.backend._synthetic_focus_dirty)
            # Second foreground click sends no synthetic focus messages at all.
            self.events.clear()
            self.backend.click(220, 320)
            self.assertFalse(any(msg in (win32con.WM_ACTIVATE, win32con.WM_SETFOCUS, win32con.WM_KILLFOCUS)
                                 for msg, _ in self.messages()))

    def test_foreground_resync_aborts_cleanly_if_user_switches_away_mid_resync(self):
        with patch.object(self.backend, '_physical_alt_down', return_value=False):
            self.backend.click(120, 240)
            self.events.clear()
            self.window.is_foreground.return_value = True
            self.sleep_hook = lambda sec: setattr(self.window.is_foreground, 'return_value', False) if sec == .05 else None
            self.assertFalse(self.backend._resync_foreground_locked())
        self.assertEqual(self.messages()[-3:], self.inactive())
        self.assertTrue(self.backend._synthetic_focus_dirty)


if __name__ == '__main__':
    unittest.main()
