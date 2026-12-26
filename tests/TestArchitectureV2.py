"""Regression suite for v2 architecture upgrade (ok-script 3.x + PP-OCRv6 + ported features)."""

import re
import unittest
from itertools import chain, repeat
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from ok import Box

from src.core.exceptions import SessionStopException
from src.patches.ocr_det_resize_patch import install_ocr_det_resize_patch, make_area_det_resize
from src.patches.ocr_text_fix_patch import _apply_confusion_to_match, _build_char_confusion, reload_ocr_text_fix
from src.patches.shutdown_patch import guard_destroy, stop_launcher
from src.tasks.ClearMapTask import ClearMapTask, merge_maps
from src.tasks.daily.ActivityAreaTask import ActivityAreaTask
from src.tasks.daily.DailyRoutineTask import DailyRoutineTask
from src.tasks.daily.WeeklyTask import WeeklyTask
from src.tasks.FoodStatusMixin import FOOD_AUTO_SKIP_PATTERN, FOOD_SKIP_BUTTON_PATTERN, RETURN_COOKING_PATTERN
from src.tasks.map_recognition import MapRecognizer, extract_map_name, same_map_location, stable_map_names


def _box(name, x, y, w=40, h=20, width=1920, height=1080):
    return Box(round(x * width - w / 2), round(y * height - h / 2), w, h, name=name)


class TestPatchesAndCore(unittest.TestCase):
    def test_ocr_text_fix_expands_confused_chars_safely(self):
        mapping = reload_ocr_text_fix()
        self.assertIn("镜", mapping)
        self.assertIn("一", mapping)
        expanded = _apply_confusion_to_match("下一个")
        self.assertIsInstance(expanded, list)
        self.assertIn("下一个", expanded)
        self.assertIn("下ー个", expanded)
        regex = _apply_confusion_to_match(re.compile(r"^镜像冗余\d+$"))
        self.assertIsNotNone(regex.match("鏡像冗余1"))
        self.assertIsNotNone(regex.match("镜像冗余2"))
        self.assertIsNone(regex.match("镜像冗余abc"))

    def test_build_char_confusion_ignores_mismatched_lengths(self):
        self.assertEqual(_build_char_confusion({"abc": "ab"}), {})

    def test_ocr_det_resize_patch_uses_inter_area_for_4k_downscale_and_linear_otherwise(self):
        import cv2
        import onnxocr.operators as operators

        recorded = []
        real_resize = cv2.resize

        def spy_resize(src, dsize, *args, **kwargs):
            recorded.append((src.shape[:2], dsize, kwargs.get("interpolation")))
            return real_resize(src, dsize, *args, **kwargs)

        wrapped = make_area_det_resize(lambda self, img: (img, [1.0, 1.0]))
        det_max = SimpleNamespace(limit_side_len=960, limit_type="max")
        det_min = SimpleNamespace(limit_side_len=960, limit_type="min")
        with patch("src.patches.ocr_det_resize_patch.cv2.resize", side_effect=spy_resize):
            out_4k, ratios_4k = wrapped(det_max, np.zeros((2133, 3838, 3), dtype=np.uint8))
            out_small, _ = wrapped(det_min, np.zeros((320, 640, 3), dtype=np.uint8))
        self.assertEqual(out_4k.shape[:2], (544, 960))
        self.assertAlmostEqual(ratios_4k[0], 544 / 2133)
        self.assertAlmostEqual(ratios_4k[1], 960 / 3838)
        self.assertEqual(recorded[0][2], cv2.INTER_AREA)
        self.assertEqual(out_small.shape[0], 960)
        self.assertEqual(recorded[1][2], cv2.INTER_LINEAR)
        self.assertTrue(install_ocr_det_resize_patch())
        self.assertTrue(install_ocr_det_resize_patch())
        self.assertTrue(getattr(operators.DetResizeForTest.resize_image_type0, "_ok_gf2_area_det_resize", False))

    def test_shutdown_guard_skips_invalid_window_and_verifies_launcher_path(self):
        original = Mock(return_value="ok")
        wrapped = guard_destroy(original, lambda hwnd: hwnd == 100)
        self.assertIsNone(wrapped(SimpleNamespace(hwnd_window=SimpleNamespace(hwnd=200))))
        original.assert_not_called()
        self.assertEqual(wrapped(SimpleNamespace(hwnd_window=SimpleNamespace(hwnd=100))), "ok")
        original.assert_called_once()

        fake_proc = SimpleNamespace(exe=lambda: r"C:\Other\evil.exe", terminate=Mock(), wait=Mock())
        logger = Mock()
        self.assertFalse(stop_launcher(999, r"C:\Example\ok-gf2.exe", 5, lambda _pid: fake_proc, logger))
        fake_proc.terminate.assert_not_called()

    def test_is_main_raises_session_stop_on_disconnect_dialog(self):
        executor = SimpleNamespace(scene=None, current_task=None, method=SimpleNamespace(width=1920, height=1080))
        task = DailyRoutineTask(executor, None)
        task.ocr = Mock(return_value=[_box("连接已断开，将返回登录界面", 0.5, 0.5)])
        with self.assertRaises(SessionStopException):
            task.is_main(esc=True)


class TestMapRecognitionAndClearMap(unittest.TestCase):
    def test_extract_map_name_and_location_merge(self):
        self.assertEqual(extract_map_name("SA-1-5*"), "SA-1-5")
        self.assertEqual(extract_map_name("KF1-12"), "KF-1-12")
        self.assertEqual(extract_map_name("1－3"), "1-3")
        self.assertIsNone(extract_map_name("普通对话 1-2 和 1-3"))
        b1 = Box(100, 200, 60, 20, name="1-1")
        b2 = Box(104, 202, 58, 18, name="1-1")
        self.assertTrue(same_map_location(b1, b2))
        self.assertTrue(stable_map_names([b1], [b2], tolerance=10))
        self.assertFalse(stable_map_names([b1], [Box(500, 200, 60, 20, name="1-1")], tolerance=10))

    def test_map_recognizer_normalizes_720p_and_triggers_white_gray_fallback(self):
        class FakeEngine:
            def __init__(self):
                self.calls = 0

            def ocr(self, image, cls=False):
                self.calls += 1
                if self.calls == 1:
                    return [[([[100, 100], [180, 100], [180, 130], [100, 130]], ("1-1", 0.85))]]
                return [[
                    ([[100, 100], [180, 100], [180, 130], [100, 130]], ("1-1", 0.95)),
                    ([[400, 100], [490, 100], [490, 130], [400, 130]], ("SA-1-2", 0.96)),
                ]]

        engine = FakeEngine()
        recognizer = MapRecognizer(engine=engine)
        frame_720p = np.zeros((720, 1280, 3), dtype=np.uint8)
        boxes = recognizer.recognize(frame_720p)
        self.assertEqual(engine.calls, 2)
        self.assertEqual([b.name for b in boxes], ["1-1", "SA-1-2"])
        self.assertLess(boxes[0].x, 1280)
        self.assertLess(boxes[1].x, 1280)

    def test_merge_maps_keeps_identities_aligned(self):
        b1 = Box(200, 300, 40, 20, name="1-2")
        b2 = Box(50, 300, 40, 20, name="1-1")
        merged, groups = merge_maps([b1, b2])
        ordered = sorted(zip(merged, groups, strict=True), key=lambda item: item[0].x)
        self.assertEqual([b.name for b, _ in ordered], ["1-1", "1-2"])
        self.assertEqual([g for _, g in ordered], [{"1-1"}, {"1-2"}])
        task = ClearMapTask(SimpleNamespace(scene=None, current_task=None), None)
        self.assertIsInstance(task._map_recognizer, MapRecognizer)


class TestActivityLayerEdgeFixes(unittest.TestCase):
    def test_skip_button_accepts_icon_prefix_and_rejects_dialogue_sentence(self):
        for good in ("跳过", "日跳过", "口跳过", "□ 跳 过", "▶跳过", "|跳过", "@跳过动画", "8 跳 过"):
            self.assertIsNotNone(FOOD_SKIP_BUTTON_PATTERN.search(good), good)
        for bad in ("我们可以跳过这个步骤", "是否跳过本段剧情", "自动跳过", "C自动跳过", "不可跳过", "已跳过"):
            self.assertIsNone(FOOD_SKIP_BUTTON_PATTERN.search(bad), bad)
        for merged_good in ("自动跳过", "C自动跳过", "8自动#跳过", "(自动)▶|跳过动画"):
            self.assertIsNotNone(FOOD_AUTO_SKIP_PATTERN.search(merged_good), merged_good)
        for merged_bad in ("不要自动跳过", "是否自动跳过", "请自动跳过"):
            self.assertIsNone(FOOD_AUTO_SKIP_PATTERN.search(merged_bad), merged_bad)
        self.assertIsNotNone(RETURN_COOKING_PATTERN.search("↺返回烹饪"))

    def _make_activity_task(self):
        executor = SimpleNamespace(
            scene=None,
            current_task=None,
            method=SimpleNamespace(width=1920, height=1080),
            frame=np.zeros((1080, 1920, 3), dtype=np.uint8),
        )
        task = ActivityAreaTask(executor, None)
        task.is_adb = Mock(return_value=False)
        task.sleep = Mock()
        task.next_frame = Mock()
        task.click = Mock()
        task.send_key = Mock()
        task.back = Mock()
        task.log_info = Mock()
        task.log_error = Mock()
        task.info_set = Mock()
        task.screenshot = Mock()
        return task

    def test_drink_overwrite_modal_cancels_and_verifies_done(self):
        task = self._make_activity_task()
        task.food_daily_status = Mock(side_effect=["available", "done"])
        task.return_to_activity_world = Mock(return_value=True)
        task.wait_ocr = Mock(side_effect=[
            [_box("茶歇一刻0/1", 0.7, 0.5)],  # entry prompt
            None,  # 今日已饮用 check
        ])
        task.wait_click_ocr = Mock(return_value=[_box("制作", 0.85, 0.9)])
        overwrite_frame = [
            _box("同名饮品已生效，是否覆盖", 0.5, 0.45),
            _box("取消", 0.4, 0.65),
            _box("确认", 0.6, 0.65),
        ]
        task.ocr = Mock(side_effect=[
            [],  # payment check after F
            overwrite_frame,  # post main_btn frame
            [],  # modal gone after cancel
        ])
        with patch("src.tasks.ActivityAreaMixin.ensure_tea_available", return_value=True):
            result = task.do_food_flow(
                enter_func=lambda after_sleep=1: True,
                entry_match=re.compile("茶歇一刻"),
                main_btn="制作",
                second_btn="确认",
                skip_end_match=["饮品加成"],
            )
        self.assertTrue(result)
        self.assertEqual([c.args[0].name for c in task.click.call_args_list], ["取消"])

    def test_meal_cooking_failure_retries_in_place_and_succeeds(self):
        task = self._make_activity_task()
        task.food_daily_status = Mock(side_effect=["available", "done"])
        task.is_free_layer = Mock(return_value=True)
        task.wait_ocr = Mock(side_effect=[
            [_box("美味烹调", 0.7, 0.5)],  # entry prompt
            [_box("常规菜品", 0.5, 0.1)],  # menu header
            [_box("常规菜品每日首次免费，与自研菜品效果不叠加", 0.5, 0.9)],
            [_box("02 邀请人形", 0.5, 0.1)],  # 1st attempt invite
            [_box("02 邀请人形", 0.5, 0.1)],  # 2nd attempt invite after 返回烹饪
            None,  # reward close popup check
        ])
        task.wait_click_ocr = Mock(return_value=[_box("ok", 0.8, 0.9)])
        task._food_finish_result = Mock(side_effect=["retry_cooking", True])
        task.ocr = Mock(side_effect=[
            [],  # after F payment check
            [],  # after 1st 下一步
            [_box("返回烹饪", 0.4, 0.85), _box("确认", 0.6, 0.85)],  # recover read
            [_box("常规菜品", 0.5, 0.1), _box("下一步", 0.85, 0.9)],  # returned to menu
            [],  # after 2nd 下一步
        ])
        result = task.do_food_flow(
            enter_func=lambda after_sleep=1: True,
            entry_match=re.compile("美味烹调"),
            main_btn="下一步",
            second_btn="确认邀请",
            skip_end_match=["前往战役"],
            need_again_test=True,
        )
        self.assertTrue(result)
        self.assertEqual(task.send_key.call_count, 1)  # Never re-entered F or walked again
        self.assertEqual([c.args[0].name for c in task.click.call_args_list], ["返回烹饪"])


class TestShopWishlistPurchase(unittest.TestCase):
    def _make_shop_task(self, *frames):
        executor = SimpleNamespace(scene=None, current_task=None, method=SimpleNamespace(width=1920, height=1080))
        task = WeeklyTask(executor, None)
        task.is_adb = Mock(return_value=False)
        task.ensure_main = Mock(return_value=True)
        task.sleep = Mock()
        task.next_frame = Mock(return_value=np.zeros((1080, 1920, 3), dtype=np.uint8))
        task.send_key = Mock()
        task.click = Mock()
        task.click_relative = Mock()
        task.info_set = Mock()
        task.log_info = Mock()
        task.log_error = Mock()
        task.screenshot = Mock()
        task.ocr = Mock(side_effect=chain(frames, repeat(frames[-1] if frames else [])))
        return task

    def test_wishlist_buys_available_shop_and_skips_empty_shops(self):
        exchange_tabs = [
            _box("家具商店", 0.10, 0.25),
            _box("班组商店", 0.10, 0.35),
            _box("调度商店", 0.10, 0.45),
            _box("讯段交易", 0.10, 0.55),
            _box("心智统合", 0.10, 0.65),
            _box("人形堆栈", 0.10, 0.75),
        ]
        task = self._make_shop_task(
            [_box("品质甄选", 0.10, 0.20), _box("易物所", 0.06, 0.94)],  # shop home
            exchange_tabs,  # enter exchange hall
            exchange_tabs,  # select 家具商店
            [*exchange_tabs, _box("一键购买", 0.85, 0.90)],  # buy button visible
            [_box("确认购买心愿单", 0.5, 0.4), _box("购买", 0.65, 0.75), _box("取消", 0.35, 0.75)],  # confirm
            [_box("获得道具", 0.5, 0.15), _box("点击空白处关闭", 0.5, 0.88)],  # reward
            exchange_tabs,  # back on list -> purchased 家具商店; remaining 5 shops have no buy button
        )
        self.assertIs(task.collect_shop_wishlist(), True)
        clicked = [c.args[0].name for c in task.click.call_args_list]
        self.assertIn("易物所", clicked)
        self.assertIn("家具商店", clicked)
        self.assertIn("一键购买", clicked)
        self.assertIn("购买", clicked)
        self.assertIn("点击空白处关闭", clicked)
        self.assertEqual(task.ensure_main.call_count, 2)

    def test_wishlist_aborts_and_cancels_if_paid_currency_appears_in_modal(self):
        exchange_tabs = [_box("家具商店", 0.10, 0.25)]
        task = self._make_shop_task(
            exchange_tabs,  # already visible in exchange hall
            exchange_tabs,  # select 家具商店
            [*exchange_tabs, _box("一键购买", 0.85, 0.90)],
            [_box("消耗120坍塌晶条", 0.5, 0.45), _box("购买", 0.65, 0.75), _box("取消", 0.35, 0.75)],
        )
        self.assertIs(task.collect_shop_wishlist(), False)
        clicked = [c.args[0].name for c in task.click.call_args_list]
        self.assertIn("取消", clicked)
        self.assertNotIn("购买", clicked)
        task.screenshot.assert_called_once()


class TestHeadlessLocaleAndOcrCatalog(unittest.TestCase):
    def test_config_defaults_to_zh_cn_and_ocr_mo_never_rewrites_chinese(self):
        import gettext
        from pathlib import Path
        from src.config import config

        self.assertEqual(config.get("locale"), "zh_CN")
        root = Path(__file__).resolve().parents[1] / "i18n"
        for locale_name in ("zh_CN", "en_US"):
            mo_path = root / locale_name / "LC_MESSAGES" / "ocr.mo"
            self.assertTrue(mo_path.is_file(), f"Missing {mo_path}")
            with mo_path.open("rb") as fh:
                catalog = gettext.GNUTranslations(fh)._catalog
            rewritten = [
                (k, v) for k, v in catalog.items()
                if isinstance(k, str) and k and any("\u4e00" <= ch <= "\u9fff" for ch in k) and v != k
            ]
            self.assertEqual(rewritten, [], f"{locale_name} ocr.mo must not rewrite Chinese labels: {rewritten}")


if __name__ == "__main__":
    unittest.main()
