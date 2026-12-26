"""Account transitions use mocked game I/O; no OS or game input is sent."""

import time
import unittest
from unittest.mock import Mock, patch

from ok.task.exceptions import TaskDisabledException

from src.tasks.SavedAccountMixin import SavedAccountMixin, SavedAccountLoginRequired
from src.tasks.SavedAccountRecognition import saved_account_panel
from TestSavedAccountRecognition import (
    FIRST, SECOND, box, login_boxes, profile_boxes, settings_boxes,
)


THIRD = 'third@example.invalid'
FOURTH = '138****0404'


class ScriptTask(SavedAccountMixin):
    width, height = 1485, 827
    frame = None

    def __init__(self, accounts=(FIRST, SECOND), *, viewport=2):
        self.accounts = list(accounts)
        self.uid_map = {ident: f'1000010{idx + 1}' for idx, ident in enumerate(self.accounts)}
        self.viewport = viewport
        self.scroll_offset = 0
        self.scene = 'home'
        self.selected = self.accounts[0]
        self.uid = self.uid_map[self.selected]
        self.delay = {}
        self.clicks = []
        self.swipes = []
        self.back_count = 0
        self.login_count = 0
        self.log_info = Mock()
        self.info_set = Mock()
        self.screenshot = Mock()
        self.sleep = Mock()
        self.is_adb = Mock(return_value=False)
        self.next_frame = Mock()
        self.ensure_calls = []

    def visible_entries(self):
        max_offset = max(0, len(self.accounts) - self.viewport)
        offset = min(max(0, self.scroll_offset), max_offset)
        return tuple(self.accounts[offset:offset + self.viewport])

    def ocr(self):
        return {'home': [], 'profile': profile_boxes(self.uid),
                'settings': settings_boxes(), 'animation': [],
                'dialog': login_boxes(self.selected),
                'dropdown': login_boxes(self.selected, expanded=True, entries=self.visible_entries()),
                'logout_confirm': [box('是否退出当前账号？', .5, .4),
                                   box('确认', .65, .65), box('取消', .35, .65)]}[self.scene]

    def is_main(self, *, esc):
        assert esc is False
        return self.scene == 'home'

    def back(self, **kwargs):
        self.back_count += 1
        if not self._delay('profile'):
            self.scene = 'profile'

    def _delay(self, name):
        count = self.delay.get(name, 0)
        if count:
            self.delay[name] = count - 1
        return bool(count)

    def swipe_relative(self, from_x, from_y, to_x, to_y, duration=0.5, settle_time=0):
        self.swipes.append((from_x, from_y, to_x, to_y))
        if self.scene != 'dropdown':
            return
        max_offset = max(0, len(self.accounts) - self.viewport)
        if to_y < from_y:
            # Dragging upward reveals accounts lower in the list; bounces back at bottom.
            self.scroll_offset = min(max_offset, self.scroll_offset + 1)
        elif to_y > from_y:
            self.scroll_offset = max(0, self.scroll_offset - 1)

    def click(self, target, y=None, **kwargs):
        if isinstance(target, (int, float)):
            self.clicks.append((target, y))
            if target == .995:
                if self.scene == 'animation' and not self._delay('edge'):
                    self.scene = 'dialog'
            elif target == .70:
                if not self._delay('dropdown'):
                    if self.scene == 'dropdown':
                        self.scene = 'dialog'
                    else:
                        self.scroll_offset = 0
                        self.scene = 'dropdown'
            return
        self.clicks.append((target.name, (target.x + target.width / 2) / self.width,
                            (target.y + target.height / 2) / self.height))
        if self._delay(target.name):
            return
        if target.name == '设置':
            self.scene = 'settings'
        elif target.name == '个人信息':
            self.scene = 'profile'
        elif target.name == '退出账号':
            self.scene = 'logout_confirm'
        elif target.name == '确认':
            self.scene = 'animation'
        elif target.name == '已保存账号':
            visible = self.visible_entries()
            cy = (target.y + target.height / 2) / self.height
            row_idx = min(len(visible) - 1, max(0, round((cy - .509) / .125))) if visible else 0
            self.selected = visible[row_idx]
            self.scene = 'dialog'
        elif target.name == '登录':
            self.login_count += 1
            self.uid = self.uid_map.get(self.selected, '10000199')
            # Real client promotes the most recently logged-in account to the top of the list.
            if self.selected in self.accounts:
                self.accounts.remove(self.selected)
                self.accounts.insert(0, self.selected)
            self.scroll_offset = 0
            self.scene = 'animation'

    def ensure_main(self, **kwargs):
        self.ensure_calls.append(kwargs)
        if kwargs.get('login_probe'):
            assert self._saved_account_expected_identity == self.selected
            before = self.login_count
            assert self.scene == 'dialog'
            self.handle_saved_account_login(self.ocr())
            assert self.login_count == before + 1
        self.scene = 'home'
        return True


class TestSavedAccountLogin(unittest.TestCase):
    def setUp(self):
        self.task = ScriptTask()

    def test_plain_animation_is_left_to_existing_blank_click_logic(self):
        self.assertFalse(self.task.handle_saved_account_login([box('点击开始', .5, .88)]))
        self.assertEqual(self.task.clicks, [])

    def test_first_login_clicks_only_explicit_saved_account_login(self):
        self.assertTrue(self.task.handle_saved_account_login(login_boxes()))
        self.assertEqual([entry[0] for entry in self.task.clicks], ['登录'])
        self.assertTrue(self.task._home_login_pending)
        self.assertEqual(self.task._home_login_probe_remaining, 4)

    def test_read_only_modal_has_no_input_no_budget_change_or_auth_exception(self):
        boxes = [box('SUNBORN散爆', .52, .247), box('短信验证码', .5, .40)]
        self.assertTrue(self.task.handle_saved_account_login(boxes, allow_input=False))
        self.assertEqual(self.task.clicks, [])
        self.task.sleep.assert_not_called()
        self.assertFalse(hasattr(self.task, '_saved_login_attempts'))

    def test_manual_auth_stops_without_closing_or_logging_in(self):
        boxes = [box('SUNBORN散爆', .52, .247), box('短信验证码', .5, .40)]
        with self.assertRaises(SavedAccountLoginRequired):
            self.task.handle_saved_account_login(boxes)
        self.assertEqual(self.task.clicks, [])

    def test_first_login_expanded_list_closes_current_row_without_switching(self):
        self.task.scene = 'dropdown'
        self.assertTrue(self.task.handle_saved_account_login(login_boxes(expanded=True)))
        self.assertEqual(self.task.selected, FIRST)
        self.assertEqual(self.task.login_count, 0)
        self.assertTrue(self.task.handle_saved_account_login(self.task.ocr()))
        self.assertEqual(self.task.login_count, 1)

    def test_login_failure_retries_at_most_four_clicks(self):
        for _ in range(4):
            self.task.handle_saved_account_login(login_boxes())
        with self.assertRaisesRegex(RuntimeError, '重试'):
            self.task.handle_saved_account_login(login_boxes())
        self.assertEqual(len(self.task.clicks), 4)

    def test_unknown_dialog_wait_is_bounded_without_generic_escape(self):
        boxes = [item for item in login_boxes() if item.name != FIRST]
        for _ in range(12):
            self.assertTrue(self.task.handle_saved_account_login(boxes))
        with self.assertRaisesRegex(RuntimeError, '唯一账号'):
            self.task.handle_saved_account_login(boxes)
        self.assertEqual(self.task.clicks, [])

    def test_expected_identity_blocks_relogin_original(self):
        self.task._saved_account_expected_identity = SECOND
        with self.assertRaisesRegex(RuntimeError, '目标不一致'):
            self.task.handle_saved_account_login(login_boxes())
        self.assertEqual(self.task.clicks, [])

    def test_budget_reset_keeps_switch_identity(self):
        self.task._saved_account_expected_identity = SECOND
        self.task._saved_login_attempts = {'登录': 4}
        self.task.reset_saved_login_attempts()
        self.assertEqual(self.task._saved_account_expected_identity, SECOND)
        self.assertEqual(self.task._saved_login_attempts, {})

    def test_expired_deadline_and_cancel_stop_before_click(self):
        self.task._home_return_deadline = time.monotonic() - 1
        with self.assertRaisesRegex(RuntimeError, '超时'):
            self.task.handle_saved_account_login(login_boxes())
        self.task._home_return_deadline = None
        self.task.sleep.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            self.task.handle_saved_account_login(login_boxes())
        self.assertEqual(self.task.clicks, [])


class TestSavedAccountSwitch(unittest.TestCase):
    def setUp(self):
        self.task = ScriptTask()

    def test_complete_switch_requires_changed_header_uid_and_final_navigation(self):
        self.assertTrue(self.task.switch_to_next_saved_account())
        self.assertEqual(self.task.scene, 'home')
        self.assertEqual(self.task.selected, SECOND)
        self.assertEqual(self.task.login_count, 1)
        self.assertEqual(len(self.task.ensure_calls), 3)
        self.assertEqual(self.task.back_count, 2)
        names = [entry[0] for entry in self.task.clicks]
        self.assertLess(names.index('已保存账号'), names.index('登录'))
        self.assertEqual(names.count('退出账号'), 1)
        self.assertFalse(self.task._saved_account_switching)
        self.assertIsNone(self.task._saved_account_expected_identity)
        logged = repr(self.task.log_info.call_args_list) + repr(self.task.info_set.call_args_list)
        for private in (FIRST, SECOND, '10000101', '10000102'):
            self.assertNotIn(private, logged)

    def test_remembered_settings_tab_returns_to_personal_info_for_uid(self):
        self.task.scene = 'settings'
        boxes = self.task._saved_open_profile(time.monotonic() + 30)
        self.assertEqual(self.task.scene, 'profile')
        self.assertEqual([entry[0] for entry in self.task.clicks], ['个人信息'])
        self.assertTrue(any('UID' in item.name for item in boxes))
        self.assertEqual(self.task.back_count, 0)

    def test_remembered_resources_tab_uses_three_tab_strip(self):
        original_ocr = self.task.ocr
        self.task.scene = 'settings'
        def ocr():
            if self.task.scene == 'settings':
                return [item for item in settings_boxes()
                        if item.name in ('个人信息', '资源', '设置')] + [box('坍塌晶条', .5, .35)]
            return original_ocr()
        self.task.ocr = ocr
        self.assertTrue(self.task._saved_open_profile(time.monotonic() + 30))
        self.assertEqual([entry[0] for entry in self.task.clicks], ['个人信息'])

    def test_already_personal_info_returns_without_input(self):
        self.task.scene = 'profile'
        self.assertTrue(self.task._saved_open_profile(time.monotonic() + 30))
        self.assertEqual(self.task.clicks, [])
        self.assertEqual(self.task.back_count, 0)

    def test_delayed_setting_logout_selection_and_login_controls_retry(self):
        self.task.delay = {'profile': 1, '设置': 1, '退出账号': 1,
                           '确认': 1, 'dropdown': 1, '已保存账号': 2}
        self.assertTrue(self.task.switch_to_next_saved_account())
        names = [entry[0] for entry in self.task.clicks]
        self.assertEqual(names.count('已保存账号'), 3)
        self.assertEqual(names.count('退出账号'), 2)
        self.assertEqual(self.task.login_count, 1)

    def test_missing_original_uid_stops_before_logout(self):
        self.task.uid = None
        with self.assertRaisesRegex(RuntimeError, 'UID'):
            self.task.switch_to_next_saved_account()
        self.assertNotIn('退出账号', [entry[0] for entry in self.task.clicks])
        self.assertEqual(self.task.login_count, 0)

    def test_same_uid_after_login_is_failure(self):
        original_click = self.task.click
        def click(*args, **kwargs):
            original_click(*args, **kwargs)
            if self.task.login_count:
                self.task.uid = '10000101'
        self.task.click = click
        with self.assertRaisesRegex(RuntimeError, '原账号相同'):
            self.task.switch_to_next_saved_account()
        self.assertFalse(self.task._saved_account_switching)
        self.assertIsNone(self.task._saved_account_expected_identity)

    def test_missing_target_uid_is_failure(self):
        original_click = self.task.click
        def click(*args, **kwargs):
            original_click(*args, **kwargs)
            if self.task.login_count:
                self.task.uid = None
        self.task.click = click
        with self.assertRaisesRegex(RuntimeError, 'UID'):
            self.task.switch_to_next_saved_account()
        self.assertEqual(len(self.task.ensure_calls), 2)

    def test_list_with_only_original_account_bounces_and_finishes_without_relogin(self):
        self.task = ScriptTask(accounts=(FIRST,))
        self.task.scene = 'dropdown'
        panel = saved_account_panel(self.task.ocr(), 1485, 827)
        outcome = self.task._saved_select_other(panel, time.monotonic() + 60, {})
        self.assertEqual(outcome, 'no_more_accounts')
        self.assertTrue(self.task._saved_account_list_exhausted)
        self.assertEqual(self.task.login_count, 0)
        self.assertEqual(len(self.task.swipes), 2)
        for from_x, from_y, to_x, to_y in self.task.swipes:
            self.assertLess(from_x, .55)
            self.assertLess(to_x, .55)
            self.assertLess(to_y, from_y)

    def test_single_account_switch_returns_no_more_accounts_cleanly(self):
        self.task = ScriptTask(accounts=(FIRST,))
        self.assertEqual(self.task.switch_to_next_saved_account(), 'no_more_accounts')
        self.assertEqual(self.task.login_count, 0)
        self.assertTrue(self.task._saved_account_list_exhausted)

    def test_four_accounts_with_two_row_viewport_drag_through_every_account_once(self):
        task = ScriptTask(accounts=(FIRST, SECOND, THIRD, FOURTH), viewport=2)
        visited_identities = set()
        visited_uids = set()
        seen_uids = [task.uid]
        while not getattr(task, '_saved_account_list_exhausted', False):
            outcome = task.switch_to_next_saved_account(
                visited_identities=visited_identities,
                visited_uids=visited_uids,
            )
            if outcome == 'no_more_accounts':
                break
            self.assertIs(outcome, True)
            seen_uids.append(task.uid)
        self.assertEqual(len(seen_uids), 4)
        self.assertEqual(set(seen_uids), set(task.uid_map.values()))
        self.assertEqual(task.login_count, 3)
        self.assertTrue(task._saved_account_list_exhausted)
        self.assertGreaterEqual(len(task.swipes), 2)
        for from_x, _from_y, to_x, _to_y in task.swipes:
            # Every drag stays on the left text column, well away from the right-side delete X.
            self.assertLess(from_x, .55)
            self.assertLess(to_x, .55)
        logged = repr(task.log_info.call_args_list) + repr(task.info_set.call_args_list)
        for private in (FIRST, SECOND, THIRD, FOURTH, *task.uid_map.values()):
            self.assertNotIn(private, logged)

    def test_expanded_partial_list_recovers_from_fresh_frames(self):
        no_rows = [item for item in login_boxes(expanded=True)
                   if item.name not in (FIRST, SECOND)
                   or (item.y + item.height / 2) / 827 < .465]
        cases = (
            no_rows,
            [item for item in login_boxes(expanded=True)
             if item.name != FIRST or (item.y + item.height / 2) / 827 > .465],
            login_boxes(expanded=True, entries=(FIRST,)),
            login_boxes(expanded=True, entries=(SECOND,)),
            login_boxes(expanded=True, entries=(THIRD, SECOND)),
        )
        for initial in cases:
            with self.subTest(kind=len(initial)):
                task = ScriptTask()
                task.scene = 'dropdown'
                task.ocr = Mock(wraps=task.ocr)
                panel = saved_account_panel(initial, task.width, task.height)
                outcome = task._saved_select_other(panel, time.monotonic() + 60, {})
                self.assertEqual(outcome, 'selected')
                self.assertEqual(task._saved_account_expected_identity, SECOND)
                self.assertGreaterEqual(task.ocr.call_count, 2)
                self.assertEqual([item[0] for item in task.clicks], ['已保存账号'])
                self.assertEqual(task.login_count, 0)
                task.screenshot.assert_not_called()

    def test_only_other_row_persisting_is_not_selected(self):
        self.task.scene = 'dropdown'
        boxes = login_boxes(expanded=True, entries=(SECOND,))
        self.task.ocr = Mock(return_value=boxes)
        with self.assertRaisesRegex(RuntimeError, '多次观察'):
            self.task._saved_select_other(saved_account_panel(boxes, 1485, 827),
                                         time.monotonic() + 60, {})
        self.assertEqual(self.task.clicks, [])
        self.assertEqual(self.task.swipes, [])
        self.task.screenshot.assert_called_once_with('saved_account_selection_failed')
        logs = repr(self.task.log_info.call_args_list)
        for key in ('selected_seen', 'expanded', 'row_count', 'unique_count', 'original_matches', 'candidate_count'):
            self.assertIn(key, logs)
        for private in (FIRST, SECOND, '10000101', '10000102'):
            self.assertNotIn(private, logs)

    def test_three_visible_accounts_selects_next_without_dragging_and_marks_not_exhausted(self):
        task = ScriptTask(accounts=(FIRST, SECOND, THIRD), viewport=3)
        task.scene = 'dropdown'
        compact_dropdown = [item for item in login_boxes(expanded=True)
                            if (item.y + item.height / 2) / 827 < .465]
        for identity, y in ((FIRST, .50), (SECOND, .585), (THIRD, .67)):
            compact_dropdown += [box(identity, .45, y), box('上次登录2小时前', .42, y + .035)]
        original_ocr = task.ocr
        task.ocr = lambda: compact_dropdown if task.scene == 'dropdown' else original_ocr()
        panel = saved_account_panel(task.ocr(), 1485, 827)
        self.assertEqual(len(panel.entries), 3)
        outcome = task._saved_select_other(panel, time.monotonic() + 60, {})
        self.assertEqual(outcome, 'selected')
        self.assertEqual(task._saved_account_expected_identity, SECOND)
        self.assertFalse(task._saved_account_list_exhausted)
        self.assertEqual(task.swipes, [])

    def test_scrolls_back_up_when_last_unvisited_account_was_scrolled_above_viewport(self):
        # THIRD & FOURTH are already visited; SECOND is on page 0 and scrolls above the
        # viewport once we drag to the bottom ([THIRD, FOURTH]).
        task = ScriptTask(accounts=(FIRST, SECOND, THIRD, FOURTH), viewport=2)
        task.scene = 'dropdown'
        panel = saved_account_panel(task.ocr(), 1485, 827)
        outcome = task._saved_select_other(
            panel, time.monotonic() + 60, {}, visited_identities={FIRST, THIRD, FOURTH}
        )
        self.assertEqual(outcome, 'selected')
        self.assertEqual(task._saved_account_expected_identity, SECOND)
        self.assertTrue(task._saved_account_list_exhausted)
        # Confirmed both downward probing drags and an upward drag back to SECOND.
        self.assertTrue(any(to_y < from_y for _, from_y, _, to_y in task.swipes))
        self.assertTrue(any(to_y > from_y for _, from_y, _, to_y in task.swipes))

    def test_already_visited_uid_after_login_is_rejected(self):
        task = ScriptTask(accounts=(FIRST, SECOND, THIRD), viewport=2)
        visited_identities = set()
        visited_uids = {'10000102'}
        with self.assertRaisesRegex(RuntimeError, '相同'):
            task.switch_to_next_saved_account(
                visited_identities=visited_identities,
                visited_uids=visited_uids,
            )

    def test_incomplete_list_cancellation_propagates_without_capture_or_input(self):
        self.task.scene = 'dropdown'
        boxes = login_boxes(expanded=True, entries=(SECOND,))
        def cancel_on_wait(duration):
            if duration == .5:
                raise TaskDisabledException()
        self.task.sleep.side_effect = cancel_on_wait
        with self.assertRaises(TaskDisabledException):
            self.task._saved_select_other(saved_account_panel(boxes, 1485, 827),
                                         time.monotonic() + 60, {})
        self.assertEqual(self.task.clicks, [])
        self.task.screenshot.assert_not_called()

    def test_incomplete_list_does_not_extend_shared_deadline(self):
        self.task.scene = 'dropdown'
        boxes = login_boxes(expanded=True, entries=(SECOND,))
        self.task.ocr = Mock(return_value=boxes)
        with patch('src.tasks.SavedAccountMixin.time.monotonic', side_effect=[100, 101, 105]):
            with self.assertRaisesRegex(RuntimeError, '超时'):
                self.task._saved_select_other(saved_account_panel(boxes, 1485, 827), 104, {})
        self.assertEqual(self.task.clicks, [])
        self.task.screenshot.assert_called_once_with('saved_account_selection_failed')

    def test_target_list_change_after_selection_stops_before_other_click(self):
        self.task.scene = 'dropdown'
        self.task.delay['已保存账号'] = 1
        stable = login_boxes(expanded=True, entries=(FIRST, SECOND))
        changed = login_boxes(expanded=True, entries=(FIRST, THIRD))
        # First two reads confirm bounce-back bottom; after clicking SECOND, list unexpectedly mutates.
        self.task.ocr = Mock(side_effect=[stable, stable, changed])
        panel = saved_account_panel(stable, 1485, 827)
        with self.assertRaisesRegex(RuntimeError, '账号列表变化'):
            self.task._saved_select_other(panel, time.monotonic() + 60, {})
        self.assertEqual([item[0] for item in self.task.clicks], ['已保存账号'])
        self.assertEqual(self.task.login_count, 0)
        self.task.screenshot.assert_called_once_with('saved_account_selection_failed')

    def test_failure_capture_error_does_not_replace_selection_error(self):
        self.task.scene = 'dropdown'
        boxes = login_boxes(expanded=True, entries=(SECOND,))
        self.task.ocr = Mock(return_value=boxes)
        self.task.screenshot.side_effect = OSError('synthetic capture failure')
        with self.assertRaisesRegex(RuntimeError, '多次观察'):
            self.task._saved_select_other(saved_account_panel(boxes, 1485, 827),
                                         time.monotonic() + 60, {})

    def test_failure_capture_cancellation_is_not_swallowed(self):
        self.task.scene = 'dropdown'
        boxes = login_boxes(expanded=True, entries=(SECOND,))
        self.task.ocr = Mock(return_value=boxes)
        self.task.screenshot.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            self.task._saved_select_other(saved_account_panel(boxes, 1485, 827),
                                         time.monotonic() + 60, {})


    def test_repeated_row_click_without_selection_change_does_not_login(self):
        self.task.scene = 'dropdown'
        self.task.delay['已保存账号'] = 10
        panel = saved_account_panel(self.task.ocr(), 1485, 827)
        with self.assertRaisesRegex(RuntimeError, '重试'):
            self.task._saved_select_other(panel, time.monotonic() + 60, {})
        self.assertEqual(self.task.login_count, 0)
        self.assertEqual(len(self.task.clicks), 4)

    def test_selection_collapsed_but_header_unchanged_never_logs_in(self):
        original_click = self.task.click
        def click(*args, **kwargs):
            original_click(*args, **kwargs)
            self.task.selected = FIRST
        self.task.click = click
        panel = saved_account_panel(login_boxes(), 1485, 827)
        with self.assertRaisesRegex(RuntimeError, '未生效'):
            self.task._saved_select_other(panel, time.monotonic() + 60, {})
        self.assertEqual(self.task.login_count, 0)

    def test_selected_target_waits_for_delayed_login_without_reopening_dropdown(self):
        original_ocr = self.task.ocr
        missing = [3]
        def ocr():
            boxes = original_ocr()
            if self.task.selected == SECOND and missing[0] > 0:
                missing[0] -= 1
                return [item for item in boxes if item.name != '登录']
            return boxes
        self.task.ocr = ocr
        panel = saved_account_panel(login_boxes(), 1485, 827)
        self.task._saved_select_other(panel, time.monotonic() + 60, {})
        self.assertEqual(self.task._saved_account_expected_identity, SECOND)
        self.assertEqual(self.task.login_count, 0)
        self.assertEqual(self.task.clicks.count((.70, .405)), 1)

    def test_logout_does_not_repeat_after_unknown_animation_and_returned_settings(self):
        self.task.ocr = Mock(side_effect=[[], settings_boxes()])
        with self.assertRaisesRegex(RuntimeError, '再次出现设置页'):
            self.task._saved_logout_to_panel(settings_boxes(), time.monotonic() + 60, {})
        self.assertEqual([entry[0] for entry in self.task.clicks].count('退出账号'), 1)

    def test_failed_navigation_after_target_login_does_not_claim_switch_success(self):
        def fail(**kwargs):
            if kwargs.get('login_probe'):
                raise RuntimeError('navigation timeout')
            self.task.scene = 'home'
        self.task.ensure_main = Mock(side_effect=fail)
        with self.assertRaisesRegex(RuntimeError, 'navigation timeout'):
            self.task.switch_to_next_saved_account()
        self.assertNotIn('已确认另一账号', repr(self.task.info_set.call_args_list))

    def test_cancel_and_timeout_release_switch_state_without_input(self):
        self.task.sleep.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            self.task.switch_to_next_saved_account()
        self.assertFalse(self.task._saved_account_switching)
        self.assertIsNone(self.task._saved_account_switch_deadline)
        self.assertEqual(self.task.clicks, [])
        self.task.sleep.side_effect = None
        self.task.saved_account_timeout = -1
        with self.assertRaisesRegex(RuntimeError, '超时'):
            self.task.switch_to_next_saved_account()
        self.assertEqual(self.task.clicks, [])

    def test_uid_local_enlargement_recovers_missing_digits(self):
        self.task.scene = 'profile'
        with patch('src.tasks.SavedAccountMixin.enlarged_region', return_value=profile_boxes()):
            self.assertEqual(self.task._saved_read_uid(profile_boxes(None), time.monotonic() + 10),
                             '10000101')

    def test_uid_requires_agreement_across_two_new_frames(self):
        self.task.ocr = Mock(side_effect=[profile_boxes('10000102'), profile_boxes('10000102')])
        value = self.task._saved_read_uid(profile_boxes('10000101'), time.monotonic() + 10)
        self.assertEqual(value, '10000102')
        self.assertEqual(self.task.next_frame.call_count, 2)

    def test_uid_changing_every_frame_is_not_accepted(self):
        self.task.ocr = Mock(side_effect=[profile_boxes(str(10000102 + index)) for index in range(5)])
        with self.assertRaisesRegex(RuntimeError, 'UID'):
            self.task._saved_read_uid(profile_boxes(), time.monotonic() + 10)

    def test_uid_unknown_frame_breaks_stable_agreement(self):
        self.task.ocr = Mock(side_effect=[profile_boxes(None), profile_boxes(), profile_boxes()])
        value = self.task._saved_read_uid(profile_boxes(), time.monotonic() + 10)
        self.assertEqual(value, '10000101')
        self.assertEqual(self.task.next_frame.call_count, 3)

    def test_adb_rejected_before_navigation_or_logout(self):
        self.task.is_adb.return_value = True
        with self.assertRaisesRegex(RuntimeError, 'PC'):
            self.task.switch_to_next_saved_account()
        self.assertEqual(self.task.clicks, [])
        self.assertEqual(self.task.ensure_calls, [])

    def test_identify_current_account_uid_reads_caches_and_never_logs_value(self):
        self.assertEqual(self.task.identify_current_account_uid(), '10000101')
        self.assertEqual(self.task.scene, 'home')
        self.assertEqual(self.task.back_count, 1)
        # Second call reuses the verified session UID without reopening profile.
        self.assertEqual(self.task.identify_current_account_uid(), '10000101')
        self.assertEqual(self.task.back_count, 1)
        logged = repr(self.task.log_info.call_args_list) + repr(self.task.info_set.call_args_list)
        self.assertNotIn('10000101', logged)

    def test_switch_updates_cached_uid_and_clears_before_failed_logout(self):
        self.assertTrue(self.task.switch_to_next_saved_account())
        self.assertEqual(self.task._current_account_uid, '10000102')

        failing = ScriptTask()
        failing.uid = '10000101'
        failing._saved_logout_to_panel = Mock(side_effect=RuntimeError('logout interrupted'))
        with self.assertRaisesRegex(RuntimeError, 'logout interrupted'):
            failing.switch_to_next_saved_account()
        self.assertIsNone(failing._current_account_uid)

    def test_identify_current_account_uid_returns_none_on_adb(self):
        self.task.is_adb.return_value = True
        self.assertIsNone(self.task.identify_current_account_uid())
        self.assertEqual(self.task.ensure_calls, [])


if __name__ == '__main__':
    unittest.main()
