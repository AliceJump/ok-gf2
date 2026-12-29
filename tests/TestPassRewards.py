"""Pass daily OCR/state regressions; no GUI, capture or game input.

daily_ready is the local 2026-09-20T093142 capture. The post-claim OCR and
narrow status-column image come from 2026-09-20T094702; no game input is sent.
"""

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from ok import Box
from ok.task.exceptions import FinishedException, TaskDisabledException

from src.tasks.PassRewardMixin import PassRewardMixin
from src.tasks.PopupRecoveryMixin import PopupRecoveryMixin


def label(text, x=0.5, y=0.5):
    return Box(x * 1918 - 20, y * 1053 - 10, 40, 20, name=text)


def ready():
    fixture = Path(__file__).parent / 'fixtures/pass_rewards/daily_ready.ocr.json'
    return [label(row['text'], *row['center']) for row in json.loads(fixture.read_text(encoding='utf-8'))]


def claimed():
    boxes = ready()
    for box in boxes:
        if box.name == '领取':
            box.name = '已领取'
    return [box for box in boxes if box.name != '一键领取']


def partial_daily(*, remaining='领取', unfinished_status='前往'):
    """Fixture variant: activity is 79/80; the other three actions are earned."""
    boxes = ready()
    next(box for box in boxes if box.name == '80/80').name = '79/80'
    for index, box in enumerate([box for box in boxes if box.name == '领取']):
        status = unfinished_status if index == 0 else remaining
        if status is None:
            boxes.remove(box)
        else:
            box.name = status
    return boxes if remaining == '领取' else [box for box in boxes if box.name != '一键领取']


def unfinished_daily():
    boxes = ready()
    for box in boxes:
        if box.name in ('80/80', '2/2', '1/1'):
            box.name = '0/' + box.name.split('/')[1]
        elif box.name == '领取':
            box.name = '前往'
    return [box for box in boxes if box.name != '一键领取']


def recorded_claimed():
    fixture = Path(__file__).parent / 'fixtures/pass_rewards/daily_claimed.ocr.json'
    return [label(row['text'], *row['center']) for row in json.loads(fixture.read_text(encoding='utf-8'))]


def column_frame(name):
    path = Path(__file__).parent / 'fixtures/pass_rewards' / (name + '_column.png')
    frame = np.zeros((1053, 1918, 3), dtype=np.uint8)
    frame[220:780, 1630:1800] = cv2.imread(str(path))
    return frame


def level_page(name):
    fixture = Path(__file__).parent / 'fixtures/pass_rewards' / (name + '.ocr.json')
    return [label(row['text'], *row['center']) for row in json.loads(fixture.read_text(encoding='utf-8'))]


def level_frame():
    fixture = Path(__file__).parent / 'fixtures/pass_rewards/level_free_row.png'
    frame = np.zeros((1053, 1918, 3), dtype=np.uint8)
    frame[450:540, 800:1730] = cv2.imread(str(fixture))
    return frame


def level_controls_frame(name):
    folder = Path(__file__).parent / 'fixtures/pass_rewards'
    frame = level_frame()
    frame[0:90, 730:980] = cv2.imread(str(folder / ('level_' + name + '_header.png')))
    frame[940:1020, 1500:1850] = cv2.imread(str(folder / ('level_' + name + '_button.png')))
    return frame


def header():
    return [label('远航巡录', 0.4385, 0.0404), label('沿途行动', 0.5605, 0.0404)]


def home():
    fixture = Path(__file__).parent / 'fixtures/pass_rewards/home_20261005.ocr.json'
    return [label(row['text'], *row['center']) for row in json.loads(fixture.read_text(encoding='utf-8'))]


def active_banner_voyage():
    fixture = Path(__file__).parent / 'fixtures/pass_rewards/voyage_active_banner_20261006.ocr.json'
    return [label(row['text'], *row['center']) for row in json.loads(fixture.read_text(encoding='utf-8'))]


def popup():
    return [label('获得道具', 0.5, 0.15), label('点击空白处关闭', 0.5, 0.9)]


class OfflinePassTask(PassRewardMixin, PopupRecoveryMixin):
    pass


class Frames:
    def __init__(self, frames, images=None):
        self.frames = frames
        self.images = images or [None]
        self.index = -1
        self.after_ocr = None
        self.task = OfflinePassTask()
        self.task.width, self.task.height = 1918, 1053
        self.task.pass_reward_max_frames = 12
        for name in ('sleep', 'click', 'back', 'ensure_main', 'info_set', 'log_error', 'screenshot'):
            setattr(self.task, name, Mock())
        self.task.next_frame = Mock(side_effect=self.advance)
        self.task.ocr = Mock(side_effect=self.read)

    def advance(self):
        self.index += 1
        self.task.frame = self.images[min(self.index, len(self.images) - 1)]

    def read(self, *, frame=None):
        if frame is not None:
            return []
        if self.index < 0:
            raise AssertionError('Must capture a fresh frame before reading OCR')
        if self.after_ocr:
            self.after_ocr()
        return self.frames[min(self.index, len(self.frames) - 1)]

    def run(self):
        return self.task.collect_pass_daily_rewards()

    @property
    def clicked(self):
        return [getattr(call.args[0], 'name', call.args[0]) for call in self.task.click.call_args_list]


class TestPassRewards(unittest.TestCase):
    def test_recorded_active_banner_allows_daily_route_through_voyage(self):
        flow = Frames([home(), active_banner_voyage(), ready(), ready(), ready(), popup(), claimed()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicked, ['巡录', '沿途行动', '每日行动', '一键领取', '点击空白处关闭'])
        flow.task.log_error.assert_not_called()

    def test_recorded_active_banner_allows_voyage_claim_and_return(self):
        before = active_banner_voyage()
        empty = [item for item in before if item.name != '一键领取']
        flow = Frames([before, before, popup(), empty])
        self.assertTrue(flow.task.collect_pass_level_rewards())
        self.assertEqual(flow.clicked, ['一键领取', '点击空白处关闭'])
        flow.task.ensure_main.assert_called_once()
        flow.task.log_error.assert_not_called()

    def test_activity_status_grammar_does_not_depend_on_event_name_or_position(self):
        for text in ('【下一期活动】开启中', '全新主题即将开启', '限时开启',
                     '活动未开启', '活动已开启', '活动已经开启', '正在开启',
                     '开启时间：明天', '开启条件尚未满足', '距离开启还有一天',
                     '【开 启 中】_', '未开放'):
            for x, y in ((.895, .258), (.50, .40)):
                with self.subTest(text=text, position=(x, y)):
                    task = Frames([]).task
                    # "下一期" is a period label, not a 下一/下一个 control.
                    self.assertEqual(task._pass_find([label(text, x, y)], task.pass_blocking_pattern), [])

    def test_banner_does_not_hide_real_modal_control_payment_or_choice(self):
        for text in ('【开启】_', '下一个', '下一步', '下一', '确认', '确定', '取消',
                     '支付50元', '购买', '充值', '请选择奖励', '未知自选礼箱',
                     '活动开启中·确认', '活动开启中·购买', '是否开启礼箱？'):
            for daily in (True, False):
                with self.subTest(text=text, daily=daily):
                    flow = Frames([active_banner_voyage() + [label(text)]])
                    method = flow.task.collect_pass_daily_rewards if daily else flow.task.collect_pass_level_rewards
                    self.assertFalse(method())
                    self.assertEqual(flow.clicked, [])

    def test_free_preview_accepts_background_activity_state_but_not_another_action(self):
        preview = level_page('level_confirm')
        task = Frames([]).task
        for text in ('任意活动开启中', '即将开启', '已开启', '限时开启'):
            with self.subTest(text=text):
                # The preview's own confirmation still needs its full known
                # title/earned-rewards/cancel content before it can be used.
                target = task._pass_free_reward_confirmation(preview + [label(text, .65, .30)], None)
                self.assertIsNotNone(target)
                self.assertEqual(target.name, '确认')
        for text in ('开启', '下一个', '支付50元', '购买', '未知自选礼箱',
                     '是否开启礼箱？', '要不要开启礼箱？', '确定要开启礼箱？', '确认要开启礼箱？'):
            with self.subTest(text=text):
                self.assertIsNone(task._pass_free_reward_confirmation(
                    preview + [label('活动开启中', .89, .258), label(text, .65, .30)], None))

    def test_recorded_home_event_label_allows_entry_and_daily_claim(self):
        flow = Frames([home(), ready(), ready(), ready(), popup(), claimed()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicked, ['巡录', '每日行动', '一键领取', '点击空白处关闭'])

    def test_decorated_home_event_label_is_not_gift_action(self):
        boxes = home()
        next(b for b in boxes if b.name == '限时开启').name = '【限 时 开 启】_'
        flow = Frames([boxes, claimed()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicked, ['巡录', '每日行动'])

    def test_home_event_label_does_not_hide_real_modal_controls(self):
        for text in ('开启', '下一个', '下一步', '确定', '取消', '确认', '购买',
                     '充值', '请选择奖励', '支付50元', '限时开启·确认'):
            with self.subTest(text=text):
                flow = Frames([home() + [label(text)], ready()])
                self.assertFalse(flow.run())
                self.assertEqual(flow.clicked, [])

    def test_real_open_action_still_blocks_at_home_event_coordinates(self):
        boxes = home()
        next(b for b in boxes if b.name == '限时开启').name = '【开启】_'
        flow = Frames([boxes, ready()])
        self.assertFalse(flow.run())
        self.assertEqual(flow.clicked, [])

    def test_visible_button_ignores_missing_or_malformed_row_counters(self):
        minimal = header() + [label('每日行动', .10, .24), label('一键领取', .88, .94)]
        for rows in ([], [label('171')], [label('7?/80')], [label('0/2')]):
            with self.subTest(rows=[b.name for b in rows]):
                before = minimal + rows
                flow = Frames([before] * 3 + [popup(), claimed(), claimed()])
                self.assertTrue(flow.run())
                self.assertEqual(flow.clicked, ['每日行动', '一键领取', '点击空白处关闭'])

    def test_missing_button_without_any_rows_skips_and_continues_voyage(self):
        flow = Frames([header() + [label('每日行动', .10, .24)]])
        flow.task.collect_pass_level_rewards = Mock(return_value=True)
        self.assertTrue(flow.task.collect_pass_rewards())
        self.assertEqual(flow.clicked, ['每日行动'])
        flow.task.collect_pass_level_rewards.assert_called_once()

    def test_dropped_daily_claim_click_is_retried_then_result_closed(self):
        flow = Frames([ready()] * 5 + [popup(), claimed(), claimed()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicked, ['每日行动', '一键领取', '一键领取', '点击空白处关闭'])
        waits = [c.kwargs['after_sleep'] for c in flow.task.click.call_args_list if c.args[0].name == '一键领取']
        self.assertEqual(waits, [1.0, 1.5])

    def test_voyage_absent_button_skips_without_counter_or_checkmark_gates(self):
        for source in ('level_ready', 'level_empty'):
            boxes = [b for b in level_page(source) if b.name != '一键领取']
            flow = Frames([boxes])
            self.assertTrue(flow.task.collect_pass_level_rewards())
            self.assertEqual(flow.clicked, [])
            self.assertIn(('远航巡录', '未显示一键领取，跳过远航巡录'),
                          [c.args for c in flow.task.info_set.call_args_list])

    def test_delayed_notice_requires_fresh_business_frames_without_using_their_budget(self):
        notice = [label('系统公告', .5, .2)]
        daily = unfinished_daily()
        level = level_page('level_empty')
        cases = (
            ('daily', [daily, daily, notice, daily], [None], 7, 8),
            ('level', [level, level, notice, level], [level_frame()], 5, 6),
            ('combined', [daily, daily, notice] + [daily] * 5 + [
                          level, notice, notice, level, level, level],
             [None] * 8 + [level_frame()] * 6, 9, 14),
        )
        for mode, frames, images, business_limit, observed_frames in cases:
            with self.subTest(mode=mode):
                flow = Frames(frames, images)
                flow.task.pass_reward_max_frames = business_limit
                operation = {'daily': flow.task.collect_pass_daily_rewards,
                             'level': flow.task.collect_pass_level_rewards,
                             'combined': flow.task.collect_pass_rewards}[mode]
                self.assertIs(operation(), True)
                self.assertEqual(flow.task.next_frame.call_count, observed_frames)
                self.assertNotIn('一键领取', flow.clicked)
                self.assertNotIn('确认', flow.clicked)
                self.assertTrue(any(call.args == (.995, .005)
                                    for call in flow.task.click.call_args_list))
                flow.task.ensure_main.assert_called_once()
        self.assertIs(PopupRecoveryMixin.has_notice_popup(popup()), False)

    def test_notice_recovery_budget_is_shared_and_cancellation_propagates(self):
        notice = [label('更新公告', .5, .2)]
        limit = PopupRecoveryMixin.popup_recovery_limit
        first_part = limit // 2
        for mode in ('daily', 'level', 'combined'):
            with self.subTest(mode=mode, terminal='exhausted'):
                frames = ([notice] * first_part + [unfinished_daily()] * 6
                          + [notice] * (limit - first_part + 1)
                          if mode == 'combined' else [notice] * (limit + 1))
                flow = Frames(frames)
                operation = {'daily': flow.task.collect_pass_daily_rewards,
                             'level': flow.task.collect_pass_level_rewards,
                             'combined': flow.task.collect_pass_rewards}[mode]
                self.assertIs(operation(), False)
                blank_rounds = min(PopupRecoveryMixin.popup_blank_rounds, limit)
                edge_clicks = [call for call in flow.task.click.call_args_list
                               if call.args == (.995, .005)]
                self.assertEqual(len(edge_clicks), blank_rounds * PopupRecoveryMixin.popup_blank_clicks)
                self.assertEqual(flow.task.back.call_count, limit - blank_rounds)
                self.assertEqual(flow.task.next_frame.call_count,
                                 limit + 1 + (6 if mode == 'combined' else 0))
                flow.task.ensure_main.assert_not_called()
                self.assertIn('公告恢复次数已耗尽', flow.task.info_set.call_args.args[1])
                self.assertNotIn('一键领取', flow.clicked)
        for mode in ('daily', 'level'):
            for method in ('sleep', 'click', 'back'):
                for error_type in (TaskDisabledException, FinishedException):
                    with self.subTest(mode=mode, cancel_at=method, error=error_type.__name__):
                        flow = Frames([notice])
                        error = error_type()
                        getattr(flow.task, method).side_effect = error
                        operation = (flow.task.collect_pass_daily_rewards if mode == 'daily'
                                     else flow.task.collect_pass_level_rewards)
                        with self.assertRaises(error_type) as caught:
                            operation()
                        self.assertIs(caught.exception, error)
                        flow.task.ensure_main.assert_not_called()
                        flow.task.log_error.assert_not_called()
                        flow.task.screenshot.assert_not_called()

    def test_notice_escape_restores_current_pass_stage_without_repeating_claims(self):
        notice = [label('系统公告', .5, .2)]
        notices = [notice] * (PopupRecoveryMixin.popup_blank_rounds + 1)
        empty = level_page('level_empty')
        cases = (
            ('daily', [ready()] * 3 + notices + [home(), header(), claimed(), claimed()], [None],
             ['每日行动', '一键领取', '巡录', '沿途行动']),
            ('level', [level_page('level_ready')] * 2 + notices
             + [home(), header(), level_page('level_ready'), empty, empty, empty], [level_frame()],
             ['一键领取', '巡录', '远航巡录']),
            ('combined', [unfinished_daily()] * 6 + [level_page('level_ready')] * 2 + notices
             + [home(), header(), empty, empty, empty], [None] * 6 + [level_frame()] * 12,
             ['每日行动', '一键领取', '巡录', '远航巡录']),
        )
        for mode, frames, images, expected in cases:
            with self.subTest(mode=mode):
                flow = Frames(frames, images)
                operation = {'daily': flow.task.collect_pass_daily_rewards,
                             'level': flow.task.collect_pass_level_rewards,
                             'combined': flow.task.collect_pass_rewards}[mode]
                self.assertIs(operation(), True)
                self.assertEqual([name for name in flow.clicked if isinstance(name, str)], expected)
                flow.task.ensure_main.assert_called_once()
        exit_popup = [label('是否退出游戏？'), label('确认'), label('取消', .35, .6)]
        flow = Frames([ready()] * 3 + [exit_popup, claimed(), claimed()])
        self.assertIs(flow.task.collect_pass_daily_rewards(), True)
        self.assertEqual(flow.clicked, ['每日行动', '一键领取', '取消'])

    def test_pass_reentry_budget_and_cancel_bound_navigation_without_claiming(self):
        notice = [label('系统公告', .5, .2)]
        frames = ([notice] * PopupRecoveryMixin.popup_blank_rounds
                  + [notice, home(), header()] * 4)
        flow = Frames(frames)
        self.assertIs(flow.task.collect_pass_daily_rewards(), False)
        self.assertEqual([name for name in flow.clicked if isinstance(name, str)],
                         ['巡录', '沿途行动'] * 3)
        self.assertIn('重入次数已耗尽', flow.task.info_set.call_args.args[1])
        self.assertLess(flow.task.next_frame.call_count, 20)
        flow = Frames([notice] * (PopupRecoveryMixin.popup_blank_rounds + 1) + [home()])
        cancelled = TaskDisabledException()
        def click(target, *args, **kwargs):
            if not args:
                raise cancelled
        flow.task.click.side_effect = click
        with self.assertRaises(TaskDisabledException) as caught:
            flow.task.collect_pass_daily_rewards()
        self.assertIs(caught.exception, cancelled)
        flow.task.log_error.assert_not_called()
        flow.task.screenshot.assert_not_called()

    def test_notice_reentry_accepts_decorated_tabs_in_both_directions(self):
        for daily, target_name, step in ((True, '沿途行动', 'along'),
                                         (False, '远航巡录', 'voyage')):
            with self.subTest(daily=daily):
                boxes = header()
                for item in boxes:
                    item.name = '【' + ' '.join(item.name) + '】'
                flow = Frames([boxes])
                budget = {'route': {'steps': {}, 'counted': False}}
                with patch('src.tasks.PassRewardMixin.time.monotonic', return_value=0):
                    result = flow.task._pass_reenter_after_popup(
                        boxes, budget, daily=daily, deadline=30)
                self.assertEqual(result, 'navigating')
                target = next(item for item in boxes if target_name in item.name.replace(' ', ''))
                flow.task.click.assert_called_once_with(target, after_sleep=.4)
                self.assertEqual(budget['route']['steps'], {step: 1})
                self.assertEqual(budget['reentries'], 1)
                flow.task.ensure_main.assert_not_called()

    def test_notice_reentry_missing_or_duplicate_targets_wait_without_using_budget(self):
        for daily, target_name, x in ((True, '沿途行动', .57),
                                      (False, '远航巡录', .43)):
            for variant in ('missing', 'duplicate'):
                with self.subTest(daily=daily, variant=variant):
                    boxes = header()
                    if variant == 'missing':
                        boxes = [item for item in boxes if item.name != target_name]
                    else:
                        boxes.append(label('【' + target_name + '】', x, .05))
                    flow = Frames([boxes])
                    budget = {'route': {'steps': {}, 'counted': False}}
                    with patch('src.tasks.PassRewardMixin.time.monotonic', return_value=0):
                        result = flow.task._pass_reenter_after_popup(
                            boxes, budget, daily=daily, deadline=30)
                    self.assertIsNone(result)
                    self.assertEqual(budget, {'route': {'steps': {}, 'counted': False}})
                    flow.task.click.assert_not_called()
                    flow.task.log_error.assert_not_called()
                    # Keep the target guard independent from today's strict
                    # header detector: a future broader page signal must not
                    # authorize an absent or ambiguous control either.
                    with patch.object(flow.task, '_pass_has_header', return_value=True):
                        result = flow.task._pass_reenter_after_popup(
                            boxes, budget, daily=daily, deadline=30)
                    self.assertIsNone(result)
                    flow.task.click.assert_not_called()
                    self.assertEqual(budget, {'route': {'steps': {}, 'counted': False}})

    def test_decorated_notice_reentry_preserves_already_issued_claims(self):
        notice = [label('系统公告', .5, .2)]
        notices = [notice] * (PopupRecoveryMixin.popup_blank_rounds + 1)
        decorated = header()
        for item in decorated:
            item.name = '【' + item.name + '】'
        cases = (
            ('daily', [ready()] * 3 + notices + [home(), decorated, claimed(), claimed()],
             [None], '【沿途行动】'),
            ('level', [level_page('level_ready')] * 2 + notices +
             [home(), decorated, level_page('level_empty')], [level_frame()], '【远航巡录】'),
        )
        for mode, frames, images, target_name in cases:
            with self.subTest(mode=mode):
                flow = Frames(frames, images)
                operation = (flow.task.collect_pass_daily_rewards if mode == 'daily'
                             else flow.task.collect_pass_level_rewards)
                self.assertIs(operation(), True)
                self.assertEqual(flow.clicked.count('一键领取'), 1)
                self.assertEqual(flow.clicked.count(target_name), 1)
                flow.task.ensure_main.assert_called_once()

    def test_recorded_free_reward_preview_confirms_once_without_unlocking(self):
        flow = Frames([level_page('level_ready'), level_page('level_ready'),
                       level_page('level_confirm'), level_page('level_confirm'), level_page('level_confirm'),
                       popup(), level_page('level_empty')], [level_frame()])
        self.assertIs(flow.task.collect_pass_level_rewards(), True)
        self.assertEqual(flow.clicked, ['一键领取', '确认', '点击空白处关闭'])
        self.assertNotIn('前往解锁', flow.clicked)

    def test_free_preview_requires_current_claim_amount_and_complete_known_content(self):
        for removed in ('领取奖励', '已满级，获得340里程，获得如下奖励', '取消'):
            preview = [box for box in level_page('level_confirm') if box.name != removed]
            flow = Frames([level_page('level_ready'), level_page('level_ready'), preview], [level_frame()])
            self.assertIs(flow.task.collect_pass_level_rewards(), False)
            self.assertEqual(flow.clicked, ['一键领取'])
        flow = Frames([level_page('level_confirm')], [level_frame()])
        self.assertIs(flow.task.collect_pass_level_rewards(), False)
        self.assertEqual(flow.clicked, [])

    def test_owned_free_reward_preview_does_not_require_max_level_wording(self):
        before = [box for box in level_page('level_ready') if box.name != '340/50']
        preview = level_page('level_confirm')
        next(box for box in preview if '已满级' in box.name).name = '获得以下奖励'
        flow = Frames([before, before, preview, preview, popup(), level_page('level_empty')], [level_frame()])
        self.assertIs(flow.task.collect_pass_level_rewards(), True)
        self.assertEqual(flow.clicked, ['一键领取', '确认', '点击空白处关闭'])

    def test_reward_preview_with_payment_requirement_or_wrong_mileage_is_not_confirmed(self):
        for wording in ('购买后获得以下奖励', '已满级，获得390里程，获得如下奖励'):
            preview = level_page('level_confirm')
            next(box for box in preview if '已满级' in box.name).name = wording
            flow = Frames([level_page('level_ready'), level_page('level_ready'), preview], [level_frame()])
            self.assertIs(flow.task.collect_pass_level_rewards(), False)
            self.assertEqual(flow.clicked, ['一键领取'])
        preview = level_page('level_confirm') + [label('支付50元', 0.5, 0.63)]
        flow = Frames([level_page('level_ready'), level_page('level_ready'), preview], [level_frame()])
        self.assertIs(flow.task.collect_pass_level_rewards(), False)
        self.assertEqual(flow.clicked, ['一键领取'])

    def test_normal_empty_state_does_not_depend_on_old_pass_level_numbers(self):
        boxes = [box for box in level_page('level_empty')
                 if box.name not in {str(n) for n in range(52, 61)}
                 and '等级上限' not in box.name and box.name != '40/50']
        boxes.append(label('巡录等级Lv.1', 0.4, 0.31))
        flow = Frames([boxes], [level_controls_frame('empty')])
        self.assertIs(flow.task.collect_pass_level_rewards(), True)
        self.assertEqual(flow.clicked, [])
        self.assertEqual(flow.task.next_frame.call_count, 3)

    def test_recorded_max_level_no_pending_rewards_is_verified_without_claim(self):
        flow = Frames([level_page('level_empty')], [level_frame()])
        self.assertIs(flow.task.collect_pass_level_rewards(), True)
        self.assertEqual(flow.clicked, [])
        flow.task.ensure_main.assert_called_once()

    def test_recorded_voyage_claim_then_reward_popup_and_empty_terminal(self):
        flow = Frames([recorded_claimed(), level_page('level_ready'), level_page('level_ready'),
                       popup(), level_page('level_empty'), level_page('level_empty')], [level_frame()])
        self.assertIs(flow.task.collect_pass_level_rewards(), True)
        self.assertEqual(flow.clicked, ['远航巡录', '一键领取', '点击空白处关闭'])
        self.assertNotIn('航线解锁', flow.clicked)

    def test_voyage_no_feedback_retries_claim_with_a_limit_without_purchase(self):
        flow = Frames([level_page('level_ready')], [level_frame()])
        self.assertIs(flow.task.collect_pass_level_rewards(), False)
        self.assertEqual(flow.clicked, ['一键领取'] * 4)

    def test_voyage_choice_or_payment_prompt_preserves_scene_without_selection(self):
        for text in ('标准武器自选礼箱', '选择奖励', '确认', '购买'):
            flow = Frames([level_page('level_ready'), level_page('level_ready'), [label(text)]], [level_frame()])
            self.assertIs(flow.task.collect_pass_level_rewards(), False)
            self.assertEqual(flow.clicked, ['一键领取'])

    def test_item_named_choice_box_is_closed_only_in_owned_plain_reward_popup(self):
        for control in (None, '选择奖励', '下一步', '确认'):
            reward = popup() + [label('标准武器自选礼箱')]
            if control:
                reward.append(label(control, 0.7, 0.8))
            flow = Frames([level_page('level_ready'), level_page('level_ready'), reward,
                           level_page('level_empty')], [level_frame()])
            self.assertIs(flow.task.collect_pass_level_rewards(), control is None)
            self.assertEqual(flow.clicked,
                             ['一键领取', '点击空白处关闭'] if control is None else ['一键领取'])

    def test_voyage_missing_page_or_ambiguous_claim_cannot_click(self):
        for boxes in ([label('一键领取', 0.88, 0.93)],
                      level_page('level_ready') + [label('一键领取', 0.89, 0.92)]):
            flow = Frames([boxes], [level_frame()])
            self.assertIs(flow.task.collect_pass_level_rewards(), False)
            self.assertEqual(flow.clicked, [])

    def test_voyage_popup_cannot_expose_background_empty_terminal(self):
        flow = Frames([level_page('level_empty') + popup()], [level_frame()])
        self.assertIs(flow.task.collect_pass_level_rewards(), False)
        self.assertEqual(flow.clicked, [])

    def test_voyage_cancellation_propagates(self):
        flow = Frames([level_page('level_empty')], [level_frame()])
        cancelled = TaskDisabledException()
        flow.task.ensure_main.side_effect = cancelled
        with self.assertRaises(TaskDisabledException) as caught:
            flow.task.collect_pass_level_rewards()
        self.assertIs(caught.exception, cancelled)

    def test_combined_pass_requires_both_parts_and_keeps_daily_page(self):
        for daily in (True, False, None):
            flow = Frames([[]])
            flow.task.collect_pass_daily_rewards = Mock(return_value=daily)
            flow.task.collect_pass_level_rewards = Mock(return_value=True)
            self.assertIs(flow.task.collect_pass_rewards(), daily is True)
            daily_call = flow.task.collect_pass_daily_rewards.call_args
            flow.task.collect_pass_daily_rewards.assert_called_once()
            self.assertEqual(daily_call.kwargs, {'return_home': False, '_notice_budget': {'attempts': 0}})
            self.assertEqual(flow.task.collect_pass_level_rewards.call_count, int(daily is True))
            if daily is True:
                self.assertIs(flow.task.collect_pass_level_rewards.call_args.kwargs['_notice_budget'],
                              daily_call.kwargs['_notice_budget'])

    def test_recorded_daily_without_button_is_skipped(self):
        flow = Frames([recorded_claimed()], [column_frame('daily_claimed')])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['每日行动'])
        flow.task.ensure_main.assert_called_once()

    def test_daily_subflow_can_continue_to_level_rewards_without_returning_home(self):
        flow = Frames([recorded_claimed()], [column_frame('daily_claimed')])
        self.assertIs(flow.task.collect_pass_daily_rewards(return_home=False), True)
        self.assertEqual(flow.clicked, ['每日行动'])
        flow.task.ensure_main.assert_not_called()
        self.assertEqual(flow.task.info_set.call_args.args,
                         ('巡录每日', '未显示一键领取，跳过每日行动'))

    def test_real_claim_before_and_after_fixtures_complete_without_a_second_claim(self):
        flow = Frames([ready(), ready(), ready(), recorded_claimed(), recorded_claimed()],
                      [column_frame('daily_ready')] * 3 + [column_frame('daily_claimed')] * 2)
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['每日行动', '一键领取'])

    def test_visual_claimed_marks_do_not_bypass_an_unknown_overlay(self):
        flow = Frames([recorded_claimed() + [label('确认')]], [column_frame('daily_claimed')])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicked, [])

    def test_home_and_pass_index_to_daily_then_claim_and_verified_terminal(self):
        flow = Frames([home(), header(), ready(), ready(), ready(), popup(), claimed(), claimed()])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['巡录', '沿途行动', '每日行动', '一键领取', '点击空白处关闭'])
        flow.task.ensure_main.assert_called_once()
        self.assertEqual([call.args[0] for call in flow.task.screenshot.call_args_list],
                         ['pass_daily_before_claim', 'pass_daily_claimed'])

    def test_existing_daily_page_is_used_without_initial_home_recovery(self):
        flow = Frames([ready(), ready(), ready(), claimed(), claimed()])
        flow.task.ensure_main.side_effect = lambda **kw: self.assertIn('一键领取', flow.clicked)
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['每日行动', '一键领取'])

    def test_explicit_all_claimed_is_verified_without_claiming_again(self):
        flow = Frames([claimed()])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['每日行动'])
        flow.task.ensure_main.assert_called_once()

    def test_partial_daily_clicks_button_and_handles_result(self):
        before, after = partial_daily(), partial_daily(remaining='已领取')
        flow = Frames([before, before, before, popup(), after, after])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['每日行动', '一键领取', '点击空白处关闭'])
        flow.task.ensure_main.assert_called_once()
        self.assertEqual(flow.task.info_set.call_args.args,
                         ('大月卡', '一键领取已处理'))
        self.assertEqual([call.args[0] for call in flow.task.screenshot.call_args_list],
                         ['pass_daily_before_claim', 'pass_daily_claimed'])

    def test_all_unfinished_is_positive_no_earned_rewards_without_claiming(self):
        flow = Frames([unfinished_daily()])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicked, ['每日行动'])
        self.assertEqual(flow.task.next_frame.call_count, 6)
        detail = flow.task.info_set.call_args.args[1]
        self.assertEqual(detail, '未显示一键领取，跳过每日行动')
        self.assertNotIn('均已领取', detail)

    def test_partial_or_unfinished_daily_continues_to_actual_voyage_reward_flow(self):
        for daily in (partial_daily(remaining='已领取'), unfinished_daily()):
            with self.subTest(all_unfinished=daily[6].name == '0/80'):
                flow = Frames([daily] * 7 + [level_page('level_ready')] * 2 + [popup()]
                              + [level_page('level_empty')] * 3,
                              [None] * 7 + [level_frame()] * 6)
                self.assertIs(flow.task.collect_pass_rewards(), True)
                self.assertEqual(flow.clicked, ['每日行动', '远航巡录', '一键领取', '点击空白处关闭'])
                flow.task.ensure_main.assert_called_once()
                self.assertIn('未显示一键领取', flow.task.info_set.call_args_list[1].args[1])
                self.assertEqual(flow.task.info_set.call_args.args,
                                 ('大月卡', '巡录一键领取检查完成并回到主页'))

    def test_mixed_daily_and_voyage_rewards_are_both_collected_once(self):
        before, after = partial_daily(), partial_daily(remaining='已领取')
        frames = [before] * 3 + [popup()] + [after] * 6 + [level_page('level_ready')] * 2
        frames += [popup()] + [level_page('level_empty')] * 3
        flow = Frames(frames, [None] * 10 + [level_frame()] * 6)
        self.assertIs(flow.task.collect_pass_rewards(), True)
        self.assertEqual(flow.clicked, ['每日行动', '一键领取', '点击空白处关闭',
                                       '远航巡录', '一键领取', '点击空白处关闭'])
        flow.task.ensure_main.assert_called_once()

    def test_daily_persistent_button_retries_four_times_without_starting_voyage(self):
        flow = Frames([partial_daily()])
        flow.task.collect_pass_level_rewards = Mock(return_value=True)
        self.assertIs(flow.task.collect_pass_rewards(), False)
        flow.task.collect_pass_level_rewards.assert_not_called()
        self.assertEqual(flow.clicked, ['每日行动'] + ['一键领取'] * 4)

    def test_partial_daily_payment_or_selection_stops_before_later_clean_frame(self):
        for text in ('支付50元', '请选择奖励', '标准武器自选礼箱', '下一步', '确认'):
            with self.subTest(text=text):
                before, after = partial_daily(), partial_daily(remaining='已领取')
                modal = after + [label(text, .5, .6)]
                flow = Frames([before] * 3 + [modal, after])
                flow.task.collect_pass_level_rewards = Mock(return_value=True)
                self.assertIs(flow.task.collect_pass_rewards(), False)
                flow.task.collect_pass_level_rewards.assert_not_called()
                self.assertEqual(flow.clicked, ['每日行动', '一键领取'])
                self.assertEqual(flow.task.next_frame.call_count, 4)

    def test_partial_daily_cancellation_never_continues_to_voyage(self):
        flow = Frames([partial_daily(remaining='已领取')])
        cancelled = TaskDisabledException()
        flow.task.sleep.side_effect = cancelled
        flow.task.collect_pass_level_rewards = Mock(return_value=True)
        with self.assertRaises(TaskDisabledException) as caught:
            flow.task.collect_pass_rewards()
        self.assertIs(caught.exception, cancelled)
        flow.task.collect_pass_level_rewards.assert_not_called()
        flow.task.ensure_main.assert_not_called()
        flow.task.log_error.assert_not_called()

    def test_weekly_or_pass_level_claim_is_not_daily_claim(self):
        for boxes in (header() + [label('一键领取', 0.88, 0.94)],
                      header() + [label('每日行动', 0.10, 0.24), label('每周获得活跃度'),
                                  label('一键领取', 0.88, 0.94)]):
            flow = Frames([boxes])
            self.assertIs(flow.run(), False)
            self.assertNotIn('一键领取', flow.clicked)

    def test_claim_requires_unique_bottom_control(self):
        for position in ((0.5, 0.5), (0.1, 0.94)):
            boxes = [box for box in ready() if box.name != '一键领取'] + [label('一键领取', *position)]
            flow = Frames([boxes])
            self.assertIs(flow.run(), True)
            self.assertNotIn('一键领取', flow.clicked)
        flow = Frames([ready() + [label('一键领取', 0.9, 0.94)]])
        self.assertIs(flow.run(), False)
        self.assertNotIn('一键领取', flow.clicked)

    def test_changed_page_before_second_read_does_not_use_stale_claim(self):
        flow = Frames([ready(), ready(), []])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicked, ['每日行动'])

    def test_unknown_screens_do_not_click_or_recover_home(self):
        for boxes in ([], [label('一键领取', 0.88, 0.94)], home()[:1], [label('已领取')]):
            flow = Frames([boxes])
            self.assertIs(flow.run(), False)
            self.assertEqual(flow.clicked, [])
            flow.task.ensure_main.assert_not_called()
            self.assertEqual(flow.task.next_frame.call_count, flow.task.pass_reward_max_frames)

    def test_background_claimed_rows_cannot_bypass_overlay(self):
        for overlay in ([label('确认')], [label('取消')], popup(), [label('获得道具', 0.5, 0.15)]):
            flow = Frames([claimed() + overlay])
            self.assertIs(flow.run(), False)
            self.assertEqual(flow.clicked, [])
            flow.task.ensure_main.assert_not_called()

    def test_reward_popup_without_verified_terminal_is_not_success(self):
        flow = Frames([ready(), ready(), ready(), popup(), []])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicked, ['每日行动', '一键领取', '点击空白处关闭'])
        flow.task.ensure_main.assert_not_called()

    def test_no_reward_popup_is_closed_before_this_claim(self):
        flow = Frames([popup()])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicked, [])

    def test_unknown_confirmation_after_claim_is_not_clicked(self):
        flow = Frames([ready(), ready(), ready(), [label('确认'), label('购买')]])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicked, ['每日行动', '一键领取'])

    def test_persistent_reward_popup_closing_is_bounded(self):
        flow = Frames([ready(), ready(), ready(), popup()])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicked.count('一键领取'), 1)
        self.assertEqual(flow.clicked.count('点击空白处关闭'), 3)

    def test_cancellation_is_not_reported_as_a_failed_or_completed_task(self):
        for method in ('next_frame', 'ocr', 'sleep', 'click', 'ensure_main'):
            for exception_type in (TaskDisabledException, FinishedException):
                with self.subTest(method=method, error=exception_type.__name__):
                    flow = Frames([claimed()])
                    cancellation = exception_type()
                    getattr(flow.task, method).side_effect = cancellation
                    with self.assertRaises(exception_type) as caught:
                        flow.run()
                    self.assertIs(caught.exception, cancellation)
                    self.assertNotIn('pass_daily_rewards_failed',
                                     [call.args[0] for call in flow.task.screenshot.call_args_list])

    def test_home_recovery_failure_propagates_without_success_status(self):
        flow = Frames([claimed()])
        flow.task.ensure_main.side_effect = RuntimeError('home failure')
        with self.assertRaisesRegex(RuntimeError, 'home failure'):
            flow.run()
        self.assertFalse(any('均已领取' in str(call.args) for call in flow.task.info_set.call_args_list))

    def test_deadline_during_ocr_prevents_any_click(self):
        flow = Frames([ready()])
        clock = SimpleNamespace(now=0)
        flow.after_ocr = lambda: setattr(clock, 'now', 46)
        with patch('src.tasks.PassRewardMixin.time.monotonic', side_effect=lambda: clock.now):
            self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicked, [])

    def test_home_recovery_has_separate_budget_after_claim_check(self):
        flow = Frames([claimed()])
        clock = SimpleNamespace(now=0)
        flow.task.ensure_main.side_effect = lambda **kw: setattr(clock, 'now', 46)
        with patch('src.tasks.PassRewardMixin.time.monotonic', side_effect=lambda: clock.now):
            self.assertIs(flow.run(), True)

    def test_current_daily_entry_returns_the_helpers_boolean(self):
        from src.tasks.DailyTask import DailyTask
        for result in (True, False):
            task = SimpleNamespace(collect_pass_rewards=Mock(return_value=result))
            self.assertIs(DailyTask.xunlu(task), result)
            task.collect_pass_rewards.assert_called_once()


if __name__ == '__main__':
    unittest.main()
