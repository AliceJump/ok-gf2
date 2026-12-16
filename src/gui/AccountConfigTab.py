"""账号配置页：管理账号列表与「按账号覆盖任务配置」。

移植自 ok-end-field 的 ``src/gui/AccountConfigTab.py``，并适配 ``ok-script`` 3.x ``ok.ui.qt.kit`` 组件体系：

- ``GlobalZipLineConfigProxy`` / ``GlobalKeyConfigProxy``：依赖 ok-end-field 的
  ``src.core.global_config_store``（滑索配置、全局键位），ok-gf2 没有对应的全局配置存储。
- 界面控件基于 ``ok.ui.qt.kit`` 与 ``ok.ui.qt.tasks.config_form.ConfigForm`` 构建。
- 「地图同步 content」（``hg/check data.content``，用于官方地图位置同步）：终末地专有，ok-gf2 无此概念。

与 ok-end-field 的差异：账号列表以**任务配置里的 ``账号列表``** 为准（那边账号页列表与任务列表是两套）。
本页保存账号列表时会写入存储层的注册表以分配稳定 ID，任务侧 ``get_account_list()`` 也会按需创建 ID。
"""

from __future__ import annotations

import copy
from collections import OrderedDict
from typing import Any, ClassVar

from ok import og
from ok.core.icons import Icon
from ok.ui.qt.Communicate import communicate
from ok.ui.qt.kit import Button, ComboBox, Label, SettingRow, Switch
from ok.ui.qt.tasks.config_form import ConfigForm
from ok.ui.qt.widget.CustomTab import CustomTab
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QHBoxLayout, QPlainTextEdit, QSizePolicy, QVBoxLayout, QWidget

from src.tasks.account_scope_store import (
    load_overrides,
    parse_account_list_text,
    sync_account_list_text,
    update_overrides,
)


def _tr(text: str) -> str:
    app = getattr(og, "app", None)
    return app.tr(text) if app is not None and callable(getattr(app, "tr", None)) else text


class InMemoryConfig(dict):
    """A lightweight config object used by ConfigForm for account overrides."""

    def __init__(self, initial: dict[str, Any], defaults: dict[str, Any]):
        super().__init__(initial)
        self.default = defaults

    def get_default(self, key):
        """Get the default value for a configuration key."""
        return self.default.get(key)

    def has_user_config(self):
        """Check if any user-defined (non-internal) configuration keys exist."""
        return any(not str(key).startswith("_") for key in self.keys())

    def reset_to_default(self):
        """Reset all keys in this virtual config back to their default values."""
        self.clear()
        self.update(copy.deepcopy(self.default))


class _AccountEditorCard(QWidget):
    """Container holding a task-account header label and a 3.x ConfigForm."""

    def __init__(self, config: InMemoryConfig, config_description: dict, config_type: dict, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.title_label = Label("", "strong", self, word_wrap=True)
        self.form = ConfigForm(None, config, {}, config_description, config_type, self)
        layout.addWidget(self.title_label)
        layout.addWidget(self.form)

    @property
    def config(self) -> InMemoryConfig:
        return self.form.config

    @property
    def config_widgets(self):
        return self.form.config_widgets

    @property
    def reset_config(self):
        return self.form.reset_config

    def set_title(self, title: str) -> None:
        self.title_label.setText(title)

    def update_config(self) -> None:
        self.form.update_config()


class AccountConfigTab(CustomTab):
    """Tab for managing per-account configuration overrides and account list."""

    ALWAYS_HIDDEN_CONFIG_KEYS: ClassVar[set[str]] = {"多账户模式", "多账户独立配置", "账号列表"}

    # 启动后空闲预热：提前完成账号页首屏构建，消除首次切换到本页的卡顿。
    PREBUILD_DELAY_MS = 4500

    icon = Icon.PEOPLE

    def __init__(self):
        super().__init__()
        self._loaded_once = False
        self._building = False
        QTimer.singleShot(self.PREBUILD_DELAY_MS, self, self._prewarm_refresh)

        self.overrides_data: dict[str, Any] = {"accounts": {}}
        self.task_map: dict[str, Any] = {}
        self.current_virtual_config: InMemoryConfig | None = None
        self.current_task = None
        self.current_account_key = ""
        self.current_account_name = ""
        self.current_editable_keys: list[str] = []
        self.current_base_values: dict[str, Any] = {}
        self.current_original_values: dict[str, Any] = {}
        self.current_editor_card: _AccountEditorCard | None = None
        self.current_account_list_value = ""
        self._editor_cards: OrderedDict[tuple[Any, ...], _AccountEditorCard] = OrderedDict()
        self.account_display_to_key: dict[str, str] = {}
        self.account_display_to_name: dict[str, str] = {}

        self._build_ui()
        communicate.task.connect(self._on_task_state_changed)

    @property
    def name(self):
        """Get the tab name key for translation."""
        # MainWindow 会对 tab 的 name 统一调用 self.app.tr(name)，
        # 这里必须返回源 key（"账号配置"）而非已翻译文本，
        # 否则会对翻译结果二次 tr()，把繁体 key 当作待翻译字符串收集进 ok.po。
        return "账号配置"

    @property
    def add_after_default_tabs(self):
        """Indicate whether this tab should be added after default tabs."""
        return False

    def showEvent(self, event):
        """Handle widget show event, loading or syncing configuration data."""
        super().showEvent(event)
        if not self._loaded_once and self.executor is not None:
            self._loaded_once = True
            # 首次加载：选择器先立即就绪，重的编辑卡片渲染延后一拍，
            # 保证切换到本页瞬间不被阻塞。
            self.refresh_from_source(defer_render=True)
        elif self.executor is not None:
            self.sync_from_source()

    def _prewarm_refresh(self):
        """启动空闲时预热账号页首屏，效果等同首次 showEvent 的加载。"""
        if self._loaded_once or self.executor is None:
            return
        self._loaded_once = True
        self.refresh_from_source()

    def sync_from_source(self):
        """Synchronize account configuration from the source without rebuilding task list."""
        self._save_pending_changes()
        self._building = True
        try:
            self.overrides_data = load_overrides()
            account_list = str(self.overrides_data.get("account_list_text", "") or "")
            if self.account_list_edit.toPlainText() == self.current_account_list_value:
                self.account_list_edit.setPlainText(account_list)
            self.current_account_list_value = account_list
            self.rebuild_account_selector()
            self.rebuild_task_selector()
            self.render_task_editor()
        finally:
            self._building = False

    def _build_ui(self):
        header = QWidget()
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(6)
        tip = Label(
            _tr(
                "按账号和任务配置独立参数。先选账号，再选任务，下面会自动出现该任务的属性控件。"
                "账号页只需要填写账号名（手机号），无需填写密码。系统兼容旧格式 `账号,密码` 但不会保存密码。"
                "登录时也可只使用手机号后四位进行匹配（若唯一）。"
            ),
            parent=header,
            word_wrap=True,
        )
        header_layout.addWidget(tip)
        self.add_card(_tr("账号配置中心"), header)

        base_widget = QWidget()
        base_layout = QVBoxLayout(base_widget)
        base_layout.setContentsMargins(0, 0, 0, 0)
        base_layout.setSpacing(0)

        self.account_list_edit = QPlainTextEdit()
        self.account_list_edit.setMinimumHeight(120)
        self.account_list_edit.setPlaceholderText(_tr("手机号A\n手机号B"))
        account_list_row = SettingRow(
            _tr("账号列表"),
            _tr("每行一个账号名（手机号），无需密码"),
            control=self.account_list_edit,
            control_width=420,
            parent=base_widget,
        )
        account_list_row.set_first(True)
        base_layout.addWidget(account_list_row)

        self.save_base_button = Button(_tr("保存账号列表"), variant="primary")
        base_action_row = SettingRow(
            _tr("账号列表操作"),
            control=self.save_base_button,
            parent=base_widget,
        )
        base_action_row.set_first(False)
        base_layout.addWidget(base_action_row)

        self.add_card(_tr("账号基础设置"), base_widget)

        selector_widget = QWidget()
        selector_layout = QVBoxLayout(selector_widget)
        selector_layout.setContentsMargins(0, 0, 0, 0)
        selector_layout.setSpacing(0)

        self.account_selector = ComboBox()
        account_selector_row = SettingRow(
            _tr("账号"),
            _tr("从账号列表或已有覆盖中选择"),
            control=self.account_selector,
            control_width=240,
            parent=selector_widget,
        )
        account_selector_row.set_first(True)
        selector_layout.addWidget(account_selector_row)

        self.task_selector = ComboBox()
        task_selector_row = SettingRow(
            _tr("任务"),
            _tr("选择任务后自动渲染属性控件"),
            control=self.task_selector,
            control_width=300,
            parent=selector_widget,
        )
        task_selector_row.set_first(False)
        selector_layout.addWidget(task_selector_row)

        self.only_diff_switch = Switch()
        view_row = SettingRow(
            _tr("视图"),
            _tr("开启后仅显示与原配置不同的项"),
            control=self.only_diff_switch,
            parent=selector_widget,
        )
        view_row.set_first(False)
        selector_layout.addWidget(view_row)

        action_holder = QWidget(selector_widget)
        action_holder.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        action_layout = QHBoxLayout(action_holder)
        action_layout.setContentsMargins(0, 0, 0, 0)
        action_layout.setSpacing(8)
        self.save_current_config_button = Button(_tr("保存当前账号配置"), variant="primary")
        self.clear_task_override_button = Button(_tr("清空当前任务覆盖"))
        self.clear_account_override_button = Button(_tr("清空当前账号全部覆盖"))
        action_layout.addWidget(self.save_current_config_button)
        action_layout.addWidget(self.clear_task_override_button)
        action_layout.addWidget(self.clear_account_override_button)

        action_row = SettingRow(
            _tr("账号任务覆盖操作"),
            control=action_holder,
            parent=selector_widget,
        )
        action_row.set_first(False)
        selector_layout.addWidget(action_row)

        self.add_card(_tr("账号任务选择"), selector_widget)

        editor_widget = QWidget()
        self.editor_layout = QVBoxLayout(editor_widget)
        self.editor_layout.setContentsMargins(0, 0, 0, 0)
        self.editor_layout.setSpacing(8)
        self.editor_summary_label = Label("", "secondary", editor_widget, word_wrap=True)
        self.editor_empty_label = Label(_tr("请先选择账号与任务"), "secondary", editor_widget, word_wrap=True)
        self.editor_layout.addWidget(self.editor_summary_label)
        self.editor_layout.addWidget(self.editor_empty_label)
        self.editor_summary_label.hide()
        self.add_card(_tr("任务属性配置"), editor_widget)

        status_widget = QWidget()
        status_layout = QVBoxLayout(status_widget)
        status_layout.setContentsMargins(0, 0, 0, 0)
        status_layout.setSpacing(4)
        self.status_label = Label(_tr("就绪"), parent=status_widget, word_wrap=True)
        status_layout.addWidget(self.status_label)
        self.add_card(_tr("状态"), status_widget)

        self.save_base_button.clicked.connect(self.save_base_settings)
        self.account_selector.currentTextChanged.connect(self.on_account_changed)
        self.task_selector.currentTextChanged.connect(self.on_task_changed)
        self.only_diff_switch.toggled.connect(self.on_view_mode_changed)
        self.save_current_config_button.clicked.connect(self.save_current_account_config)
        self.clear_task_override_button.clicked.connect(self.clear_current_task_override)
        self.clear_account_override_button.clicked.connect(self.clear_current_account_overrides)

    def _set_status(self, text: str):
        self.status_label.setText(text)

    def _ensure_executor(self):
        if self.executor is None:
            self._set_status(_tr("界面初始化中，请稍候"))
            return False
        return True

    @staticmethod
    def _parse_accounts(account_list_text: str) -> list[dict[str, str]]:
        """Parse account list text into structured account dictionaries with username and password."""
        accounts: list[dict[str, str]] = []
        seen = set()
        for entry in parse_account_list_text(account_list_text):
            username = str(entry.get("username", "")).strip()
            if username and username not in seen:
                seen.add(username)
                accounts.append({"username": username, "password": str(entry.get("password", ""))})
        return accounts

    def _resolve_account_key_by_username(self, username: str) -> str:
        """Resolve the internal account key from a username by looking up the account registry."""
        username = username.strip()
        if not username:
            return ""

        registry = self.overrides_data.get("account_registry") or {}
        for account_id, meta in registry.items():
            if not isinstance(account_id, str) or not isinstance(meta, dict):
                continue

            current_name = str(meta.get("username", "") or "").strip()
            if username == current_name:
                return account_id

        return ""

    def _get_account_name_by_key(self, account_key: str) -> str:
        """Get the account display name (username) from the internal account key."""
        if not account_key:
            return ""

        registry = self.overrides_data.get("account_registry") or {}
        meta = registry.get(account_key)
        if isinstance(meta, dict):
            username = str(meta.get("username", "") or "").strip()
            if username:
                return username
        return account_key

    @staticmethod
    def _is_supported_value(value: Any) -> bool:
        """Check if a value is a supported configuration type."""
        return isinstance(value, (bool, int, float, str, list))

    @staticmethod
    def _config_key_set(task, attribute: str) -> set[str]:
        """Extract configuration keys from a task attribute, handling strings, lists, tuples, and sets."""
        value = getattr(task, attribute, None)
        if isinstance(value, str):
            return {value}
        if isinstance(value, (list, tuple, set)):
            return {str(key) for key in value}
        return set()

    @staticmethod
    def _task_storage_name(task) -> str:
        """Get the storage name for a task used in account override keys."""
        return str(getattr(task, "account_override_name", task.__class__.__name__))

    def _account_config_schema(self, task, task_override: dict[str, Any]) -> dict[str, Any]:
        """Build the configuration schema for a task including default and account-specific settings."""
        schema = dict(task.default_config)
        extra_defaults = getattr(task, "account_config_defaults", None)
        if isinstance(extra_defaults, dict):
            schema.update(extra_defaults)

        whitelist = self._config_key_set(task, "account_config_whitelist")
        for key in whitelist:
            if key in schema:
                continue
            if key in task_override:
                schema[key] = task_override[key]
            elif key in task.config:
                schema[key] = dict.get(task.config, key)
        return schema

    def _account_config_rules(self, task) -> tuple[set[str], set[str]]:
        """Determine configuration key blacklist and whitelist for account overrides."""
        blacklist = self.ALWAYS_HIDDEN_CONFIG_KEYS | self._config_key_set(task, "account_config_blacklist")
        whitelist = self._config_key_set(task, "account_config_whitelist")

        config_types = dict(task.config_type or {})
        config_types.update(getattr(task, "account_config_type", {}) or {})
        for key, type_meta in config_types.items():
            if not isinstance(type_meta, dict):
                continue
            if type_meta.get("type") == "button" or (
                "type" not in type_meta and ("buttons" in type_meta or "callback" in type_meta)
            ):
                blacklist.add(key)
            sub_configs = type_meta.get("sub_configs")
            if isinstance(sub_configs, dict):
                other_keys = sub_configs.get("其他配置", [])
                if isinstance(other_keys, str):
                    blacklist.add(other_keys)
                elif isinstance(other_keys, (list, tuple, set)):
                    blacklist.update(str(item) for item in other_keys)

        if "配置选择" in task.default_config or "配置选择" in config_types:
            whitelist.add("配置选择")

        whitelist -= blacklist
        return blacklist, whitelist

    @staticmethod
    def _account_config_base_value(task, key: str, default_value: Any) -> Any:
        """Get the base configuration value for a key, falling back to default if not in task config."""
        if key in task.config:
            return dict.get(task.config, key, default_value)
        provider = getattr(task, "get_account_config_base_value", None)
        if callable(provider):
            return provider(key, default_value)
        return default_value

    @staticmethod
    def _coerce_like(base_value: Any, value: Any) -> Any:
        """Coerce a value to match the type of the base value, with fallback for incompatible types."""
        if base_value is None or value is None:
            return value

        if isinstance(base_value, bool):
            if isinstance(value, bool):
                return value
            if isinstance(value, str):
                text = value.strip().lower()
                if text in {"true", "1", "yes", "on", "是", "开启"}:
                    return True
                if text in {"false", "0", "no", "off", "否", "关闭"}:
                    return False
            return base_value

        if isinstance(base_value, int) and not isinstance(base_value, bool):
            if isinstance(value, int):
                return value
            if isinstance(value, str):
                try:
                    return int(value.strip())
                except ValueError:
                    return base_value
            return base_value

        if isinstance(base_value, float):
            if isinstance(value, (int, float)):
                return float(value)
            if isinstance(value, str):
                try:
                    return float(value.strip())
                except ValueError:
                    return base_value
            return base_value

        if isinstance(base_value, list):
            return value if isinstance(value, list) else base_value

        if isinstance(base_value, str):
            return str(value)

        return value if isinstance(value, type(base_value)) else base_value

    def _collect_tasks(self):
        """Collect all tasks that support multi-account configuration from the executor."""
        if self.executor is None:
            return []

        tasks = []
        seen = set()
        for task in list(getattr(self.executor, "onetime_tasks", [])) + list(
            getattr(self.executor, "trigger_tasks", [])
        ):
            if not getattr(task, "support_multi_account", False):
                continue
            class_name = AccountConfigTab._task_storage_name(task)
            if class_name in seen:
                continue
            seen.add(class_name)
            tasks.append(task)
        return tasks

    def refresh_from_source(self, defer_render: bool = False):
        """Fully refresh account configuration and task list from source data."""
        if not self._ensure_executor():
            return

        self._building = True
        try:
            self.overrides_data = load_overrides(force=True)
            self.current_account_list_value = str(self.overrides_data.get("account_list_text", "") or "")
            self.account_list_edit.setPlainText(self.current_account_list_value)

            tasks = self._collect_tasks()

            self.rebuild_account_selector(keep_selection=False)
            self.rebuild_task_selector(keep_selection=False)

            if defer_render:
                QTimer.singleShot(0, self, self._finish_deferred_refresh)
            else:
                self.render_task_editor()

            if not tasks:
                self._set_status(_tr("未找到 support_multi_account=True 的任务"))
            else:
                self._set_status(_tr("已刷新账号与任务配置（账号页账号列表与任务账号列表独立）"))
        finally:
            self._building = False

    def _finish_deferred_refresh(self):
        """完成 refresh_from_source(defer_render=True) 延后的重渲染部分。"""
        self.render_task_editor()

    def save_base_settings(self):
        """Save the account list and synchronize account registry."""
        if not self._ensure_executor():
            return

        self._save_pending_changes()
        account_list = self.account_list_edit.toPlainText().strip()

        summary = sync_account_list_text(account_list)
        self.overrides_data = load_overrides(force=True)
        self.current_account_list_value = str(self.overrides_data.get("account_list_text", "") or "")
        self.account_list_edit.setPlainText(self.current_account_list_value)

        self.rebuild_account_selector()
        self.render_task_editor()
        status = _tr("账号列表已保存") + _tr("（复用ID {reused}，新建ID {created}）").format(
            reused=summary.get("reused_count", 0),
            created=summary.get("created_count", 0),
        )
        status += _tr("；账号名（手机号）是唯一ID，密码变化不影响ID，账号名变化会新建ID")
        status += _tr("；账号页无需填写密码，保存时会移除任何密码信息（仅保留用户名）")

        invalid_count = int(summary.get("invalid_count", 0) or 0)
        if invalid_count > 0:
            status += _tr("；忽略无效行 {count} 条").format(count=invalid_count)

        self._set_status(status)

    def _current_account_key(self) -> str:
        """Get the internal account key for the currently selected account."""
        display = self.account_selector.currentText().strip()
        return self.account_display_to_key.get(display, "")

    def _current_account_name(self) -> str:
        """Get the display name (username) for the currently selected account."""
        display = self.account_selector.currentText().strip()
        return self.account_display_to_name.get(display, "")

    def _current_task(self):
        """Get the task object for the currently selected task."""
        display = self.task_selector.currentText().strip()
        return self.task_map.get(display)

    def rebuild_account_selector(self, keep_selection: bool = True):
        """Rebuild the account selector dropdown, optionally preserving the current selection."""
        current_key = self._current_account_key() if keep_selection else ""

        raw_items: list[tuple[str, str]] = []
        for account_entry in self._parse_accounts(self.account_list_edit.toPlainText()):
            username = str(account_entry.get("username", "")).strip()
            if not username:
                continue
            account_key = self._resolve_account_key_by_username(username) or username
            raw_items.append((account_key, username))

        for account_key in self.overrides_data.get("accounts") or {}:
            display_name = self._get_account_name_by_key(account_key)
            raw_items.append((str(account_key), display_name))

        dedup_items: list[tuple[str, str]] = []
        seen_keys = set()
        for account_key, account_name in raw_items:
            if not account_key or account_key in seen_keys:
                continue
            seen_keys.add(account_key)
            dedup_items.append((account_key, account_name))

        display_to_key = {}
        display_to_name = {}
        displays = []
        used_display = set()
        for account_key, account_name in dedup_items:
            display = account_name or account_key
            if display in used_display:
                display = f"{display} ({account_key[-6:]})"
            used_display.add(display)
            displays.append(display)
            display_to_key[display] = account_key
            display_to_name[display] = account_name or account_key

        selected_display = next(
            (display for display, key in display_to_key.items() if key == current_key),
            displays[0] if displays else "",
        )
        current_displays = [self.account_selector.itemText(i) for i in range(self.account_selector.count())]

        self.account_selector.blockSignals(True)
        try:
            if current_displays != displays:
                self.account_selector.clear()
                for display in displays:
                    self.account_selector.addItem(display)
            self.account_display_to_key = display_to_key
            self.account_display_to_name = display_to_name
            if selected_display and self.account_selector.currentText() != selected_display:
                self.account_selector.setCurrentText(selected_display)
        finally:
            self.account_selector.blockSignals(False)

    def rebuild_task_selector(self, keep_selection: bool = True):
        """Rebuild the task selector dropdown, optionally preserving the current selection."""
        current_task = self._current_task()
        current_class_name = (
            AccountConfigTab._task_storage_name(current_task) if keep_selection and current_task else ""
        )

        task_map = {}
        displays = []
        for task in self._collect_tasks():
            display = f"{_tr(task.name)} ({AccountConfigTab._task_storage_name(task)})"
            task_map[display] = task
            displays.append(display)

        selected_display = next(
            (
                display
                for display, task in task_map.items()
                if AccountConfigTab._task_storage_name(task) == current_class_name
            ),
            displays[0] if displays else "",
        )
        current_displays = [self.task_selector.itemText(i) for i in range(self.task_selector.count())]

        self.task_selector.blockSignals(True)
        try:
            if current_displays != displays:
                self.task_selector.clear()
                for display in displays:
                    self.task_selector.addItem(display)
            self.task_map = task_map
            if selected_display and self.task_selector.currentText() != selected_display:
                self.task_selector.setCurrentText(selected_display)
        finally:
            self.task_selector.blockSignals(False)

    def on_account_changed(self, _):
        """Handle account selector change event, saving pending changes and reloading task editor."""
        if self._building:
            return
        self._save_pending_changes()
        self.render_task_editor()

    def on_task_changed(self, _):
        """Handle task selector change event, saving pending changes and reloading task editor."""
        if self._building:
            return
        self._save_pending_changes()
        self.render_task_editor()

    def on_view_mode_changed(self, _):
        """Handle view mode switch change event (all config vs. diff only)."""
        if self._building:
            return
        self._save_pending_changes()
        self.render_task_editor()

    def _build_virtual_config(self, task, account_key: str, account_name: str, only_diff: bool = False):
        task_class = AccountConfigTab._task_storage_name(task)
        accounts = self.overrides_data.get("accounts") or {}
        account_map = accounts.get(account_key, {})
        if account_name and (not isinstance(account_map, dict) or (not account_map and account_name in accounts)):
            legacy_account_map = accounts.get(account_name, {})
            if isinstance(legacy_account_map, dict):
                account_map = legacy_account_map
        task_override = account_map.get(task_class, {}) if isinstance(account_map, dict) else {}

        defaults = {}
        initial = {}
        base_values = {}
        editable_keys = []
        total_supported_keys = 0
        blacklist, whitelist = self._account_config_rules(task)

        for key, default_value in self._account_config_schema(task, task_override).items():
            forced = key in whitelist
            if key in blacklist:
                continue
            if str(key).startswith("_") and not forced:
                continue

            type_meta = task.config_type.get(key) if task.config_type else None
            account_config_type = getattr(task, "account_config_type", None)
            if isinstance(account_config_type, dict) and key in account_config_type:
                type_meta = account_config_type.get(key)
            if type_meta and type_meta.get("type") in {"global", "button"} and not forced:
                continue

            if not self._is_supported_value(default_value):
                continue

            total_supported_keys += 1

            base_value = self._account_config_base_value(task, key, default_value)
            override_value = task_override.get(key, base_value)
            value = self._coerce_like(base_value, override_value)

            if only_diff and value == base_value and not forced:
                continue

            defaults[key] = default_value
            initial[key] = value
            base_values[key] = base_value
            editable_keys.append(key)

        return InMemoryConfig(initial, defaults), editable_keys, base_values, total_supported_keys

    def _hide_task_editor(self):
        if self.current_editor_card is not None:
            self.current_editor_card.hide()
        self.current_editor_card = None
        self.editor_summary_label.hide()
        self.editor_empty_label.hide()

    def _set_current_task_editor_enabled(self, enabled: bool):
        if self.current_editor_card is not None:
            for widget in self.current_editor_card.config_widgets:
                widget.setEnabled(enabled)
            if self.current_editor_card.reset_config is not None:
                self.current_editor_card.reset_config.setEnabled(enabled)
        self.save_current_config_button.setEnabled(enabled)
        self.clear_task_override_button.setEnabled(enabled)
        self.clear_account_override_button.setEnabled(enabled)

    def _on_task_state_changed(self, _):
        task = self.current_task
        self._set_current_task_editor_enabled(not bool(task and task.running))

    def render_task_editor(self):
        """Render the task configuration editor for the currently selected account and task."""
        self._hide_task_editor()
        self.current_virtual_config = None
        self.current_task = None
        self.current_account_key = ""
        self.current_account_name = ""
        self.current_editable_keys = []
        self.current_base_values = {}
        self.current_original_values = {}

        account_key = self._current_account_key()
        account_name = self._current_account_name()
        if not account_key:
            self.editor_empty_label.setText(_tr("请先选择账号"))
            self.editor_empty_label.show()
            return

        task = self._current_task()
        if task is None:
            self.editor_empty_label.setText(_tr("请先选择任务"))
            self.editor_empty_label.show()
            return

        only_diff = bool(self.only_diff_switch.isChecked())
        virtual_config, editable_keys, base_values, total_supported_keys = self._build_virtual_config(
            task,
            account_key,
            account_name,
            only_diff=only_diff,
        )
        if not editable_keys:
            empty_text = _tr("当前账号在该任务下没有差异项") if only_diff else _tr("该任务暂无可编辑配置项")
            self.editor_empty_label.setText(empty_text)
            self.editor_empty_label.show()
            return

        view_mode = _tr("仅差异项") if only_diff else _tr("全部配置")
        summary_text = _tr("当前视图：{view_mode} | 展示 {count} / {total} 项").format(
            view_mode=view_mode, count=len(editable_keys), total=total_supported_keys
        )
        self.editor_summary_label.setText(summary_text)
        self.editor_summary_label.show()

        config_description = dict(task.config_description or {})
        config_description.update(getattr(task, "account_config_description", {}) or {})
        config_type = dict(task.config_type or {})
        config_type.update(getattr(task, "account_config_type", {}) or {})
        config_type = {key: value for key, value in config_type.items() if key in editable_keys}

        cache_key = (
            id(task),
            tuple(editable_keys),
            repr(config_type),
            repr(config_description),
        )
        card = self._editor_cards.get(cache_key)
        if card is None:
            card = _AccountEditorCard(virtual_config, config_description, config_type, self)
            card.set_title(f"{_tr(task.name)} - {account_name or account_key}")
            self._editor_cards[cache_key] = card
            self.editor_layout.addWidget(card)
            while len(self._editor_cards) > 8:
                _, stale_card = self._editor_cards.popitem(last=False)
                self.editor_layout.removeWidget(stale_card)
                stale_card.deleteLater()
        else:
            self._editor_cards.move_to_end(cache_key)
            card.config.clear()
            card.config.update(virtual_config)
            card.config.default = dict(virtual_config.default)
            card.set_title(f"{_tr(task.name)} - {account_name or account_key}")
            card.update_config()

        card.show()

        self.current_virtual_config = card.config
        self.current_task = task
        self.current_account_key = account_key
        self.current_account_name = account_name
        self.current_editable_keys = editable_keys
        self.current_base_values = base_values
        self.current_original_values = copy.deepcopy(dict(card.config))
        self.current_editor_card = card
        self._set_current_task_editor_enabled(not bool(task.running))

    def _apply_current_task_override(self, cleanup_blacklist: bool = False) -> bool:
        if self.current_virtual_config is None or self.current_task is None or not self.current_account_key:
            return False

        accounts = self.overrides_data.setdefault("accounts", {})
        account_map = accounts.setdefault(self.current_account_key, {})

        task_class = AccountConfigTab._task_storage_name(self.current_task)
        existing_config = account_map.get(task_class, {})
        snapshot, snapshot_keys, _, _ = self._build_virtual_config(
            self.current_task,
            self.current_account_key,
            getattr(self, "current_account_name", ""),
            only_diff=False,
        )
        full_config = {key: copy.deepcopy(snapshot[key]) for key in snapshot_keys if key in snapshot}
        for key in self.current_editable_keys:
            if key not in self.current_virtual_config:
                continue
            full_config[key] = copy.deepcopy(self.current_virtual_config[key])

        changed = full_config != existing_config
        if full_config:
            account_map[task_class] = full_config
        else:
            account_map.pop(task_class, None)

        if not account_map:
            accounts.pop(self.current_account_key, None)
        return changed

    def _has_current_task_changes(self) -> bool:
        if self.current_virtual_config is None:
            return False
        return any(
            key in self.current_virtual_config
            and self.current_virtual_config[key] != self.current_original_values.get(key)
            for key in self.current_editable_keys
        )

    def _save_pending_changes(self, show_status: bool = False, cleanup_blacklist: bool = False) -> bool:
        task_dirty = self._has_current_task_changes()
        if not task_dirty and not cleanup_blacklist:
            if show_status:
                self._set_status(_tr("当前账号配置没有变化"))
            return False

        changes = {"task": False}

        def merge(latest):
            self.overrides_data = latest
            if task_dirty or cleanup_blacklist:
                changes["task"] = self._apply_current_task_override(cleanup_blacklist=cleanup_blacklist)
            return self.overrides_data

        self.overrides_data = update_overrides(merge)
        changed = changes["task"]
        if task_dirty and self.current_virtual_config is not None:
            self.current_original_values = copy.deepcopy(dict(self.current_virtual_config))

        if show_status:
            account = self.current_account_name or self._get_account_name_by_key(self.current_account_key)
            message = _tr("已保存当前账号配置" if changed else "当前账号配置没有变化")
            self._set_status(f"{message}：{account}" if account else message)
        return changed

    def save_current_account_config(self):
        """Save the currently edited account configuration."""
        if not self.current_account_key:
            self._set_status(_tr("请先选择账号"))
            return
        self._save_pending_changes(show_status=True, cleanup_blacklist=True)

    def clear_current_task_override(self):
        """Clear the configuration override for the current account and task combination."""
        account_key = self._current_account_key()
        account_name = self._current_account_name()
        task = self._current_task()
        if not account_key or task is None:
            self._set_status(_tr("请先选择账号与任务"))
            return

        task_class = AccountConfigTab._task_storage_name(task)

        def clear_task(latest):
            self.overrides_data = latest
            accounts = self.overrides_data.get("accounts", {})
            target_key = account_key
            account_map = accounts.get(target_key, {})
            if account_name and (not isinstance(account_map, dict) or (not account_map and account_name in accounts)):
                legacy_account_map = accounts.get(account_name, {})
                if isinstance(legacy_account_map, dict):
                    account_map = legacy_account_map
                    target_key = account_name
            account_map.pop(task_class, None)
            if not account_map:
                accounts.pop(target_key, None)
            return self.overrides_data

        self.overrides_data = update_overrides(clear_task)
        self.rebuild_account_selector()
        self.render_task_editor()
        self._set_status(
            _tr("已清空：{account} / {task} 覆盖").format(account=account_name or account_key, task=_tr(task.name))
        )

    def clear_current_account_overrides(self):
        """Clear all task configuration overrides for the currently selected account."""
        account_key = self._current_account_key()
        account_name = self._current_account_name()
        if not account_key:
            self._set_status(_tr("请先选择账号"))
            return

        def clear_account(latest):
            self.overrides_data = latest
            accounts = self.overrides_data.get("accounts", {})
            if account_key in accounts:
                accounts.pop(account_key, None)
            elif account_name in accounts:
                accounts.pop(account_name, None)
            return self.overrides_data

        self.overrides_data = update_overrides(clear_account)
        self.rebuild_account_selector()
        self.render_task_editor()
        self._set_status(_tr("已清空账号全部覆盖：{account}").format(account=account_name or account_key))
