"""ok-script 3.x kit 自定义 Tab（AccountConfigTab / ImportantNoticesTab）回归测试。"""

from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from typing import ClassVar

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ok.ui.qt.shell.nav_icons import nav_icon
from PySide6.QtWidgets import QApplication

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
        self._store_backup = account_scope_store.load_overrides(force=True)

    def tearDown(self):
        account_scope_store.save_overrides(self._store_backup)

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
            tab.current_virtual_config["邮件"] = False
            tab.save_current_account_config()
            tab.only_diff_switch.setChecked(True)
            self.assertEqual(tab.current_editable_keys, ["邮件"])

            # 清空当前任务覆盖后，「仅差异」视图应无剩余项
            tab.clear_current_task_override()
            self.assertEqual(tab.current_editable_keys, [])
        finally:
            tab.deleteLater()


if __name__ == "__main__":
    unittest.main()
