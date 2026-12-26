"""Explicit session configuration paths; all runner and game I/O are mocked."""

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import itertools
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/daily_step_session.py'
SPEC = importlib.util.spec_from_file_location('tested_daily_step_session', SCRIPT)
session = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(session)


def request():
    return {'id': 'mail-01', 'step': 'mail', 'options': {},
            'from_current_screen': False, 'timeout': 10}


class TestDailyStepSession(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='ok-gf2-session-config-')
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        original_cwd = Path.cwd()
        self.addCleanup(os.chdir, original_cwd)

    def config_file(self):
        path = self.folder / 'chosen package' / 'app' / 'configs' / 'DailyTask.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('not JSON: synthetic-private-value', encoding='utf-8')
        return path

    def test_cli_requires_explicit_config_before_starting_a_session(self):
        error = io.StringIO()
        with patch.object(session, 'run_session') as run, redirect_stderr(error):
            with self.assertRaises(SystemExit) as raised:
                session.main([])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn('--package-config', error.getvalue())
        run.assert_not_called()

    def test_missing_explicit_file_does_not_fall_back_to_another_existing_package(self):
        self.config_file()
        missing = self.folder / 'deleted package' / 'app' / 'configs' / 'DailyTask.json'
        error = io.StringIO()
        with patch.object(session, 'load_runner') as load, redirect_stderr(error):
            self.assertEqual(session.main(['--package-config', str(missing)]), 1)
        load.assert_not_called()
        self.assertIn('--package-config must point to an existing config file', error.getvalue())
        self.assertNotIn('synthetic-private-value', error.getvalue())

    def test_config_directory_is_rejected_before_admin_or_runner_initialization(self):
        error = io.StringIO()
        with patch.object(session, 'load_runner') as load, redirect_stderr(error):
            self.assertEqual(session.main(['--package-config', str(self.folder)]), 1)
        load.assert_not_called()

    def test_relative_file_is_resolved_from_the_callers_working_directory(self):
        selected = self.config_file()
        os.chdir(self.folder)
        relative = selected.relative_to(self.folder)
        self.assertEqual(session.resolve_package_config(relative), selected.resolve())
        self.assertTrue(session.resolve_package_config(relative).is_absolute())

    def test_resolving_path_does_not_read_parse_or_print_configuration(self):
        selected = self.config_file()
        output = io.StringIO()
        with patch.object(Path, 'read_text', side_effect=AssertionError('Config contents must not be read')):
            with redirect_stdout(output), redirect_stderr(output):
                self.assertEqual(session.resolve_package_config(selected), selected.resolve())
        self.assertEqual(output.getvalue(), '')

    def test_runner_command_uses_only_explicit_path_and_preserves_argument_boundaries(self):
        selected = self.config_file().resolve()
        chosen = request() | {'options': {'自主循环': False}, 'from_current_screen': True}
        task_dir = self.folder / 'task evidence'
        command = session.make_command(chosen, task_dir, selected)
        self.assertEqual(command[command.index('--config') + 1], str(selected))
        self.assertEqual(command[4], str(session.RUNNER))
        self.assertEqual(command[command.index('--run-dir') + 1], str(task_dir))
        self.assertEqual(command[command.index('--set') + 1], '自主循环=false')
        self.assertEqual(command.count('--config'), 1)
        self.assertIn('--from-current-screen', command)
        self.assertNotIn('synthetic-private-value', ' '.join(command))

    def test_request_cannot_override_the_sessions_config_path(self):
        value = request() | {'package_config': 'another/DailyTask.json'}
        with self.assertRaisesRegex(ValueError, 'exactly'):
            session.validate_request(value, None, set())

    def test_session_binds_relative_selection_before_chdir_and_passes_it_to_runner(self):
        selected = self.config_file()
        os.chdir(self.folder)
        args = SimpleNamespace(package_config=selected.relative_to(self.folder),
                               session_dir=self.folder / 'fresh session',
                               idle_timeout=60, total_timeout=60)
        runner = SimpleNamespace(STEPS={'mail': ('邮件', {})}, COMMON_OPTIONS={},
                                 read_options=Mock(return_value={}), require_admin=Mock())
        owned = SimpleNamespace(process=SimpleNamespace(poll=Mock(return_value=0), returncode=0),
                                close=Mock())
        real_write_json = session.write_json

        def session_status(path, value):
            real_write_json(path, value)
            if path.name == 'ready.json' and value['status'] == 'ready':
                if value['last_completed_id'] is None:
                    (path.parent / 'request.json').write_text(json.dumps(request()), encoding='utf-8')
                else:
                    (path.parent / 'STOP').touch()

        output = io.StringIO()
        ticks = itertools.count()
        with patch.object(session, 'load_runner', return_value=runner), \
                patch.object(session, 'RunnerProcess', return_value=owned) as launch, \
                patch.object(session, 'write_json', side_effect=session_status), \
                patch.object(session.time, 'sleep'), \
                patch.object(session.time, 'monotonic', side_effect=lambda: next(ticks) / 10), \
                redirect_stdout(output):
            self.assertEqual(session.run_session(args), 0)
        launch.assert_called_once()
        command = launch.call_args.args[0]
        self.assertEqual(command[command.index('--config') + 1], str(selected.resolve()))
        self.assertEqual(Path.cwd(), session.ROOT)
        self.assertNotIn('synthetic-private-value', output.getvalue())
        runner.require_admin.assert_called_once()
        self.assertTrue((args.session_dir / 'processed' / 'mail-01.json').is_file())
        self.assertEqual(json.loads((args.session_dir / 'ready.json').read_text())['status'], 'stopped')


if __name__ == '__main__':
    unittest.main()
