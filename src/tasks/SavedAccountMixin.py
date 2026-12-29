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
    saved_account_max_drags = 8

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

    def _saved_selection_counts(self, panel, original, *, visited=None):
        entries = panel.entries if panel is not None else ()
        visited_set = set(visited or ())
        if original is not None:
            visited_set.add(original)
        return {
            'selected_seen': panel is not None and panel.selected is not None,
            'expanded': panel is not None and panel.expanded,
            'row_count': len(entries),
            'unique_count': len({row.identity for row in entries}),
            'original_matches': sum(row.identity == original for row in entries),
            'candidate_count': sum(row.identity not in visited_set for row in entries),
        }

    def _saved_selection_failure(self, panel, original, *, visited=None):
        # Values never leave local comparison. Logs contain only recognition
        # counts; the local screenshot is private diagnostic evidence.
        self.log_info('账号列表识别失败：' + str(self._saved_selection_counts(panel, original, visited=visited)))
        try:
            self.screenshot('saved_account_selection_failed')
        except (TaskDisabledException, FinishedException):
            raise
        except Exception:
            self.log_info('账号列表失败截图未能保存，保留原错误')

    def _saved_drag_dropdown(self, deadline, *, direction='down'):
        """Drag inside the safe left text area (x=0.45), far from the delete X (~0.70)."""
        self._saved_check(deadline)
        if direction == 'down':
            self.swipe_relative(.45, .66, .45, .50, duration=.45, settle_time=.15)
        else:
            self.swipe_relative(.45, .50, .45, .66, duration=.45, settle_time=.15)
        self.sleep(.5)

    def _saved_collapse_dropdown(self, deadline):
        """Gently collapse the dropdown when finishing with no more accounts."""
        try:
            self._saved_check(deadline)
            self.click(.70, .405, after_sleep=.5)
        except (TaskDisabledException, FinishedException):
            raise
        except Exception:
            pass

    def _saved_select_other(self, panel, deadline, budget, *, visited_identities=None):
        state = {'panel': panel, 'original': None}
        try:
            return self._saved_select_other_observations(
                panel, deadline, budget, state, visited_identities=visited_identities
            )
        except (TaskDisabledException, FinishedException):
            raise
        except SavedAccountLoginRequired:
            # An authentication form may contain private typed input; leave
            # that page to the user instead of collecting its screenshot.
            raise
        except RuntimeError:
            self._saved_selection_failure(state['panel'], state['original'], visited=visited_identities)
            raise

    def _saved_select_other_observations(self, panel, deadline, budget, state, *, visited_identities=None):
        original = expected = None
        visited = set(visited_identities or ())
        seen_order = []
        seen = set()
        last_counts = None
        no_new_drags = 0
        down_drags = 0
        up_drags = 0
        saw_incomplete_list = False
        exhausted_list = False
        seeking_target_up = False
        max_attempts = 80
        for attempt in range(max_attempts):
            state['panel'] = panel
            self._saved_check(deadline)
            if panel is not None:
                if panel.manual_auth:
                    raise SavedAccountLoginRequired('账号需要手动认证，已停止切换')
                if panel.selected is not None:
                    if original is None:
                        original = panel.selected.identity
                        state['original'] = original
                        visited.add(original)
                    if expected is not None and not panel.expanded:
                        if panel.selected.identity == expected:
                            if panel.login is not None:
                                self._saved_account_expected_identity = expected
                                self._saved_account_selected_identity = expected
                                self._saved_account_list_exhausted = exhausted_list
                                # The shared first-login handler owns every
                                # login click and its four-attempt budget.
                                # ensure_main re-observes this modal before
                                # submitting the now-verified target account.
                                return 'selected'
                            # A selected row can render before the red login
                            # action. Wait for that action; do not reopen the
                            # dropdown and consume the selection retry budget.
                            self.sleep(.5)
                            if attempt < max_attempts - 1:
                                boxes = self._saved_read(deadline)
                                panel = saved_account_panel(boxes, self.width, self.height)
                            continue
                        if panel.selected.identity not in (original, expected):
                            raise RuntimeError('选中账号出现意外变化，未点击登录')
                    if panel.expanded:
                        counts = self._saved_selection_counts(panel, original, visited=visited)
                        if counts != last_counts:
                            self.log_info('账号列表观察：' + str(counts))
                            last_counts = counts
                        if not panel.entries:
                            saw_incomplete_list = True
                            self.sleep(.5)
                        elif original not in seen and original not in {row.identity for row in panel.entries}:
                            # Right after expanding from the top of the list, wait until
                            # the just-logged-out account is confirmed visible before
                            # dragging or selecting to avoid partial-frame OCR guesses.
                            saw_incomplete_list = True
                            self.sleep(.5)
                        else:
                            for row in panel.entries:
                                if row.identity not in seen:
                                    seen.add(row.identity)
                                    seen_order.append(row.identity)
                            unvisited_seen = [ident for ident in seen_order if ident not in visited]
                            unvisited_rows = [row for row in panel.entries if row.identity not in visited]

                            if expected is not None:
                                matches = [row for row in panel.entries if row.identity == expected]
                                if matches:
                                    seeking_target_up = False
                                    self._saved_click(matches[0].target, '选择另一账号', budget, deadline)
                                elif seeking_target_up and up_drags < self.saved_account_max_drags:
                                    up_drags += 1
                                    self._saved_drag_dropdown(deadline, direction='up')
                                else:
                                    raise RuntimeError('账号列表变化，已停止选择')
                            elif len(unvisited_seen) >= 2 and unvisited_rows:
                                # At least two unvisited accounts exist, so more accounts remain
                                # after this one; pick the first visible unvisited row right away.
                                expected = unvisited_rows[0].identity
                                exhausted_list = False
                                self._saved_click(unvisited_rows[0].target, '选择另一账号', budget, deadline)
                            elif no_new_drags < 2 and down_drags < self.saved_account_max_drags:
                                # Probe downward by dragging like a touch list; bounce-back with
                                # no new identities twice confirms we reached the bottom.
                                down_drags += 1
                                before = set(seen)
                                self._saved_drag_dropdown(deadline, direction='down')
                                boxes = self._saved_read(deadline)
                                panel = saved_account_panel(boxes, self.width, self.height)
                                if panel is not None and panel.expanded and panel.entries:
                                    after_ids = {row.identity for row in panel.entries}
                                    if after_ids <= before:
                                        no_new_drags += 1
                                    else:
                                        no_new_drags = 0
                                continue
                            else:
                                if not unvisited_seen:
                                    if no_new_drags < 2:
                                        raise RuntimeError('拖拽账号列表超过上限仍未确认列表底部，未继续切换')
                                    self._saved_collapse_dropdown(deadline)
                                    self._saved_account_list_exhausted = True
                                    return 'no_more_accounts'
                                if unvisited_rows:
                                    expected = unvisited_rows[0].identity
                                    exhausted_list = (no_new_drags >= 2 and len(unvisited_seen) == 1)
                                    self._saved_click(unvisited_rows[0].target, '选择另一账号', budget, deadline)
                                else:
                                    # The remaining unvisited account scrolled above the viewport.
                                    expected = unvisited_seen[0]
                                    exhausted_list = (no_new_drags >= 2 and len(unvisited_seen) == 1)
                                    seeking_target_up = True
                                    if up_drags < self.saved_account_max_drags:
                                        up_drags += 1
                                        self._saved_drag_dropdown(deadline, direction='up')
                                    else:
                                        raise RuntimeError('未能向上拖拽回到待切换账号，未点击登录')
                    else:
                        # Arrow is inside the strongly identified summary
                        # row; no delete-row coordinates.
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
            if attempt < max_attempts - 1:
                boxes = self._saved_read(deadline)
                panel = saved_account_panel(boxes, self.width, self.height)
        if saw_incomplete_list:
            raise RuntimeError('多次观察仍未发现有效的已保存账号列表，未点击登录')
        raise RuntimeError('未能确认选中下一个已保存账号，未点击登录')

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

    def switch_to_next_saved_account(self, *, visited_identities=None, visited_uids=None):
        if self.is_adb():
            raise RuntimeError('自动切换账号仅支持 PC 已保存账号登录')
        if visited_identities is None:
            visited_identities = getattr(self, '_saved_account_visited_identities', None)
            if visited_identities is None:
                visited_identities = set()
                self._saved_account_visited_identities = visited_identities
        if visited_uids is None:
            visited_uids = getattr(self, '_saved_account_visited_uids', None)
            if visited_uids is None:
                visited_uids = set()
                self._saved_account_visited_uids = visited_uids
        deadline = time.monotonic() + self.saved_account_timeout
        self._saved_account_switch_deadline = deadline
        self._saved_account_switching = True
        self._saved_account_selected_identity = None
        self._saved_account_list_exhausted = False
        self.reset_saved_login_attempts()
        budget = {}
        try:
            self.info_set('current_task', '切换账号')
            self._saved_check(deadline)
            self.ensure_main(time_out=min(30, deadline - time.monotonic()))
            boxes = self._saved_open_profile(deadline)
            original_uid = self._saved_read_uid(boxes, deadline)
            self._current_account_uid = original_uid
            visited_uids.add(original_uid)
            boxes = self._saved_read(deadline)
            boxes = self._saved_open_settings(boxes, deadline, budget)
            self._current_account_uid = None
            panel = self._saved_logout_to_panel(boxes, deadline, budget)
            if panel.selected is not None:
                visited_identities.add(panel.selected.identity)
            outcome = self._saved_select_other(
                panel, deadline, budget, visited_identities=visited_identities
            )
            if outcome == 'no_more_accounts':
                self.info_set('切换账号', '已保存账号列表均已完成，无更多账号')
                self.log_info('切换账号：已保存账号列表均已执行完毕，没有新账号，结束本次日常')
                return 'no_more_accounts'
            selected_identity = getattr(self, '_saved_account_selected_identity', None)
            self._saved_check(deadline)
            self.ensure_main(time_out=min(90, deadline - time.monotonic()), login_probe=True)
            self._saved_check(deadline)
            boxes = self._saved_open_profile(deadline)
            target_uid = self._saved_read_uid(boxes, deadline)
            if target_uid == original_uid:
                raise RuntimeError('登录后 UID 与原账号相同，未开始下一个账号的日常')
            if target_uid in visited_uids:
                raise RuntimeError('登录后 UID 与本轮已执行账号相同，未重复执行日常')
            self._current_account_uid = target_uid
            visited_uids.add(target_uid)
            if selected_identity is not None:
                visited_identities.add(selected_identity)
            self._saved_check(deadline)
            self.ensure_main(time_out=min(30, deadline - time.monotonic()))
            self._saved_check(deadline)
            self.info_set('切换账号', '已确认下一账号并返回导航页')
            self.log_info('切换账号：选中下一个已保存账号，UID 已变更并返回导航页')
            return True
        finally:
            self._saved_account_expected_identity = None
            self._saved_account_selected_identity = None
            self._saved_account_switch_deadline = None
            self._saved_account_switching = False
            self.reset_saved_login_attempts()
