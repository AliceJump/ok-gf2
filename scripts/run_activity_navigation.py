"""Navigate to a PC activity station without interacting with or consuming food.

Use the fork's .venv Python from an administrator PowerShell, with the game
already open. Every invocation owns a new output directory. Create its STOP
file to cancel; only this invocation's worker may be terminated after grace.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import traceback


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_daily_step import EXIT_CODES, positive_seconds, require_admin, write_json


PYTHON = ROOT / '.venv' / 'Scripts' / 'python.exe'
STATIONS = {'tea': '茶歇一刻', 'meal': '美味烹调'}


def require_fork_python():
    if Path(sys.executable).resolve() != PYTHON.resolve():
        raise RuntimeError('Use the fork interpreter: ' + str(PYTHON))


def read_request(run_dir):
    request = json.loads((run_dir / 'request.json').read_text(encoding='utf-8'))
    if request.get('station') not in STATIONS:
        raise ValueError('Unknown navigation station')
    if type(request.get('from_current_screen')) is not bool:
        raise ValueError('from_current_screen must be a boolean')
    for key in ('timeout_seconds', 'deadline_monotonic'):
        value = request.get(key)
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError('Invalid navigation deadline: ' + key)
    return request


def navigate_only(task, station, from_current_screen):
    """The sole navigation operation; no daily module/food entry is called."""
    if station not in STATIONS:
        raise ValueError('Unknown navigation station')
    task.sleep(0.01)

    def known_activity_screen():
        boxes = task.ocr() or []
        return task._activity_nav_is_world(boxes) or task._activity_nav_is_map(boxes)

    if from_current_screen:
        task.next_frame()
        if not known_activity_screen():
            task.info_set('活动区导航', '未完成：当前不是可识别的活动世界或地图')
            return False
    else:
        task.ensure_main(recheck_time=2, time_out=60)
        if not task.wait_click_ocr(match='活动层', box=task.box.right, time_out=3,
                                   raise_if_not_found=False, after_sleep=0.5):
            task.info_set('活动区导航', '未完成：未确认活动层入口')
            return False
        if not task.wait_until(known_activity_screen, time_out=20):
            task.info_set('活动区导航', '未完成：未确认进入活动世界或地图')
            return False
    return task.navigate_activity_station(STATIONS[station])


def navigation_task_class(base_class, request, result, cancelled, snapshot, run_dir):
    """Build a dedicated SDK task without inheriting the daily execution path."""
    class ActivityStationNavigation(base_class):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.name = '导航验证：' + STATIONS[request['station']]
            self.default_config = {}
            self.config_description = {}
            self.config_type = {}
            self.support_schedule_task = False
            self.enable_after_start = False
            self.exit_after_task = False

        def send_key(self, key, *args, **kwargs):
            if str(key).lower() == 'f':
                raise RuntimeError('Navigation verification cannot press the F interaction key')
            return super().send_key(key, *args, **kwargs)

        def send_key_down(self, key, *args, **kwargs):
            if str(key).lower() == 'f':
                raise RuntimeError('Navigation verification cannot hold the F interaction key')
            return super().send_key_down(key, *args, **kwargs)

        def _corner_key(self, key, duration):
            window = self.executor.interaction.hwnd_window
            result.setdefault('navigation_keys', []).append({
                'key': key, 'seconds': duration, 'foreground': bool(window.is_foreground()),
            })
            return super()._corner_key(key, duration)

        def execute_module(self):
            raise RuntimeError('Navigation verification cannot execute activity daily actions')

        def run(self):
            result['stage'] = 'navigation'
            result['started_utc'] = datetime.now(timezone.utc).isoformat()
            try:
                if cancelled.is_set():
                    result['status'] = 'cancelled'
                    return
                snapshot(self, 'before')
                value = navigate_only(self, request['station'], request['from_current_screen'])
                result['status'] = ('confirmed' if value is True else
                                    'incomplete' if value is False else 'unverified')
                result['return_type'] = type(value).__name__
                # Preserve fresh evidence at the prompt without pressing F or
                # returning home. A stop during this read still cancels the run.
                self.next_frame()
            except BaseException as error:
                result.update(status='cancelled' if cancelled.is_set() else 'error',
                              exception_type=type(error).__name__, error=str(error))
                raise
            finally:
                snapshot(self, 'after')
                result['task_info'] = dict(self.info)
                result['finished_utc'] = datetime.now(timezone.utc).isoformat()
                write_json(run_dir / 'worker-result.json', result)

    return ActivityStationNavigation


def worker(run_dir):
    require_fork_python()
    require_admin()
    request = read_request(run_dir)
    result = {'station': request['station'], 'status': 'error', 'stage': 'initializing'}
    state = {'app': None, 'task': None}
    finished, cancelled = threading.Event(), threading.Event()

    def watch_stop():
        while not finished.wait(0.1):
            if (run_dir / 'STOP').exists() or time.monotonic() >= request['deadline_monotonic']:
                cancelled.set()
                task, app = state['task'], state['app']
                if task is not None:
                    task.disable()
                if app is not None:
                    if app.task_executor is not None:
                        app.task_executor.stop()
                    app.exit_event.set()
                # Repeat while SDK initialization may still publish app/task.

    threading.Thread(target=watch_stop, name='ActivityNavigationStop', daemon=True).start()
    try:
        os.chdir(ROOT)
        sys.argv = [str(Path(__file__).resolve())]
        for key in tuple(os.environ):
            if key.startswith('PYAPPIFY_'):
                os.environ.pop(key, None)
        os.environ['OK_GF2_LOCAL_PACKAGE'] = '1'
        os.environ['OK_DISABLE_FILE_LOG'] = '1'
        from src.launcher_compat import prepare_startup
        prepare_startup()
        from copy import deepcopy
        import cv2
        import ok
        import win32gui
        from ok import OK
        from src.config import config
        from src.tasks.daily.ActivityAreaTask import ActivityAreaTask
        from scripts.capture_game import find_game_window

        hwnd, pid, process_path = find_game_window()
        if win32gui.IsIconic(hwnd) or not win32gui.IsWindowVisible(hwnd):
            raise RuntimeError('The already-running game window must be visible and not minimized')
        result.update(target={'hwnd': hwnd, 'pid': pid, 'path': process_path},
                      interpreter=sys.executable, framework=ok.__file__)
        app_config = deepcopy(config)
        app_config.pop('gui', None)
        app_config.update(use_gui=False, debug=False, locale='zh_CN', check_mutex=False,
                          config_folder=str(run_dir / 'configs'),
                          screenshots_folder=str(run_dir / 'screenshots'),
                          click_screenshots_folder=str(run_dir / 'clicks'),
                          disable_file_log=True, analytics=None, custom_tasks=False,
                          onetime_tasks=[], trigger_tasks=[])
        app_config['template_tab'] = {'generate_label_enum': False}
        app_config['windows']['start_exe'] = False
        app = state['app'] = OK(app_config)
        app.global_config.get_config('Basic Options').update({
            'Auto Start Game When App Starts': False,
            'Auto Resize Game Window': False,
            'Kill Launcher After Start': False,
            'Exit App when Game Exits': False,
        })
        app.global_config.get_config('Notification')['System Notification'] = False
        app.device_manager.config['selected_hwnd'] = hwnd
        app.device_manager.config['selected_exe'] = 'GF2_Exilium.exe'

        def snapshot(task, name):
            frame = task.executor.nullable_frame()
            if frame is not None:
                success, encoded = cv2.imencode('.png', frame)
                if success:
                    (run_dir / (name + '.png')).write_bytes(encoded.tobytes())

        task_class = navigation_task_class(ActivityAreaTask, request, result, cancelled, snapshot, run_dir)
        task = state['task'] = app.get_onetime_task(task_class)
        if not cancelled.is_set():
            app.run_task(task, exit_after=False)
        if cancelled.is_set():
            result['status'] = 'cancelled'
        elif result['stage'] == 'initializing':
            result.update(status='error', error='Framework did not enter the navigation task')
    except BaseException as error:
        result.update(status='cancelled' if cancelled.is_set() else 'error',
                      exception_type=type(error).__name__, error=str(error))
        traceback.print_exc()
    finally:
        finished.set()
        app = state['app']
        if app is not None:
            app.quit()
            if app.task_executor is not None:
                app.task_executor.stop()
                app.task_executor.request_destroy()
        write_json(run_dir / 'worker-result.json', result)
    return EXIT_CODES[result['status']]


def supervise(args):
    require_fork_python()
    require_admin()
    if args.output:
        run_dir = args.output.resolve()
        run_dir.mkdir(parents=True, exist_ok=False)
    else:
        output_root = ROOT / 'build' / 'activity-navigation'
        output_root.mkdir(parents=True, exist_ok=True)
        run_dir = Path(tempfile.mkdtemp(prefix=args.station + '-', dir=output_root))
    started = time.monotonic()
    request = {'station': args.station, 'from_current_screen': args.from_current_screen,
               'deadline_monotonic': started + args.timeout, 'timeout_seconds': args.timeout}
    write_json(run_dir / 'request.json', request)
    stop_file = run_dir / 'STOP'
    print(f'Output: {run_dir}\nLog: {run_dir / "runner.log"}\nStop: create {stop_file}', flush=True)
    environment = os.environ.copy()
    environment.update(PYTHONUTF8='1', PYTHONUNBUFFERED='1')
    reason = stop_started = None
    forced = False
    with (run_dir / 'runner.log').open('w', encoding='utf-8') as log:
        process = subprocess.Popen(
            [str(PYTHON), '-X', 'utf8', '-u', str(Path(__file__).resolve()),
             '--station', args.station, '--_worker', str(run_dir)],
            cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW)
        while process.poll() is None:
            try:
                now = time.monotonic()
                if reason is None:
                    if stop_file.exists():
                        reason = 'cancelled'
                    elif now >= request['deadline_monotonic']:
                        reason = 'timeout'
                    if reason:
                        stop_file.touch(exist_ok=True)
                        stop_started = now
                if stop_started is not None and now - stop_started >= 5:
                    process.terminate()
                    process.wait(timeout=5)
                    forced = True
                    break
                time.sleep(0.1)
            except KeyboardInterrupt:
                reason = 'cancelled'
                stop_file.touch(exist_ok=True)
                if stop_started is None:
                    stop_started = time.monotonic()
    result_file = run_dir / 'worker-result.json'
    result = json.loads(result_file.read_text(encoding='utf-8')) if result_file.exists() else {
        'station': args.station, 'status': 'error', 'error': 'Worker exited before recording a result'}
    if reason:
        result.update(task_status=result['status'], status=reason)
    elif process.returncode != EXIT_CODES.get(result['status'], 1):
        result.update(task_status=result['status'], status='error',
                      error='Worker exit code does not match its recorded task result')
    result.update(worker_exit_code=process.returncode, worker_forced_termination=forced,
                  elapsed_seconds=round(time.monotonic() - started, 3), run_dir=str(run_dir))
    write_json(run_dir / 'result.json', result)
    print(f'Result: {result["status"]} ({run_dir / "result.json"})', flush=True)
    return EXIT_CODES.get(result['status'], 1)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--station', required=True, choices=STATIONS)
    parser.add_argument('--output', type=Path, help='New, nonexistent evidence directory')
    parser.add_argument('--timeout', type=positive_seconds, default=180,
                        help='Total seconds including SDK initialization; cancellation grace is 5 seconds')
    parser.add_argument('--from-current-screen', action='store_true',
                        help='Require an already visible activity-world or map screen')
    parser.add_argument('--_worker', type=Path, help=argparse.SUPPRESS)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return worker(args._worker.resolve()) if args._worker else supervise(args)
    except (ValueError, OSError, RuntimeError) as error:
        print(f'Cannot run activity navigation: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
