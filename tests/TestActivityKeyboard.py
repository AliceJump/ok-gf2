"""Exercise the fork's key-message backend with all OS input mocked."""

from contextlib import contextmanager
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import win32con

from ok.task.exceptions import FinishedException, TaskDisabledException
from src.interaction.Gf2Interaction import Gf2Interaction
from src.tasks.ActivityCornerNavigationMixin import ActivityCornerNavigationMixin
from src.tasks.ActivityContinuousInputMixin import _ActivityHoldInterrupted, _ActivityUserTakeover
from src.tasks.ActivityNavigationMixin import _ActivityNavigationFailed


def movement_messages(key, background):
    alt_down = [(win32con.WM_KEYDOWN, win32con.VK_MENU)] if background else []
    alt_up = [(win32con.WM_KEYUP, win32con.VK_MENU)] if background else []
    return [*alt_down, (win32con.WM_KEYDOWN, key), (win32con.WM_KEYUP, key), *alt_up]


class KeyboardFlow(ActivityCornerNavigationMixin):
    def __init__(self, *, background=False):
        window = SimpleNamespace(hwnd=12345, top_hwnd=0, visible_monitors=[],
                                 to_handle_mute=background,
                                 is_foreground=Mock(return_value=not background))
        self.backend = Gf2Interaction(SimpleNamespace(), window)
        self.events = []
        self.held = set()
        self.sdk_checks = 0
        self.cancel_on_check = None
        self.cancelled = TaskDisabledException()
        self.now = 0.0
        self.released = threading.Event()
        self.backend.post = Mock(side_effect=self.post)
        self.backend.post_interaction.post = Mock(side_effect=self.post)
        self.backend.operate = Mock(side_effect=AssertionError('Cursor-restoring operate is forbidden'))
        self.backend.user32 = SimpleNamespace(BlockInput=Mock(side_effect=AssertionError('Input blocking is forbidden')))
        for method in ('activate', 'deactivate'):
            setattr(self.backend, method, Mock(side_effect=AssertionError('Movement focus is forbidden: ' + method)))
        self.owner = SimpleNamespace(_enabled=True, paused=False)
        self.executor = SimpleNamespace(interaction=self.backend, reset_scene=Mock(),
                                        paused=False, current_task=self.owner, exit_event=threading.Event())
        self.executor.pause = Mock(side_effect=lambda: setattr(self.executor, 'paused', True))
        self.sleep = Mock(side_effect=self.sdk_sleep)

    def post(self, message, key=0, data=0, **_):
        self.events.append(('post', message, key))
        if message == win32con.WM_KEYDOWN:
            self.held.add(key)
        elif message == win32con.WM_KEYUP:
            self.held.discard(key)
            if not self.held:
                self.released.set()

    def sdk_sleep(self, seconds):
        # SDK sleep blocks while paused. It must only run after key release.
        if self.held:
            raise AssertionError('SDK pause/cancel wait entered with a held movement key')
        self.sdk_checks += 1
        self.events.append(('sdk_check', seconds))
        if self.sdk_checks == self.cancel_on_check:
            raise self.cancelled

    def hold_sleep(self, seconds):
        self.events.append(('hold', seconds, bool(self.held & self.backend.movement_keys)))
        self.now += seconds

    @contextmanager
    def clock(self, sleep=None):
        def wait(seconds):
            if self.held & self.backend.movement_keys:
                (sleep or self.hold_sleep)(seconds)
            else:
                # Activation and Alt-only settling are not route travel. The
                # backend suite separately checks activation wait durations.
                self.events.append(('activation_wait', seconds))
        with patch('src.tasks.ActivityContinuousInputMixin.time.monotonic', side_effect=lambda: self.now), \
             patch('src.tasks.ActivityContinuousInputMixin.time.sleep', side_effect=wait):
            yield


class TestActivityKeyboard(unittest.TestCase):
    def setUp(self):
        # No test may reach any real pointer or keyboard output API.
        self.pointer = self.enterContext(patch(
            'ok.device.interaction_methods.genshin.win32api.SetCursorPos',
            side_effect=AssertionError('Activity holds must not position the desktop mouse')))
        self.pointer_read = self.enterContext(patch(
            'ok.device.interaction_methods.genshin.win32api.GetCursorPos',
            side_effect=AssertionError('Activity holds must not snapshot a stale desktop position')))
        # Even an expected cancellation must not swallow an unexpected pointer
        # write as a cleanup exception. Enforce the new contract for every case.
        self.addCleanup(self.pointer.assert_not_called)
        self.addCleanup(self.pointer_read.assert_not_called)
        self.enterContext(patch('ok.device.interaction_methods.genshin.win32gui.PostMessage',
                                side_effect=AssertionError('Unmocked OS key output')))
        self.enterContext(patch('ok.device.interaction_methods.genshin.SendInput',
                                side_effect=AssertionError('Unmocked OS input')))
        for name in ('SetFocus', 'SetForegroundWindow', 'BringWindowToTop'):
            self.enterContext(patch('ok.device.interaction_methods.genshin.win32gui.' + name,
                                    side_effect=AssertionError('Must not change system focus')))

    def assert_finished_session(self, flow, *, deactivations=1):
        """Focus/key lifecycle still completes, without borrowing the cursor."""
        self.pointer_read.assert_not_called()
        self.pointer.assert_not_called()
        self.assertIsNone(flow.backend._activity_movement)
        messages = [event[1:] for event in flow.events if event[0] == 'post']
        for message in ((win32con.WM_KILLFOCUS, 0), (win32con.WM_ACTIVATEAPP, 0),
                        (win32con.WM_ACTIVATE, win32con.WA_INACTIVE)):
            self.assertEqual(messages.count(message), deactivations)
        if deactivations:
            self.assertTrue(flow.backend.hwnd_window.to_handle_mute)

    def test_background_input_is_scoped_to_hold_without_desktop_pointer_access(self):
        for background in (False, True):
            with self.subTest(background=background):
                flow = KeyboardFlow(background=background)
                self.pointer.reset_mock()
                self.pointer_read.reset_mock()
                with flow.clock():
                    flow._corner_key('w', .25)
                holds = [event for event in flow.events if event[0] == 'hold']
                self.assertAlmostEqual(sum(event[1] for event in holds), .25)
                self.assertTrue(all(event[2] for event in holds))
                self.assertFalse(flow.held)
                self.assertGreaterEqual(flow.sdk_checks, 1)
                flow.backend.operate.assert_not_called()
                activations = [event[2] for event in flow.events
                               if event[0] == 'post' and event[1] == win32con.WM_ACTIVATE]
                self.assertEqual(activations, [win32con.WA_ACTIVE, win32con.WA_INACTIVE] if background else [])
                messages = [event[1:] for event in flow.events if event[0] == 'post']
                expected = [
                    *([(win32con.WM_ACTIVATE, win32con.WA_ACTIVE),
                       (win32con.WM_ACTIVATEAPP, 1), (win32con.WM_SETFOCUS, 0)] if background else []),
                    *movement_messages(ord('W'), background),
                    *([(win32con.WM_KILLFOCUS, 0), (win32con.WM_ACTIVATEAPP, 0),
                       (win32con.WM_ACTIVATE, win32con.WA_INACTIVE)] if background else []),
                ]
                self.assertEqual(messages, expected)
                self.assert_finished_session(flow, deactivations=int(background))
                flow.backend.user32.BlockInput.assert_not_called()

    def test_short_tap_still_holds_before_keyup(self):
        flow = KeyboardFlow()
        with flow.clock():
            flow._corner_key('d', .15)
        held_at = max(i for i, event in enumerate(flow.events) if event[0] == 'hold')
        released_at = next(i for i, event in enumerate(flow.events)
                           if event[0] == 'post' and event[1] == win32con.WM_KEYUP)
        self.assertLess(held_at, released_at)
        self.assertAlmostEqual(flow.now, .15)

    def test_cancel_before_keydown_sends_no_movement(self):
        flow = KeyboardFlow()
        flow.cancel_on_check = 1
        with self.assertRaises(TaskDisabledException) as raised:
            flow._corner_key('w', .25)
        self.assertIs(raised.exception, flow.cancelled)
        flow.backend.post.assert_not_called()
        self.assertFalse(flow.held)

    def test_interrupt_during_hold_always_releases_and_preserves_exception(self):
        for background in (False, True):
            with self.subTest(background=background):
                flow = KeyboardFlow(background=background)
                def interrupt_held_wait(seconds):
                    if flow.held & flow.backend.movement_keys:
                        raise flow.cancelled
                with patch('src.tasks.ActivityContinuousInputMixin.time.sleep', side_effect=interrupt_held_wait):
                    with self.assertRaises(TaskDisabledException) as raised:
                        flow._corner_key('s', .25)
                self.assertIs(raised.exception, flow.cancelled)
                self.assertFalse(flow.held)
                messages = [event[1] for event in flow.events if event[0] == 'post']
                self.assertIn(win32con.WM_KEYUP, messages)
                self.assertEqual(flow.events[-1], ('post', win32con.WM_ACTIVATE, win32con.WA_INACTIVE)
                                 if background else ('post', win32con.WM_KEYUP, ord('S')))

    def test_cancellation_after_pulse_is_seen_only_after_release(self):
        flow = KeyboardFlow()
        flow.cancel_on_check = 2
        with flow.clock():
            with self.assertRaises(TaskDisabledException) as raised:
                flow._corner_key('w', .25)
        self.assertIs(raised.exception, flow.cancelled)
        self.assertFalse(flow.held)
        self.assertTrue(any(event[0] == 'post' and event[1] == win32con.WM_KEYUP for event in flow.events))

    def test_unsupported_backend_cannot_emit_keys(self):
        flow = KeyboardFlow()
        unsupported = SimpleNamespace(do_send_key_down=Mock(), do_send_key_up=Mock(), activate=Mock())
        flow.executor.interaction = unsupported
        with self.assertRaises(_ActivityNavigationFailed):
            flow._corner_key('w', .25)
        unsupported.do_send_key_down.assert_not_called()
        unsupported.activate.assert_not_called()

    def test_invalid_directions_and_durations_cannot_emit_keys(self):
        for key, duration in (('a', .2), ('f', .2), ('w', 0), ('w', -.1), ('w', .51), ('w', float('nan'))):
            with self.subTest(key=key, duration=duration):
                flow = KeyboardFlow()
                with self.assertRaises(ValueError):
                    flow._corner_key(key, duration)
                flow.backend.post.assert_not_called()
                flow.backend.post_interaction.post.assert_not_called()

    def test_ten_second_hold_keeps_movement_and_background_alt_down_through_capture_checks(self):
        for background in (False, True):
            with self.subTest(background=background):
                flow = KeyboardFlow(background=background)
                # Child modules can be disabled individually while the parent
                # daily task owns execution; check the SDK's current task.
                flow._enabled = False
                observed = []
                with flow.clock(), flow._corner_hold_key('w') as hold:
                    hold.wait(10)
                    for _ in range(3):
                        hold.checkpoint()
                        observed.append((flow.now, frozenset(flow.held)))
                        hold.wait(1)
                held_keys = frozenset((ord('W'), win32con.VK_MENU) if background else (ord('W'),))
                self.assertEqual(observed, [(10, held_keys), (11, held_keys), (12, held_keys)])
                messages = [event[1:] for event in flow.events if event[0] == 'post'
                            and event[1] in (win32con.WM_KEYDOWN, win32con.WM_KEYUP)]
                self.assertEqual(messages, movement_messages(ord('W'), background))
                self.assertFalse(flow.held)
                self.assertEqual(flow.sdk_checks, 2)
                self.assertIsNone(flow._corner_active_hold)

    def test_sdk_pause_releases_during_wait_and_never_represses_after_resume(self):
        for owner_pause in (False, True):
            with self.subTest(task_pause=owner_pause):
                flow = KeyboardFlow(background=True)
                def pause(seconds):
                    flow.hold_sleep(seconds)
                    setattr(flow.owner if owner_pause else flow.executor, 'paused', True)
                with flow.clock(pause):
                    with self.assertRaises(_ActivityHoldInterrupted):
                        with flow._corner_hold_key('w') as hold:
                            hold.wait(10)
                self.assertFalse(flow.held)
                self.assertLessEqual(flow.now, .02)
                flow.owner.paused = flow.executor.paused = False
                with self.assertRaises(_ActivityHoldInterrupted):
                    hold.checkpoint()
                self.assertEqual(sum(event[0] == 'post' and event[1] == win32con.WM_KEYDOWN
                                     for event in flow.events), 2)
                self.assertEqual(flow.sdk_checks, 1)

    def test_watcher_releases_while_capture_blocks_for_pause_cancel_or_exit(self):
        for interruption in ('executor_pause', 'task_pause', 'cancel', 'task_switch', 'exit'):
            for background in (False, True):
                with self.subTest(interruption=interruption, background=background):
                    flow = KeyboardFlow(background=background)
                    error = (TaskDisabledException if interruption in ('cancel', 'task_switch') else
                             FinishedException if interruption == 'exit' else _ActivityHoldInterrupted)
                    with self.assertRaises(error):
                        with flow._corner_hold_key('w') as hold:
                            if interruption == 'executor_pause':
                                flow.executor.paused = True
                            elif interruption == 'task_pause':
                                flow.owner.paused = True
                            elif interruption == 'cancel':
                                flow.owner._enabled = False
                            elif interruption == 'task_switch':
                                flow.executor.current_task = SimpleNamespace(_enabled=True, paused=False)
                            else:
                                flow.executor.exit_event.set()
                            # Model a capture/SDK wait that cannot call the
                            # hold's checkpoints. Only the watcher can release.
                            self.assertTrue(flow.released.wait(1))
                            self.assertFalse(flow.held)
                            flow.executor.paused = flow.owner.paused = False
                            hold.checkpoint()
                    keyups = [event for event in flow.events if event[0] == 'post'
                              and event[1] == win32con.WM_KEYUP]
                    self.assertEqual([event[2] for event in keyups],
                                     [ord('W'), win32con.VK_MENU] if background else [ord('W')])
                    deactivations = [event for event in flow.events if event[0] == 'post'
                                     and event[1:] == (win32con.WM_ACTIVATE, win32con.WA_INACTIVE)]
                    self.assertEqual(len(deactivations), int(background))
                    self.assertFalse(hold._worker.is_alive())

    def test_foreground_takeover_releases_and_pauses_while_capture_is_blocked(self):
        flow = KeyboardFlow(background=True)
        capture_entered = threading.Event()
        finish_capture = threading.Event()
        pause_gate = threading.Event()
        paused = threading.Event()
        resume = threading.Event()
        errors = []

        def pause():
            self.assertFalse(flow.held, 'Release before requesting SDK pause')
            flow.executor.paused = True
            paused.set()

        def sdk_gate(seconds):
            flow.sdk_sleep(seconds)
            if flow.executor.paused:
                pause_gate.set()
                if not resume.wait(2):
                    raise AssertionError('Test resume was not signalled')

        flow.executor.pause.side_effect = pause
        flow.sleep.side_effect = sdk_gate

        def run():
            try:
                with flow._corner_hold_key('w') as hold:
                    capture_entered.set()
                    if not finish_capture.wait(2):
                        raise AssertionError('Test capture was not released')
                    hold.checkpoint()
                    errors.append(AssertionError('A taken-over route must never continue'))
            except BaseException as error:
                errors.append(error)

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        try:
            self.assertTrue(capture_entered.wait(1))
            flow.backend.hwnd_window.is_foreground.return_value = True
            self.assertTrue(paused.wait(1))
            self.assertFalse(flow.held)
            finish_capture.set()
            self.assertTrue(pause_gate.wait(1))
            self.assertTrue(worker.is_alive(), 'The task must wait for resume before any recovery')
            self.assertEqual(errors, [])
            self.assertFalse(flow.backend.has_pending_input())
            self.assertFalse(any(e[:2] == ('post', win32con.WM_KILLFOCUS) for e in flow.events))
        finally:
            flow.executor.paused = False
            finish_capture.set()
            resume.set()
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], _ActivityUserTakeover)
        flow.executor.pause.assert_called_once()
        self.assertEqual([e[2] for e in flow.events if e[:2] == ('post', win32con.WM_KEYUP)],
                         [ord('W'), win32con.VK_MENU])

    def test_takeover_during_activation_pauses_before_direction_down(self):
        flow = KeyboardFlow(background=True)

        def activation(_):
            flow.backend.hwnd_window.is_foreground.return_value = True

        with patch('src.interaction.Gf2Interaction.time.sleep', side_effect=activation):
            with self.assertRaises(_ActivityUserTakeover):
                with flow._corner_hold_key('w'):
                    self.fail('Must not enter a route after user takeover')
        self.assertEqual([e[2] for e in flow.events if e[:2] == ('post', win32con.WM_KEYDOWN)],
                         [win32con.VK_MENU])
        self.assertFalse(flow.held)
        self.assertTrue(flow.executor.paused)
        flow.executor.pause.assert_called_once()

    def test_initial_foreground_run_is_not_mistaken_for_user_takeover(self):
        flow = KeyboardFlow(background=False)
        with flow.clock():
            with flow._corner_hold_key('s') as hold:
                hold.wait(.25)
        self.assertFalse(flow.held)
        flow.executor.pause.assert_not_called()

    def test_switching_to_foreground_before_alt_down_pauses_without_pressing_keys(self):
        flow = KeyboardFlow(background=True)

        def focus_taken(message, key, data):
            flow.post(message, key, data)
            if message == win32con.WM_SETFOCUS:
                flow.backend.hwnd_window.is_foreground.return_value = True

        flow.backend.post.side_effect = focus_taken
        with flow.clock(), self.assertRaises(_ActivityUserTakeover):
            with flow._corner_hold_key('w'):
                self.fail('Must not start moving after the user took focus')
        self.assertFalse(flow.held)
        self.assertFalse(flow.backend.has_pending_input())
        self.assertFalse(any(e[:2] == ('post', win32con.WM_KEYDOWN) for e in flow.events))
        flow.executor.pause.assert_called_once()

    def test_failed_pause_after_takeover_cancels_instead_of_recovering_route(self):
        flow = KeyboardFlow(background=True)
        flow.executor.pause.side_effect = RuntimeError('pause signal unavailable')
        with flow.clock(), self.assertRaises(TaskDisabledException):
            with flow._corner_hold_key('w') as hold:
                flow.backend.hwnd_window.is_foreground.return_value = True
                hold.checkpoint()
        self.assertFalse(flow.held)
        self.assertFalse(flow.owner._enabled)
        self.assertEqual(flow.sdk_checks, 1)

    def test_focus_query_failure_while_capture_blocks_still_releases(self):
        flow = KeyboardFlow(background=True)
        with self.assertRaisesRegex(_ActivityNavigationFailed, '前后台状态'):
            with flow._corner_hold_key('w') as hold:
                flow.backend.hwnd_window.is_foreground.side_effect = RuntimeError('window disappeared')
                self.assertTrue(flow.released.wait(1))
                self.assertFalse(flow.held)
                hold.checkpoint()
        flow.executor.pause.assert_not_called()

    def test_failed_takeover_keyup_does_not_wait_paused_with_residual_key(self):
        flow = KeyboardFlow(background=True)
        error = RuntimeError('movement KEYUP transport failed')
        with flow.clock(), self.assertRaisesRegex(RuntimeError, 'KEYUP transport'):
            with flow._corner_hold_key('w') as hold:
                original_post = flow.backend.post.side_effect

                def post(message, key=0, data=0):
                    if message == win32con.WM_KEYUP and key == ord('W'):
                        raise error
                    original_post(message, key, data)

                flow.backend.post.side_effect = post
                flow.backend.hwnd_window.is_foreground.return_value = True
                hold.checkpoint()
        self.assertTrue(flow.backend.has_pending_input())
        flow.executor.pause.assert_not_called()
        self.assertEqual(flow.sdk_checks, 1)
        flow.backend.post.side_effect = original_post
        flow.backend.on_destroy()
        self.assertFalse(flow.held)

    def test_deadline_releases_during_blocked_capture_and_cannot_resume_old_hold(self):
        for background in (False, True):
            with self.subTest(background=background):
                flow = KeyboardFlow(background=background)
                with flow.clock():
                    with self.assertRaisesRegex(_ActivityNavigationFailed, '达到时限'):
                        with flow._corner_hold_key('w', deadline=40) as hold:
                            hold.wait(10)
                            self.assertTrue(flow.held)
                            # Capture is blocked and cannot reach a checkpoint.
                            # Cross its hard deadline; the watcher must release.
                            flow.now = 40
                            self.assertTrue(flow.released.wait(1))
                            self.assertFalse(flow.held)
                            hold.checkpoint()
                    # Even a mocked clock rewind cannot restart an expired hold.
                    flow.now = 10
                    with self.assertRaisesRegex(_ActivityNavigationFailed, '达到时限'):
                        hold.checkpoint()
                messages = [event[1:] for event in flow.events if event[0] == 'post'
                            and event[1] in (win32con.WM_KEYDOWN, win32con.WM_KEYUP)]
                self.assertEqual(messages, movement_messages(ord('W'), background))
                deactivations = [event for event in flow.events if event[0] == 'post'
                                 and event[1:] == (win32con.WM_ACTIVATE, win32con.WA_INACTIVE)]
                self.assertEqual(len(deactivations), int(background))
                self.assertFalse(hold._worker.is_alive())
                self.assertEqual(flow.sdk_checks, 1)

    def test_cancel_and_deadline_release_before_deactivation_settle(self):
        for reason in ('cancel', 'deadline'):
            with self.subTest(reason=reason):
                flow = KeyboardFlow(background=True)
                error = TaskDisabledException if reason == 'cancel' else _ActivityNavigationFailed
                with flow.clock():
                    with self.assertRaises(error):
                        with flow._corner_hold_key('w', deadline=40) as hold:
                            if reason == 'cancel':
                                flow.owner._enabled = False
                            else:
                                flow.now = 40
                            hold.checkpoint()
                self.assertFalse(flow.held)
                release_at = next(i for i, e in enumerate(flow.events)
                                  if e[:2] == ('post', win32con.WM_KEYUP))
                self.assertEqual(flow.events[release_at + 1], ('activation_wait', .15))
                self.assertEqual(flow.events[release_at + 2:release_at + 6], [
                    ('post', win32con.WM_KEYUP, win32con.VK_MENU),
                    ('post', win32con.WM_KILLFOCUS, 0),
                    ('post', win32con.WM_ACTIVATEAPP, 0),
                    ('post', win32con.WM_ACTIVATE, win32con.WA_INACTIVE)])
                self.assertIsNone(flow.backend._activity_movement)
                self.assertEqual(sum(event[0] == 'post' and event[1] == win32con.WM_KEYUP
                                     for event in flow.events), 2)

    def test_deadline_prevents_late_keydown_and_interrupts_normal_wait(self):
        flow = KeyboardFlow(background=True)
        with flow.clock():
            with self.assertRaisesRegex(_ActivityNavigationFailed, '达到时限'):
                with flow._corner_hold_key('w', deadline=0):
                    self.fail('Expired hold must not enter its body')
        flow.backend.post.assert_not_called()
        flow.backend.post_interaction.post.assert_not_called()
        self.assertFalse(flow.held)
        flow = KeyboardFlow()
        with flow.clock():
            with self.assertRaisesRegex(_ActivityNavigationFailed, '达到时限'):
                with flow._corner_hold_key('s', deadline=.1) as hold:
                    hold.wait(10)
        self.assertFalse(flow.held)
        self.assertLessEqual(flow.now, .12)
        for deadline in (float('nan'), float('inf'), '40'):
            with self.subTest(invalid_deadline=deadline):
                flow = KeyboardFlow()
                with self.assertRaises(ValueError):
                    with flow._corner_hold_key('w', deadline=deadline):
                        self.fail('Invalid deadline must not enter its body')
                flow.backend.post.assert_not_called()
                flow.sleep.assert_not_called()

    def test_partial_keydown_failure_releases_and_nested_hold_is_rejected(self):
        flow = KeyboardFlow(background=True)
        original = flow.backend.do_send_key_down
        error = RuntimeError('partial keydown')
        def fail_after_down(key):
            original(key)
            if key == 'w':
                raise error
        flow.backend.do_send_key_down = fail_after_down
        with self.assertRaises(RuntimeError) as raised:
            with flow._corner_hold_key('w'):
                self.fail('Failed keydown must not reach the body')
        self.assertIs(raised.exception, error)
        self.assertFalse(flow.held)
        self.assertEqual(flow.events[-1], ('post', win32con.WM_ACTIVATE, win32con.WA_INACTIVE))
        flow = KeyboardFlow()
        with flow._corner_hold_key('w'):
            with self.assertRaises(_ActivityNavigationFailed):
                with flow._corner_hold_key('d'):
                    self.fail('Nested keydown must not be sent')
        self.assertFalse(flow.held)

    def test_long_hold_and_short_adjustment_each_release_their_activation(self):
        for background in (False, True):
            for direction, correction in (('w', 'd'), ('s', 'w')):
                with self.subTest(background=background, direction=direction):
                    flow = KeyboardFlow(background=background)
                    self.pointer.reset_mock()
                    with flow.clock():
                        with flow._corner_hold_key(direction) as hold:
                            hold.wait(10)
                            hold.checkpoint()
                        flow._corner_key(correction, .15)
                        flow.backend.send_key(correction, .15)
                    self.assertEqual([event[1:] for event in flow.events if event[0] == 'post'
                                      and event[1] in (win32con.WM_KEYDOWN, win32con.WM_KEYUP)], [
                        *movement_messages(ord(direction.upper()), background),
                        *movement_messages(ord(correction.upper()), background),
                        (win32con.WM_KEYDOWN, ord(correction.upper())),
                        (win32con.WM_KEYUP, ord(correction.upper())),
                    ])
                    flow.backend.user32.BlockInput.assert_not_called()
                    flow.backend.operate.assert_not_called()
                    self.assert_finished_session(flow, deactivations=2 if background else 0)
                    activations = [e[2] for e in flow.events if e[:2] == ('post', win32con.WM_ACTIVATE)]
                    self.assertEqual(activations, [win32con.WA_ACTIVE, win32con.WA_INACTIVE]*2
                                     if background else [])
                    self.assertFalse(flow.held)

    def test_failed_movement_release_revokes_focus_and_retains_key_for_shutdown(self):
        flow = KeyboardFlow(background=True)
        reject_release = True
        error = RuntimeError('release rejected before delivery')
        def post(message, key=0, data=0, **kwargs):
            if message == win32con.WM_KEYUP and key == ord('W') and reject_release:
                raise error
            flow.post(message, key, data, **kwargs)
        flow.backend.post.side_effect = post
        with self.assertRaises(RuntimeError) as raised:
            with flow._corner_hold_key('w'):
                pass
        self.assertIs(raised.exception, error)
        self.assertEqual(flow.held, {ord('W')})
        self.assertIn(ord('W'), flow.backend._held_keys)
        reject_release = False
        flow.backend.on_destroy()
        self.assertFalse(flow.held)
        self.assertEqual([event[1:] for event in flow.events if event[0] == 'post'
                          and event[1] in (win32con.WM_KEYDOWN, win32con.WM_KEYUP)],
                         [(win32con.WM_KEYDOWN, win32con.VK_MENU),
                          (win32con.WM_KEYDOWN, ord('W')),
                          (win32con.WM_KEYUP, win32con.VK_MENU),
                          (win32con.WM_KEYUP, ord('W'))])
        self.assert_finished_session(flow)
        self.assertIsNone(flow.backend._activity_movement)

    def test_interruption_during_activation_prevents_late_keydown_and_cleans_focus(self):
        for interruption in ('pause', 'cancel', 'deadline'):
            with self.subTest(interruption=interruption):
                flow = KeyboardFlow(background=True)
                self.pointer.reset_mock()
                def activation_wait(seconds):
                    if interruption == 'pause':
                        flow.executor.paused = True
                    elif interruption == 'cancel':
                        flow.owner._enabled = False
                    else:
                        flow.now = 40
                expected = TaskDisabledException if interruption == 'cancel' else _ActivityNavigationFailed
                with patch('src.tasks.ActivityContinuousInputMixin.time.monotonic', side_effect=lambda: flow.now), \
                     patch('src.interaction.Gf2Interaction.time.sleep', side_effect=activation_wait):
                    with self.assertRaises(expected):
                        with flow._corner_hold_key('w', deadline=40):
                            self.fail('Interrupted activation must not reach movement')
                self.assertFalse(flow.held)
                self.assertEqual([e[2] for e in flow.events
                                  if e[:2] == ('post', win32con.WM_KEYDOWN)], [win32con.VK_MENU])
                self.assert_finished_session(flow)
                self.assertIsNone(flow.backend._activity_movement)

    def test_cleanup_failure_keeps_primary_cancellation_after_keyup(self):
        flow = KeyboardFlow(background=True)
        def fail_deactivation(message, key=0, data=0, **kwargs):
            flow.post(message, key, data, **kwargs)
            if message == win32con.WM_KILLFOCUS:
                raise RuntimeError('deactivation delivery failed')
        flow.backend.post.side_effect = fail_deactivation
        with flow.clock():
            with self.assertRaises(TaskDisabledException) as caught:
                with flow._corner_hold_key('w'):
                    raise flow.cancelled
        self.assertIs(caught.exception, flow.cancelled)
        self.assertFalse(flow.held)
        self.assert_finished_session(flow)
        self.assertEqual([e[2] for e in flow.events if e[:2] == ('post', win32con.WM_KEYUP)],
                         [ord('W'), win32con.VK_MENU])
        self.assertTrue(any('deactivation delivery failed' in note for note in caught.exception.__notes__))

    def test_partial_alt_keydown_failure_releases_alt_without_starting_movement(self):
        for after_delivery in (False, True):
            with self.subTest(after_delivery=after_delivery):
                flow = KeyboardFlow(background=True)
                self.pointer.reset_mock()
                failure = RuntimeError('Alt delivery failed')

                def failed_post(message, key=0, data=0, **kwargs):
                    alt_down = message == win32con.WM_KEYDOWN and key == win32con.VK_MENU
                    if alt_down and not after_delivery:
                        raise failure
                    flow.post(message, key, data, **kwargs)
                    if alt_down:
                        raise failure

                flow.backend.post.side_effect = failed_post
                with flow.clock(), self.assertRaises(RuntimeError) as caught:
                    with flow._corner_hold_key('w'):
                        self.fail('Failed Alt must not reach route movement')
                self.assertIs(caught.exception, failure)
                self.assertFalse(flow.held)
                self.assertFalse(flow.backend._held_keys)
                key_events = [e[1:] for e in flow.events if e[0] == 'post'
                              and e[1] in (win32con.WM_KEYDOWN, win32con.WM_KEYUP)]
                self.assertEqual(key_events,
                                 ([(win32con.WM_KEYDOWN, win32con.VK_MENU)] if after_delivery else [])
                                 + [(win32con.WM_KEYUP, win32con.VK_MENU)])
                self.assertIsNone(flow.backend._activity_movement)
                self.assert_finished_session(flow)

    def test_interruption_after_alt_prevents_late_movement_and_releases_alt(self):
        for interruption in ('pause', 'cancel', 'deadline', 'exit'):
            with self.subTest(interruption=interruption):
                flow = KeyboardFlow(background=True)
                self.pointer.reset_mock()

                def interrupt_after_alt(message, key=0, data=0, **kwargs):
                    flow.post(message, key, data, **kwargs)
                    if message == win32con.WM_KEYDOWN and key == win32con.VK_MENU:
                        if interruption == 'pause':
                            flow.executor.paused = True
                        elif interruption == 'cancel':
                            flow.owner._enabled = False
                        elif interruption == 'exit':
                            flow.executor.exit_event.set()
                        else:
                            flow.now = 40

                flow.backend.post.side_effect = interrupt_after_alt
                expected = (TaskDisabledException if interruption == 'cancel' else
                            FinishedException if interruption == 'exit' else _ActivityNavigationFailed)
                with flow.clock(), self.assertRaises(expected):
                    with flow._corner_hold_key('s', deadline=40):
                        self.fail('An interrupted Alt press must not continue into S')
                self.assertEqual([e[1:] for e in flow.events if e[0] == 'post'
                                  and e[1] in (win32con.WM_KEYDOWN, win32con.WM_KEYUP)],
                                 [(win32con.WM_KEYDOWN, win32con.VK_MENU),
                                  (win32con.WM_KEYUP, win32con.VK_MENU)])
                self.assertFalse(flow.held)
                self.assertIsNone(flow.backend._activity_movement)
                self.assert_finished_session(flow)

    def test_alt_release_failure_still_releases_direction_and_ends_session(self):
        flow = KeyboardFlow(background=True)
        reject_alt_release = True
        failure = RuntimeError('Alt release rejected')

        def failed_post(message, key=0, data=0, **kwargs):
            if message == win32con.WM_KEYUP and key == win32con.VK_MENU and reject_alt_release:
                raise failure
            flow.post(message, key, data, **kwargs)

        flow.backend.post.side_effect = failed_post
        with flow.clock(), self.assertRaises(RuntimeError) as caught:
            with flow._corner_hold_key('d'):
                pass
        self.assertIs(caught.exception, failure)
        self.assertEqual(flow.held, {win32con.VK_MENU})
        self.assertEqual(set(flow.backend._held_keys), {win32con.VK_MENU})
        self.assertIsNone(flow.backend._activity_movement)
        self.assertEqual(flow.events[-1], ('post', win32con.WM_ACTIVATE, win32con.WA_INACTIVE))
        self.assert_finished_session(flow)
        reject_alt_release = False
        flow.backend.on_destroy()
        self.assertFalse(flow.held)
        self.assertFalse(flow.backend._held_keys)
        self.assert_finished_session(flow)

    def test_both_release_failures_still_end_session_and_preserve_cancellation(self):
        flow = KeyboardFlow(background=True)
        attempted = []
        reject_release = True

        def failed_post(message, key=0, data=0, **kwargs):
            if message == win32con.WM_KEYUP:
                attempted.append(key)
                if reject_release:
                    raise RuntimeError('release failed for ' + str(key))
            flow.post(message, key, data, **kwargs)

        flow.backend.post.side_effect = failed_post
        with flow.clock(), self.assertRaises(TaskDisabledException) as caught:
            with flow._corner_hold_key('s'):
                raise flow.cancelled
        self.assertIs(caught.exception, flow.cancelled)
        self.assertEqual(attempted, [ord('S'), win32con.VK_MENU, win32con.VK_MENU])
        self.assertEqual(flow.held, {ord('S'), win32con.VK_MENU})
        self.assertIsNone(flow.backend._activity_movement)
        self.assertTrue(caught.exception.__notes__)
        self.assert_finished_session(flow)
        reject_release = False
        flow.backend.on_destroy()
        self.assertFalse(flow.held)
        self.assertFalse(flow.backend._held_keys)
        self.assert_finished_session(flow)

    def test_destroy_during_hold_releases_direction_then_alt_without_double_cleanup(self):
        flow = KeyboardFlow(background=True)
        with flow.clock():
            with flow._corner_hold_key('w'):
                self.assertEqual(flow.held, {ord('W'), win32con.VK_MENU})
                flow.backend.on_destroy()
                self.assertFalse(flow.held)
        self.assertEqual([e[1:] for e in flow.events if e[0] == 'post'
                          and e[1] in (win32con.WM_KEYDOWN, win32con.WM_KEYUP)], [
            (win32con.WM_KEYDOWN, win32con.VK_MENU), (win32con.WM_KEYDOWN, ord('W')),
            (win32con.WM_KEYUP, ord('W')), (win32con.WM_KEYUP, win32con.VK_MENU)])
        self.assertIsNone(flow.backend._activity_movement)
        self.assertIsNone(flow._corner_active_hold)
        self.assert_finished_session(flow)


if __name__ == '__main__':
    unittest.main()
