"""Run one explicit DailyTask step with the installed ok-script capture/input.

Run from an elevated PowerShell with the fork's Python. The game must already
be open. This does not call DailyTask.run(), start the game, or exit the game.
Each invocation owns a new output directory: create its STOP file to cancel.
The supervisor first cancels through TaskExecutor, then terminates only its
own worker if cancellation/cleanup exceeds five seconds.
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
AUTO_CONFIRMED = "已确认启用游戏内全局自动功能"
COMMON_OPTIONS = {AUTO_CONFIRMED: bool, "自主循环": bool}
# Names are explicit methods, never an arbitrary getattr supplied by the user.
STEPS = {
    "mail": ("邮件", {}),
    "activities": ("情报和战前补给", {}),
    "free_time_layer": ("活动层", {"喝水": str, "吃饭": str}),
    "tea": ("活动层", {"喝水": str}),
    "meal": ("活动层", {"吃饭": str}),
    "gongongqu": ("自主循环", {}),
    "shopping": ("购买免费礼包", {"商店心愿单购买": bool}),
    "activity": ("活动自律", {"当前物资关卡名称": str}),
    "battle": ("自动刷体力", {"刷钱本": bool, "体力本": str}),
    "arena": ("竞技场", {}),
    "guild": ("班组", {"尘烟": bool}),
    "explore_claim": ("探索领取", {}),
    "star_wish": ("闪耀星愿", {}),
    "collect_support_rewards": ("助战奖励", {}),
    "collect_friend_blessings": ("动态祝福", {}),
    "claim_quest": ("领任务", {}),
    "xunlu": ("大月卡", {}),
}
EXIT_CODES = {"confirmed": 0, "skipped": 0, "incomplete": 2,
              "unverified": 3, "error": 1, "cancelled": 130, "timeout": 124}


def write_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def positive_seconds(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("must be a finite, positive number of seconds")
    return number


def read_options(step, config_path, overrides):
    allowed = COMMON_OPTIONS | STEPS[step][1]
    options = {}
    if config_path:
        # Extract only whitelisted business values. Never persist/log the raw
        # file, credentials, cookies, notification targets, or other settings.
        raw = json.loads(config_path.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError("--config must contain a DailyTask JSON object")
        options = {key: raw[key] for key in allowed if key in raw}
        del raw
    for override in overrides:
        key, separator, value = override.partition("=")
        if not separator or key not in allowed:
            raise ValueError(f"Unsupported --set key for {step}; allowed: {', '.join(allowed)}")
        try:
            options[key] = json.loads(value)
        except json.JSONDecodeError:
            options[key] = value
    for key, value in options.items():
        if type(value) is not allowed[key]:
            raise ValueError(f"Invalid type for option {key}: expected {allowed[key].__name__}")
        if isinstance(value, str) and (not value.strip() or len(value) > 200):
            raise ValueError(f"Invalid empty/oversized option {key}")
    for key, count in (("喝水", 3), ("吃饭", 1)):
        if key in options:
            parts = options[key].split("-")
            try:
                valid = len(parts) == count and all(
                    math.isfinite(float(part)) and float(part) >= 0 for part in parts)
            except ValueError:
                valid = False
            if not valid:
                raise ValueError(f"Invalid movement durations for {key}")
    if "体力本" in options and options["体力本"] not in ("军备解析", "深度搜索", "决策构象", "定向"):
        raise ValueError("Unsupported 体力本 option")
    return options


def require_admin():
    import ctypes
    if os.name != "nt" or not ctypes.windll.shell32.IsUserAnAdmin():
        raise RuntimeError("Run the fork's Python from an administrator PowerShell; this runner does not auto-elevate.")


def run_food_step(task, step, from_current_screen):
    import re
    if not from_current_screen:
        task.wait_click_ocr(match="活动层", box=task.box.right, time_out=2, raise_if_not_found=True)
    if not task.is_free_layer():
        return False
    # With --from-current-screen, the operator has already reached the target
    # world prompt; do_food_flow must still recognize it before any input.
    no_walk = lambda **kwargs: None
    if step == "tea":
        return task.do_food_flow(
            enter_func=no_walk if from_current_screen else task.go_drink, entry_match=re.compile("茶歇一刻"),
            main_btn="制作", second_btn="确认", skip_end_match=["饮品加成"],
            need_extra_confirm=False)
    return task.do_food_flow(
        enter_func=no_walk if from_current_screen else task.go_eat, entry_match=re.compile("美味烹调"),
        main_btn="下一步", second_btn="确认邀请", skip_end_match=["前往战役"],
        need_extra_confirm=True, need_again_test=True)


def worker(run_dir):
    """Only the supervisor calls this; all real game work lives in this process."""
    require_admin()
    request = json.loads((run_dir / "request.json").read_text(encoding="utf-8"))
    step = request["step"]
    options = read_options(step, None, [f"{k}={json.dumps(v)}" for k, v in request["options"].items()])
    stop_file = run_dir / "STOP"
    result = {"step": step, "status": "error", "stage": "initializing"}
    state = {"app": None, "task": None}
    finished = threading.Event()
    cancelled = threading.Event()

    def watch_stop():
        while not finished.wait(0.1):
            if stop_file.exists() or time.monotonic() >= request["deadline_monotonic"]:
                cancelled.set()
                task, app = state["task"], state["app"]
                if task is not None:
                    task.disable()
                if app is not None:
                    if app.task_executor is not None:
                        app.task_executor.stop()
                    app.exit_event.set()
                # Retry if cancellation happened while OK was initializing.

    threading.Thread(target=watch_stop, name="DailyStepStop", daemon=True).start()
    try:
        os.chdir(ROOT)
        sys.path.insert(0, str(ROOT))
        sys.argv = [str(Path(__file__).resolve())]
        for key in tuple(os.environ):
            if key.startswith("PYAPPIFY_"):
                os.environ.pop(key, None)
        os.environ["OK_GF2_LOCAL_PACKAGE"] = "1"
        os.environ["OK_DISABLE_FILE_LOG"] = "1"
        from src.launcher_compat import prepare_startup
        prepare_startup()
        from copy import deepcopy
        import cv2
        import ok
        import win32gui
        from ok import OK
        from src.config import config
        from src.tasks.DailyTask import DailyTask
        from scripts.capture_game import find_game_window

        hwnd, pid, process_path = find_game_window()
        if win32gui.IsIconic(hwnd) or not win32gui.IsWindowVisible(hwnd):
            raise RuntimeError("The already-running game window must be visible and not minimized")
        result.update(target={"hwnd": hwnd, "pid": pid, "path": process_path},
                      interpreter=sys.executable, framework=ok.__file__)
        app_config = deepcopy(config)
        app_config.pop("gui", None)
        app_config.update(use_gui=False, debug=False, locale="zh_CN", check_mutex=False,
                          config_folder=str(run_dir / "configs"),
                          screenshots_folder=str(run_dir / "screenshots"),
                          click_screenshots_folder=str(run_dir / "clicks"),
                          disable_file_log=True, analytics=None, custom_tasks=False,
                          onetime_tasks=[], trigger_tasks=[])
        app_config["template_tab"] = {"generate_label_enum": False}
        app_config["windows"]["start_exe"] = False
        app = state["app"] = OK(app_config)
        app.global_config.get_config("Basic Options").update({
            "Auto Start Game When App Starts": False,
            "Auto Resize Game Window": False,
            "Kill Launcher After Start": False,
            "Exit App when Game Exits": False,
        })
        app.global_config.get_config("Notification")["System Notification"] = False
        app.device_manager.config["selected_hwnd"] = hwnd
        app.device_manager.config["selected_exe"] = "GF2_Exilium.exe"

        def snapshot(task, name):
            # Save the framework's actual last frame synchronously. Framework
            # click/error screenshots are also retained in separate folders.
            frame = task.executor.nullable_frame()
            if frame is not None:
                path = run_dir / f"{name}.png"
                success, encoded = cv2.imencode(".png", frame)
                if success:
                    path.write_bytes(encoded.tobytes())

        class SingleDailyStep(DailyTask):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                for label, _ in self.daily_steps():
                    self.default_config[label] = False
                self.default_config[STEPS[step][0]] = True
                # Potential resource spending needs an explicit business option
                # from --config/--set, never the source's permissive defaults.
                self.default_config.update({"商店心愿单购买": False, "尘烟": False,
                                            "Exit After Task": False})
                self.default_config.update(options)
                self.default_config.pop("用户名", None)
                self.default_config.pop("密码", None)
                self.name = "单步验证：" + step
                self.support_schedule_task = False
                self.enable_after_start = False

            def run(self):
                result["stage"] = "task"
                result["started_utc"] = datetime.now(timezone.utc).isoformat()
                try:
                    if cancelled.is_set():
                        return
                    snapshot(self, "before")
                    if self.config.get("自主循环") and STEPS[step][0] in self.auto_loop_manual_steps:
                        result.update(status="skipped", reason=self.auto_loop_manual_status)
                        return
                    if self.requires_auto_battle() and not self.config.get(AUTO_CONFIRMED):
                        self.confirm_auto_battle_up()
                    if not request["from_current_screen"]:
                        self.ensure_main(recheck_time=2, time_out=90)
                    result["stage"] = "selected_step"
                    if step in ("tea", "meal"):
                        value = run_food_step(self, step, request["from_current_screen"])
                    else:
                        value = getattr(self, step)()
                    result["status"] = ("confirmed" if value is True else
                                        "incomplete" if value is False else "unverified")
                    result["return_type"] = type(value).__name__
                    # A fresh end frame distinguishes results from the frame
                    # last used for a click; cancellation still propagates.
                    self.next_frame()
                except BaseException as error:
                    result.update(status="cancelled" if cancelled.is_set() else "error",
                                  exception_type=type(error).__name__, error=str(error))
                    raise
                finally:
                    snapshot(self, "after")
                    result["task_info"] = dict(self.info)
                    result["finished_utc"] = datetime.now(timezone.utc).isoformat()
                    write_json(run_dir / "worker-result.json", result)

        task = state["task"] = app.get_onetime_task(SingleDailyStep)
        task.exit_after_task = False
        task.config["Exit After Task"] = False
        result["options"] = {key: task.config.get(key) for key in COMMON_OPTIONS | STEPS[step][1]}
        if not cancelled.is_set():
            app.run_task(task, exit_after=False)
        if cancelled.is_set():
            result["status"] = "cancelled"
        elif result["stage"] == "initializing":
            result.update(status="error", error="Framework did not enter the selected task")
    except BaseException as error:
        result.update(status="cancelled" if cancelled.is_set() else "error",
                      exception_type=type(error).__name__, error=str(error))
        traceback.print_exc()
    finally:
        finished.set()
        app = state["app"]
        if app is not None:
            app.quit()
            if app.task_executor is not None:
                app.task_executor.stop()
                app.task_executor.request_destroy()
        write_json(run_dir / "worker-result.json", result)
    return EXIT_CODES[result["status"]]


def supervise(args):
    options = read_options(args.step, args.config, args.set)
    require_admin()
    if args.run_dir:
        run_dir = args.run_dir.resolve()
        run_dir.mkdir(parents=True, exist_ok=False)
    else:
        output_root = ROOT / "build" / "daily-step"
        output_root.mkdir(parents=True, exist_ok=True)
        run_dir = Path(tempfile.mkdtemp(prefix=args.step + "-", dir=output_root))
    started = time.monotonic()
    request = {"step": args.step, "options": options,
               "from_current_screen": args.from_current_screen,
               "deadline_monotonic": started + args.timeout, "timeout_seconds": args.timeout}
    write_json(run_dir / "request.json", request)
    stop_file = run_dir / "STOP"
    print(f"Run directory: {run_dir}\nLog: {run_dir / 'runner.log'}\nStop: create {stop_file}", flush=True)
    environment = os.environ.copy()
    environment["PYTHONUTF8"] = "1"
    environment["PYTHONUNBUFFERED"] = "1"
    reason = None
    stop_started = None
    forced = False
    with (run_dir / "runner.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-u", str(Path(__file__).resolve()),
             "--step", args.step, "--_worker", str(run_dir)],
            cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW)
        while process.poll() is None:
            try:
                now = time.monotonic()
                if reason is None:
                    if stop_file.exists():
                        reason = "cancelled"
                    elif now >= request["deadline_monotonic"]:
                        reason = "timeout"
                    if reason:
                        stop_file.touch(exist_ok=True)
                        stop_started = now
                if stop_started is not None and now - stop_started >= 5:
                    # Popen owns this exact worker PID. Never enumerate or
                    # terminate GF2, other Python processes, or a process tree.
                    process.terminate()
                    process.wait(timeout=5)
                    forced = True
                    break
                time.sleep(0.1)
            except KeyboardInterrupt:
                reason = "cancelled"
                stop_file.touch(exist_ok=True)
                if stop_started is None:
                    stop_started = time.monotonic()
    result_file = run_dir / "worker-result.json"
    result = json.loads(result_file.read_text(encoding="utf-8")) if result_file.exists() else {
        "step": args.step, "status": "error", "error": "Worker exited before recording a result"}
    if reason:
        result["task_status"] = result["status"]
        result["status"] = reason
    elif process.returncode != EXIT_CODES.get(result["status"], 1):
        result["task_status"] = result["status"]
        result.update(status="error", error="Worker exit code does not match its recorded task result")
    result.update(worker_exit_code=process.returncode, worker_forced_termination=forced,
                  elapsed_seconds=round(time.monotonic() - started, 3), run_dir=str(run_dir))
    write_json(run_dir / "result.json", result)
    print(f"Result: {result['status']} ({run_dir / 'result.json'})", flush=True)
    return EXIT_CODES.get(result["status"], 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", required=True, choices=STEPS)
    parser.add_argument("--config", type=Path, help="DailyTask.json to read; only this step's business options are copied")
    parser.add_argument("--set", action="append", default=[], metavar="KEY=JSON", help="Override a whitelisted option")
    parser.add_argument("--timeout", type=positive_seconds, default=600, help="Total seconds including initialization (default: 600); cancellation grace: 5 s")
    parser.add_argument("--run-dir", type=Path, help="New, nonexistent output directory (default: build/daily-step/<unique>)")
    parser.add_argument("--from-current-screen", action="store_true", help="Skip initial ensure_main; tea/meal skip walking and require their world interaction prompt")
    parser.add_argument("--_worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        return worker(args._worker.resolve()) if args._worker else supervise(args)
    except (ValueError, OSError, RuntimeError) as error:
        print(f"Cannot run daily step: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
