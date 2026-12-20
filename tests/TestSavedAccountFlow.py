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


class ScriptTask(SavedAccountMixin):
    width, height = 1485, 827
    frame = None

    def __init__(self):
        self.scene = 'home'
        self.uid = '10000101'
        self.selected = FIRST
        self.delay = {}
        self.clicks = []
        self.back_count = 0
        self.login_count = 0
        self.log_info = Mock()
        self.info_set = Mock()
        self.screenshot = Mock()
        self.sleep = Mock()
        self.is_adb = Mock(return_value=False)
        self.next_frame = Mock()
        self.ensure_calls = []

    def ocr(self):
        return {'home': [], 'profile': profile_boxes(self.uid),
                'settings': settings_boxes(), 'animation': [],
                'dialog': login_boxes(self.selected),
                'dropdown': login_boxes(self.selected, expanded=True),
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

    def click(self, target, y=None, **kwargs):
        if isinstance(target, (int, float)):
            self.clicks.append((target, y))
            if target == .995:
                if self.scene == 'animation' and not self._delay('edge'):
                    self.scene = 'dialog'
            elif target == .70:
                if not self._delay('dropdown'):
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
            self.selected = SECOND if (target.y + target.height / 2) / self.height > .6 else FIRST
            self.scene = 'dialog'
        elif target.name == '登录':
            self.login_count += 1
            self.uid = '10000102' if self.selected == SECOND else '10000101'
            self.scene = 'animation'

    def ensure_main(self, **kwargs):
        self.ensure_calls.append(kwargs)
        if kwargs.get('login_probe'):
            assert self._saved_account_expected_identity == SECOND
            assert self.login_count == 0
            assert self.scene == 'dialog'
            self.handle_saved_account_login(self.ocr())
            assert self.login_count == 1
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

    def test_list_with_only_original_account_never_logs_in_again(self):
        self.task.scene = 'dropdown'
        self.task.ocr = Mock(return_value=login_boxes(expanded=True, entries=(FIRST,)))
        panel = saved_account_panel(self.task.ocr(), 1485, 827)
        with self.assertRaisesRegex(RuntimeError, '选中了另一个'):
            self.task._saved_select_other(panel, time.monotonic() + 60, {})
        self.assertEqual(self.task.login_count, 0)

    def test_list_with_two_other_accounts_does_not_guess(self):
        self.task.scene = 'dropdown'
        boxes = login_boxes(expanded=True, entries=(SECOND, 'third@example.invalid'))
        self.task.ocr = Mock(return_value=boxes)
        panel = saved_account_panel(boxes, 1485, 827)
        with self.assertRaisesRegex(RuntimeError, '唯一的另一个'):
            self.task._saved_select_other(panel, time.monotonic() + 60, {})
        self.assertEqual(self.task.clicks, [])
        self.assertEqual(self.task.ocr.call_count, 39)
        self.task.screenshot.assert_called_once_with('saved_account_selection_failed')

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
            login_boxes(expanded=True, entries=('third@example.invalid', SECOND)),
        )
        for initial in cases:
            with self.subTest(kind=len(initial)):
                task = ScriptTask()
                task.scene = 'dropdown'
                task.ocr = Mock(wraps=task.ocr)
                panel = saved_account_panel(initial, task.width, task.height)
                task._saved_select_other(panel, time.monotonic() + 60, {})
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
        self.assertEqual(self.task.ocr.call_count, 39)
        self.task.screenshot.assert_called_once_with('saved_account_selection_failed')
        logs = repr(self.task.log_info.call_args_list)
        for key in ('selected_seen', 'expanded', 'row_count', 'unique_count', 'original_matches', 'candidate_count'):
            self.assertIn(key, logs)
        for private in (FIRST, SECOND, '10000101', '10000102'):
            self.assertNotIn(private, logs)

    def test_three_visible_accounts_are_not_arbitrarily_selected(self):
        self.task.scene = 'dropdown'
        boxes = [item for item in login_boxes(expanded=True)
                 if (item.y + item.height / 2) / 827 < .465]
        for identity, y in ((FIRST, .50), (SECOND, .585), ('third@example.invalid', .67)):
            boxes += [box(identity, .45, y), box('上次登录2小时前', .42, y + .035)]
        self.task.ocr = Mock(return_value=boxes)
        panel = saved_account_panel(boxes, 1485, 827)
        self.assertEqual(len(panel.entries), 3)
        with self.assertRaisesRegex(RuntimeError, '多次观察'):
            self.task._saved_select_other(panel, time.monotonic() + 60, {})
        self.assertEqual(self.task.clicks, [])
        self.assertEqual(self.task.ocr.call_count, 39)

    def test_duplicated_original_row_does_not_hide_ambiguous_list(self):
        self.task.scene = 'dropdown'
        boxes = [item for item in login_boxes(expanded=True)
                 if (item.y + item.height / 2) / 827 < .465]
        for identity, y in ((FIRST, .50), (FIRST, .585), (SECOND, .67)):
            boxes += [box(identity, .45, y), box('上次登录2小时前', .42, y + .035)]
        self.task.ocr = Mock(return_value=boxes)
        panel = saved_account_panel(boxes, 1485, 827)
        self.assertEqual(len(panel.entries), 3)
        with self.assertRaisesRegex(RuntimeError, '多次观察'):
            self.task._saved_select_other(panel, time.monotonic() + 60, {})
        self.assertEqual(self.task.clicks, [])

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
        self.task.ocr = Mock(return_value=login_boxes(expanded=True, entries=(FIRST, 'third@example.invalid')))
        panel = saved_account_panel(login_boxes(expanded=True), 1485, 827)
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
