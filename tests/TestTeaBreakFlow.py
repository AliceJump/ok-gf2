"""茶歇一刻（当期特饮、秘方购买解锁、多账号话题挑选与失败隔离）单元测试。"""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ok.task.exceptions import TaskDisabledException

from src.core.exceptions import SessionStopException
from src.tasks.daily import tea_break_flow as tea
from src.tasks.daily.daily_activity_mixin import DailyActivityMixin
from src.tasks.DailyTask import DailyTask


class _FakeFrame:
    def __init__(self, state, *, width=1366, height=768):
        self.state = state
        self.shape = (height, width, 3)

    def __getitem__(self, _key):
        return self


class _FakeBox:
    def __init__(self, name, x=100, y=100, width=80, height=30, confidence=1.0):
        self.name = name
        self.x = x
        self.y = y
        self.width = width
        self.height = height
        self.confidence = confidence


class _FakeTask:
    width = 1366
    height = 768

    def __init__(self, initial_state, *, on_click=None, on_back=None, on_sleep=None, adb=False):
        self.state = initial_state
        self.on_click = on_click
        self.on_back = on_back
        self.on_sleep = on_sleep
        self._adb = adb
        self.current_account_id = ""
        self.current_user = ""
        self.actions = []
        self.logs = []
        self.infos = {}
        self.screenshots = []
        self.sleeps = []
        self.disabled = False

    @property
    def frame(self):
        return _FakeFrame(self.state, width=self.width, height=self.height)

    def is_adb(self):
        return self._adb

    def log_info(self, message, **_kwargs):
        self.logs.append(("info", message))

    def log_warning(self, message, **_kwargs):
        self.logs.append(("warning", message))

    def info_set(self, key, value):
        self.infos[key] = value

    def screenshot(self, name=None, **_kwargs):
        self.screenshots.append(name)

    def disable(self):
        self.disabled = True

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.actions.append(("sleep", seconds))
        if self.on_sleep:
            self.on_sleep(self, seconds)

    def send_key(self, key, down_time=0.0):
        self.actions.append(("send_key", key))

    def move(self, x, y):
        self.actions.append(("move", x, y))

    def click(self, point, *coordinates, **kwargs):
        label = kwargs.get("name") or getattr(point, "name", point)
        self.actions.append(("click", label))
        if self.on_click:
            self.on_click(self, label)
        return True

    def click_with_key(self, key, point, **_kwargs):
        label = getattr(point, "name", point)
        self.actions.append(("click_with_key", key, label))
        if self.on_click:
            self.on_click(self, label)
        return True

    def back(self):
        self.actions.append(("back",))
        if self.on_back:
            self.on_back(self)

    def is_free_layer(self, time_out=0.1):
        return self.state == "layer"

    def box_of_screen(self, x1, y1, x2, y2):
        return (x1, y1, x2, y2)

    def wait_until(self, condition, time_out=0, settle_time=0):
        return condition()

    def wait_ocr(self, match=None, time_out=0, **_kwargs):
        return self.ocr(match=match)

    def ocr(self, x=0, y=0, to_x=1, to_y=1, match=None, frame=None, box=None):
        state = frame.state if frame is not None else self.state
        bounds = box if box is not None else (x, y, to_x, to_y)
        boxes = self._boxes_for(state, bounds)
        if match is None:
            return boxes
        if isinstance(match, str):
            return [item for item in boxes if match in item.name]
        return [item for item in boxes if match.search(item.name)]

    def _boxes_for(self, state, bounds):
        if state == "shop_catalog":
            if bounds == tea.SHOP_TAB:
                return [_FakeBox("定向调整")]
            if bounds == (0.178, 0.276, 0.305, 0.321):
                return [_FakeBox("粉蓝冲击·秘方")]
            if bounds == tea.FIRST_PRODUCT:
                return [_FakeBox("限购1")]
        elif state == "shop_detail":
            if bounds == tea.MODAL:
                return [_FakeBox("粉蓝冲击·秘方"), _FakeBox("购买")]
            if bounds == tea.MODAL_BUTTONS:
                return [_FakeBox("购买")]
        elif state == "reward_overlay":
            if bounds == tea.RECIPE_REWARD_TITLE:
                return [_FakeBox("获得道具")]
            if bounds == tea.RECIPE_REWARD_DISMISS:
                return [_FakeBox("点击空白处关闭")]
        elif state == "unlock_confirm":
            if bounds == tea.DRINK_ACTION:
                return [_FakeBox("解锁")]
            if bounds == tea.MODAL:
                return [_FakeBox("粉蓝冲击·秘方"), _FakeBox("消耗解锁")]
            if bounds == tea.MODAL_BUTTONS:
                return [_FakeBox("确认")]
        elif state == "unlock_overlay":
            if bounds == tea.UNLOCK_SUCCESS_TITLE:
                return [_FakeBox("解锁成功")]
            if bounds == tea.UNLOCK_SUCCESS_DRINK:
                return [_FakeBox("粉蓝冲击")]
            if bounds == tea.UNLOCK_SUCCESS_DISMISS:
                return [_FakeBox("点击空白处关闭")]
        elif state == "drink_ready":
            if bounds == tea.DRINK_TITLE:
                return [_FakeBox("粉蓝冲击")]
            if bounds == tea.DRINK_ACTION:
                return [_FakeBox("制作")]
        return []


class TeaOverlayDismissTests(unittest.TestCase):
    def _setup_buy(self, on_click=None, on_back=None, on_sleep=None):
        task = _FakeTask("shop_catalog", on_click=on_click, on_back=on_back, on_sleep=on_sleep)
        tb = tea.TeaBreak(task, auto_buy_recipe=True)
        tb.open_recipe_tab = lambda: None
        return task, tb

    def test_buy_recipe_settles_and_retries_when_first_dismiss_click_is_eaten(self):
        dismiss_clicks = 0

        def on_click(task, label):
            nonlocal dismiss_clicks
            if label == "粉蓝冲击·秘方":
                task.state = "shop_detail"
            elif label == "购买":
                task.state = "reward_overlay"
            elif label == "点击空白处关闭":
                dismiss_clicks += 1
                if dismiss_clicks == 2:
                    task.state = "shop_catalog"

        def on_back(task):
            if task.state == "shop_catalog":
                task.state = "layer"

        task, tb = self._setup_buy(on_click=on_click, on_back=on_back)
        with patch.object(tea, "warm_fraction", return_value=0.8):
            tb.buy_recipe("粉蓝冲击")

        self.assertEqual(dismiss_clicks, 2)
        self.assertEqual(task.state, "layer")
        self.assertIn(("sleep", 0.9), task.actions)
        buy_idx = task.actions.index(("click", "购买"))
        first_dismiss_idx = task.actions.index(("click", "点击空白处关闭"))
        self.assertLess(buy_idx, task.actions.index(("sleep", 0.9)))
        self.assertLess(task.actions.index(("sleep", 0.9)), first_dismiss_idx)
        self.assertEqual(task.actions.count(("back",)), 1)

    def test_buy_recipe_falls_back_to_esc_when_reward_clicks_fail(self):
        dismiss_clicks = 0

        def on_click(task, label):
            nonlocal dismiss_clicks
            if label == "粉蓝冲击·秘方":
                task.state = "shop_detail"
            elif label == "购买":
                task.state = "reward_overlay"
            elif label == "点击空白处关闭":
                dismiss_clicks += 1

        def on_back(task):
            if task.state == "reward_overlay":
                task.state = "shop_catalog"
            elif task.state == "shop_catalog":
                task.state = "layer"

        task, tb = self._setup_buy(on_click=on_click, on_back=on_back)
        with patch.object(tea, "warm_fraction", return_value=0.8):
            tb.buy_recipe("粉蓝冲击")

        self.assertEqual(dismiss_clicks, 2)
        self.assertEqual(task.actions.count(("back",)), 2)
        self.assertEqual(task.state, "layer")

    def test_buy_recipe_raises_when_reward_overlay_never_closes(self):
        def on_click(task, label):
            if label == "粉蓝冲击·秘方":
                task.state = "shop_detail"
            elif label == "购买":
                task.state = "reward_overlay"

        _, tb = self._setup_buy(on_click=on_click)
        with (
            patch.object(tea, "warm_fraction", return_value=0.8),
            self.assertRaisesRegex(tea.TeaBlocked, "关闭到账页后未确认已回到商店"),
        ):
            tb.buy_recipe("粉蓝冲击")

    def test_buy_recipe_skips_dismiss_click_if_overlay_closes_during_settle(self):
        def on_click(task, label):
            if label == "粉蓝冲击·秘方":
                task.state = "shop_detail"
            elif label == "购买":
                task.state = "reward_overlay"

        def on_sleep(task, seconds):
            if seconds == 0.9 and task.state == "reward_overlay":
                task.state = "shop_catalog"

        def on_back(task):
            if task.state == "shop_catalog":
                task.state = "layer"

        task, tb = self._setup_buy(on_click=on_click, on_back=on_back, on_sleep=on_sleep)
        with patch.object(tea, "warm_fraction", return_value=0.8):
            tb.buy_recipe("粉蓝冲击")

        self.assertNotIn(("click", "点击空白处关闭"), task.actions)
        self.assertEqual(task.actions.count(("back",)), 1)

    def test_unlock_retries_dismissing_unlock_overlay_until_make_appears(self):
        dismiss_clicks = 0

        def on_click(task, label):
            nonlocal dismiss_clicks
            if label == "解锁":
                task.state = "unlock_confirm"
            elif label == "确认":
                task.state = "unlock_overlay"
            elif label == "点击空白处关闭":
                dismiss_clicks += 1
                if dismiss_clicks == 2:
                    task.state = "drink_ready"

        task = _FakeTask("unlock_confirm", on_click=on_click)
        tb = tea.TeaBreak(task)
        with patch.object(tea, "warm_fraction", return_value=0.8):
            result = tb.unlock("粉蓝冲击", _FakeBox("粉蓝冲击·秘方"))

        self.assertEqual(dismiss_clicks, 2)
        self.assertEqual(result.name, "制作")
        self.assertNotIn(("back",), task.actions)

    def test_unlock_falls_back_to_esc_only_while_unlock_overlay_is_still_showing(self):
        dismiss_clicks = 0

        def on_click(task, label):
            nonlocal dismiss_clicks
            if label == "解锁":
                task.state = "unlock_confirm"
            elif label == "确认":
                task.state = "unlock_overlay"
            elif label == "点击空白处关闭":
                dismiss_clicks += 1

        def on_back(task):
            if task.state == "unlock_overlay":
                task.state = "drink_ready"

        task = _FakeTask("unlock_confirm", on_click=on_click, on_back=on_back)
        tb = tea.TeaBreak(task)
        with patch.object(tea, "warm_fraction", return_value=0.8):
            result = tb.unlock("粉蓝冲击", _FakeBox("粉蓝冲击·秘方"))

        self.assertEqual(dismiss_clicks, 2)
        self.assertEqual(task.actions.count(("back",)), 1)
        self.assertEqual(result.name, "制作")

    def test_unlock_does_not_press_esc_if_overlay_already_gone_but_action_not_ready(self):
        def on_click(task, label):
            if label == "解锁":
                task.state = "unlock_confirm"
            elif label == "确认":
                task.state = "unlock_overlay"

        def on_sleep(task, seconds):
            if seconds == 0.9 and task.state == "unlock_overlay":
                task.state = "transitioning"

        task = _FakeTask("unlock_confirm", on_click=on_click, on_sleep=on_sleep)
        tb = tea.TeaBreak(task)
        with (
            patch.object(tea, "warm_fraction", return_value=0.8),
            self.assertRaisesRegex(tea.TeaBlocked, "关闭解锁提示后未识别到同一饮品的操作页"),
        ):
            tb.unlock("粉蓝冲击", _FakeBox("粉蓝冲击·秘方"))

        self.assertNotIn(("back",), task.actions)
        self.assertNotIn(("click", "点击空白处关闭"), task.actions)


class TeaRecipePurchaseGateTests(unittest.TestCase):
    def test_prepare_make_raises_when_auto_buy_off_and_recipe_missing(self):
        task = _FakeTask("unlock_page")
        tb = tea.TeaBreak(task, auto_buy_recipe=False)
        left_water_bar = []
        tb.read_recipe_inventory = lambda _drink: (_FakeBox("粉蓝冲击·秘方"), 0)
        tb.leave_water_bar = lambda: left_water_bar.append(True)
        tb.buy_recipe = Mock()

        with self.assertRaisesRegex(tea.TeaBlocked, "未开启「茶歇自动购买特饮秘方」"):
            tb.prepare_make("茶歇一刻", "粉蓝冲击", _FakeBox("未解锁"))

        self.assertEqual(left_water_bar, [True])
        tb.buy_recipe.assert_not_called()
        self.assertNotIn(("send_key", "f6"), task.actions)

    def test_prepare_make_unlocks_owned_recipe_even_when_auto_buy_off(self):
        task = _FakeTask("unlock_page")
        tb = tea.TeaBreak(task, auto_buy_recipe=False)
        material = _FakeBox("粉蓝冲击·秘方")
        make_btn = _FakeBox("制作")
        tb.read_recipe_inventory = lambda _drink: (material, 1)
        tb.unlock = Mock(return_value=make_btn)
        tb.buy_recipe = Mock()

        result = tb.prepare_make("茶歇一刻", "粉蓝冲击", _FakeBox("未解锁"))

        self.assertIs(result, make_btn)
        tb.unlock.assert_called_once_with("粉蓝冲击", material)
        tb.buy_recipe.assert_not_called()

    def test_prepare_make_blocks_on_adb_when_auto_buy_on(self):
        task = _FakeTask("unlock_page", adb=True)
        tb = tea.TeaBreak(task, auto_buy_recipe=True)
        left_water_bar = []
        tb.read_recipe_inventory = lambda _drink: (_FakeBox("粉蓝冲击·秘方"), 0)
        tb.leave_water_bar = lambda: left_water_bar.append(True)
        tb.buy_recipe = Mock()

        with self.assertRaisesRegex(tea.TeaBlocked, "ADB 模式暂不支持"):
            tb.prepare_make("茶歇一刻", "粉蓝冲击", _FakeBox("未解锁"))

        self.assertEqual(left_water_bar, [True])
        tb.buy_recipe.assert_not_called()
        self.assertNotIn(("send_key", "f6"), task.actions)

    def test_prepare_make_buys_then_unlocks_when_auto_buy_enabled(self):
        task = _FakeTask("unlock_page", adb=False)
        tb = tea.TeaBreak(task, auto_buy_recipe=True)
        events = []
        counts = iter([0, 1])
        material = _FakeBox("粉蓝冲击·秘方")
        make_btn = _FakeBox("制作")

        tb.read_recipe_inventory = lambda _drink: (material, next(counts))
        tb.leave_water_bar = lambda: events.append("leave")
        tb.buy_recipe = lambda drink: events.append(("buy", drink))
        tb.open_tea = lambda _match, expected=None: (
            events.append(("reopen", expected))
            or (
                expected,
                _FakeBox("未解锁"),
            )
        )
        tb.unlock = lambda drink, mat: events.append(("unlock", drink, mat.name)) or make_btn

        result = tb.prepare_make("茶歇一刻", "粉蓝冲击", _FakeBox("未解锁"))

        self.assertIs(result, make_btn)
        self.assertEqual(
            events,
            [
                "leave",
                ("buy", "粉蓝冲击"),
                ("reopen", "粉蓝冲击"),
                ("unlock", "粉蓝冲击", "粉蓝冲击·秘方"),
            ],
        )


class TeaTopicSelectionTests(unittest.TestCase):
    def _run_choice(self, labeled, *, existing_data=None, account_id="default", history_path=None):
        class _TopicTask(_FakeTask):
            def __init__(self):
                super().__init__("menu", on_click=self._handle_click)

            @staticmethod
            def _handle_click(task_obj, _label):
                task_obj.state = "after_choice"

            def _boxes_for(self, state, bounds):
                if state == "after_choice":
                    if bounds == tea.DIALOGUE_CONTROLS:
                        return [_FakeBox("自动"), _FakeBox("跳过")]
                    if bounds == tea.DIALOGUE_SUBTITLE:
                        return [_FakeBox("确认切换后的全新对白内容")]
                return []

        task = _TopicTask()
        task.current_account_id = account_id
        tb = tea.TeaBreak(task)

        def execute_with_path(path):
            if existing_data is not None and not path.exists():
                path.write_text(json.dumps(existing_data, ensure_ascii=False, indent=2), encoding="utf-8")
            store = tea.TeaTopicStore(path, warn=task.log_warning)
            with patch.object(tea, "option_cards", return_value=[]):
                tb.choose_dialogue_topic(store, account_id, "粉蓝冲击", labeled, "怎么了指挥官有什么话想对我说吗")
            return store.get_drink_records(account_id, "粉蓝冲击")

        if history_path is not None:
            records = execute_with_path(Path(history_path))
        else:
            with tempfile.TemporaryDirectory() as tmp:
                records = execute_with_path(Path(tmp) / "topics.json")

        clicked = [item[1] for item in task.actions if item[0] == "click"]
        return clicked, records, task.logs

    def test_skips_visually_done_special_topic_even_without_history(self):
        labeled = [
            ("left", 1, "available", "关于娱乐", (0.10, 0.28, 0.31, 0.35)),
            ("left", 2, "available", "关于传闻", (0.07, 0.45, 0.28, 0.52)),
            ("left", 3, "available", "关于过去", (0.11, 0.62, 0.32, 0.69)),
            ("right", 1, "available", "关于网络", (0.68, 0.28, 0.89, 0.35)),
            ("right", 2, "available", "关于美食", (0.72, 0.45, 0.93, 0.52)),
            ("right", 3, "done", "关于重逢", (0.68, 0.62, 0.89, 0.69)),
        ]
        clicked, records, _ = self._run_choice(labeled)
        self.assertEqual(clicked, ["关于娱乐"])
        self.assertEqual(list(records.keys()), ["关于娱乐"])
        self.assertEqual((records["关于娱乐"]["side"], records["关于娱乐"]["row"]), ("left", 1))
        self.assertIsNotNone(records["关于娱乐"]["confirmed_at"])

    def test_prioritizes_unselected_special_topic_before_available_slots(self):
        labeled = [
            ("left", 1, "available", "关于娱乐", (0.10, 0.28, 0.31, 0.35)),
            ("left", 2, "available", "关于传闻", (0.07, 0.45, 0.28, 0.52)),
            ("left", 3, "available", "关于过去", (0.11, 0.62, 0.32, 0.69)),
            ("right", 1, "available", "关于网络", (0.68, 0.28, 0.89, 0.35)),
            ("right", 2, "special", "关于美食", (0.72, 0.45, 0.93, 0.52)),
            ("right", 3, "done", "关于重逢", (0.68, 0.62, 0.89, 0.69)),
        ]
        clicked, records, _ = self._run_choice(labeled)
        self.assertEqual(clicked, ["关于美食"])
        self.assertEqual((records["关于美食"]["side"], records["关于美食"]["row"]), ("right", 2))

    def test_reuses_topic_when_all_visible_cards_are_visually_done_with_empty_history(self):
        labeled = [
            ("left", 1, "done", "关于娱乐", (0.10, 0.28, 0.31, 0.35)),
            ("left", 2, "done", "关于传闻", (0.07, 0.45, 0.28, 0.52)),
            ("left", 3, "done", "关于过去", (0.11, 0.62, 0.32, 0.69)),
            ("right", 1, "done", "关于网络", (0.68, 0.28, 0.89, 0.35)),
            ("right", 2, "done", "关于美食", (0.72, 0.45, 0.93, 0.52)),
            ("right", 3, "done", "关于重逢", (0.68, 0.62, 0.89, 0.69)),
        ]
        clicked, records, logs = self._run_choice(labeled)
        self.assertEqual(clicked, ["关于重逢"])
        self.assertEqual((records["关于重逢"]["side"], records["关于重逢"]["row"]), ("right", 3))
        self.assertIsNotNone(records["关于重逢"]["confirmed_at"])
        self.assertTrue(any("全部话题已完成，容错复用" in msg for _, msg in logs))

    def test_blocks_when_pending_unconfirmed_record_exists_and_no_fresh_eligible(self):
        labeled = [
            ("left", 1, "done", "关于娱乐", (0.10, 0.28, 0.31, 0.35)),
            ("left", 2, "done", "关于传闻", (0.07, 0.45, 0.28, 0.52)),
            ("left", 3, "done", "关于过去", (0.11, 0.62, 0.32, 0.69)),
            ("right", 1, "done", "关于网络", (0.68, 0.28, 0.89, 0.35)),
            ("right", 2, "done", "关于美食", (0.72, 0.45, 0.93, 0.52)),
            ("right", 3, "available", "关于重逢", (0.68, 0.62, 0.89, 0.69)),
        ]
        existing_data = {
            "schema_version": 1,
            "accounts": {
                "default": {
                    "粉蓝冲击": {
                        "关于重逢": {
                            "attempted_at": "2026-12-01T09:13:34+08:00",
                            "confirmed_at": None,
                            "side": "right",
                            "row": 3,
                        }
                    }
                }
            },
        }
        with self.assertRaisesRegex(tea.TeaBlocked, "没有可确认且未尝试过的茶歇话题"):
            self._run_choice(labeled, existing_data=existing_data)

    def test_multi_account_topics_are_isolated_by_account_id(self):
        labeled = [
            ("left", 1, "available", "关于娱乐", (0.10, 0.28, 0.31, 0.35)),
            ("left", 2, "available", "关于传闻", (0.07, 0.45, 0.28, 0.52)),
            ("left", 3, "available", "关于过去", (0.11, 0.62, 0.32, 0.69)),
            ("right", 1, "available", "关于网络", (0.68, 0.28, 0.89, 0.35)),
            ("right", 2, "available", "关于美食", (0.72, 0.45, 0.93, 0.52)),
            ("right", 3, "special", "关于重逢", (0.68, 0.62, 0.89, 0.69)),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            history_file = Path(tmp) / "topics.json"
            clicked_a, _, _ = self._run_choice(labeled, account_id="acc_alpha001", history_path=history_file)
            clicked_b, _, _ = self._run_choice(labeled, account_id="acc_beta0002", history_path=history_file)
            clicked_a_next, _, _ = self._run_choice(labeled, account_id="acc_alpha001", history_path=history_file)

            self.assertEqual(clicked_a, ["关于重逢"])
            self.assertEqual(clicked_b, ["关于重逢"])
            self.assertEqual(clicked_a_next, ["关于娱乐"])
            persisted = json.loads(history_file.read_text(encoding="utf-8"))
            self.assertIn("关于重逢", persisted["accounts"]["acc_alpha001"]["粉蓝冲击"])
            self.assertIn("关于娱乐", persisted["accounts"]["acc_alpha001"]["粉蓝冲击"])
            self.assertEqual(list(persisted["accounts"]["acc_beta0002"]["粉蓝冲击"].keys()), ["关于重逢"])

    def test_corrupt_topic_history_backs_up_and_recovers_cleanly(self):
        labeled = [
            ("left", 1, "available", "关于娱乐", (0.10, 0.28, 0.31, 0.35)),
            ("left", 2, "available", "关于传闻", (0.07, 0.45, 0.28, 0.52)),
            ("left", 3, "available", "关于过去", (0.11, 0.62, 0.32, 0.69)),
            ("right", 1, "available", "关于网络", (0.68, 0.28, 0.89, 0.35)),
            ("right", 2, "available", "关于美食", (0.72, 0.45, 0.93, 0.52)),
            ("right", 3, "special", "关于重逢", (0.68, 0.62, 0.89, 0.69)),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            history_file = Path(tmp) / "topics.json"
            history_file.write_text("{corrupt-json", encoding="utf-8")

            clicked, records, logs = self._run_choice(labeled, history_path=history_file)

            self.assertEqual(clicked, ["关于重逢"])
            self.assertIn("关于重逢", records)
            self.assertTrue(history_file.with_name("topics.json.corrupt").is_file())
            self.assertTrue(any(level == "warning" and "损坏" in msg for level, msg in logs))


class TeaDialogueAdvanceTests(unittest.TestCase):
    def test_bundled_arrow_asset_exists_and_decodes(self):
        arrow_path = tea._resolve_arrow_path()
        self.assertTrue(arrow_path.is_file(), f"Missing arrow asset at {arrow_path}")
        arrow = tea.cv2.imdecode(tea.np.frombuffer(arrow_path.read_bytes(), tea.np.uint8), tea.cv2.IMREAD_GRAYSCALE)
        self.assertIsNotNone(arrow)
        self.assertGreater(arrow.shape[0], 0)

    def test_advance_dialogue_selects_special_topic_settles_and_confirms_result(self):
        cards_menu = [
            ("left", 1, "available", (0.10, 0.28, 0.31, 0.35)),
            ("left", 2, "available", (0.07, 0.45, 0.28, 0.52)),
            ("left", 3, "available", (0.11, 0.62, 0.32, 0.69)),
            ("right", 1, "available", (0.68, 0.28, 0.89, 0.35)),
            ("right", 2, "available", (0.72, 0.45, 0.93, 0.52)),
            ("right", 3, "special", (0.68, 0.62, 0.89, 0.69)),
        ]
        card_labels = {
            ("left", 1): "关于绘画",
            ("left", 2): "关于四季",
            ("left", 3): "关于阅读",
            ("right", 1): "关于生日",
            ("right", 2): "关于旅行",
            ("right", 3): "关于重逢",
        }

        class _DialogueTask(_FakeTask):
            def __init__(self):
                super().__init__("menu", on_click=self._handle_click, on_sleep=self._handle_sleep)
                self.current_account_id = "acc_demo001"
                self.confirmed_result = False

            @staticmethod
            def _handle_click(task_obj, label):
                if label == "关于重逢":
                    task_obj.state = "after_choice"

            @staticmethod
            def _handle_sleep(task_obj, _seconds):
                if task_obj.state == "after_choice":
                    task_obj.state = "drink_result"

            def _confirm_drink_result(self):
                self.actions.append(("confirm_drink_result",))
                self.confirmed_result = True
                return True

            def _boxes_for(self, state, bounds):
                if state == "menu":
                    if bounds == tea.DIALOGUE_CONTROLS:
                        return [_FakeBox("自动"), _FakeBox("跳过")]
                    if bounds == tea.DIALOGUE_SUBTITLE:
                        return [_FakeBox("怎么了？指挥官，有什么话想对我说吗？")]
                    for side, row, _, (x1, y1, x2, y2) in cards_menu:
                        expected = (x1 + 0.03, y1 + 0.005, min(x2 - 0.015, x1 + 0.82 * (x2 - x1)), y2 - 0.005)
                        if all(abs(a - b) < 1e-6 for a, b in zip(bounds, expected, strict=True)):
                            return [_FakeBox(card_labels[(side, row)], confidence=0.98)]
                elif state == "after_choice":
                    if bounds == tea.DIALOGUE_CONTROLS:
                        return [_FakeBox("自动"), _FakeBox("跳过")]
                    if bounds == tea.DIALOGUE_SUBTITLE:
                        return [_FakeBox("原来如此，这段回忆我也一直记得呢。")]
                elif state == "drink_result":
                    if bounds == (0.40, 0.30, 0.70, 0.382):
                        return [_FakeBox("饮品加成")]
                    if bounds == (0.60, 0.645, 0.78, 0.718):
                        return [_FakeBox("确认")]
                return []

        task = _DialogueTask()
        tb = tea.TeaBreak(task)

        def fake_option_cards(frame):
            return cards_menu if frame.state == "menu" else []

        with tempfile.TemporaryDirectory() as tmp:
            history_file = Path(tmp) / "topics.json"
            store = tea.TeaTopicStore(history_file)
            with patch.object(tea, "option_cards", side_effect=fake_option_cards):
                self.assertTrue(tb.advance_dialogue("粉蓝冲击", store, account_key="acc_demo001"))

            self.assertTrue(task.confirmed_result)
            settle_idx = task.actions.index(("sleep", 0.7))
            confirm_idx = task.actions.index(("confirm_drink_result",))
            self.assertLess(settle_idx, confirm_idx)
            records = store.get_drink_records("acc_demo001", "粉蓝冲击")
            self.assertIn("关于重逢", records)
            self.assertEqual((records["关于重逢"]["side"], records["关于重逢"]["row"]), ("right", 3))
            self.assertIsNotNone(records["关于重逢"]["confirmed_at"])


class _ActivityStub(DailyActivityMixin):
    def __init__(self, config):
        self.config = config
        self.box = SimpleNamespace(bottom_right="bottom_right", bottom="bottom", center="center", top="top")
        self.logs = []
        self.infos = {}
        self.screenshots = []
        self.events = []

    def info_set(self, key, value):
        self.infos[key] = value

    def log_info(self, message, **_kwargs):
        self.logs.append(("info", message))

    def log_warning(self, message, **_kwargs):
        self.logs.append(("warning", message))

    def log_error(self, message, **_kwargs):
        self.logs.append(("error", message))

    def screenshot(self, name=None, **_kwargs):
        self.screenshots.append(name)


class TeaBreakIntegrationTests(unittest.TestCase):
    def test_do_food_flow_default_off_uses_legacy_path(self):
        stub = _ActivityStub({"茶歇选当期特饮与话题": False})
        stub._run_tea_break_flow = Mock()
        stub.wait_ocr = Mock(return_value=[SimpleNamespace(name="茶歇一刻1/1")])

        result = stub.do_food_flow(
            enter_func=lambda **_kwargs: stub.events.append("enter"),
            entry_match="茶歇一刻",
            main_btn="制作",
            second_btn="确认",
            skip_end_match=["饮品加成"],
        )

        self.assertIs(result, True)
        self.assertEqual(stub.events, ["enter"])
        stub._run_tea_break_flow.assert_not_called()

    def test_do_food_flow_enabled_routes_drink_to_tea_break_and_keeps_eat_legacy(self):
        stub = _ActivityStub({"茶歇选当期特饮与话题": True})
        stub._run_tea_break_flow = Mock(return_value="tea-ok")

        drink_res = stub.do_food_flow(
            enter_func=lambda **_kwargs: stub.events.append("enter-drink"),
            entry_match="茶歇一刻",
            main_btn="制作",
            second_btn="确认",
            skip_end_match=["饮品加成"],
        )
        self.assertEqual(drink_res, "tea-ok")
        stub._run_tea_break_flow.assert_called_once()
        self.assertEqual(stub.events, [])

        stub._run_tea_break_flow.reset_mock()
        stub.box_of_screen = lambda *bounds: bounds
        stub.wait_ocr = Mock(side_effect=[[SimpleNamespace(name="美味烹调")], []])
        stub.ocr = Mock(return_value=[])
        stub.wait_click_ocr = Mock(return_value=True)
        stub.click_with_key = Mock()
        stub.skip_dialogs = Mock(return_value=[SimpleNamespace(name="前往战役")])
        stub._confirm_meal_result = Mock(return_value=True)
        eat_res = stub.do_food_flow(
            enter_func=lambda **_kwargs: stub.events.append("enter-eat"),
            entry_match="美味烹调",
            main_btn="下一步",
            second_btn="确认邀请",
            skip_end_match=["前往战役"],
            need_extra_confirm=True,
            need_again_test=True,
        )
        self.assertIs(eat_res, True)
        self.assertEqual(stub.events, ["enter-eat"])
        stub._run_tea_break_flow.assert_not_called()

    def test_run_tea_break_flow_turns_tea_blocked_into_uncertain_without_disabling(self):
        task = _FakeTask("menu")
        task.config = {"茶歇自动购买特饮秘方": False}

        with patch.object(tea.TeaBreak, "run", side_effect=tea.TeaBlocked("测试受阻原因")):
            result = tea.run_tea_break_flow(task, enter_func=lambda **_kw: None, entry_match="茶歇一刻")

        self.assertEqual(result, "待核查")
        self.assertFalse(task.disabled)
        self.assertEqual(task.infos["茶歇"], "测试受阻原因")
        self.assertEqual(task.screenshots, ["tea_break_blocked"])
        self.assertTrue(any(level == "warning" and "测试受阻原因" in msg for level, msg in task.logs))

    def test_run_tea_break_flow_propagates_stop_exceptions(self):
        for exc_type in (TaskDisabledException, SessionStopException):
            with self.subTest(exc_type=exc_type):
                task = _FakeTask("menu")
                task.config = {}
                with (
                    patch.object(tea.TeaBreak, "run", side_effect=exc_type("stop")),
                    self.assertRaises(exc_type),
                ):
                    tea.run_tea_break_flow(task, enter_func=lambda **_kw: None, entry_match="茶歇一刻")

    def test_free_time_layer_continues_after_uncertain_tea_break(self):
        for eat_result, expected in ((True, "待核查"), (False, False)):
            with self.subTest(eat_result=eat_result):
                stub = _ActivityStub({"活动层浇花": True, "茶歇选当期特饮与话题": True})
                stub.go_drink = lambda **_kw: None
                stub.go_eat = lambda **_kw: None
                stub._enter_free_time_layer = lambda stub=stub: stub.events.append("enter_layer") or True
                stub.is_free_layer = lambda **_kw: True
                stub.ensure_main = lambda stub=stub, **_kw: stub.events.append("ensure_main")
                stub.do_food_flow = Mock(side_effect=["待核查", eat_result])
                stub.water_flowers = lambda stub=stub: stub.events.append("water_flowers") or True

                result = stub.free_time_layer()

                self.assertEqual(result, expected)
                self.assertEqual(stub.do_food_flow.call_count, 2)
                self.assertIn("water_flowers", stub.events)
                self.assertEqual(stub.events.count("ensure_main"), 3)

    def test_daily_task_config_defaults_group_and_multi_account_eligibility(self):
        task = DailyTask.__new__(DailyTask)
        task.default_config = {}
        task.config_description = {}
        task.config_type = {}
        task.default_config_group = {}
        task._init_default_config()
        task._init_default_config_group()

        self.assertIs(task.default_config["茶歇选当期特饮与话题"], False)
        self.assertIs(task.default_config["茶歇自动购买特饮秘方"], False)
        self.assertIn("茶歇选当期特饮与话题", task.config_description)
        self.assertIn("茶歇自动购买特饮秘方", task.config_description)
        self.assertIn("茶歇选当期特饮与话题", task.default_config_group["活动层"])
        self.assertIn("茶歇自动购买特饮秘方", task.default_config_group["活动层"])
        self.assertNotIn("茶歇选当期特饮与话题", DailyTask.account_config_blacklist)
        self.assertNotIn("茶歇自动购买特饮秘方", DailyTask.account_config_blacklist)


if __name__ == "__main__":
    unittest.main()
