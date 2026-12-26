"""Retry observed loop entry pages without repeating loop submission."""

import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from ok import Box
from ok.task.exceptions import TaskDisabledException

from TestAutoLoop import Frames, commission, home, label, loop_page, summary
from src.tasks.PopupRecoveryMixin import PopupRecoveryMixin


def notices():
    return [[label('系统公告', .5, .2)]] * (PopupRecoveryMixin.popup_blank_rounds + 1)


def allow_notice_recovery(flow):
    def click(target, *args, **kwargs):
        if not args:
            flow.click(target, **kwargs)

    flow.task.click = Mock(side_effect=click)
    flow.task.back = Mock()


class TestNativeLoopEntry(unittest.TestCase):
    @staticmethod
    def recorded_home_flow(*, recovery=False, width=1918, height=1007):
        source = json.loads((Path(__file__).parent / 'fixtures/auto_loop/'
                             'home_entry_1918x1007.ocr.json').read_text(encoding='utf-8'))
        # The recorded OCR is the failure evidence. Other sizes are synthetic
        # uniform glyph scaling plus bottom anchoring, not real game captures.
        scale = width / source['width']
        saved = [Box(row['x'] * scale,
                     height - (source['height'] - row['y']) * scale,
                     row['width'] * scale, row['height'] * scale, name=row['name'])
                 for row in source['records']]
        def screen(boxes):
            return [Box(box.x / 1920 * width, box.y / 1080 * height,
                        box.width / 1920 * width, box.height / 1080 * height, name=box.name)
                    for box in boxes]
        # Two home frames exercise a dropped entry click and fresh retry.
        frames = [saved, saved, screen(commission()), screen(loop_page()),
                  screen([label('循环进行中', .5, .93)])]
        flow = Frames(frames)
        flow.task.executor.method.width = width
        flow.task.executor.method.height = height
        flow.task._loop_reset_recovery()
        if recovery:
            flow.task._native_loop_phase = 'active'
            flow.task._loop_reentry = {'attempts': {}, 'counted': False}
        return flow

    def test_recorded_navigation_entry_crossing_old_rectangle_is_retried(self):
        flow = self.recorded_home_flow()
        target = next(box for box in flow.frames[0] if box.name == '委托')
        self.assertEqual(flow.task.box._claim.in_boundary([target]), [])
        result = flow.task._loop_open_page(float('inf'))
        self.assertIs(result, flow.frames[3])
        self.assertEqual(flow.clicked, ['委托', '委托', '自主循环'])
        self.assertIs(flow.events[0][1], target)
        flow.task.ensure_main.assert_not_called()

    def test_bottom_anchored_entry_survives_viewport_sizes_without_fixed_x_limit(self):
        for width, height in ((1280, 720), (1918, 1007), (1918, 1173), (2560, 1440)):
            with self.subTest(size=(width, height)):
                flow = self.recorded_home_flow(width=width, height=height)
                self.assertIs(flow.task._loop_open_page(float('inf')), flow.frames[3])
                self.assertEqual(flow.clicked, ['委托', '委托', '自主循环'])

    def test_recorded_navigation_reentry_restores_page_without_restarting_loop(self):
        flow = self.recorded_home_flow(recovery=True)
        result = flow.task._loop_read_screen(float('inf'))
        self.assertIs(result, flow.frames[3])
        self.assertEqual(flow.clicked, ['委托', '委托', '自主循环'])
        self.assertEqual(flow.task._native_loop_phase, 'active')
        self.assertIsNone(flow.task._loop_reentry)

    def test_expanded_row_still_rejects_two_commission_targets(self):
        flow = self.recorded_home_flow()
        flow.frames[0].append(Box(1510, 933, 55, 30, name='委托'))
        self.assertIsNone(flow.task._loop_open_page(float('inf')))
        self.assertEqual(flow.clicked, [])

    def test_dropped_home_and_commission_clicks_use_fresh_frame_targets(self):
        first_home, next_home = home(), [label('委托', .74, .93)]
        first_commission, next_commission = commission(), commission(entrance=False)
        next_commission.append(label('自主循环', .18, .91))
        flow = Frames([first_home, next_home, first_commission, next_commission,
                       loop_page(), summary(), summary()])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['委托', '委托', '自主循环', '自主循环', '开始循环', '确认'])
        self.assertEqual([index for index, _ in flow.events[:4]], [0, 1, 2, 3])
        self.assertIs(flow.events[1][1], next_home[0])
        self.assertIs(flow.events[3][1], next_commission[-1])
        self.assertEqual([call.kwargs['after_sleep'] for call in flow.task.click.call_args_list[:4]],
                         [1.0, 1.5, 1.0, 1.5])

    def test_fourth_attempt_at_each_entry_can_reach_start(self):
        flow = Frames([*([home()] * 4), *([commission()] * 4), loop_page(), summary(), summary()])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['委托'] * 4 + ['自主循环'] * 4 + ['开始循环', '确认'])

    def test_unknown_frames_and_missing_entry_wait_without_reusing_old_target(self):
        flow = Frames([home(), [], [], home(), commission(entrance=False), commission(),
                       [], commission(), loop_page(), summary(), summary()])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual([index for index, _ in flow.events[:4]], [0, 3, 5, 7])

    def test_loading_and_upgrade_overlay_do_not_click_background_entries(self):
        for text in ('资源加载中', '正在加载', '等级提升', '契合度提升'):
            with self.subTest(text=text):
                flow = Frames([[*home(), label(text)], home(),
                               commission(label(text)), commission(),
                               loop_page(label(text)), loop_page(), summary(), summary()])
                self.assertIs(flow.task.auto_loop(), True)
                self.assertEqual([index for index, _ in flow.events[:3]], [1, 3, 5])

    def test_modal_or_ambiguous_entry_after_first_click_never_retries_background(self):
        for current in (home(), commission()):
            for overlay in ('确认', '确定', '取消', '获得奖励', '点击任意位置继续'):
                with self.subTest(page=current[0].name, overlay=overlay):
                    flow = Frames([current, [*current, label(overlay)]])
                    self.assertIs(flow.task.auto_loop(), False)
                    self.assertEqual(len(flow.clicked), 1)
            duplicate = label('委托', .73, .91) if len(current) == 1 else label('自主循环', .25, .9)
            flow = Frames([current, [*current, duplicate]])
            self.assertIs(flow.task.auto_loop(), False)
            self.assertEqual(len(flow.clicked), 1)

    def test_entry_text_in_wrong_region_never_authorizes_click(self):
        for current in ([label('委托', .4, .4)], commission(label('自主循环', .8, .5), entrance=False)):
            flow = Frames([current])
            self.assertIs(flow.task.auto_loop(), False)
            self.assertEqual(flow.clicked, [])

    def test_running_and_end_preempt_background_parent_page_on_retry(self):
        for current in (home(), commission()):
            for terminal in ([label('循环进行中', .5, .93)], summary()):
                with self.subTest(page=current[0].name, terminal=terminal[0].name):
                    flow = Frames([current, [*current, *terminal], summary(), summary()])
                    self.assertIs(flow.task.auto_loop(), True)
                    self.assertEqual(flow.clicked, [current[-1].name, '确认'])

    def test_notice_reentry_retries_both_steps_without_restarting_submitted_loop(self):
        flow = Frames([loop_page(), *notices(), *([home()] * 4), *([commission()] * 4),
                       loop_page(), [label('循环进行中', .5, .93)], summary(), summary()])
        allow_notice_recovery(flow)
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['开始循环'] + ['委托'] * 4 + ['自主循环'] * 4 + ['确认'])
        self.assertEqual(flow.task._loop_reentries, 1)
        self.assertEqual(flow.task._loop_notice_attempts, 5)

    def test_notice_reentry_failed_clicks_stop_at_four(self):
        for current, prefix in ((home(), []), (commission(), [home()])):
            with self.subTest(page=current[0].name):
                flow = Frames([loop_page(), *notices(), *prefix, current])
                allow_notice_recovery(flow)
                self.assertIs(flow.task.auto_loop(), False)
                self.assertEqual(flow.clicked.count(current[-1].name), 4)
                self.assertEqual(flow.clicked.count('开始循环'), 1)

    def test_repeat_notice_does_not_reset_pending_route_click_allowance(self):
        flow = Frames([loop_page(), *notices(), home(), home(), [label('系统公告', .5, .2)], home()])
        allow_notice_recovery(flow)
        self.assertIs(flow.task.auto_loop(), False)
        self.assertEqual(flow.clicked, ['开始循环'] + ['委托'] * 4)
        self.assertEqual(flow.task._loop_reentries, 1)

    def test_reentry_waits_on_missing_entry_and_loading_without_stale_click(self):
        flow = Frames([loop_page(), *notices(), [*home(), label('资源加载中')], home(),
                       commission(entrance=False), commission(label('等级提升')), commission(),
                       loop_page(), summary(), summary()])
        allow_notice_recovery(flow)
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['开始循环', '委托', '自主循环', '确认'])

    def test_run_or_end_clears_reentry_before_another_parent_click(self):
        for terminal in ([label('循环进行中', .5, .93)], summary()):
            with self.subTest(terminal=terminal[0].name):
                flow = Frames([loop_page(), *notices(), home(), [*home(), *terminal], summary(), summary()])
                allow_notice_recovery(flow)
                self.assertIs(flow.task.auto_loop(), True)
                self.assertEqual(flow.clicked, ['开始循环', '委托', '确认'])
                self.assertIsNone(flow.task._loop_reentry)

    def test_reentry_modal_after_first_click_blocks_another_parent_click(self):
        for overlay in ('确认', '取消', '获得道具'):
            with self.subTest(overlay=overlay):
                flow = Frames([loop_page(), *notices(), home(), [*home(), label(overlay)]])
                allow_notice_recovery(flow)
                self.assertIs(flow.task.auto_loop(), False)
                self.assertEqual(flow.clicked, ['开始循环', '委托'])

    def test_deadline_crossed_during_second_ocr_prevents_retry(self):
        for recovery in (False, True):
            with self.subTest(recovery=recovery):
                flow = Frames([home()])
                now = [0.0]
                flow.after_ocr = lambda: now.__setitem__(0, 11 if flow.index > 0 else 0)
                flow.task._loop_reset_recovery()
                if recovery:
                    flow.task._loop_reentry = {'attempts': {}, 'counted': False}
                with patch('src.tasks.NativeLoopMixin.time.monotonic', side_effect=lambda: now[0]):
                    result = (flow.task._loop_read_screen(10) if recovery else flow.task._loop_open_page(10))
                self.assertIsNone(result)
                self.assertEqual(flow.clicked, ['委托'])

    def test_deadline_and_cancellation_checked_immediately_before_retry(self):
        for recovery in (False, True):
            for cancel in (False, True):
                with self.subTest(recovery=recovery, cancel=cancel):
                    flow = Frames([home()])
                    now = [0.0]
                    flow.task._loop_reset_recovery()
                    if recovery:
                        flow.task._loop_reentry = {'attempts': {}, 'counted': False}

                    def wait(seconds):
                        if seconds == .01 and flow.clicked:
                            if cancel:
                                raise TaskDisabledException()
                            now[0] = 11

                    flow.task.sleep.side_effect = wait
                    with patch('src.tasks.NativeLoopMixin.time.monotonic', side_effect=lambda: now[0]):
                        call = lambda: (flow.task._loop_read_screen(10) if recovery else flow.task._loop_open_page(10))
                        if cancel:
                            with self.assertRaises(TaskDisabledException):
                                call()
                        else:
                            self.assertIsNone(call())
                    self.assertEqual(flow.clicked, ['委托'])

    def test_commission_daily_intel_purchase_task_does_not_block_loop_entry(self):
        real_commission = [
            Box(1085, 37, 108, 35, name='每日订单'),
            Box(460, 128, 163, 28, name='每日指标9/13'),
            Box(577, 683, 216, 33, name='每日指标：情报购买'),
            Box(577, 714, 320, 33, name='消耗坍塌晶条兑换情报拼图1次'),
            Box(60, 967, 94, 28, name='自主循环'),
        ]
        flow = Frames([home(), real_commission, loop_page(), summary(), summary()])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['委托', '自主循环', '开始循环', '确认'])

        # Split OCR box '情报购买' on commission page must not block loop entry either,
        # while a real '购买' / '确认购买' / '取消' modal control must still block.
        split_commission = [
            Box(1085, 37, 108, 35, name='每日订单'),
            Box(650, 683, 90, 33, name='情报购买'),
            Box(60, 967, 94, 28, name='自主循环'),
        ]
        flow = Frames([home(), split_commission, loop_page(), summary(), summary()])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['委托', '自主循环', '开始循环', '确认'])

        for modal in ('购买', '确认购买', '确认', '取消'):
            with self.subTest(modal=modal):
                blocked_flow = Frames([home(), [*real_commission, label(modal, .5, .5)]])
                self.assertIs(blocked_flow.task.auto_loop(), False)
                self.assertEqual(blocked_flow.clicked, ['委托'])

    def test_periodic_orders_tab_switches_back_to_daily_orders_for_native_loop(self):
        periodic_orders = [
            label('每日订单', .59, .05),
            label('周期订单', .70, .05),
            label('危途见证', .81, .05),
            label('扩编实练', .06, .14),
            label('首领挑战', .06, .24),
            label('峰值推定', .06, .34),
            label('逸趣导算', .06, .44),
            label('前往', .90, .35),
        ]
        flow = Frames([home(), periodic_orders, commission(), loop_page(), summary(), summary()])
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['委托', '每日订单', '自主循环', '开始循环', '确认'])

    def test_notice_reentry_from_periodic_orders_switches_to_daily_tab(self):
        periodic_orders = [
            label('每日订单', .59, .05),
            label('周期订单', .70, .05),
            label('扩编实练', .06, .14),
            label('首领挑战', .06, .24),
        ]
        flow = Frames([loop_page(), *notices(), home(), periodic_orders, commission(),
                       loop_page(), [label('循环进行中', .5, .93)], summary(), summary()])
        allow_notice_recovery(flow)
        self.assertIs(flow.task.auto_loop(), True)
        self.assertEqual(flow.clicked, ['开始循环', '委托', '每日订单', '自主循环', '确认'])


if __name__ == '__main__':
    unittest.main()
