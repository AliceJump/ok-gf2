"""Pass choices through a real task and recorded selection marks, without game I/O."""

from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from ok import Box
from ok.task.exceptions import FinishedException, TaskDisabledException

from src.tasks.daily.PassRewardTask import PassRewardTask
from TestPassRewards import active_banner_voyage, level_controls_frame, level_frame, level_page, popup


WIDTH, HEIGHT = 1918, 1053
FIXTURES = Path(__file__).parent / 'fixtures/pass_rewards'
SUPPLY = '拂晓之光补给包'
STANDARD = '标准武器自选礼箱'
GUARDIAN = '远行守护自选礼箱'


def label(name, x=.5, y=.5, width=WIDTH, height=HEIGHT):
    return Box(round((x - .025) * width), round((y - .012) * height),
               round(.05 * width), round(.024 * height), name=name)


@lru_cache(maxsize=2)
def card_crop(selected):
    path = FIXTURES / ('choice_selected_card.png' if selected else 'choice_unselected_card.png')
    crop = cv2.imread(str(path))
    if crop is None:
        raise AssertionError('Recorded choice card missing: ' + str(path))
    return crop


def cards_frame(options, selected=None, width=WIDTH, height=HEIGHT):
    """Reuse the real marker pixels; option names for weapon cases are synthetic OCR."""
    meta = json.loads((FIXTURES / 'choice_cards.json').read_text(encoding='utf-8'))
    left, top, w, h = meta['rect']
    frame = np.zeros((height, width, 3), np.uint8)
    boxes = []
    for index, name in enumerate(options):
        column, row = index % 3, index // 3
        x = round((left / meta['width'] + column * .194) * width)
        y = round((top / meta['height'] + row * .101) * height)
        crop = cv2.resize(card_crop(name == selected),
                          (round(w / meta['width'] * width), round(h / meta['height'] * height)),
                          interpolation=cv2.INTER_AREA)
        frame[y:y + crop.shape[0], x:x + crop.shape[1]] = crop
        boxes.append(label(name, .292 + column * .194, .378 + row * .101, width, height))
    return frame, boxes


def choice(title=SUPPLY, options=('坍塌晶条', '数据链路'), *, page=None, views=None, selected=None):
    return dict(title=title, views=views or [list(options)], page=page, selected=selected)


class ChoiceFlow:
    """Input acceptance changes UI state on the next capture; capture alone never advances."""

    def __init__(self, choices, *, start='choice', config=None, accept_after=None, split_next=False,
                 split_open=False, crop_recover=False):
        self.choices = choices
        self.stage = start
        self.page_index = 0
        self.viewport = 0
        self.selected = choices[0].get('selected') if choices else None
        self.now = 0
        self.frame_number = 0
        self.pending = None
        self.events = []
        self.attempts = Counter()
        self.accept_after = accept_after or {}
        self.overlay = []
        self.omit = set()
        self.duplicate_button = False
        self.split_next = split_next
        self.split_open = split_open
        self.crop_recover = crop_recover
        self.reward_item_names = []
        executor = SimpleNamespace(scene=None, debug=False,
                                   method=SimpleNamespace(width=WIDTH, height=HEIGHT), frame=None,
                                   device_manager=SimpleNamespace(supported_ratio=None))
        self.task = PassRewardTask(executor, None)
        self.task.config = dict(self.task.default_config)
        self.task.config.update(config or {})
        self.task.next_frame = Mock(side_effect=self.capture)
        self.task.ocr = Mock(side_effect=self.read)
        self.task.click = Mock(side_effect=self.click)
        self.task.scroll_relative = Mock(side_effect=self.scroll)
        self.task.sleep = Mock(side_effect=self.elapse)
        self.task.back = Mock(side_effect=lambda **kw: self.elapse(kw.get('after_sleep', 0)))
        self.task.ensure_main = Mock(side_effect=self.finish_home)
        for name in ('info_set', 'log_error', 'log_info', 'screenshot'):
            setattr(self.task, name, Mock())
        self.render()

    def elapse(self, seconds):
        self.now += seconds

    def render(self):
        if self.stage == 'choice':
            page = self.choices[self.page_index]
            options = page['views'][self.viewport]
            frame, boxes = cards_frame(options, self.selected)
            self.button = '开启' if self.page_index == len(self.choices) - 1 else '下一个'
            action_control = label(self.button, .616, .737)
            boxes += [label(page['title'], .5, .268),
                      label('请在以上奖励中选择1项', .5, .670),
                      label('取消', .405, .737), action_control]
            if page['page'] is not None:
                boxes.append(label(page['page'], .5, .216))
            if self.duplicate_button:
                boxes.append(label(self.button, .65, .75))
            if self.split_next and self.button == '下一个':
                boxes.remove(action_control)
                boxes += [Box(1143, 759, 44, 31, name='下一'), Box(1181, 761, 36, 23, name='个')]
            if self.split_open and self.button == '开启':
                boxes.remove(action_control)
                boxes += [Box(1149, 759, 30, 31, name='开'), Box(1180, 761, 30, 27, name='启')]
            self.screen_boxes = list(boxes) + self.overlay
            boxes = [box for box in boxes if box.name not in self.omit]
            boxes += self.overlay
        elif self.stage == 'level':
            boxes, frame = level_page('level_ready'), level_frame()
        elif self.stage == 'preview':
            boxes, frame = level_page('level_confirm'), level_frame()
        elif self.stage == 'reward':
            boxes = popup() + [label(name, .5, .45) for name in self.reward_item_names]
            frame = np.zeros((HEIGHT, WIDTH, 3), np.uint8)
        else:
            boxes, frame = level_page('level_empty'), level_controls_frame('empty')
        self.boxes = boxes
        self.task.executor.frame = frame

    def capture(self):
        self.frame_number += 1
        self.elapse(.05)
        if self.pending is not None:
            action, value = self.pending
            self.pending = None
            if action == 'stage':
                self.stage = value
            elif action == 'select':
                self.selected = None if self.selected == value else value
            elif action == 'next':
                self.page_index += 1
                self.viewport = 0
                self.selected = self.choices[self.page_index].get('selected')
            elif action == 'scroll':
                self.viewport = min(self.viewport + 1, len(self.choices[self.page_index]['views']) - 1)
        self.render()
        self.events.append(('frame', self.page_index, self.stage, self.frame_number))

    def read(self, *, frame=None):
        if frame is not None:
            if not self.crop_recover or self.stage != 'choice':
                return []
            left, top = round(.20 * WIDTH), round(.17 * HEIGHT)
            return [Box((box.x - left) * 2, (box.y - top) * 2,
                        box.width * 2, box.height * 2, name=box.name)
                    for box in self.screen_boxes]
        return self.boxes

    def schedule(self, action, value=None):
        if self.pending is not None:
            raise AssertionError('A new frame must be read before another UI action')
        self.pending = (action, value)

    def click(self, target, *args, **kwargs):
        self.elapse(kwargs.get('after_sleep', 0))
        if not isinstance(target, Box):
            self.events.append(('point', self.page_index, target, args))
            return
        split_action = (self.stage == 'choice' and (self.split_next or self.split_open)
                        and target.name == self.button
                        and 1143 <= target.x + target.width / 2 <= 1217
                        and 759 <= target.y + target.height / 2 <= 790
                        and ({'下一', '个'} if target.name == '下一个' else {'开', '启'})
                        <= {box.name for box in self.boxes})
        crop_target = (self.stage == 'choice' and self.crop_recover and any(
            target.name == box.name and abs(target.x - box.x) < 1 and abs(target.y - box.y) < 1
            for box in self.screen_boxes))
        if not split_action and not crop_target and not any(target is box for box in self.boxes):
            raise AssertionError('A stale OCR target was clicked')
        name = target.name
        self.events.append(('click', self.page_index, name, self.frame_number))
        key = (self.page_index, name)
        self.attempts[key] += 1
        threshold = self.accept_after.get(key, 1)
        if threshold is None or self.attempts[key] < threshold:
            return
        if self.stage == 'level' and name == '一键领取':
            self.schedule('stage', 'preview')
        elif self.stage == 'preview' and name == '确认':
            self.schedule('stage', 'choice')
        elif self.stage == 'choice':
            visible = self.choices[self.page_index]['views'][self.viewport]
            if name in visible:
                self.schedule('select', name)
            elif name == self.button and self.selected in visible:
                self.schedule('stage', 'reward') if name == '开启' else self.schedule('next')
        elif self.stage == 'reward' and name == '点击空白处关闭':
            self.schedule('stage', 'empty')

    def scroll(self, x, y, count, **kwargs):
        self.events.append(('scroll', self.page_index, (x, y, count), self.frame_number))
        if self.stage != 'choice':
            raise AssertionError('Scroll must remain inside an observed choice page')
        self.schedule('scroll')

    def finish_home(self, **kwargs):
        if self.stage != 'empty':
            raise AssertionError('Returning home before observed reward closure')
        self.events.append(('home', self.frame_number))
        return True

    def run(self):
        with patch('src.tasks.PassRewardMixin.time.monotonic', side_effect=lambda: self.now):
            return self.task.collect_pass_level_rewards()

    @property
    def clicked(self):
        return [event[2] for event in self.events if event[0] == 'click']


class TestPassChoiceSelectionRecognition(unittest.TestCase):
    def test_open_status_is_not_a_choice_action_even_in_button_region(self):
        task = ChoiceFlow([choice()]).task
        for text in ('活动开启中', '即将开启', '限时开启', '已开启', '未开启', '开启时间'):
            with self.subTest(text=text):
                self.assertEqual(task._pass_choice_actions([label(text, .616, .737)]), [])
        for text in ('【开启】_', '点击开启', '下一个'):
            with self.subTest(text=text):
                self.assertEqual([item.name for item in task._pass_choice_actions([label(text, .616, .737)])],
                                 [text])

    def test_recorded_single_supply_has_only_open_and_no_page_counter(self):
        record = json.loads((FIXTURES / 'choice_single_open_20260927.ocr.json').read_text(encoding='utf-8'))
        boxes = [Box(row['x'], row['y'], row['width'], row['height'], name=row['name'])
                 for row in record['records']]
        flow = ChoiceFlow([choice()])
        flow.task.executor.method.width, flow.task.executor.method.height = record['width'], record['height']
        # Recorded full-frame OCR plus the real selected-card pixels at their
        # original position. This checks layout; it is not a fresh game run.
        frame, _ = cards_frame(['坍塌晶条'], '坍塌晶条', record['width'], record['height'])
        flow.task.executor.frame = frame
        flow.task.click = Mock()
        state = {}
        self.assertEqual([box.name for box in flow.task._pass_choice_actions(boxes)], ['开启'])
        self.assertEqual(flow.task._pass_find(boxes, r'\d+/\d+'), [])
        for _ in range(2):
            self.assertEqual(flow.task._pass_choice_step(boxes, state, float('inf')), 'handled')
        self.assertEqual(flow.task.click.call_args.args[0].name, '开启')
        self.assertEqual(state['page'], (SUPPLY, '', '开启'))

    def test_actual_one_of_five_failure_selects_resource_after_split_next_is_recognized(self):
        record = json.loads((FIXTURES / 'choice_split_next_20261001.ocr.json').read_text(encoding='utf-8'))
        frame = cv2.imread(str(FIXTURES / 'choice_split_next_20261001.png'))
        self.assertEqual(frame.shape[:2], (record['height'], record['width']))
        boxes = [Box(row['x'], row['y'], row['width'], row['height'], name=row['name'])
                 for row in record['records']]
        flow = ChoiceFlow([choice()])
        flow.task.executor.frame = frame
        flow.task.click = Mock()
        actions = flow.task._pass_choice_actions(boxes)
        self.assertEqual(len(actions), 1)
        self.assertEqual((actions[0].name, actions[0].x, actions[0].y,
                          actions[0].width, actions[0].height), ('下一个', 1143, 759, 74, 31))
        state = {}
        self.assertEqual(flow.task._pass_choice_step(boxes, state, float('inf')), 'handled')
        flow.task.click.assert_not_called()
        self.assertEqual(flow.task._pass_choice_step(boxes, state, float('inf')), 'handled')
        flow.task.click.assert_called_once()
        self.assertEqual(flow.task.click.call_args.args[0].name, '坍塌晶条')
        self.assertEqual(state['page'], (SUPPLY, '1/5', '下一个'))
        self.assertEqual(state['pages'], 1)
        self.assertEqual(state['action_attempts'], 0)

    def test_split_action_requires_both_adjacent_parts_in_same_button_region(self):
        flow = ChoiceFlow([choice()])
        for boxes in ([Box(1143, 759, 44, 31, name='下一')],
                      [Box(1181, 761, 36, 23, name='个')],
                      [Box(1143, 759, 44, 31, name='下一'), Box(1240, 761, 36, 23, name='个')],
                      [Box(1143, 759, 44, 31, name='下一'), Box(1181, 809, 36, 23, name='个')],
                      [Box(1181, 761, 36, 23, name='下一'), Box(1143, 759, 44, 31, name='个')],
                      [Box(700, 759, 44, 31, name='下一'), Box(738, 761, 36, 23, name='个')]):
            with self.subTest(boxes=[(box.name, box.x, box.y) for box in boxes]):
                self.assertEqual(flow.task._pass_choice_actions(boxes), [])

    def test_split_open_requires_both_adjacent_characters_in_the_button(self):
        task = ChoiceFlow([choice()]).task
        for boxes in ([Box(1149, 759, 30, 31, name='开')],
                      [Box(1180, 761, 30, 27, name='启')],
                      [Box(1149, 759, 30, 31, name='开'), Box(1230, 761, 30, 27, name='启')],
                      [Box(1149, 759, 30, 31, name='开'), Box(1180, 809, 30, 27, name='启')]):
            with self.subTest(boxes=[box.name for box in boxes]):
                self.assertEqual(task._pass_choice_actions(boxes), [])

    def test_recorded_selected_and_unselected_cards_at_supported_sizes_and_columns(self):
        for size in ((1280, 720), (1918, 1053), (2560, 1440), (3838, 2133)):
            for column in range(3):
                for selected in (None, '坍塌晶条'):
                    with self.subTest(size=size, column=column, selected=selected):
                        options = ['其他' + str(i) for i in range(3)]
                        options[column] = '坍塌晶条'
                        frame, boxes = cards_frame(options, selected, *size)
                        self.assertEqual(PassRewardTask._pass_choice_selected(frame, boxes[column]),
                                         selected is not None)

    def test_another_cards_check_cannot_authorize_the_unselected_target(self):
        frame, boxes = cards_frame(['坍塌晶条', '数据链路'], selected='数据链路')
        self.assertFalse(PassRewardTask._pass_choice_selected(frame, boxes[0]))
        self.assertTrue(PassRewardTask._pass_choice_selected(frame, boxes[1]))


class TestPassChoiceRewards(unittest.TestCase):
    @staticmethod
    def alternate_page_counter_ocr(flow, *, missing_first):
        """Keep the real page still while its OCR counter disappears every two reads."""
        def read(*, frame=None):
            if frame is not None:
                return flow.read(frame=frame)
            boxes = flow.read()
            visible = ((flow.task.ocr.call_count - 1) // 2) % 2 == int(missing_first)
            return boxes if visible else [box for box in boxes
                                          if box.name != flow.choices[flow.page_index]['page']]

        flow.task.ocr.side_effect = read

    def test_claim_preview_three_choice_boxes_rewards_and_empty_page_complete_in_order(self):
        flow = ChoiceFlow([choice(page='1/3'),
                           choice(STANDARD, ['野兔', '退热'], page='2/3'),
                           choice(GUARDIAN, ['绝密手稿', '游星'], page='3/3')], start='level')
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['一键领取', '确认', '坍塌晶条', '下一个',
                                        '野兔', '下一个', '绝密手稿', '开启', '点击空白处关闭'])
        flow.task.ensure_main.assert_called_once()
        flow.task.back.assert_not_called()
        self.assertEqual(flow.stage, 'empty')

    def test_recorded_background_activity_banner_survives_entire_claim_preview_choice_chain(self):
        banner = [item for item in active_banner_voyage() if '开启中' in item.name]
        self.assertEqual(len(banner), 1)
        for text in (banner[0].name, '【未来任意活动】即将开启'):
            with self.subTest(text=text):
                flow = ChoiceFlow([choice(page='1/3'),
                                   choice(STANDARD, ['野兔', '退热'], page='2/3'),
                                   choice(GUARDIAN, ['绝密手稿', '游星'], page='3/3')], start='level')
                background = label(text, .895, .258)
                flow.task.ocr.side_effect = lambda frame=None: (
                    flow.read(frame=frame) + ([background] if frame is None else []))
                self.assertTrue(flow.run())
                self.assertEqual(flow.clicked, ['一键领取', '确认', '坍塌晶条', '下一个',
                                                '野兔', '下一个', '绝密手稿', '开启', '点击空白处关闭'])
                flow.task.ensure_main.assert_called_once()
                flow.task.log_error.assert_not_called()

    def test_background_status_does_not_hide_second_action_confirmation_or_payment(self):
        for text in ('【开启】_', '下一个', '确认', '确定', '支付60元', '购买', '是否开启礼箱？',
                     '活动开启中·确认', '活动开启中·购买'):
            with self.subTest(text=text):
                flow = ChoiceFlow([choice()])
                flow.overlay = [label('【未来活动】开启中', .895, .258), label(text, .60, .59)]
                self.assertFalse(flow.run())
                self.assertEqual(flow.clicked, [])
                flow.task.ensure_main.assert_not_called()

    def test_foreground_payment_blocks_before_preview_or_choice_actions(self):
        for stage, expected in (('preview', ['一键领取']),
                                ('choice', ['一键领取', '确认'])):
            with self.subTest(stage=stage):
                flow = ChoiceFlow([choice()], start='level')
                payment = label('支付60元', .22, .82)
                flow.task.ocr.side_effect = lambda frame=None: (flow.read(frame=frame) +
                    ([payment] if frame is None and flow.stage == stage else []))
                self.assertFalse(flow.run())
                self.assertEqual(flow.clicked, expected)
                flow.task.ensure_main.assert_not_called()

    def test_extra_open_question_does_not_submit_known_free_preview(self):
        for text in ('是否开启礼箱？', '要不要开启礼箱？', '确定要开启礼箱？', '确认要开启礼箱？'):
            with self.subTest(text=text):
                flow = ChoiceFlow([choice()], start='level')
                question = label(text, .50, .55)
                flow.task.ocr.side_effect = lambda frame=None: (flow.read(frame=frame) +
                    ([question] if frame is None and flow.stage == 'preview' else []))
                self.assertFalse(flow.run())
                self.assertEqual(flow.clicked, ['一键领取'])
                flow.task.ensure_main.assert_not_called()

    def test_activity_status_cannot_replace_missing_open_button(self):
        flow = ChoiceFlow([choice()])
        flow.omit.add('开启')
        flow.overlay = [label('活动开启中', .616, .737)]
        self.assertFalse(flow.run())
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()

    def test_direct_single_box_without_page_counter_is_processed(self):
        flow = ChoiceFlow([choice()])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['坍塌晶条', '开启', '点击空白处关闭'])

    def test_single_box_split_open_retries_after_a_dropped_click(self):
        flow = ChoiceFlow([choice()], split_open=True, accept_after={(0, '开启'): 2})
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['坍塌晶条', '开启', '开启', '点击空白处关闭'])

    def test_single_box_crop_recovers_missing_full_frame_labels_without_next(self):
        for missing in (SUPPLY, '请在以上奖励中选择1项', '取消', '开启', '坍塌晶条'):
            with self.subTest(missing=missing):
                flow = ChoiceFlow([choice()], crop_recover=True)
                flow.omit.add(missing)
                self.assertIs(flow.run(), True)
                self.assertEqual(flow.clicked, ['坍塌晶条', '开启', '点击空白处关闭'])
                self.assertTrue(any(call.kwargs.get('frame') is not None
                                    for call in flow.task.ocr.call_args_list))

    def test_complete_single_box_does_not_run_an_extra_crop_ocr(self):
        flow = ChoiceFlow([choice()])
        self.assertIs(flow.run(), True)
        self.assertTrue(all(not call.kwargs for call in flow.task.ocr.call_args_list))

    def test_task_entry_uses_crop_to_resume_single_box_before_home(self):
        flow = ChoiceFlow([choice()], crop_recover=True)
        flow.omit.add('请在以上奖励中选择1项')
        flow.task.collect_pass_rewards = Mock(return_value=True)
        with patch('src.tasks.PassRewardMixin.time.monotonic', side_effect=lambda: flow.now):
            self.assertIs(flow.task.execute_module(), True)
        self.assertEqual(flow.clicked, ['坍塌晶条', '开启', '点击空白处关闭'])
        flow.task.collect_pass_rewards.assert_called_once()

    def test_crop_does_not_erase_payment_or_duplicate_controls_from_full_ocr(self):
        for unsafe in ('支付60元', '确认', 'duplicate'):
            with self.subTest(unsafe=unsafe):
                flow = ChoiceFlow([choice()], crop_recover=True)
                flow.omit.add('请在以上奖励中选择1项')
                if unsafe == 'duplicate':
                    flow.duplicate_button = True
                else:
                    flow.overlay = [label(unsafe, .5, .59)]
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.clicked, [])

    def test_crop_only_payment_or_confirmation_blocks_choice(self):
        for warning in ('支付60元', '确认', '维护通知'):
            with self.subTest(warning=warning):
                flow = ChoiceFlow([choice()])
                boxes = [box for box in flow.read() if box.name != '请在以上奖励中选择1项']
                local = [label('请在以上奖励中选择1项', .5, .67), label(warning, .5, .59)]
                with patch('src.tasks.PassChoiceRewardMixin.enlarged_region', return_value=local):
                    self.assertEqual(flow.task._pass_choice_step(boxes, {}, float('inf')), 'failed')
                self.assertEqual(flow.clicked, [])

    def test_second_action_discovered_only_by_crop_blocks_selection(self):
        flow = ChoiceFlow([choice()])
        boxes = [box for box in flow.read() if box.name != '请在以上奖励中选择1项']
        local = flow.read() + [label('开启', .69, .737)]
        with patch('src.tasks.PassChoiceRewardMixin.enlarged_region', return_value=local):
            self.assertEqual(flow.task._pass_choice_step(boxes, {}, float('inf')), 'failed')
        self.assertEqual(flow.clicked, [])

    def test_crop_second_title_cancel_or_target_remains_ambiguous(self):
        for duplicate in (label(STANDARD, .5, .23), label('取消', .33, .737),
                          label('坍塌晶条', .486, .378)):
            with self.subTest(duplicate=duplicate.name):
                flow = ChoiceFlow([choice()])
                boxes = [box for box in flow.read() if box.name != '请在以上奖励中选择1项']
                local = flow.read() + [duplicate]
                with patch('src.tasks.PassChoiceRewardMixin.enlarged_region', return_value=local):
                    state = {}
                    outcomes = [flow.task._pass_choice_step(boxes, state, float('inf')) for _ in range(2)]
                    self.assertEqual(outcomes[-1], 'failed')
                self.assertEqual(flow.clicked, [])

    def test_same_controls_from_full_and_crop_are_counted_once_despite_box_jitter(self):
        flow = ChoiceFlow([choice()])
        boxes = [box for box in flow.read() if box.name != '请在以上奖励中选择1项']
        local = [Box(box.x + 2, box.y + 1, box.width - 3, box.height - 2, name=box.name)
                 for box in flow.read()]
        with patch('src.tasks.PassChoiceRewardMixin.enlarged_region', return_value=local):
            merged = flow.task._pass_choice_observation(boxes)
            self.assertEqual(len(flow.task._pass_choice_actions(merged)), 1)
            self.assertEqual(len(flow.task._pass_find(merged, SUPPLY)), 1)
            self.assertEqual(len(flow.task._pass_find(merged, '取消')), 1)
            self.assertEqual(len(flow.task._pass_find(merged, '坍塌晶条')), 1)
            state = {}
            for _ in range(2):
                self.assertEqual(flow.task._pass_choice_step(boxes, state, float('inf')), 'handled')
        self.assertEqual(flow.clicked, ['坍塌晶条'])

    def test_same_split_open_and_crop_full_open_are_one_control(self):
        flow = ChoiceFlow([choice()], split_open=True)
        boxes = [box for box in flow.read() if box.name != '请在以上奖励中选择1项']
        local = [box for box in flow.read() if box.name not in ('开', '启')]
        local.append(Box(1149, 759, 61, 31, name='开启'))
        with patch('src.tasks.PassChoiceRewardMixin.enlarged_region', return_value=local):
            merged = flow.task._pass_choice_observation(boxes)
        self.assertEqual(len(flow.task._pass_choice_actions(merged)), 1)

    def test_direct_already_selected_single_box_opens_without_toggling_selection(self):
        flow = ChoiceFlow([choice(selected='坍塌晶条')])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['开启', '点击空白处关闭'])

    def test_both_weapon_preferences_are_configurable(self):
        flow = ChoiceFlow([choice(STANDARD, ['野兔', '自定标准武器'], page='1/2'),
                           choice(GUARDIAN, ['绝密手稿', '自定守护武器'], page='2/2')],
                          config={'标准武器自选': '自定标准武器', '远行守护自选': '自定守护武器'})
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['自定标准武器', '下一个', '自定守护武器', '开启', '点击空白处关闭'])

    def test_same_title_with_changed_page_or_shrinking_total_selects_each_box(self):
        flow = ChoiceFlow([choice(STANDARD, ['野兔'], page='1/3'),
                           choice(STANDARD, ['野兔'], page='1/2'),
                           choice(STANDARD, ['野兔'])])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked.count('野兔'), 3)
        self.assertEqual(flow.clicked.count('下一个'), 2)
        self.assertEqual(flow.clicked.count('开启'), 1)

    def test_more_than_thirty_choice_pages_stops_without_opening_the_remaining_box(self):
        flow = ChoiceFlow([choice(page=str(index) + '/31') for index in range(1, 32)])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicked.count('坍塌晶条'), 30)
        self.assertEqual(flow.clicked.count('下一个'), 30)
        self.assertNotIn('开启', flow.clicked)
        self.assertNotIn('点击空白处关闭', flow.clicked)
        flow.task.ensure_main.assert_not_called()

    def test_ignored_first_selection_next_or_open_retries_only_the_current_action(self):
        for ignored in ((0, '坍塌晶条'), (0, '下一个'), (1, '开启')):
            with self.subTest(ignored=ignored):
                flow = ChoiceFlow([choice(page='1/2'), choice(STANDARD, ['野兔'], page='2/2')],
                                  accept_after={ignored: 2})
                self.assertIs(flow.run(), True)
                for key in ((0, '坍塌晶条'), (0, '下一个'), (1, '野兔'), (1, '开启')):
                    self.assertEqual(flow.attempts[key], 2 if key == ignored else 1)
                self.assertEqual(flow.clicked.count('点击空白处关闭'), 1)

    def test_split_next_retries_current_page_then_uses_configured_weapon_and_open(self):
        flow = ChoiceFlow([choice(page='1/2'), choice(STANDARD, ['野兔', '退热'], page='2/2')],
                          config={'标准武器自选': '退热'}, split_next=True,
                          accept_after={(0, '下一个'): 2})
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['坍塌晶条', '下一个', '下一个', '退热', '开启', '点击空白处关闭'])
        self.assertEqual(flow.stage, 'empty')

    def test_split_and_unsplit_next_ocr_cannot_reset_current_page_attempt_budget(self):
        flow = ChoiceFlow([choice(page='1/2'), choice(STANDARD, ['野兔'], page='2/2')],
                          split_next=True, accept_after={(0, '下一个'): None})
        def capture():
            flow.split_next = flow.frame_number % 2 == 0
            flow.capture()
        flow.task.next_frame.side_effect = capture
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicked, ['坍塌晶条'] + ['下一个'] * 4)
        self.assertEqual(flow.page_index, 0)
        flow.task.ensure_main.assert_not_called()

    def test_duplicate_split_next_with_another_control_never_authorizes_selection(self):
        flow = ChoiceFlow([choice(page='1/2'), choice(page='2/2')], split_next=True)
        flow.duplicate_button = True
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicked, [])

    def test_stuck_selection_next_or_open_stops_at_four_attempts(self):
        for stuck in ((0, '坍塌晶条'), (0, '下一个'), (1, '开启')):
            with self.subTest(stuck=stuck):
                flow = ChoiceFlow([choice(page='1/2'), choice(STANDARD, ['野兔'], page='2/2')],
                                  accept_after={stuck: None})
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.attempts[stuck], 4)
                self.assertNotIn('点击空白处关闭', flow.clicked)
                flow.task.ensure_main.assert_not_called()
                flow.task.back.assert_not_called()

    def test_missing_and_reappearing_page_counter_preserves_four_attempt_limit(self):
        for missing_first in (False, True):
            for stuck in ((0, '坍塌晶条'), (0, '下一个'), (1, '开启')):
                with self.subTest(missing_first=missing_first, stuck=stuck):
                    flow = ChoiceFlow([choice(page='1/2'), choice(STANDARD, ['野兔'], page='2/2')],
                                      accept_after={stuck: None})
                    self.alternate_page_counter_ocr(flow, missing_first=missing_first)
                    self.assertIs(flow.run(), False)
                    self.assertEqual(flow.attempts[stuck], 4)
                    self.assertNotIn('点击空白处关闭', flow.clicked)
                    flow.task.ensure_main.assert_not_called()

    def test_scroll_finds_configured_weapon_without_selecting_a_visible_alternative(self):
        flow = ChoiceFlow([choice(STANDARD, views=[['退热', '旧型号'], ['野兔', '旧型号']])])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['野兔', '开启', '点击空白处关闭'])
        flow.task.scroll_relative.assert_called_once_with(.70, .50, -3)

    def test_missing_preference_stops_after_six_scrolls_without_defaulting_to_another_item(self):
        flow = ChoiceFlow([choice(STANDARD, ['退热', '其他武器'])])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.task.scroll_relative.call_count, 6)
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()

    def test_missing_and_reappearing_page_counter_preserves_six_scroll_limit(self):
        for missing_first in (False, True):
            with self.subTest(missing_first=missing_first):
                flow = ChoiceFlow([choice(STANDARD, ['退热', '其他武器'], page='1/1')])
                self.alternate_page_counter_ocr(flow, missing_first=missing_first)
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.task.scroll_relative.call_count, 6)
                self.assertEqual(flow.clicked, [])
                flow.task.ensure_main.assert_not_called()

    def test_duplicate_option_or_action_never_authorizes_selection_or_open(self):
        for duplicate_action in (False, True):
            with self.subTest(duplicate_action=duplicate_action):
                flow = ChoiceFlow([choice(options=['坍塌晶条'] if duplicate_action
                                         else ['坍塌晶条', '坍塌晶条'])])
                flow.duplicate_button = duplicate_action
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.clicked, [])

    def test_incomplete_or_unknown_choice_dialog_never_selects_or_opens(self):
        for missing in ('请在以上奖励中选择1项', '取消', '开启'):
            with self.subTest(missing=missing):
                flow = ChoiceFlow([choice()])
                flow.omit.add(missing)
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.clicked, [])
        flow = ChoiceFlow([choice('未知自选礼箱')])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicked, [])

    def test_payment_or_notice_over_choice_never_clicks_its_background_controls(self):
        for text in ('支付60元', '售价￥68', '购买', '充值', '价格68元', '系统公告', '版本更新内容'):
            with self.subTest(text=text):
                flow = ChoiceFlow([choice()])
                flow.overlay = [label(text, .5, .59)]
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.clicked, [])
                flow.task.ensure_main.assert_not_called()

    def test_pass_price_advertisement_outside_choice_does_not_block_free_reward(self):
        flow = ChoiceFlow([choice()])
        flow.overlay = [label('￥68', .13, .87)]
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['坍塌晶条', '开启', '点击空白处关闭'])

    def test_notice_or_exit_text_outside_choice_still_blocks_its_controls(self):
        for text in ('系统公告', '维护通知', '更新说明', '退出游戏', '返回登录'):
            with self.subTest(text=text):
                flow = ChoiceFlow([choice()])
                flow.overlay = [label(text, .13, .87)]
                flow.capture()
                self.assertEqual(flow.task._pass_choice_step(flow.read(), {}, float('inf')), 'failed')
                self.assertEqual(flow.clicked, [])
                flow.task.ensure_main.assert_not_called()

    def test_plain_reward_item_name_does_not_reopen_another_choice_box(self):
        flow = ChoiceFlow([choice()])
        flow.reward_item_names = [STANDARD]
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['坍塌晶条', '开启', '点击空白处关闭'])

    def test_empty_weapon_config_does_not_choose_default_or_scroll(self):
        for title, field in ((STANDARD, '标准武器自选'), (GUARDIAN, '远行守护自选'), (SUPPLY, '拂晓之光补给包奖励')):
            with self.subTest(field=field):
                flow = ChoiceFlow([choice(title, ['坍塌晶条', '数据链路', '野兔', '绝密手稿'])], config={field: ' '})
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.clicked, [])
                flow.task.scroll_relative.assert_not_called()

    def test_dawn_supply_respects_configured_preference_instead_of_forcing_collapse_piece(self):
        for title in (SUPPLY, '破晓天光补给包'):
            with self.subTest(title=title):
                flow = ChoiceFlow([choice(title, ['坍塌晶条', '数据链路'])],
                                  config={'拂晓之光补给包奖励': '数据链路'})
                self.assertIs(flow.run(), True)
                self.assertEqual(flow.clicked, ['数据链路', '开启', '点击空白处关闭'])

        # Missing configured reward must stop without falling back to 坍塌晶条.
        missing = ChoiceFlow([choice(SUPPLY, ['坍塌晶条', '萨狄斯金'])],
                             config={'拂晓之光补给包奖励': '数据链路'})
        self.assertIs(missing.run(), False)
        self.assertEqual(missing.clicked, [])
        missing.task.ensure_main.assert_not_called()

    def test_cancellation_before_input_propagates_without_opening_or_returning_home(self):
        for exception_type in (TaskDisabledException, FinishedException):
            with self.subTest(exception=exception_type.__name__):
                flow = ChoiceFlow([choice()])
                cancelled = exception_type()

                def checkpoint(seconds):
                    if seconds == .01:
                        raise cancelled
                    flow.elapse(seconds)

                flow.task.sleep.side_effect = checkpoint
                with self.assertRaises(exception_type) as caught:
                    flow.run()
                self.assertIs(caught.exception, cancelled)
                self.assertEqual(flow.clicked, [])
                flow.task.ensure_main.assert_not_called()

    def test_deadline_after_ocr_prevents_late_selection_or_open(self):
        flow = ChoiceFlow([choice()])

        def read():
            flow.now = 1000
            return flow.boxes

        flow.task.ocr.side_effect = read
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_not_called()


if __name__ == '__main__':
    unittest.main()
