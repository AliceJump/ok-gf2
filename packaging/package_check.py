"""Checks shipped as app/package_check.py in the self-contained Windows package."""

import argparse
import contextlib
import importlib
from importlib import metadata
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import threading
import time
import traceback
from unittest.mock import patch


MODULE_DISTRIBUTIONS = {
    "ok": "ok-script",
    "pyappify": "pyappify",
    "numpy": "numpy",
    "cv2": "opencv-python",
    "PySide6": "ok-pyside-minimal",
    "openvino": "openvino-minimal",
    "onnxocr": "onnxocr-ppocrv6",
}
BASELINE_VERSIONS = {
    "ok-script": "3.0.26",
    "pyappify": "1.0.28",
    "numpy": "2.5.5",
    "opencv-python": "5.1.0.95",
    "ok-pyside-minimal": "6.12.1",
    "openvino-minimal": "2026.5.1",
    "onnxocr-ppocrv6": "0.0.2",
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_daily_task_hierarchy(layout, registrations, module_defaults):
    """Validate the live cards against the shipped task configuration."""
    main, children, others = layout.ordered_cards()
    require(main is not None, "Daily task hierarchy is missing its main task")
    main_name = type(main.task).__name__
    require(main_name == "DailyRoutineTask" and main_name in module_defaults,
            "Daily task hierarchy has an unexpected main task")

    daily_registrations = [(module, name) for module, name in registrations
                           if module.startswith("src.tasks.daily.") or name in module_defaults]
    registered_names = [name for _, name in daily_registrations]
    require(len(registered_names) == len(module_defaults)
            and set(registered_names) == set(module_defaults),
            "Daily task registrations do not match the configured modules")

    modules = main.task.modules
    module_classes = [task_class for _, _, task_class in modules]
    module_names = [task_class.__name__ for task_class in module_classes]
    expected_children = set(module_defaults) - {main_name}
    require(len(module_names) == len(expected_children)
            and set(module_names) == expected_children,
            "Daily main task does not include every configured module exactly once")
    options = [option for _, option, _ in modules]
    # Switching accounts controls the whole routine; it is not a child task.
    child_options = set(module_defaults[main_name]) - {"自动切换账号"}
    require(len(options) == len(child_options)
            and set(options) == child_options,
            "Daily main task switches do not match its configured modules")
    require([type(card.task) for card in children] == module_classes,
            "Daily child cards are missing, duplicated, or out of task order")

    cards = [main, *children]
    card_registrations = [(type(card.task).__module__, type(card.task).__name__) for card in cards]
    require(set(card_registrations) == set(daily_registrations),
            "Daily task cards do not match their registered task classes")
    require(not any(type(card.task).__name__ in module_defaults for card in others),
            "Daily task cards are duplicated or outside the main task hierarchy")


def package_paths():
    app_dir = Path(__file__).resolve().parent
    root = app_dir.parent
    runtime = root / "runtime"
    require(app_dir.name == "app", "Run the copy of package_check.py inside the built app directory")
    require(runtime.is_dir(), "The package runtime directory is missing")
    require(Path(sys.executable).resolve().is_relative_to(runtime), "Python executable is outside the package runtime")
    require(Path(sys.prefix).resolve() == runtime.resolve(), "sys.prefix does not point to the package runtime")
    require(Path(sys.base_prefix).resolve() == runtime.resolve(), "Python depends on a base installation outside this package")
    return root, app_dir, runtime.resolve()


def prepare_imports(app_dir, runtime):
    """Exclude inherited development checkouts and global site-packages."""
    allowed = []
    for entry in sys.path:
        if not entry:
            continue
        resolved = Path(entry).resolve()
        if resolved.is_relative_to(runtime) and entry not in allowed:
            allowed.append(entry)
    sys.path[:] = [str(app_dir), *allowed]
    os.chdir(app_dir)


def check_package(root, app_dir, runtime):
    manifest = json.loads((root / "build-info.json").read_text(encoding="utf-8-sig"))
    version = manifest.get("version")
    require(isinstance(version, str) and bool(version.strip()), "build-info.json has no package version")
    expected = dict(BASELINE_VERSIONS)
    if isinstance(manifest.get("dependencies"), dict):
        expected.update(manifest["dependencies"])

    versions = {}
    loaded = {}
    for name, distribution_name in MODULE_DISTRIBUTIONS.items():
        module = importlib.import_module(name)
        origin = getattr(module, "__file__", None)
        require(origin is not None, f"Cannot determine the origin of {name}")
        require(Path(origin).resolve().is_relative_to(runtime), f"{name} was imported from outside runtime: {origin}")
        distribution = metadata.distribution(distribution_name)
        require(Path(distribution.locate_file("")).resolve().is_relative_to(runtime),
                f"{distribution_name} metadata came from outside runtime")
        actual = distribution.version
        require(actual == expected[distribution_name],
                f"{distribution_name}: expected {expected[distribution_name]}, found {actual}")
        versions[distribution_name] = actual
        loaded[name] = module

    onnx_models = Path(loaded["onnxocr"].__file__).resolve().parent / "models"
    model_dir = onnx_models / "ppocrv6" / "small"
    resources = [
        onnx_models / "ppocrv5" / "cls" / "cls.onnx",
        model_dir / "det" / "det.onnx",
        model_dir / "rec" / "rec.onnx",
        model_dir / "ppocrv6_dict.txt",
        model_dir / "manifest.json",
        app_dir / "assets" / "coco_annotations.json",
        app_dir / "assets" / "ocr_fix" / "ocr_text_fix.json",
    ]
    for resource in resources:
        require(resource.is_file() and resource.stat().st_size > 0, f"Required resource is missing or empty: {resource}")
    return {
        "check": "self-test", "status": "passed", "version": version,
        "python": sys.version.split()[0], "runtime": str(runtime),
        "dependencies": versions, "resources": len(resources),
    }


class Tee:
    """Keep diagnostic output visible to the launcher and in the isolated run log."""

    def __init__(self, output, log):
        self.output = output
        self.log = log
        self.lock = threading.RLock()
        self.encoding = "utf-8"

    def write(self, text):
        with self.lock:
            if self.output is not None:
                self.output.write(text)
            if not self.log.closed:
                self.log.write(text)
            self.flush()
        return len(text)

    def flush(self):
        with self.lock:
            if self.output is not None:
                self.output.flush()
            if not self.log.closed:
                self.log.flush()

    def isatty(self):
        return False


def smoke_test(root, app_dir, runtime):
    require(os.environ.get("OK_GF2_LOCAL_PACKAGE") == "1", "Smoke test requires OK_GF2_LOCAL_PACKAGE=1")
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["OK_DISABLE_FILE_LOG"] = "1"
    # A package check must never inherit a running launcher's PID or update source.
    for name in list(os.environ):
        if name.startswith("PYAPPIFY_"):
            os.environ.pop(name, None)
    check_root = root / "check-data"
    check_root.mkdir(exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="smoke-", dir=check_root))
    for name in ("configs", "screenshots", "logs"):
        (run_dir / name).mkdir()

    with (run_dir / "logs" / "smoke.log").open("w", encoding="utf-8") as log:
        output = Tee(sys.stdout, log)
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            try:
                return run_smoke(root, app_dir, runtime, run_dir)
            except BaseException:
                traceback.print_exc(file=sys.stdout)
                raise


def run_smoke(root, app_dir, runtime, run_dir):
    instances = []
    timers = []
    observed = []
    failures = []
    started = time.monotonic()
    sys.argv = [str(app_dir / "main.py")]

    with patch("subprocess.Popen", side_effect=AssertionError("Package smoke test attempted to spawn a child process")) as spawn:
        summary = check_package(root, app_dir, runtime)
        from src.launcher_compat import prepare_startup
        prepare_startup()
        from src.config import config
        config["config_folder"] = str(run_dir / "configs")
        config["screenshots_folder"] = str(run_dir / "screenshots")
        config["disable_file_log"] = True
        config["check_mutex"] = False
        config["analytics"] = None
        config["windows"]["start_exe"] = False

        from ok import OK
        from PySide6.QtCore import QTimer, Qt
        original_init = OK.__init__
        original_start = OK.start

        def monitored_init(app, *args, **kwargs):
            instances.append(app)
            return original_init(app, *args, **kwargs)

        def monitored_start(app):
            display_deadline = time.monotonic() + 30

            def on_event_loop():
                try:
                    window = getattr(app.app, "main_window", None)
                    if window is None or not window.isVisible():
                        require(time.monotonic() < display_deadline, "The real main window was not shown")
                        QTimer.singleShot(100, on_event_loop)
                        return
                    visible_since = time.monotonic()

                    def finish():
                        try:
                            elapsed = time.monotonic() - visible_since
                            require(elapsed >= 35, f"GUI ran for only {elapsed:.1f} seconds")
                            require(app.app.main_window.about_tab.update_card is None,
                                    "Offline package still exposes the launcher update card")
                            from types import SimpleNamespace
                            from src.ui.DailyTaskLayout import ordered_daily_tasks
                            tasks_page = getattr(app.app.main_window, "tasks_page", None)
                            require(tasks_page is not None and tasks_page.has_tasks(),
                                    "ok-script 3.x TasksPage was not initialized with tasks")
                            main_task, child_tasks, other_tasks = ordered_daily_tasks(app.task_executor.onetime_tasks)
                            layout_proxy = SimpleNamespace(
                                ordered_cards=lambda: (
                                    SimpleNamespace(task=main_task) if main_task is not None else None,
                                    [SimpleNamespace(task=t) for t in child_tasks],
                                    [SimpleNamespace(task=t) for t in other_tasks],
                                )
                            )
                            from src.tasks.daily.defaults import DAILY_MODULE_DEFAULTS
                            check_daily_task_hierarchy(layout_proxy,
                                                       config["onetime_tasks"], DAILY_MODULE_DEFAULTS)
                            require(spawn.call_count == 0, "A child-process launch was attempted")
                            observed.append(elapsed)
                        except BaseException as error:
                            failures.append(f"{type(error).__name__}: {error}")
                        finally:
                            app.quit()

                    timer = QTimer()
                    timer.setTimerType(Qt.TimerType.PreciseTimer)
                    timer.setSingleShot(True)
                    timer.timeout.connect(finish)
                    timers.append(timer)
                    timer.start(36_000)
                except BaseException as error:
                    failures.append(f"{type(error).__name__}: {error}")
                    app.quit()

            QTimer.singleShot(0, on_event_loop)
            return original_start(app)

        try:
            with patch.object(OK, "__init__", monitored_init), patch.object(OK, "start", monitored_start):
                try:
                    runpy.run_path(str(app_dir / "main.py"), run_name="__main__")
                except SystemExit as result:
                    require(result.code in (None, 0), f"main.py exited with code {result.code}")
            require(not failures, "; ".join(failures))
            require(observed, "The main-window smoke test did not reach its 36-second check")
            spawn.assert_not_called()
        finally:
            for timer in timers:
                timer.stop()
            for app in instances:
                if not app.exit_event.is_set():
                    app.quit()

    return {
        "check": "smoke-test", "status": "passed", "version": summary["version"],
        "gui_seconds": round(observed[0], 1), "total_seconds": round(time.monotonic() - started, 1),
        "child_processes": 0, "update_card": None, "diagnostics": str(run_dir),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--smoke-test", action="store_true")
    arguments = parser.parse_args()
    try:
        root, app_dir, runtime = package_paths()
        prepare_imports(app_dir, runtime)
        result = smoke_test(root, app_dir, runtime) if arguments.smoke_test else check_package(root, app_dir, runtime)
    except BaseException as error:
        print(json.dumps({"check": "smoke-test" if arguments.smoke_test else "self-test",
                          "status": "failed", "error": f"{type(error).__name__}: {error}"}, ensure_ascii=False), flush=True)
        return 1
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
