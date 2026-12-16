"""ok-script 3.x kit 自定义 Tab（AccountConfigTab / ImportantNoticesTab）回归测试。"""

from __future__ import annotations

import os
import unittest
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ok import og
from ok.ui.qt.Communicate import communicate
from ok.ui.qt.kit import Dialog
from ok.ui.qt.shell.nav_icons import nav_icon
from ok.util.config import Config
from ok.util.GlobalConfig import ENABLE_MCP_SERVER, GlobalConfig, basic_options, register_basic_options
from PySide6.QtWidgets import QApplication, QWidget

from src.globals import Globals
from src.gui.AccountConfigTab import AccountConfigTab
from src.gui.ImportantNoticesTab import ImportantNoticesTab
from src.tasks import account_scope_store


class _StubMultiAccountTask:
    support_multi_account = True
    account_config_blacklist: ClassVar[set[str]] = {"Exit After Task"}

    def __init__(self):
        self.name = "一键日常"
        self.running = False
        self.default_config = {
            "多账户模式": False,
            "多账户独立配置": False,
            "账号列表": "",
            "邮件": True,
            "体力本": "军备解析",
            "Exit After Task": False,
        }
        self.config = dict(self.default_config)
        self.config_description = {
            "邮件": "自动领取邮件中的所有奖励",
            "体力本": "自动刷体力目标关卡",
        }
        self.config_type = {
            "体力本": {"type": "drop_down", "options": ["军备解析", "深度搜索", "决策构象", "定向"]},
        }


class GuiTabsAdaptationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp_dir = self.enterContext(TemporaryDirectory())
        self.enterContext(
            patch.multiple(
                account_scope_store,
                _STORE_PATH=os.path.join(self.temp_dir, "accounts.json"),
                _CACHE_MTIME=object(),
                _CACHE_DATA={},
            )
        )

    def test_mcp_option_matches_installed_sdk(self):
        with patch.object(Config, "config_folder", self.temp_dir):
            settings = GlobalConfig([])
            basic = register_basic_options(settings)
        basic[ENABLE_MCP_SERVER] = True
        metadata = settings.config_options[basic_options.name].config_type
        with patch.object(og, "global_config", settings):
            with patch("src.globals.find_spec", return_value=object()):
                Globals(None)
                self.assertFalse(metadata[ENABLE_MCP_SERVER].get("hidden", False))
                self.assertTrue(basic[ENABLE_MCP_SERVER])
            with patch("src.globals.find_spec", return_value=None):
                Globals(None)
                self.assertTrue(metadata[ENABLE_MCP_SERVER]["hidden"])
                self.assertFalse(basic[ENABLE_MCP_SERVER])

    def test_important_notices_tab_builds_and_resolves_nav_icon(self):
        tab = ImportantNoticesTab()
        try:
            self.assertEqual(tab.name, "重要提醒")
            self.assertFalse(tab.add_after_default_tabs)
            self.assertEqual(nav_icon(tab.icon), "info")
            # 窗口未显示时，延迟弹窗不应阻塞测试事件循环或标记已弹出
            tab._show_unread_notices()
            self.assertFalse(tab._prompted)
        finally:
            tab.deleteLater()

    def test_restore_retries_unread_prompt_once_even_if_tab_is_hidden(self):
        window = QWidget()
        tab = ImportantNoticesTab()
        tab.setParent(window)
        tab.hide()
        notice = SimpleNamespace(id="test", title="title", task="task", solution="solution", url="")
        try:
            with (
                patch("src.gui.ImportantNoticesTab.load_read_ids", return_value=set()),
                patch("src.gui.ImportantNoticesTab.unread_notices", return_value=[notice]),
                patch("src.gui.ImportantNoticesTab.mark_read") as mark,
                patch.object(Dialog, "exec", return_value=True) as show_dialog,
            ):
                tab._show_unread_notices()
                show_dialog.assert_not_called()
                for _ in range(2):
                    window.showNormal()
                    self._app.processEvents()
                    window.hide()
                show_dialog.assert_called_once()
                mark.assert_called_once_with("test")
        finally:
            window.deleteLater()

    def test_account_config_tab_crud_with_kit_config_form(self):
        tab = AccountConfigTab()
        try:
            self.assertEqual(tab.name, "账号配置")
            self.assertFalse(tab.add_after_default_tabs)
            self.assertEqual(nav_icon(tab.icon), "users")

            stub_task = _StubMultiAccountTask()
            tab.executor = SimpleNamespace(onetime_tasks=[stub_task], trigger_tasks=[])
            tab.refresh_from_source()

            tab.account_list_edit.setPlainText("13800000001\n13800000002")
            tab.save_base_settings()
            self.assertEqual(tab.account_selector.count(), 2)
            self.assertEqual(tab.task_selector.count(), 1)
            self.assertIsNotNone(tab.current_editor_card)
            self.assertIn("邮件", tab.current_virtual_config)
            self.assertNotIn("Exit After Task", tab.current_virtual_config)

            # 修改覆盖值并保存，切换到「仅差异」视图应只剩被修改的键
            switch = tab.current_editor_card.form.config_widget_by_key["邮件"].switch_button
            switch.click()
            tab.save_current_config_button.click()
            tab.account_selector.setCurrentIndex(1)
            self.assertTrue(switch.isChecked())
            tab.account_selector.setCurrentIndex(0)
            self.assertFalse(switch.isChecked())
            tab.only_diff_switch.setChecked(True)
            self.assertEqual(tab.current_editable_keys, ["邮件"])

            # 清空当前任务覆盖后，「仅差异」视图应无剩余项
            tab.clear_current_task_override()
            self.assertEqual(tab.current_editable_keys, [])
        finally:
            communicate.task.disconnect(tab._on_task_state_changed)
            tab.deleteLater()


if __name__ == "__main__":
    unittest.main()
