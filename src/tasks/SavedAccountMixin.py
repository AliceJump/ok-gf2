"""Bounded PC saved-account login and one verified account transition."""

import time

from ok.task.exceptions import FinishedException, TaskDisabledException

from src.tasks.HomeNavigationRecognition import personal_information_page
from src.tasks.LocalOcr import enlarged_region
from src.tasks.SavedAccountRecognition import (
    UID_REGION, saved_account_panel, settings_logout, profile_settings_tab,
    profile_information_tab, logout_confirmation, profile_uid,
)


class SavedAccountLoginRequired(RuntimeError):
    """Keep the client open so the user can finish manual authentication."""


class SavedAccountMixin:
    saved_account_timeout = 180
    saved_account_attempts = 4

    def reset_saved_login_attempts(self):
        # Never clear the expected account when ensure_main starts/finishes.
        self._saved_login_attempts = {}

    def _saved_check(self, deadline=None):
        self.sleep(.01)  # SDK pause/cancel check before every input.
        deadlines = [value for value in (deadline,
                     getattr(self, '_saved_account_switch_deadline', None),
                     getattr(self, '_home_return_deadline', None)) if value is not None]
        if deadlines and time.monotonic() >= min(deadlines):
            raise RuntimeError('账号登录或切换超时，未开始下一个账号的日常')

    def _saved_click(self, target, key, budget, deadline=None):
        self._saved_check(deadline)
        count = budget.get(key, 0)
        if count >= self.saved_account_attempts:
            raise RuntimeError('账号操作重试后仍未确认页面变化：' + key)
        budget[key] = count + 1
        self.click(target, after_sleep=1. if count == 0 else 1.5)

    def handle_saved_account_login(self, boxes, *, allow_input=True):
        panel = saved_account_panel(boxes, self.width, self.height)
        if panel is None:
            return False
        if not allow_input:
            return True
        self._saved_check()
        if panel.manual_auth:
            raise SavedAccountLoginRequired('登录需要密码、验证码或安全验证，请手动完成后重新运行')
        expected = getattr(self, '_saved_account_expected_identity', None)
        budget = getattr(self, '_saved_login_attempts', None)
        if budget is None:
            self.reset_saved_login_attempts()
            budget = self._saved_login_attempts
        if panel.selected is None:
            self._saved_wait_unknown(budget)
            return True
        if expected is not None and panel.selected.identity != expected:
            raise RuntimeError('登录弹窗中的账号与刚选中的目标不一致，已停止切换')
        if panel.expanded:
            current = [row for row in panel.entries if row.identity == panel.selected.identity]
            if len(current) != 1:
                self._saved_wait_unknown(budget)
                return True
            self._saved_click(current[0].target, '收起账号列表', budget)
        elif panel.login is not None:
            self.log_info('首次登录：确认已保存账号弹窗，点击登录')
            self._saved_click(panel.login, '登录', budget)
            self._home_login_pending = True
            self._home_login_probe_remaining = max(4, getattr(self, '_home_login_probe_remaining', 0))
        else:
            self._saved_wait_unknown(budget)
        return True

    def _saved_wait_unknown(self, budget):
        count = budget.get('等待账号控件', 0)
        if count >= 12:
            raise RuntimeError('已识别账号弹窗，但未能确认唯一账号和登录按钮')
        budget['等待账号控件'] = count + 1
        self.sleep(.5)

    def _saved_read(self, deadline):
        self._saved_check(deadline)
        self.next_frame()
        boxes = self.ocr() or []
        self._saved_check(deadline)
        return boxes

    def _saved_open_profile(self, deadline):
        attempts = 0
        budget = {}
        for _ in range(20):
            boxes = self._saved_read(deadline)
            if personal_information_page(boxes, self.width, self.height):
                return boxes
            personal = profile_information_tab(boxes, self.width, self.height)
            if personal is not None:
                # ESC can retain the Settings/Resources tab from the last
                # visit. Select personal info explicitly before reading UID.
                self._saved_click(personal, '打开个人信息', budget, deadline)
                continue
            if self.is_main(esc=False) is True:
                if attempts >= self.saved_account_attempts:
                    break
                self._saved_check(deadline)
                self.back(after_sleep=1. if attempts == 0 else 1.5)
                attempts += 1
            else:
                self.sleep(.5)
        raise RuntimeError('未能从导航页进入个人信息页，已停止切换账号')

    def _saved_read_uid(self, boxes, deadline):
        previous = None
        stable = 0
        for attempt in range(6):
            self._saved_check(deadline)
            value = None
            if personal_information_page(boxes, self.width, self.height):
                value = profile_uid(boxes, self.width, self.height)
                if value is None:
                    local = enlarged_region(self, UID_REGION)
                    self._saved_check(deadline)
                    value = profile_uid(local, self.width, self.height)
                stable = stable + 1 if value is not None and value == previous else 1
                if value is not None and stable >= 2:
                    return value
            previous = value
            if value is None:
                stable = 0
            if attempt < 5:
                self.sleep(.5)
                boxes = self._saved_read(deadline)
        raise RuntimeError('个人信息页 UID 未能清晰识别，未确认切换账号')

    def _saved_open_settings(self, boxes, deadline, budget):
        for _ in range(20):
            if settings_logout(boxes, self.width, self.height) is not None:
                return boxes
            if personal_information_page(boxes, self.width, self.height):
                target = profile_settings_tab(boxes, self.width, self.height)
                if target is not None:
                    self._saved_click(target, '打开设置', budget, deadline)
                else:
                    self.sleep(.5)
            else:
                self.sleep(.5)
            boxes = self._saved_read(deadline)
        raise RuntimeError('设置页退出账号按钮未出现，未退出当前账号')

    def _saved_logout_to_panel(self, boxes, deadline, budget):
        left_settings = False
        for _ in range(120):
            self._saved_check(deadline)
            panel = saved_account_panel(boxes, self.width, self.height)
            if panel is not None:
                if panel.manual_auth:
                    raise SavedAccountLoginRequired('切换账号需要手动认证，请完成后重新运行')
                return panel
            confirm = logout_confirmation(boxes, self.width, self.height)
            logout = settings_logout(boxes, self.width, self.height)
            if confirm is not None:
                self._saved_click(confirm, '确认退出账号', budget, deadline)
            elif logout is not None and not left_settings:
                self._saved_click(logout, '退出账号', budget, deadline)
            elif logout is not None:
                raise RuntimeError('退出后再次出现设置页，停止重复退出账号')
            else:
                left_settings = True
                # The animated login page needs edge input even before its
                # changing 点击开始 text can be read. Re-observe each burst.
                for _ in range(4):
                    self._saved_check(deadline)
                    self.click(.995, .005, after_sleep=.08)
                self.sleep(.5)
            boxes = self._saved_read(deadline)
        raise RuntimeError('退出账号后未出现已保存账号列表，未确认切换')

    def _saved_selection_counts(self, panel, original):
        entries = panel.entries if panel is not None else ()
        return {
            'selected_seen': panel is not None and panel.selected is not None,
            'expanded': panel is not None and panel.expanded,
            'row_count': len(entries),
            'unique_count': len({row.identity for row in entries}),
            'original_matches': sum(row.identity == original for row in entries),
            'candidate_count': sum(row.identity != original for row in entries),
        }

    def _saved_selection_failure(self, panel, original):
        # Values never leave local comparison. Logs contain only recognition
        # counts; the local screenshot is private diagnostic evidence.
        self.log_info('账号列表识别失败：' + str(self._saved_selection_counts(panel, original)))
        try:
            self.screenshot('saved_account_selection_failed')
        except (TaskDisabledException, FinishedException):
            raise
        except Exception:
            self.log_info('账号列表失败截图未能保存，保留原错误')

    def _saved_select_other(self, panel, deadline, budget):
        state = {'panel': panel, 'original': None}
        try:
            return self._saved_select_other_observations(panel, deadline, budget, state)
        except (TaskDisabledException, FinishedException):
            raise
        except SavedAccountLoginRequired:
            # An authentication form may contain private typed input; leave
            # that page to the user instead of collecting its screenshot.
            raise
        except RuntimeError:
            self._saved_selection_failure(state['panel'], state['original'])
            raise

    def _saved_select_other_observations(self, panel, deadline, budget, state):
        original = expected = None
        last_counts = None
        saw_incomplete_list = False
        for attempt in range(40):
            state['panel'] = panel
            self._saved_check(deadline)
            if panel is not None:
                if panel.manual_auth:
                    raise SavedAccountLoginRequired('账号需要手动认证，已停止切换')
                if panel.selected is not None:
                    if original is None:
                        original = panel.selected.identity
                        state['original'] = original
                    if expected is not None and not panel.expanded:
                        if panel.selected.identity == expected:
                            if panel.login is not None:
                                self._saved_account_expected_identity = expected
                                # The shared first-login handler owns every
                                # login click and its four-attempt budget.
                                # ensure_main re-observes this modal before
                                # submitting the now-verified target account.
                                return
                            # A selected row can render before the red login
                            # action. Wait for that action; do not reopen the
                            # dropdown and consume the selection retry budget.
                            self.sleep(.5)
                            if attempt < 39:
                                boxes = self._saved_read(deadline)
                                panel = saved_account_panel(boxes, self.width, self.height)
                            continue
                        if panel.selected.identity not in (original, expected):
                            raise RuntimeError('选中账号出现意外变化，未点击登录')
                    if panel.expanded:
                        identities = {row.identity for row in panel.entries}
                        others = [row for row in panel.entries if row.identity != original]
                        counts = self._saved_selection_counts(panel, original)
                        if counts != last_counts:
                            self.log_info('账号列表观察：' + str(counts))
                            last_counts = counts
                        if (len(panel.entries) != 2 or len(identities) != 2
                                or counts['original_matches'] != 1 or len(others) != 1):
                            # Expansion/recognition may reveal time rows before
                            # identities, or miss either account temporarily.
                            # Observe again without selecting or reopening. A
                            # lone other account never authorizes a selection.
                            saw_incomplete_list = True
                            self.sleep(.5)
                        else:
                            if expected is None:
                                expected = others[0].identity
                            if others[0].identity != expected:
                                raise RuntimeError('账号列表变化，已停止选择')
                            self._saved_click(others[0].target, '选择另一账号', budget, deadline)
                    else:
                        # Arrow is inside the strongly identified summary
                        # row; no scrolling or delete-row coordinates.
                        self._saved_check(deadline)
                        count = budget.get('展开账号列表', 0)
                        if count >= self.saved_account_attempts:
                            raise RuntimeError('账号列表未能展开或账号选择未生效')
                        budget['展开账号列表'] = count + 1
                        self.click(.70, .405, after_sleep=1. if count == 0 else 1.5)
                else:
                    self.sleep(.5)
            else:
                self.sleep(.5)
            if attempt < 39:
                boxes = self._saved_read(deadline)
                panel = saved_account_panel(boxes, self.width, self.height)
        if saw_incomplete_list:
            raise RuntimeError('多次观察仍未发现唯一的另一个已保存账号，未能确认选中了另一个账号，未点击登录')
        raise RuntimeError('未能确认选中了另一个已保存账号，未点击登录')

    def identify_current_account_uid(self, timeout=30):
        """Read and cache the active PC account UID without logging its value."""
        cached = getattr(self, '_current_account_uid', None)
        if cached:
            return cached
        if self.is_adb():
            return None
        self.sleep(.01)
        if self.ensure_main() is not True:
            raise RuntimeError('未能返回导航页，无法确认当前账号 UID')
        deadline = time.monotonic() + timeout
        self._saved_check(deadline)
        boxes = self._saved_open_profile(deadline)
        uid = self._saved_read_uid(boxes, deadline)
        self._saved_check(deadline)
        if self.ensure_main(time_out=min(30, max(5, deadline - time.monotonic()))) is not True:
            raise RuntimeError('读取账号 UID 后未能返回导航页')
        self._current_account_uid = uid
        return uid

    def switch_to_next_saved_account(self):
        if self.is_adb():
            raise RuntimeError('自动切换账号仅支持 PC 已保存账号登录')
        deadline = time.monotonic() + self.saved_account_timeout
        self._saved_account_switch_deadline = deadline
        self._saved_account_switching = True
        self.reset_saved_login_attempts()
        budget = {}
        try:
            self.info_set('current_task', '切换账号')
            self._saved_check(deadline)
            self.ensure_main(time_out=min(30, deadline - time.monotonic()))
            boxes = self._saved_open_profile(deadline)
            original_uid = self._saved_read_uid(boxes, deadline)
            self._current_account_uid = original_uid
            boxes = self._saved_read(deadline)
            boxes = self._saved_open_settings(boxes, deadline, budget)
            self._current_account_uid = None
            panel = self._saved_logout_to_panel(boxes, deadline, budget)
            self._saved_select_other(panel, deadline, budget)
            self._saved_check(deadline)
            self.ensure_main(time_out=min(90, deadline - time.monotonic()), login_probe=True)
            self._saved_check(deadline)
            boxes = self._saved_open_profile(deadline)
            target_uid = self._saved_read_uid(boxes, deadline)
            if target_uid == original_uid:
                raise RuntimeError('登录后 UID 与原账号相同，未开始第二个账号的日常')
            self._current_account_uid = target_uid
            self._saved_check(deadline)
            self.ensure_main(time_out=min(30, deadline - time.monotonic()))
            self._saved_check(deadline)
            self.info_set('切换账号', '已确认另一账号并返回导航页')
            self.log_info('切换账号：选中另一已保存账号，UID 已变更并返回导航页')
            return True
        finally:
            self._saved_account_expected_identity = None
            self._saved_account_switch_deadline = None
            self._saved_account_switching = False
            self.reset_saved_login_attempts()
