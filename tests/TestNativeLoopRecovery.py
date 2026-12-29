"""Failed native loops may be retried only before submitting their start."""

import unittest
from unittest.mock import Mock, patch

from ok.task.exceptions import FinishedException, TaskDisabledException

from src.tasks.daily.NativeLoopTask import NativeLoopTask
from TestAutoLoop import Frames, home, label, loop_page, summary


RUNNING = [label('循环进行中——', .5, .93)]


def recover(flow):
    return NativeLoopTask.recover_failed_loop(flow.task)


def retryable(flow):
    return NativeLoopTask.can_retry_failed_loop(flow.task)


class TestNativeLoopRecovery(unittest.TestCase):
    def test_missing_entry_is_retryable_without_start_submission(self):
        flow = Frames([home()])
        flow.task._loop_open_page = Mock(return_value=None)
        self.assertFalse(flow.task.run_native_loop())
        self.assertEqual(flow.task._native_loop_phase, 'entry')
        self.assertTrue(retryable(flow))
        self.assertTrue(recover(flow))
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()

    def test_rejected_start_does_not_claim_loop_ownership(self):
        flow = Frames([loop_page(label('取消'))])
        self.assertFalse(flow.task.run_native_loop())
        self.assertEqual(flow.task._native_loop_phase, 'entry')
        self.assertTrue(retryable(flow))
        self.assertEqual(flow.clicked, [])

    def test_backend_exception_after_start_submission_preserves_ownership(self):
        flow = Frames([loop_page()])
        failure = RuntimeError('click delivery uncertain')

        def click(*_args, **_kwargs):
            self.assertEqual(flow.task._native_loop_phase, 'active')
            raise failure

        flow.task.click.side_effect = click
        with self.assertRaises(RuntimeError) as caught:
            flow.task.run_native_loop()
        self.assertIs(caught.exception, failure)
        self.assertEqual(flow.task._native_loop_phase, 'active')
        self.assertFalse(retryable(flow))

    def test_unknown_state_after_start_never_authorizes_navigation_or_restart(self):
        flow = Frames([loop_page(), []])
        flow.task.loop_unknown_frames = 1
        self.assertFalse(flow.task.run_native_loop())
        self.assertEqual(flow.task._native_loop_phase, 'active')
        self.assertFalse(recover(flow))
        self.assertFalse(retryable(flow))
        self.assertEqual(flow.clicked, ['开始循环'])
        flow.task.ensure_main.assert_not_called()
        flow.task.back.assert_not_called()

    def test_running_read_failure_preserves_active_phase(self):
        flow = Frames([RUNNING])
        flow.task.loop_unknown_frames = 1
        flow.task.next_frame.side_effect = [None, RuntimeError('capture failed')]
        # The harness expects next_frame to advance its index before OCR.
        flow.index = 0
        with self.assertRaisesRegex(RuntimeError, 'capture failed'):
            flow.task.run_native_loop()
        self.assertEqual(flow.task._native_loop_phase, 'active')
        self.assertFalse(retryable(flow))
        self.assertEqual(flow.clicked, [])

    def test_fresh_running_overrides_stale_entry_and_idle(self):
        for previous in ('entry', 'idle', 'result', 'active'):
            with self.subTest(previous=previous):
                flow = Frames([RUNNING])
                flow.task._native_loop_phase = previous
                self.assertFalse(recover(flow))
                self.assertEqual(flow.task._native_loop_phase, 'active')
                self.assertFalse(retryable(flow))
                flow.task.ensure_main.assert_not_called()
                self.assertEqual(flow.clicked, [])

    def test_unknown_result_or_active_phase_does_not_escape(self):
        for phase in ('active', 'result', None):
            for boxes in ([], home(), loop_page()):
                with self.subTest(phase=phase, boxes=boxes):
                    flow = Frames([boxes])
                    flow.task._native_loop_phase = phase
                    self.assertFalse(recover(flow))
                    flow.task.ensure_main.assert_not_called()
                    flow.task.back.assert_not_called()
                    self.assertEqual(flow.clicked, [])

    def test_fresh_result_is_closed_then_idle_forbids_second_start(self):
        flow = Frames([summary()])
        flow.task._native_loop_phase = 'active'
        self.assertTrue(recover(flow))
        self.assertEqual(flow.task._native_loop_phase, 'idle')
        self.assertFalse(retryable(flow))
        self.assertEqual(flow.clicked, ['确认'])
        flow.task.ensure_main.assert_called_once()

    def test_ambiguous_result_stays_owned_and_does_not_escape(self):
        flow = Frames([summary(label('取消'))])
        flow.task._native_loop_phase = 'active'
        self.assertFalse(recover(flow))
        self.assertEqual(flow.task._native_loop_phase, 'result')
        self.assertFalse(retryable(flow))
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()

    def test_result_returning_to_running_stays_active(self):
        flow = Frames([summary(), RUNNING])
        flow.task._native_loop_phase = 'active'
        self.assertFalse(recover(flow))
        self.assertEqual(flow.task._native_loop_phase, 'active')
        self.assertFalse(retryable(flow))
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()

    def test_result_failure_to_return_home_never_clears_ownership(self):
        flow = Frames([summary()])
        flow.task._native_loop_phase = 'active'
        failure = RuntimeError('home unavailable')
        flow.task.ensure_main.side_effect = failure
        with self.assertRaises(RuntimeError) as caught:
            recover(flow)
        self.assertIs(caught.exception, failure)
        self.assertEqual(flow.task._native_loop_phase, 'result')
        self.assertFalse(retryable(flow))

    def test_slow_recovery_capture_does_not_authorize_input(self):
        for boxes in (home(), summary(), RUNNING):
            with self.subTest(boxes=boxes):
                flow = Frames([boxes])
                flow.task._native_loop_phase = 'entry'
                with patch('src.tasks.daily.NativeLoopTask.time.monotonic', side_effect=[0, 16]):
                    self.assertFalse(recover(flow))
                self.assertEqual(flow.clicked, [])
                flow.task.ensure_main.assert_not_called()

    def test_cancellation_during_recovery_propagates(self):
        for error_type in (TaskDisabledException, FinishedException):
            for operation in ('sleep', 'next_frame', 'ocr'):
                with self.subTest(error=error_type.__name__, operation=operation):
                    flow = Frames([summary()])
                    flow.task._native_loop_phase = 'active'
                    error = error_type()
                    getattr(flow.task, operation).side_effect = error
                    with self.assertRaises(error_type) as caught:
                        recover(flow)
                    self.assertIs(caught.exception, error)
                    self.assertEqual(flow.clicked, [])
                    flow.task.ensure_main.assert_not_called()

    def test_new_operation_resets_previous_phase_but_popup_reset_does_not(self):
        flow = Frames([home()])
        flow.task._native_loop_phase = 'active'
        flow.task._loop_reset_recovery()
        self.assertEqual(flow.task._native_loop_phase, 'active')
        self.assertIsNone(flow.task.try_resume_native_loop())
        self.assertEqual(flow.task._native_loop_phase, 'entry')
        self.assertTrue(retryable(flow))

    def test_normal_result_completion_clears_ownership(self):
        flow = Frames([loop_page(), RUNNING, summary()])
        self.assertTrue(flow.task.run_native_loop())
        self.assertEqual(flow.task._native_loop_phase, 'idle')
        self.assertFalse(retryable(flow))
        self.assertEqual(flow.clicked, ['开始循环', '确认'])


if __name__ == '__main__':
    unittest.main()
