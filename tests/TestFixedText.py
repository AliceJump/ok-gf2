"""Decorated fixed controls stay readable without weakening numeric parsers."""

import re
import unittest
from unittest.mock import patch

from ok import BaseTask, Box, find_boxes_by_name

from src.tasks.BaseGfTask import BaseGfTask
from src.tasks.FixedText import as_fixed_match, fixed_pattern, fixed_text_matches, normalize_text


class TestFixedText(unittest.TestCase):
    def test_fixed_labels_survive_decoration_and_ocr_spaces(self):
        for text, label in (
                ('：循 环 结 束_：', '循环结束'), ('【确认】', '确认'),
                ('逸 趣 事 件・每日', '逸趣事件'), ('立即一键领取！', '一键领取'),
                ('＞下 一 个（２／３）', '下一个'), ('立即开启', '开启'),
                ('活动・静默突触・开启中', '静默突触')):
            with self.subTest(text=text):
                self.assertTrue(fixed_text_matches(text, label))
                self.assertTrue(fixed_pattern(label).search(text))

    def test_fullwidth_and_whitespace_normalization(self):
        self.assertEqual(normalize_text(' Ｆ２　１２／３０\n'), 'F212/30')
        self.assertTrue(fixed_text_matches('赠送 Ａ Ｆ－１－５ 奖励', 'AF-1-5'))
        self.assertTrue(fixed_pattern('AF-1-5').search('赠送 Ａ Ｆ－１－５ 奖励'))

    def test_literal_regex_symbols_are_not_interpreted(self):
        self.assertTrue(fixed_text_matches('【活动（A+B）】', '活动(A+B)'))
        self.assertFalse(fixed_text_matches('活动AAAB', '活动(A+B)'))
        self.assertFalse(fixed_text_matches('任意文字', '.*'))

    def test_claim_status_is_not_claim_button(self):
        for text in ('已领取', '尚未领取', '已一键领取', '已领取全部',
                     '今日已领取', '今日已领', '全部已领取', '暂无可领取奖励',
                     '没有可领取奖励', '无可领取', '无法领取', '领取失败', '领取条件说明'):
            for label in ('领取', '一键领取', '键领取', '领取全部'):
                with self.subTest(text=text, label=label):
                    self.assertFalse(fixed_text_matches(text, label))
                    self.assertFalse(fixed_pattern(label).search(text))

    def test_closed_event_and_consumption_confirmation_are_not_generic_actions(self):
        for text, label in (('尚未开启', '开启'), ('已开启', '开启'), ('开启条件', '开启'),
                            ('确认购买礼包', '确认'), ('确定消耗晶条', '确定'),
                            ('是否退出作战？', '退出作战'), ('确认要离开？', '离开')):
            with self.subTest(text=text):
                self.assertFalse(fixed_text_matches(text, label))
                self.assertFalse(fixed_pattern(label).search(text))

    def test_explicit_status_and_prompt_labels_remain_searchable(self):
        self.assertTrue(fixed_text_matches('奖励・今日已领取！', '今日已领取'))
        self.assertTrue(fixed_text_matches('提示：是否退出作战？', '是否退出作战'))
        self.assertTrue(fixed_text_matches('请确认购买礼包', '确认购买'))

    def test_event_countdown_is_not_a_close_button(self):
        for text in ('21天14小时后关闭', '活动已关闭', '尚未关闭', '关闭时间：10.04',
                     '距离关闭还有三天', '活动即将关闭', '是否关闭公告？'):
            with self.subTest(text=text):
                self.assertFalse(fixed_text_matches(text, '关闭'))
                self.assertFalse(fixed_pattern('关闭').search(text))
        self.assertTrue(fixed_text_matches('＞关 闭 公 告', '关闭'))
        self.assertTrue(fixed_text_matches('公告：关闭', '关闭'))

    def test_skip_status_and_questions_are_not_skip_buttons(self):
        for text in ('已跳过', '不可跳过', '不能跳过', '无法跳过', '禁止跳过',
                     '不要跳过', '是否跳过本段动画', '确认跳过剧情'):
            for label in ('跳过', '跳过动画'):
                with self.subTest(text=text, label=label):
                    self.assertFalse(fixed_text_matches(text, label))
                    self.assertFalse(fixed_pattern(label).search(text))
        for text, label in (('▶|跳过', '跳过'), ('@跳 过 动 画', '跳过动画'), ('日跳过', '跳过')):
            with self.subTest(text=text, label=label):
                self.assertTrue(fixed_text_matches(text, label))

    def test_empty_labels_never_match(self):
        for labels in ((), ('',), (' \n',)):
            self.assertFalse(fixed_text_matches('确认', *labels))
            self.assertFalse(fixed_pattern(*labels).search('确认'))

    def test_alternative_status_label_can_match_when_action_is_denied(self):
        self.assertTrue(fixed_text_matches('【已领取】', '领取', '已领取'))
        self.assertFalse(fixed_text_matches('领取说明', '领取', '开启'))

    def test_sdk_string_adapter_preserves_data_patterns_and_source_list(self):
        numbers = re.compile(r'^\d+/\d+$')
        source = ['确认', numbers]
        converted = as_fixed_match(source)
        self.assertEqual(source, ['确认', numbers])
        self.assertIs(converted[1], numbers)
        self.assertIs(as_fixed_match(numbers), numbers)
        self.assertIsNone(as_fixed_match(None))
        self.assertTrue(converted[0].search('【确认】'))

    def test_hotkey_identifiers_remain_exact(self):
        for label, good, bad in (('F1', 'Ｆ１', 'F12'), ('Esc', 'Esc', 'Escape'), ('F', 'Ｆ', 'AF')):
            with self.subTest(label=label):
                pattern = as_fixed_match(label)
                self.assertTrue(pattern.search(good))
                self.assertFalse(pattern.search(bad))

    def test_sdk_box_filter_uses_fixed_pattern_without_rewriting_box(self):
        boxes = [Box(10, 10, 80, 20, name='：确 认！'),
                 Box(110, 10, 80, 20, name='确认购买')]
        selected = find_boxes_by_name(boxes, fixed_pattern('确认'))
        self.assertEqual(selected, [boxes[0]])
        self.assertIs(selected[0], boxes[0])
        self.assertEqual(selected[0].name, '：确 认！')

    def test_base_task_string_match_keeps_boundary_and_number_parser(self):
        task = object.__new__(BaseGfTask)
        boxes = [Box(10, 10, 80, 20, name='【确认】'),
                 Box(150, 10, 80, 20, name='确认'),
                 Box(10, 40, 80, 20, name='3/3'),
                 Box(10, 70, 80, 20, name='剩余3/3')]
        self.assertEqual(task.find_boxes(boxes, '确认', Box(0, 0, 100, 100)), [boxes[0]])
        self.assertEqual(task.find_boxes(boxes, re.compile(r'^\d+/\d+$')), [boxes[2]])

    def test_base_ocr_adapts_plain_match_and_forwards_frame_options(self):
        task = object.__new__(BaseGfTask)
        frame = object()
        with patch.object(BaseTask, 'ocr', return_value=[]) as ocr:
            task.ocr(.1, .2, .8, .9, '确认', frame=frame, target_height=720, log=True)
        args, kwargs = ocr.call_args
        self.assertEqual(args, (.1, .2, .8, .9))
        self.assertTrue(kwargs['match'].search('【确认】'))
        self.assertIs(kwargs['frame'], frame)
        self.assertEqual(kwargs['target_height'], 720)
        self.assertTrue(kwargs['log'])

    def test_base_ocr_keeps_compiled_number_pattern_unchanged(self):
        task = object.__new__(BaseGfTask)
        numbers = re.compile(r'^\d+$')
        with patch.object(BaseTask, 'ocr', return_value=[]) as ocr:
            task.ocr(match=numbers)
        self.assertIs(ocr.call_args.kwargs['match'], numbers)

    def test_home_recovery_clicks_decorated_confirmation_after_escape_attempts(self):
        from TestHomeRecovery import TestHomeRecovery
        fixture = TestHomeRecovery()
        fixture.setUp()
        button = Box(1100, 700, 100, 40, name='【确 认】')
        fixture.text_boxes = fixture.home_labels() + [button]
        for _ in range(6):
            self.assertFalse(fixture.task.is_main())
        self.assertEqual(fixture.task.back.call_count, 4)
        self.assertIs(fixture.task.click.call_args.args[0], button)
        fixture.text_boxes = [Box(1600, 200, 200, 40, name='＞整 备 室'),
                              Box(1600, 300, 200, 40, name='公共区：')]
        self.assertTrue(fixture.task.is_main())

    def test_home_question_prose_is_not_an_action(self):
        from TestHomeRecovery import TestHomeRecovery
        fixture = TestHomeRecovery()
        fixture.setUp()
        prompt = Box(900, 500, 300, 40, name='是否退出作战？')
        button = Box(1100, 700, 120, 40, name='＞退 出 作 战')
        self.assertEqual(fixture.task._home_return_controls([prompt, button]), [button])


if __name__ == '__main__':
    unittest.main()
