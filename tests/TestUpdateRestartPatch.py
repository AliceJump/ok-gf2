# 资源更新弹窗补丁回归测试
import importlib.util
import sys
import time
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "src" / "patches" / "update_restart_patch.py"


class Box:
    def __init__(self, name, x=900, y=700, width=120, height=50):
        self.name = name
        self.x, self.y, self.width, self.height = x, y, width, height


MAIN = [Box("整备室"), Box("公共区")]
DIALOG = [Box("提示"), Box("资源更新完毕，需要重新启动游戏"), Box("确认")]
DIALOG_ALT = [Box("提示"), Box("需要重新启动游戏"), Box("确认")]
NO_BTN = [Box("提示"), Box("资源更新完毕，需要重新启动游戏")]
ONLY_BTN = [Box("提示"), Box("确认")]


class ScreenPosition:
    center = Box("center", x=480, y=270, width=960, height=540)


class FakeBaseGfTask:
    def is_main(self, *args, **kwargs):
        self.calls.append("orig_is_main")
        if getattr(self, "is_main_raises", False):
            raise AttributeError("'NoneType' object has no attribute 'shape'")
        return True

    def ensure_main(self, recheck_time=1, time_out=30, esc=True):
        self.calls.append(("orig_ensure_main", recheck_time, time_out, esc))
        return "ok"


for name in ("src", "src.core", "src.patches"):
    mod = types.ModuleType(name)
    mod.__path__ = []
    sys.modules[name] = mod
core = types.ModuleType("src.core.BaseGfTask")
core.BaseGfTask = FakeBaseGfTask
sys.modules["src.core.BaseGfTask"] = core

spec = importlib.util.spec_from_file_location("src.patches.update_restart_patch", PATCH)
P = importlib.util.module_from_spec(spec)
spec.loader.exec_module(P)
P.install_update_restart_patch()


class FakeTask(FakeBaseGfTask):
    def __init__(self, frame=None, ocr_raises=False, is_main_raises=False):
        self.calls = []
        self.clicks = []
        self.logs = []
        self.frame = frame if frame is not None else []
        self.ocr_raises = ocr_raises
        self.is_main_raises = is_main_raises
        self.box = ScreenPosition()

    def ocr(self, *args, **kwargs):
        self.calls.append(("ocr", kwargs.get("box")))
        if self.ocr_raises:
            raise AttributeError("'NoneType' object has no attribute 'shape'")
        return self.frame

    def click_box(self, box, **kwargs):
        self.clicks.append(box.name)

    def log_info(self, msg, **kwargs):
        self.logs.append(msg)

    def sleep(self, s):
        self.calls.append(("sleep", s))


class UpdateRestartPatchTest(unittest.TestCase):
    def setUp(self):
        P._LAST_CLICK = 0.0

    def test_main_screen_does_not_click(self):
        task = FakeTask(MAIN)
        result = task.is_main()
        self.assertFalse(task.clicks)
        self.assertIs(result, True)
        self.assertIn("orig_is_main", task.calls)

    def test_update_dialog_clicks_confirm(self):
        task = FakeTask(DIALOG)
        result = task.is_main()
        self.assertEqual(["确认"], task.clicks)
        self.assertIs(result, False)
        self.assertNotIn("orig_is_main", task.calls)
        self.assertEqual(1, len(task.logs))
        self.assertIn("更新弹窗", task.logs[0])

    def test_cooldown_prevents_repeated_clicks(self):
        FakeTask(DIALOG).is_main()
        task = FakeTask(DIALOG)
        result = task.is_main()
        self.assertFalse(task.clicks)
        self.assertIs(result, True)

    def test_missing_confirm_button_does_not_click(self):
        task = FakeTask(NO_BTN)
        task.is_main()
        self.assertFalse(task.clicks)

    def test_other_confirm_dialog_does_not_click(self):
        task = FakeTask(ONLY_BTN)
        task.is_main()
        self.assertFalse(task.clicks)

    def test_short_restart_text_matches(self):
        task = FakeTask(DIALOG_ALT)
        task.is_main()
        self.assertEqual(["确认"], task.clicks)

    def test_blank_frame_is_skipped(self):
        task = FakeTask(ocr_raises=True)
        self.assertIs(task.is_main(), True)

    def test_normal_timeout_unchanged(self):
        task = FakeTask(MAIN)
        task.ensure_main(time_out=90)
        self.assertIn(("orig_ensure_main", 1, 90, True), task.calls)

    def test_timeout_extended_after_dialog_confirm(self):
        P._LAST_CLICK = time.time()
        task = FakeTask(MAIN)
        task.ensure_main(recheck_time=1, time_out=90, esc=False)
        self.assertIn(("orig_ensure_main", 1, P._RESTART_GRACE, False), task.calls)

    def test_blank_frame_error_swallowed_during_restart(self):
        P._LAST_CLICK = time.time()
        task = FakeTask([], is_main_raises=True)
        self.assertIs(task.is_main(), False)
        self.assertTrue(any(call[0] == "sleep" for call in task.calls if isinstance(call, tuple)))

    def test_blank_frame_error_propagates_outside_restart(self):
        task = FakeTask([], is_main_raises=True)
        with self.assertRaises(AttributeError):
            task.is_main()

    def test_install_is_idempotent(self):
        before = FakeBaseGfTask.is_main
        P.install_update_restart_patch()
        self.assertIs(before, FakeBaseGfTask.is_main)


if __name__ == "__main__":
    unittest.main()
