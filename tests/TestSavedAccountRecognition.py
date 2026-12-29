"""Saved-account layout from PC screenshots, with synthetic identities only."""

import unittest

from ok import Box

from src.tasks.SavedAccountRecognition import (
    account_identity, saved_account_panel, settings_logout, logout_confirmation,
    profile_uid, profile_settings_tab, profile_information_tab,
)


FIRST = '155****0101'
SECOND = 'second@example.invalid'


def box(text, x, y, width=1485, height=827, bw=.08, bh=.028):
    return Box((x - bw / 2) * width, (y - bh / 2) * height,
               bw * width, bh * height, name=text)


def login_boxes(selected=FIRST, *, expanded=False, width=1485, height=827,
                entries=(FIRST, SECOND), decorated=False):
    def b(text, x, y):
        if decorated and text not in (FIRST, SECOND):
            text = '【' + ' '.join(text) + '】'
        return box(text, x, y, width, height)
    result = [b('SUNBORN散爆', .52, .247), b(selected, .40, .385),
              b('上次登录1小时前', .40, .425), b('其他账号登录', .50, .709)]
    if expanded:
        for index, identity in enumerate(entries):
            y = .509 + .125 * index
            result += [b(identity, .45, y), b('上次登录2小时前', .42, y + .040),
                       b('X', .698, y + .02)]
    else:
        result += [b('登录', .50, .592)]
    return result


def profile_boxes(uid='10000101', *, width=1485, height=827):
    result = [box('个人信息', .707, .041, width, height),
              box('资源', .817, .041, width, height),
              box('设置', .928, .041, width, height),
              box('人形展示', .70, .21, width, height)]
    if uid is not None:
        result.append(box('UID:' + uid, .178, .349, width, height))
    return result


def settings_boxes():
    return [box('个人信息', .707, .041), box('资源', .817, .041),
            box('设置', .928, .041), box('退出账号', .595, .947),
            box('用户中心', .70, .947), box('客服中心', .803, .947)]


class TestSavedAccountRecognition(unittest.TestCase):
    def test_collapsed_modal_at_multiple_resolutions(self):
        for width, height in ((1485, 827), (1920, 1080), (3838, 2133), (1280, 720)):
            with self.subTest(width=width, height=height):
                panel = saved_account_panel(login_boxes(width=width, height=height), width, height)
                self.assertEqual(panel.selected.identity, FIRST)
                self.assertEqual(panel.login.name, '登录')
                self.assertFalse(panel.expanded)
                self.assertEqual(panel.entries, ())

    def test_fixed_labels_allow_spaces_decoration_and_time_changes(self):
        boxes = login_boxes(decorated=True)
        boxes[2].name = '上 次 登 录 超 过 一 天'
        panel = saved_account_panel(boxes, 1485, 827)
        self.assertEqual(panel.selected.identity, FIRST)
        self.assertIsNotNone(panel.login)

    def test_dropdown_excludes_summary_and_never_targets_delete(self):
        panel = saved_account_panel(login_boxes(expanded=True), 1485, 827)
        self.assertTrue(panel.expanded)
        self.assertEqual([row.identity for row in panel.entries], [FIRST, SECOND])
        self.assertIsNone(panel.login)
        for row in panel.entries:
            self.assertLess((row.target.x + row.target.width / 2) / 1485, .65)
            self.assertGreater((row.target.y + row.target.height / 2) / 827, .475)
            self.assertEqual(row.target.name, '已保存账号')

    def test_dropdown_suppresses_even_a_background_login_reading(self):
        panel = saved_account_panel(login_boxes(expanded=True) + [box('登录', .50, .592)], 1485, 827)
        self.assertTrue(panel.expanded)
        self.assertIsNone(panel.login)

    def test_age_alone_can_reveal_expanded_list_despite_missing_identity(self):
        boxes = login_boxes(expanded=True)
        boxes = [item for item in boxes if item.name not in (FIRST, SECOND)
                 or (item.y + item.height / 2) / 827 < .45]
        panel = saved_account_panel(boxes, 1485, 827)
        self.assertTrue(panel.expanded)
        self.assertIsNone(panel.login)
        self.assertEqual(panel.entries, ())

    def test_plain_login_and_banner_text_do_not_authorize_dialog(self):
        for boxes in ([box('登录', .5, .592)],
                      [box('每日登录奖励', .5, .592), box('账号', .4, .385)],
                      [box('SUNBORN散爆', .1, .2)] + login_boxes()[1:],
                      login_boxes()[1:]):
            with self.subTest(boxes=boxes):
                self.assertIsNone(saved_account_panel(boxes, 1485, 827))

    def test_partial_modal_blocks_without_clickable_identity(self):
        boxes = [item for item in login_boxes() if item.name != FIRST]
        panel = saved_account_panel(boxes, 1485, 827)
        self.assertIsNotNone(panel)
        self.assertIsNone(panel.selected)

    def test_manual_auth_with_logo_is_recognized_without_saved_account_footer(self):
        for prompt in ('输入密码', '短信验证码', '安全验证', '扫码登录'):
            with self.subTest(prompt=prompt):
                panel = saved_account_panel([box('SUNBORN散爆', .52, .247),
                                             box(prompt, .5, .40), box('登录', .5, .592)], 1485, 827)
                self.assertTrue(panel.manual_auth)
                self.assertIsNone(panel.login)

    def test_auth_words_elsewhere_are_not_manual_login(self):
        for prompt in ('输入密码', '验证码', '安全验证'):
            boxes = login_boxes() + [box(prompt, .90, .8)]
            self.assertFalse(saved_account_panel(boxes, 1485, 827).manual_auth)

    def test_multiple_login_controls_are_ambiguous(self):
        boxes = login_boxes() + [box('登录', .51, .62)]
        self.assertIsNone(saved_account_panel(boxes, 1485, 827).login)

    def test_identity_has_strict_format_and_does_not_parse_timestamps(self):
        for text in (FIRST, SECOND, '+8615500010101', '１５５＊＊＊＊０１０１'):
            self.assertIsNotNone(account_identity(text))
        for text in ('上次登录2小时前', '2小时', '2026.10.06', 'UID12345678', '日常奖励',
                     '点击开始', 'someone@example', '123', '****'):
            self.assertIsNone(account_identity(text))

    def test_identity_box_requires_its_own_age_row(self):
        boxes = [item for item in login_boxes() if '上次登录' not in item.name]
        self.assertIsNone(saved_account_panel(boxes, 1485, 827).selected)

    def test_settings_requires_tabs_footer_and_one_logout_in_own_region(self):
        self.assertIsNotNone(settings_logout(settings_boxes(), 1485, 827))
        for missing in ('设置', '个人信息', '退出账号'):
            boxes = [item for item in settings_boxes() if item.name != missing]
            self.assertIsNone(settings_logout(boxes, 1485, 827))
        self.assertIsNone(settings_logout([box('退出账号', .5, .6)], 1485, 827))
        self.assertIsNone(settings_logout(settings_boxes() + [box('退出账号', .60, .92)], 1485, 827))
        self.assertEqual(profile_settings_tab(profile_boxes(), 1485, 827).name, '设置')

    def test_logout_confirmation_only_accepts_account_exit_not_game_or_payment(self):
        for question in ('是否退出账号？', '确认退出当前账号？', '是否返回登录界面？', '确定退出登录？'):
            boxes = [box(question, .5, .4), box('确认', .65, .65), box('取消', .35, .65)]
            self.assertEqual(logout_confirmation(boxes, 1485, 827).name, '确认')
        for question in ('是否退出游戏？', '确认购买？', '是否消耗资源？', '系统提示'):
            self.assertIsNone(logout_confirmation([box(question, .5, .4),
                                                   box('确认', .65, .65)], 1485, 827))

    def test_profile_tab_strip_requires_all_tabs_and_no_foreground_modal(self):
        self.assertIsNotNone(profile_information_tab(settings_boxes(), 1485, 827))
        for boxes in ([box('个人信息', .707, .041), box('设置', .928, .041)],
                      settings_boxes() + [box('确认', .65, .65)],
                      settings_boxes() + [box('是否退出账号？', .50, .40)]):
            self.assertIsNone(profile_information_tab(boxes, 1485, 827))

    def test_uid_single_combined_label_or_adjacent_number(self):
        self.assertEqual(profile_uid(profile_boxes(), 1485, 827), '10000101')
        boxes = [box('UID:', .135, .349, bw=.04), box('10000101', .207, .349, bw=.09)]
        self.assertEqual(profile_uid(boxes, 1485, 827), '10000101')
        self.assertIsNone(profile_uid([box('10000101', .178, .349)], 1485, 827))

    def test_uid_misplaced_or_ambiguous_is_rejected(self):
        self.assertIsNone(profile_uid([box('UID:10000101', .6, .35)], 1485, 827))
        self.assertIsNone(profile_uid(profile_boxes() + [box('UID:10000102', .18, .40)], 1485, 827))

    def test_invalid_dimensions_rejected(self):
        for width, height in ((0, 827), (1485, 0), (-1, 827)):
            self.assertIsNone(saved_account_panel(login_boxes(), width, height))
            self.assertIsNone(settings_logout(settings_boxes(), width, height))
            self.assertIsNone(profile_uid(profile_boxes(), width, height))

    def test_repr_does_not_expose_saved_identity_or_uid(self):
        panel = saved_account_panel(login_boxes(expanded=True), 1485, 827)
        self.assertNotIn(FIRST, repr(panel))
        self.assertNotIn(SECOND, repr(panel))
        self.assertNotIn(FIRST, repr(panel.selected))


if __name__ == '__main__':
    unittest.main()
