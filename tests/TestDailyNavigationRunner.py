"""Navigation runner controls with fake processes/tasks; never opens a game."""

from contextlib import ExitStack, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts import run_activity_navigation as runner


def navigation_task():
    task = SimpleNamespace(box=SimpleNamespace(right=object()))
    for method in ('sleep', 'ensure_main', 'next_frame', 'info_set'):
        setattr(task, method, Mock())
    task.ocr = Mock(return_value=['fresh screen'])
    task._activity_nav_is_world = Mock(return_value=True)
    task._activity_nav_is_map = Mock(return_value=False)
    task.wait_click_ocr = Mock(return_value=True)
    task.wait_until = Mock(side_effect=lambda condition, **kwargs: condition())
    task.navigate_activity_station = Mock(return_value=True)
    for method in ('send_key', 'execute_module', 'do_food_flow', 'run_activity_area'):
        setattr(task, method, Mock(side_effect=AssertionError('Forbidden operation: ' + method)))
    return task


class FakeActivityBase:
    def __init__(self):
        self.default_config = {'private_saved_choice': True}
        self.info = {}
        self.next_frame = Mock()

    def send_key(self, key, *args, **kwargs):
        return key

    def send_key_down(self, key, *args, **kwargs):
        return key


class TestDailyNavigationRunner(unittest.TestCase):
    def test_cli_accepts_both_stations_and_independent_output(self):
        for station in ('tea', 'meal'):
            args = runner.build_parser().parse_args([
                '--station', station, '--output', 'new-evidence', '--timeout', '45', '--from-current-screen'])
            self.assertEqual(args.station, station)
            self.assertEqual(args.output, Path('new-evidence'))
            self.assertEqual(args.timeout, 45)
            self.assertIs(args.from_current_screen, True)

    def test_cli_rejects_unknown_station_or_nonfinite_nonpositive_timeouts(self):
        invalid = [['--station', 'cultivation']]
        invalid += [['--station', 'tea', '--timeout', value] for value in ('0', '-1', 'nan', 'inf')]
        for args in invalid:
            with self.subTest(args=args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                runner.build_parser().parse_args(args)

    def test_home_entry_waits_for_known_activity_screen_before_navigation(self):
        for station, title in runner.STATIONS.items():
            task = navigation_task()
            self.assertIs(runner.navigate_only(task, station, False), True)
            task.ensure_main.assert_called_once()
            task.wait_click_ocr.assert_called_once()
            self.assertEqual(task.wait_click_ocr.call_args.kwargs['match'], '活动层')
            self.assertGreater(task.wait_until.call_args.kwargs['time_out'], 0)
            task.navigate_activity_station.assert_called_once_with(title)
            task.send_key.assert_not_called()
            task.execute_module.assert_not_called()
            task.do_food_flow.assert_not_called()

    def test_home_entry_failure_or_unknown_world_never_starts_navigation(self):
        for failure in ('entry', 'world'):
            task = navigation_task()
            if failure == 'entry':
                task.wait_click_ocr.return_value = None
            else:
                task._activity_nav_is_world.return_value = False
                task._activity_nav_is_map.return_value = False
            self.assertIs(runner.navigate_only(task, 'tea', False), False)
            task.navigate_activity_station.assert_not_called()

    def test_current_screen_requires_fresh_recognized_world_or_map_without_home_input(self):
        for world, map_screen in ((True, False), (False, True), (False, False)):
            with self.subTest(world=world, map=map_screen):
                task = navigation_task()
                task._activity_nav_is_world.return_value = world
                task._activity_nav_is_map.return_value = map_screen
                self.assertIs(runner.navigate_only(task, 'meal', True), world or map_screen)
                task.next_frame.assert_called_once_with()
                task.ensure_main.assert_not_called()
                task.wait_click_ocr.assert_not_called()
                task.wait_until.assert_not_called()
                self.assertEqual(task.navigate_activity_station.call_count, int(world or map_screen))

    def test_navigation_cancellation_propagates_without_entering_or_interacting(self):
        task = navigation_task()
        error = KeyboardInterrupt()
        task.sleep.side_effect = error
        with self.assertRaises(KeyboardInterrupt) as caught:
            runner.navigate_only(task, 'tea', False)
        self.assertIs(caught.exception, error)
        task.ensure_main.assert_not_called()
        task.navigate_activity_station.assert_not_called()
        task.send_key.assert_not_called()

    def test_task_records_only_strict_true_as_confirmed_and_keeps_end_screenshot(self):
        for value, status in ((True, 'confirmed'), (False, 'incomplete'), (None, 'unverified'), (1, 'unverified')):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as folder:
                result = {'station': 'tea', 'status': 'error'}
                snapshot = Mock()
                cls = runner.navigation_task_class(FakeActivityBase, {
                    'station': 'tea', 'from_current_screen': True,
                }, result, threading.Event(), snapshot, Path(folder))
                task = cls()
                with patch.object(runner, 'navigate_only', return_value=value) as navigate:
                    task.run()
                navigate.assert_called_once_with(task, 'tea', True)
                self.assertEqual(task.default_config, {})
                self.assertEqual(result['status'], status)
                self.assertEqual([call.args[1] for call in snapshot.call_args_list], ['before', 'after'])
                self.assertEqual(json.loads(Path(folder, 'worker-result.json').read_text(encoding='utf-8'))['status'], status)
                task.next_frame.assert_called_once_with()

    def test_task_stop_before_navigation_records_cancelled_without_moving(self):
        with tempfile.TemporaryDirectory() as folder:
            cancelled = threading.Event()
            cancelled.set()
            result = {'station': 'meal', 'status': 'error'}
            cls = runner.navigation_task_class(FakeActivityBase, {
                'station': 'meal', 'from_current_screen': True,
            }, result, cancelled, Mock(), Path(folder))
            with patch.object(runner, 'navigate_only') as navigate:
                cls().run()
            navigate.assert_not_called()
            self.assertEqual(result['status'], 'cancelled')

    def test_task_exception_preserves_failure_evidence_and_propagates(self):
        with tempfile.TemporaryDirectory() as folder:
            result = {'station': 'tea', 'status': 'error'}
            snapshot = Mock()
            cls = runner.navigation_task_class(FakeActivityBase, {
                'station': 'tea', 'from_current_screen': False,
            }, result, threading.Event(), snapshot, Path(folder))
            error = RuntimeError('unrecognized activity screen')
            with patch.object(runner, 'navigate_only', side_effect=error):
                with self.assertRaises(RuntimeError) as caught:
                    cls().run()
            self.assertIs(caught.exception, error)
            self.assertEqual(result['status'], 'error')
            self.assertEqual(result['exception_type'], 'RuntimeError')
            self.assertEqual(snapshot.call_args.args[1], 'after')
            self.assertTrue(Path(folder, 'worker-result.json').is_file())

    def test_dedicated_task_rejects_F_and_business_module_execution(self):
        cls = runner.navigation_task_class(FakeActivityBase, {
            'station': 'tea', 'from_current_screen': True,
        }, {}, threading.Event(), Mock(), Path('unused'))
        task = cls()
        for method in (task.send_key, task.send_key_down):
            for key in ('f', 'F'):
                with self.assertRaises(RuntimeError):
                    method(key)
            self.assertEqual(method('m'), 'm')
        with self.assertRaises(RuntimeError):
            task.execute_module()

    def test_worker_request_rejects_invalid_station_types_and_deadlines(self):
        valid = {'station': 'tea', 'from_current_screen': True,
                 'deadline_monotonic': 100, 'timeout_seconds': 30}
        with tempfile.TemporaryDirectory() as folder:
            run_dir = Path(folder)
            for field, value in (('station', 'battle'), ('from_current_screen', 1),
                                 ('deadline_monotonic', float('nan')), ('timeout_seconds', 0)):
                with self.subTest(field=field):
                    runner.write_json(run_dir / 'request.json', valid | {field: value})
                    with self.assertRaises(ValueError):
                        runner.read_request(run_dir)

    def supervisor_case(self, case):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        output = Path(temporary, 'new-navigation')
        args = SimpleNamespace(station='tea', output=output, timeout=1 if case == 'timeout' else 30,
                               from_current_screen=True)
        process = Mock()
        process.returncode = 130 if case == 'stop' else 0
        process.poll.side_effect = [None, None] if case == 'timeout' else [None, process.returncode]
        if case == 'timeout':
            process.terminate.side_effect = lambda: setattr(process, 'returncode', -15)
        captured = {}

        def spawn(command, **kwargs):
            captured.update(command=command, kwargs=kwargs)
            if case != 'timeout':
                runner.write_json(output / 'worker-result.json', {
                    'station': 'tea', 'status': 'cancelled' if case == 'stop' else 'confirmed'})
            if case == 'stop':
                (output / 'STOP').touch()
            if case == 'mismatch':
                process.returncode = 2
            return process

        with ExitStack() as patches:
            patches.enter_context(patch.object(runner, 'require_admin'))
            patches.enter_context(patch.object(runner, 'require_fork_python'))
            patches.enter_context(patch.object(runner.subprocess, 'Popen', side_effect=spawn))
            patches.enter_context(patch.object(runner.time, 'sleep'))
            times = [0, 2, 7, 7.1] if case == 'timeout' else [0, 0.1, 0.2]
            patches.enter_context(patch.object(runner.time, 'monotonic', side_effect=times))
            patches.enter_context(redirect_stdout(io.StringIO()))
            code = runner.supervise(args)
        return code, json.loads((output / 'result.json').read_text(encoding='utf-8')), process, captured, output

    def test_supervisor_starts_only_fork_python_worker_without_visible_window(self):
        code, result, process, captured, output = self.supervisor_case('success')
        self.assertEqual(code, 0)
        self.assertEqual(result['status'], 'confirmed')
        self.assertEqual(captured['command'][0], str(runner.PYTHON))
        self.assertIn('--_worker', captured['command'])
        self.assertIn('run_activity_navigation.py', captured['command'][4])
        self.assertEqual(captured['kwargs']['creationflags'], runner.subprocess.CREATE_NO_WINDOW)
        self.assertEqual(captured['kwargs']['cwd'], runner.ROOT)
        self.assertTrue((output / 'runner.log').is_file())
        process.terminate.assert_not_called()

    def test_stop_file_cancels_cooperatively_without_forced_termination(self):
        code, result, process, _, output = self.supervisor_case('stop')
        self.assertEqual(code, 130)
        self.assertEqual(result['status'], 'cancelled')
        self.assertFalse(result['worker_forced_termination'])
        self.assertTrue((output / 'STOP').is_file())
        process.terminate.assert_not_called()

    def test_timeout_creates_stop_then_terminates_only_its_worker_after_grace(self):
        code, result, process, _, output = self.supervisor_case('timeout')
        self.assertEqual(code, 124)
        self.assertEqual(result['status'], 'timeout')
        self.assertTrue(result['worker_forced_termination'])
        self.assertTrue((output / 'STOP').is_file())
        process.terminate.assert_called_once_with()
        process.wait.assert_called_once_with(timeout=5)

    def test_worker_exit_mismatch_cannot_be_reported_as_confirmed(self):
        code, result, _, _, _ = self.supervisor_case('mismatch')
        self.assertEqual(code, 1)
        self.assertEqual(result['status'], 'error')
        self.assertEqual(result['task_status'], 'confirmed')

    def test_existing_output_directory_is_never_reused(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(runner, 'require_admin'), patch.object(runner, 'require_fork_python'), \
                patch.object(runner.subprocess, 'Popen') as spawn:
            args = SimpleNamespace(station='tea', output=Path(folder), timeout=30, from_current_screen=True)
            with self.assertRaises(FileExistsError):
                runner.supervise(args)
            spawn.assert_not_called()


if __name__ == '__main__':
    unittest.main()
