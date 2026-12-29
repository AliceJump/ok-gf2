"""Safe shutdown patch: never activate destroyed windows and verify launcher PID/path."""

import logging
import os
from functools import wraps

import psutil

_installed = False


def guard_destroy(original, is_window):
    """Run original on_destroy only while the target HWND is still valid."""

    @wraps(original)
    def guarded(self):
        hwnd = getattr(getattr(self, "hwnd_window", None), "hwnd", None)
        if hwnd and is_window(hwnd):
            return original(self)
        return None

    return guarded


def stop_launcher(pid, executable, timeout, process_factory, logger):
    """Verify executable path before terminating launcher PID."""
    if not pid or not executable:
        return False
    try:
        process = process_factory(pid)
        expected = os.path.normcase(os.path.realpath(executable))
        actual = os.path.normcase(os.path.realpath(process.exe()))
        if actual != expected:
            logger.warning("启动器 PID 已被其他进程使用，跳过终止")
            return False
        process.terminate()
        process.wait(timeout=timeout)
        return True
    except psutil.NoSuchProcess:
        return True
    except (psutil.AccessDenied, psutil.TimeoutExpired, OSError) as error:
        logger.warning(f"启动器未能退出，请手动关闭启动器：{error}")
        return False


def install_shutdown_patch() -> bool:
    """Install idempotent window-destroy and launcher-shutdown guards."""
    global _installed
    if _installed:
        return True

    try:
        from ok.device.interaction_methods.genshin import GenshinInteraction
    except ModuleNotFoundError as error:
        if error.name not in {"ok", "ok.device", "ok.device.interaction_methods", "ok.device.interaction_methods.genshin"}:
            raise
    else:
        import win32gui

        GenshinInteraction.on_destroy = guard_destroy(GenshinInteraction.on_destroy, win32gui.IsWindow)

    try:
        import pyappify
    except ModuleNotFoundError:
        pyappify = None

    if pyappify is not None:
        def kill_launcher(timeout=30, exit_event=None):
            if exit_event is not None and exit_event.is_set():
                return False
            return stop_launcher(
                getattr(pyappify, "pid", None),
                getattr(pyappify, "pyappify_executable", None),
                timeout,
                psutil.Process,
                getattr(pyappify, "_get_logger", lambda: logging.getLogger(__name__))(),
            )

        pyappify.kill_pyappify = kill_launcher

    _installed = True
    return True
