"""Resume existing native loops without activity navigation or another start."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ok.task.exceptions import TaskDisabledException

from TestAutoLoop import Frames, home, label, loop_page, recorded_summary
from src.tasks.daily.NativeLoopTask import NativeLoopTask


class TestNativeLoopResume(unittest.TestCase):
    def forbid_page_navigation(self, flow):
        flow.task._loop_open_page = Mock(side_effect=AssertionError('Resume must not navigate'))

    def test_unrecognized_page_probe_only_reads_one_frame(self):
        for boxes in (home(), [], loop_page(), [label('确认', .5, .5)]):
            with self.subTest(labels=[box.name for box in boxes]):
                flow = Frames([boxes])
                self.forbid_page_navigation(flow)
                self.assertIsNone(flow.task.try_resume_native_loop())
                self.assertEqual(flow.task.next_frame.call_count, 1)
                self.assertEqual(flow.task.ocr.call_count, 1)
                self.assertEqual(flow.clicked, [])
                flow.task.ensure_main.assert_not_called()

    def test_result_probe_reuses_read_and_checks_fresh_result_before_confirm(self):
        flow = Frames([recorded_summary('result_bottom')])
        self.forbid_page_navigation(flow)

        def go_home(**_):
            self.assertEqual(flow.clicked, ['确认'])
            return True

        flow.task.ensure_main.side_effect = go_home
        self.assertIs(flow.task.try_resume_native_loop(), True)
        self.assertEqual(flow.events[0][0], 1)
        self.assertEqual(flow.task.ocr.call_count, 4)
        flow.task.ensure_main.assert_called_once()

    def test_running_probe_ignores_later_start_and_unknown_confirmation(self):
        running = loop_page(label('循环进行中一_', .5, .93))
        end = recorded_summary('result_bottom')
        flow = Frames([running, loop_page(label('确认', .5, .5)), [], end, end])
        self.forbid_page_navigation(flow)
        self.assertIs(flow.task.try_resume_native_loop(), True)
        self.assertEqual(flow.clicked, ['确认'])
        self.assertEqual(flow.events[0][0], 4)

    def test_resume_only_rejects_lost_state_without_reopening_start_page(self):
        for boxes in (home(), [], loop_page(), loop_page(label('确认排序'))):
            with self.subTest(labels=[box.name for box in boxes]):
                flow = Frames([boxes])
                self.forbid_page_navigation(flow)
                self.assertIs(flow.task.run_native_loop(resume_only=True), False)
                self.assertEqual(flow.task.next_frame.call_count, 1)
                self.assertEqual(flow.clicked, [])
                flow.task.ensure_main.assert_not_called()

    def test_running_probe_cannot_restart_when_start_page_remains(self):
        flow = Frames([[label('循环进行中', .5, .93)], loop_page()])
        self.forbid_page_navigation(flow)
        self.assertIs(flow.task.try_resume_native_loop(), False)
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()
        self.assertLessEqual(flow.task.next_frame.call_count, 601)

    def test_disappearing_result_does_not_reuse_old_confirmation(self):
        flow = Frames([recorded_summary('result_bottom'), loop_page()])
        self.forbid_page_navigation(flow)
        self.assertIs(flow.task.try_resume_native_loop(), False)
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()
        self.assertLessEqual(flow.task.next_frame.call_count, 121)

    def test_probe_cancellation_propagates_without_navigation(self):
        flow = Frames([home()])
        cancelled = TaskDisabledException()
        flow.task.next_frame.side_effect = cancelled
        with self.assertRaises(TaskDisabledException) as raised:
            flow.task.try_resume_native_loop()
        self.assertIs(raised.exception, cancelled)
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()

    def test_probe_timeout_is_failure_not_permission_to_start(self):
        flow = Frames([home()])
        with patch('src.tasks.NativeLoopMixin.time.monotonic', side_effect=[0, 661]):
            self.assertIs(flow.task.try_resume_native_loop(), False)
        flow.task.next_frame.assert_not_called()
        self.assertEqual(flow.clicked, [])


class TestStandaloneNativeResume(unittest.TestCase):
    def task(self):
        executor = SimpleNamespace(scene=None, method=SimpleNamespace(width=1920, height=1080),
                                   device_manager=SimpleNamespace(supported_ratio=None))
        task = NativeLoopTask(executor, None)
        task.config = dict(task.default_config)
        for name in ('sleep', 'call_module', 'execute_module', 'log_info', 'info_set', 'ensure_main'):
            setattr(task, name, Mock())
        task.try_resume_native_loop = Mock()
        return task

    def test_resumed_success_does_not_visit_activity_or_execute_again(self):
        task = self.task()
        task.try_resume_native_loop.return_value = True
        task.run()
        task.call_module.assert_not_called()
        task.execute_module.assert_not_called()
        task.ensure_main.assert_not_called()
        task.log_info.assert_called_once_with('游戏自主循环已完成', notify=True)

    def test_failed_resume_does_not_fall_through_to_new_loop(self):
        task = self.task()
        task.try_resume_native_loop.return_value = False
        with self.assertRaisesRegex(RuntimeError, '未重新启动'):
            task.run()
        task.call_module.assert_not_called()
        task.execute_module.assert_not_called()
        task.ensure_main.assert_not_called()

    def test_cancel_is_checked_before_probe(self):
        task = self.task()
        cancelled = TaskDisabledException()
        task.sleep.side_effect = cancelled
        with self.assertRaises(TaskDisabledException) as raised:
            task.run()
        self.assertIs(raised.exception, cancelled)
        task.try_resume_native_loop.assert_not_called()
        task.call_module.assert_not_called()

    def test_cancel_during_resume_propagates_without_prerequisite(self):
        task = self.task()
        cancelled = TaskDisabledException()
        task.try_resume_native_loop.side_effect = cancelled
        with self.assertRaises(TaskDisabledException) as raised:
            task.run()
        self.assertIs(raised.exception, cancelled)
        task.call_module.assert_not_called()
        task.execute_module.assert_not_called()


if __name__ == '__main__':
    unittest.main()
