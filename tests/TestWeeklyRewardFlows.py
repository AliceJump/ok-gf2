"""Weekly transitions with fresh OCR frames; no game, GUI, or real input."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ok import Box
from ok.task.exceptions import CaptureException, FinishedException, TaskDisabledException
from src.core.exceptions import SessionStopException

from src.tasks.daily.WeeklyTask import WeeklyTask


def text(name, x=.5, y=.5):
    return Box(round(x * 1920) - 35, round(y * 1080) - 10, 70, 20, name=name)


def boss(permission='1/1'):
    return [text('常规挑战', .81, .05), text('首领挑战', .12, .1),
            text('自律', .72, .93), text(permission, .86, .87)]


def prep(count='1', cost='1', *extra):
    return [text('自律准备', .5, .23), text('自律作战次数', .5, .37),
            text(count, .5, .42), text(cost, .5, .59),
            text('确认', .61, .74), text('取消', .39, .74), *extra]


def reward():
    return [text('获得道具', .5, .2), text('点击空白处关闭', .5, .9)]


def peak(claim=True, *extra):
    return [text('周期报酬', .5, .20),
            *([text('一键领取', .80, .85)] if claim else []), *extra]


def commission_home():
    return [text('委托', .73, .94), text('活动', .65, .94)]


def orders_daily():
    return [
        text('每日订单', .59, .05), text('周期订单', .70, .05), text('危途见证', .81, .05),
        text('每日指标：情报购买', .36, .44), text('消耗坍塌晶条兑换情报拼图1次', .39, .47),
    ]


def orders_periodic(card_title='扩编实练', *, boss_done='已挑战次数：0/3', hold='3/3', extra=()):
    boxes = [
        text('每日订单', .59, .05), text('周期订单', .70, .05),
        text('扩编实练', .06, .14), text('首领挑战', .06, .24),
        text(boss_done, .08, .265), text('峰值推定', .06, .34),
        text('逸趣导算', .06, .44),
        text(card_title, .25, .165),
        text('前往', .90, .355),
    ]
    if card_title == '常规挑战' and hold is not None:
        boxes.extend([text('持有', .875, .31), text(hold, .914, .31)])
    if card_title == '峰值推定':
        boxes.extend([
            text('周期报酬', .23, .326), text('35/35', .23, .361),
            text('极限峰值', .25, .501), text('前往', .906, .691),
        ])
    boxes.extend(extra)
    return boxes


MODAL_LABELS = ('系统提示', '温馨提示', '温馨提醒', '系统提示：领取失败',
                '请选择奖励', '请选择一项奖励', '请在以上奖励中选择1项',
                '开启', '下一个', '下一步')


class Frames:
    def __init__(self, frames, *, entry=True):
        self.frames, self.index, self.events = frames, -1, []
        executor = SimpleNamespace(scene=None, frame=None,
                                   method=SimpleNamespace(width=1920, height=1080))
        self.task = WeeklyTask(executor, None)
        self.task.config = dict(self.task.default_config)
        self.task.config['商店心愿单购买'] = False
        self.task.weekly_max_frames = 30
        self.task._read_weekly_state = Mock(return_value={'slots': {}})
        self.task._write_weekly_state = Mock()
        self.task.next_frame = Mock(side_effect=self.advance)
        self.task.ocr = Mock(side_effect=self.read)
        self.task.click = Mock(side_effect=lambda target, **kw: self.events.append(('click', self.index, target.name, round((target.y + target.height / 2) / 1080, 2))))
        for name in ('sleep', 'ensure_main', 'info_set', 'log_info', 'log_error',
                     'screenshot', 'swipe_relative', 'back'):
            setattr(self.task, name, Mock())
        if entry:
            self.task._weekly_entry = Mock(side_effect=lambda *args: self.task._weekly_read(args[1]))

    def advance(self):
        self.index += 1
        return self.index

    def read(self):
        if self.index < 0:
            raise AssertionError('fresh frame required')
        return self.frames[min(self.index, len(self.frames) - 1)]

    @property
    def clicked(self):
        return [item[2] for item in self.events]


class TestWeeklyRewardBoss(unittest.TestCase):
    def test_existing_zero_permission_and_4k_cost_prefix_need_two_clean_frames(self):
        for perm in ('0/1', '消耗0/1', '消耗 0/1'):
            with self.subTest(perm=perm):
                run = Frames([boss(perm)])
                self.assertTrue(run.task.boss_fast())
                self.assertEqual(run.task.next_frame.call_count, 2)
                self.assertEqual(run.clicked, [])
                run.task.ensure_main.assert_called_once()

    def test_plain_insufficient_permission_toast_does_not_abort_zero_permission_check(self):
        run = Frames([boss('消耗0/1') + [text('挑战权限数量不足', .50, .49)]])
        self.assertTrue(run.task.boss_fast())
        self.assertEqual(run.clicked, [])

    def test_success_needs_verified_count_result_and_zero_permission(self):
        run = Frames([boss(), prep(), prep(), prep(), reward(), boss('0/1'), boss('0/1')])
        with patch('src.tasks.WeeklyRewardMixin.weekly_max_control', return_value=text('最大次数')):
            self.assertTrue(run.task.boss_fast())
        self.assertEqual(run.clicked, ['自律', '最大次数', '确认', '点击空白处关闭'])
        self.assertFalse(run.task._weekly_consumption_pending)

    def test_delayed_close_does_not_lose_reward_title(self):
        run = Frames([boss(), prep(), prep(), prep(), [text('获得奖励')],
                      [text('点击空白处关闭', .5, .9)], boss('0/1')])
        with patch('src.tasks.WeeklyRewardMixin.weekly_max_control', return_value=text('最大次数')):
            self.assertTrue(run.task.boss_fast())
        self.assertEqual(run.clicked.count('点击空白处关闭'), 1)

    def test_changed_cost_never_confirms(self):
        run = Frames([boss(), prep('1', '2')])
        with patch('src.tasks.WeeklyRewardMixin.weekly_max_control', return_value=text('最大次数')):
            self.assertFalse(run.task.boss_fast())
        self.assertNotIn('确认', run.clicked)

    def test_second_count_frame_must_also_be_valid(self):
        run = Frames([boss(), prep(), prep(), prep('1', '2')])
        with patch('src.tasks.WeeklyRewardMixin.weekly_max_control', return_value=text('最大次数')):
            self.assertFalse(run.task.boss_fast())
        self.assertNotIn('确认', run.clicked)

    def test_interrupted_preparation_requires_two_new_consecutive_frames(self):
        for interruption in ([], [text('资源加载中')], [text('提示'), text('确认')]):
            with self.subTest(interruption=interruption):
                run = Frames([boss(), prep(), prep(), interruption, prep(), prep(),
                              reward(), boss('0/1')])
                with patch('src.tasks.WeeklyRewardMixin.weekly_max_control', return_value=text('最大次数')):
                    self.assertTrue(run.task.boss_fast())
                submitted = [index for _, index, name, _ in run.events if name == '确认']
                self.assertEqual(submitted, [5])

    def test_interrupted_zero_permissions_need_two_new_consecutive_frames(self):
        for interruption in ([], [text('资源加载中')]):
            with self.subTest(interruption=interruption):
                run = Frames([boss('0/1'), interruption, boss('0/1'), boss('0/1')])
                self.assertTrue(run.task.boss_fast())
                self.assertEqual(run.index, 3)

    def test_count_must_equal_maximum_permissions(self):
        run = Frames([boss('消耗3/1'), prep(), prep(), prep('3', '3'), prep('3', '3'),
                      reward(), boss('消耗0/1')])
        with patch('src.tasks.WeeklyRewardMixin.weekly_max_control', return_value=text('最大次数')):
            self.assertTrue(run.task.boss_fast())
        self.assertEqual(run.clicked.count('最大次数'), 2)
        self.assertEqual(run.clicked.count('确认'), 1)

    def test_three_tickets_uses_sweep_controls_slider_to_click_max_even_without_dialog_digits(self):
        from TestActivitySupplyControls import controls as slider_frame
        # Exact 2026-12-21 live boss preparation layout: reward header pushes inline
        # "自律作战次数：1" to y=0.481 and ticket icon hides the numeric cost next to "消耗".
        prep_inline_1 = [
            text('自律准备', .500, .259), text('自律作战次数：1', .499, .481),
            text('消耗', .482, .596),
            text('确认', .615, .713), text('取消', .405, .714),
        ]
        prep_inline_3 = [
            text('自律准备', .500, .259), text('自律作战次数：3', .499, .481),
            text('消耗', .482, .596),
            text('确认', .615, .713), text('取消', .405, .714),
        ]
        avail_img = slider_frame('available', 1918, 1053)
        max_img = slider_frame('max', 1918, 1053)
        seq = [
            (boss('消耗3/1'), None),
            (prep_inline_1, avail_img),
            (prep_inline_3, max_img),
            (prep_inline_3, max_img),
            (reward(), None),
            (boss('消耗0/1'), None),
            (boss('消耗0/1'), None),
        ]
        run = Frames([boxes for boxes, _ in seq])
        run.task.executor.method.width = 1918
        run.task.executor.method.height = 1053
        orig_advance = run.advance
        def advance_with_frame():
            idx = orig_advance()
            run.task.executor.frame = seq[min(idx, len(seq) - 1)][1]
            return idx
        run.task.next_frame.side_effect = advance_with_frame
        self.assertTrue(run.task.boss_fast())
        self.assertEqual(run.clicked, ['自律', '最大次数', '确认', '点击空白处关闭'])
        self.assertFalse(run.task._weekly_consumption_pending)

    def test_missing_template_does_not_guess_max_position(self):
        run = Frames([boss(), prep()])
        with patch('src.tasks.WeeklyRewardMixin.weekly_max_control', return_value=None):
            self.assertFalse(run.task.boss_fast())
        self.assertEqual(run.clicked, ['自律'])

    def test_submitted_stuck_modal_is_never_resubmitted(self):
        run = Frames([boss(), prep(), prep(), prep()])
        with patch('src.tasks.WeeklyRewardMixin.weekly_max_control', return_value=text('最大次数')):
            self.assertFalse(run.task.boss_fast())
        self.assertEqual(run.clicked.count('确认'), 1)
        self.assertTrue(run.task._weekly_consumption_pending)
        run.task.ensure_main.assert_not_called()

    def test_result_without_zero_permission_is_not_complete(self):
        run = Frames([boss(), prep(), prep(), prep(), reward(), boss()])
        with patch('src.tasks.WeeklyRewardMixin.weekly_max_control', return_value=text('最大次数')):
            self.assertFalse(run.task.boss_fast())
        self.assertEqual(run.clicked.count('自律'), 1)
        self.assertEqual(run.clicked.count('确认'), 1)

    def test_permission_zero_without_owned_result_is_not_complete(self):
        run = Frames([boss(), prep(), prep(), prep(), boss('0/1')])
        with patch('src.tasks.WeeklyRewardMixin.weekly_max_control', return_value=text('最大次数')):
            self.assertFalse(run.task.boss_fast())

    def test_denominator_wrong_ambiguous_and_off_region_are_unknown(self):
        for page in (boss('0/3'), boss('0/1') + [text('1/1', .84, .84)],
                     [text('常规挑战'), text('自律', .9, .9), text('0/1', .1, .1)]):
            with self.subTest(page=page):
                run = Frames([page])
                self.assertFalse(run.task.boss_fast())
                self.assertEqual(run.clicked, [])

    def test_payment_refill_dialog_blocks_background(self):
        for extra in ([text('是否购买挑战权限'), text('确认')],
                      [text('挑战权限数量不足'), text('确认'), text('取消')]):
            with self.subTest(extra=[b.name for b in extra]):
                run = Frames([boss('0/1') + extra])
                self.assertFalse(run.task.boss_fast())
                self.assertEqual(run.clicked, [])

    def test_generic_confirm_cannot_authorize_sweep(self):
        run = Frames([boss() + [text('提示'), text('确认')]])
        self.assertFalse(run.task.boss_fast())
        self.assertEqual(run.clicked, [])

    def test_foreground_system_or_choice_modal_vetoes_zero_permission(self):
        for label in MODAL_LABELS:
            with self.subTest(label=label):
                run = Frames([boss('0/1') + [text(label)]])
                self.assertFalse(run.task.boss_fast())
                self.assertEqual(run.clicked, [])
                run.task.ensure_main.assert_not_called()

    def test_foreground_modal_cannot_authorize_background_preparation(self):
        for label in MODAL_LABELS:
            with self.subTest(label=label):
                run = Frames([boss(), prep(), prep(), prep('1', '1', text(label))])
                with patch('src.tasks.WeeklyRewardMixin.weekly_max_control', return_value=text('最大次数')):
                    self.assertFalse(run.task.boss_fast())
                self.assertEqual(run.clicked, ['自律', '最大次数'])

    def test_zero_permission_after_modal_needs_two_new_clean_frames(self):
        run = Frames([boss('0/1'), boss('0/1') + [text('系统提示')],
                      boss('0/1'), boss('0/1')])
        self.assertTrue(run.task.boss_fast())
        self.assertEqual(run.index, 3)


class TestWeeklyRewardPeak(unittest.TestCase):
    def test_auto_popup_reward_then_empty_confirmed(self):
        run = Frames([peak(), reward(), peak(False)])
        self.assertTrue(run.task.peak_estimate_tion())
        self.assertEqual(run.clicked, ['一键领取', '点击空白处关闭'])

    def test_peak_popup_with_row_claim_buttons_prefers_bulk_claim_all(self):
        # Exact 2026-12-21 live capture layout: row 3's 领取 at y=0.700 overlaps the
        # bottom ROI alongside 一键领取 at y=0.773. Must click 一键领取 without aborting.
        live_popup = [
            text('周期报酬', .499, .201),
            text('领取', .747, .446),
            text('领取', .747, .573),
            text('领取', .747, .700),
            text('一键领取', .736, .773),
        ]
        run = Frames([live_popup, reward(), peak(False)])
        self.assertTrue(run.task.peak_estimate_tion())
        self.assertEqual(run.clicked, ['一键领取', '点击空白处关闭'])

    def test_first_visit_auto_popup_completes_when_modal_auto_closes_after_reward(self):
        # First weekly entry auto-opens 周期报酬; after claiming and closing the
        # reward banner, returning straight to the main peak page completes
        # without re-opening the lower-left 周期报酬 button.
        peak_home = [text('周期报酬', .15, .85), text('常规峰值', .80, .85)]
        run = Frames([peak(), reward(), peak_home])
        self.assertTrue(run.task.peak_estimate_tion())
        self.assertEqual(run.clicked, ['一键领取', '点击空白处关闭'])

    def test_first_visit_centered_claim_button_succeeds_without_reopening(self):
        centered_popup = [text('周期报酬', .50, .20), text('领取', .50, .78)]
        peak_home = [text('周期报酬', .15, .85), text('极限峰值', .85, .85)]
        run = Frames([centered_popup, reward(), peak_home])
        self.assertTrue(run.task.peak_estimate_tion())
        self.assertEqual(run.clicked, ['领取', '点击空白处关闭'])

    def test_subsequent_visit_opens_periodic_reward_entry(self):
        page = [text('周期报酬', .15, .85), text('极限峰值', .85, .85)]
        run = Frames([page, peak(False)])
        self.assertTrue(run.task.peak_estimate_tion())
        self.assertEqual(run.clicked, ['周期报酬'])

    def test_empty_popup_needs_three_clean_frames(self):
        run = Frames([peak(False)])
        self.assertTrue(run.task.peak_estimate_tion())
        self.assertEqual(run.task.next_frame.call_count, 3)

    def test_incorrect_title_location_is_not_empty_reward_popup(self):
        run = Frames([[text('周期报酬', .1, .1)]])
        self.assertFalse(run.task.peak_estimate_tion())

    def test_claim_retries_on_fresh_frames_then_reward(self):
        run = Frames([peak(), peak(), peak(), reward(), peak(False)])
        self.assertTrue(run.task.peak_estimate_tion())
        self.assertEqual(run.clicked.count('一键领取'), 3)
        self.assertEqual([i for _, i, value, _ in run.events if value == '一键领取'], [0, 1, 2])

    def test_stuck_claim_four_clicks_is_failure(self):
        run = Frames([peak()])
        self.assertFalse(run.task.peak_estimate_tion())
        self.assertEqual(run.clicked, ['一键领取'] * 4)

    def test_missing_reward_after_claim_cannot_be_empty_success(self):
        run = Frames([peak(), peak(False)])
        self.assertFalse(run.task.peak_estimate_tion())

    def test_earlier_reward_cannot_prove_second_claim(self):
        run = Frames([peak(), reward(), peak(), peak(False)])
        self.assertFalse(run.task.peak_estimate_tion())

    def test_reward_exchange_token_name_is_not_purchase_dialog(self):
        run = Frames([peak(), reward() + [text('兑换凭条')], peak(False)])
        self.assertTrue(run.task.peak_estimate_tion())

    def test_unrelated_reward_before_claim_does_not_prove_later_claim(self):
        run = Frames([reward(), peak(), peak(False)])
        self.assertFalse(run.task.peak_estimate_tion())

    def test_unknown_popup_vetoes_background_empty(self):
        run = Frames([peak(False, text('提示'), text('确认'))])
        self.assertFalse(run.task.peak_estimate_tion())
        self.assertEqual(run.clicked, [])

    def test_foreground_system_or_choice_modal_vetoes_empty_periodic_rewards(self):
        for label in MODAL_LABELS:
            with self.subTest(label=label):
                run = Frames([peak(False, text(label))])
                self.assertFalse(run.task.peak_estimate_tion())
                self.assertEqual(run.clicked, [])
                run.task.ensure_main.assert_not_called()

    def test_foreground_system_or_choice_modal_blocks_claim(self):
        for label in MODAL_LABELS:
            with self.subTest(label=label):
                run = Frames([peak(True, text(label))])
                self.assertFalse(run.task.peak_estimate_tion())
                self.assertEqual(run.clicked, [])

    def test_empty_observations_restart_after_modal_disappears(self):
        run = Frames([peak(False), peak(False), peak(False, text('请选择奖励')),
                      peak(False), peak(False), peak(False)])
        self.assertTrue(run.task.peak_estimate_tion())
        self.assertEqual(run.index, 5)

    def test_ambiguous_claim_is_not_clicked(self):
        run = Frames([peak(True, text('一键领取', .7, .8))])
        self.assertFalse(run.task.peak_estimate_tion())
        self.assertEqual(run.clicked, [])

    def test_does_not_start_extreme_battle(self):
        run = Frames([[text('极限峰值', .9, .9), text('开始作战', .9, .8), text('01')]])
        self.assertFalse(run.task.peak_estimate_tion())
        self.assertEqual(run.clicked, [])


class TestWeeklyRewardEntryAndReporting(unittest.TestCase):
    def test_commission_orders_skips_boss_immediately_when_zero_remaining(self):
        run = Frames([
            commission_home(),
            orders_daily(),
            orders_periodic('扩编实练', boss_done='已挑战次数：3/3'),
            orders_periodic('常规挑战', boss_done='已挑战次数：3/3', hold='0/3'),
            orders_periodic('常规挑战', boss_done='已挑战次数：3/3', hold='0/3'),
        ], entry=False)
        self.assertTrue(run.task.boss_fast())
        self.assertEqual(run.clicked, ['委托', '周期订单', '首领挑战'])

    def test_commission_orders_handles_split_boss_count_and_navigates_when_available(self):
        run = Frames([
            commission_home(),
            orders_daily(),
            orders_periodic('扩编实练', boss_done='已挑战次数：0/3'),
            orders_periodic('常规挑战', boss_done='已挑战次数：0/3', hold='3/3'),
            boss('消耗0/1'),
            boss('消耗0/1'),
        ], entry=False)
        self.assertTrue(run.task.boss_fast())
        self.assertEqual(run.clicked, ['委托', '周期订单', '首领挑战', '前往'])

    def test_commission_orders_clicks_top_card_go_for_peak_never_extreme_peak(self):
        run = Frames([
            commission_home(),
            orders_daily(),
            orders_periodic('扩编实练'),
            orders_periodic('峰值推定'),
            peak(False),
            peak(False),
            peak(False),
        ], entry=False)
        self.assertTrue(run.task.peak_estimate_tion())
        self.assertEqual(run.clicked, ['委托', '周期订单', '峰值推定', '前往'])
        go_y = [item[3] for item in run.events if item[2] == '前往']
        self.assertEqual(len(go_y), 1)
        self.assertLess(go_y[0], 0.44)

    def test_modal_in_front_of_target_cannot_complete_route(self):
        for label, operation, page in (('首领挑战', 'boss_fast', boss('0/1')),
                                       ('峰值推定', 'peak_estimate_tion', peak(False))):
            with self.subTest(label=label):
                run = Frames([page + [text('系统提示')]], entry=False)
                self.assertFalse(getattr(run.task, operation)())
                self.assertEqual(run.clicked, [])
                self.assertIn('未进入', run.task.log_error.call_args.args[0])

    def test_done_home_uses_remaining_deadline(self):
        run = Frames([])
        with patch('src.tasks.WeeklyRewardMixin.time.monotonic', return_value=73):
            self.assertTrue(run.task._weekly_done('测试', '已完成', 120))
        run.task.ensure_main.assert_called_once_with(time_out=47)

    def test_expired_done_does_not_navigate_or_report_success(self):
        run = Frames([])
        with patch('src.tasks.WeeklyRewardMixin.time.monotonic', return_value=120):
            self.assertFalse(run.task._weekly_done('测试', '已完成', 120))
        run.task.ensure_main.assert_not_called()

    def test_slow_home_return_cannot_report_past_deadline_success(self):
        run = Frames([])
        with patch('src.tasks.WeeklyRewardMixin.time.monotonic', side_effect=[110, 121]):
            self.assertFalse(run.task._weekly_done('测试', '已完成', 120))
        run.task.ensure_main.assert_called_once_with(time_out=10)

    def test_slow_ocr_past_deadline_never_clicks(self):
        run = Frames([boss('0/1')], entry=False)
        with patch('src.tasks.WeeklyRewardMixin.time.monotonic', side_effect=[0, 0, 0, 121]):
            self.assertFalse(run.task.boss_fast())
        self.assertEqual(run.clicked, [])

    def test_cancel_and_capture_propagate_without_recovery(self):
        for error in (TaskDisabledException, FinishedException, CaptureException, SessionStopException):
            with self.subTest(error=error):
                run = Frames([])
                run.task.boss_fast = Mock(side_effect=error())
                run.task.peak_estimate_tion = Mock()
                with self.assertRaises(error):
                    run.task.run()
                run.task.peak_estimate_tion.assert_not_called()
                run.task.ensure_main.assert_not_called()

    def test_session_stop_during_recovery_preserves_interruption(self):
        run = Frames([])
        run.task.boss_fast = Mock(return_value=False)
        run.task.ensure_main.side_effect = SessionStopException('战斗回合')
        run.task.peak_estimate_tion = Mock()
        with self.assertRaises(SessionStopException):
            run.task.run()
        run.task.ensure_main.assert_called_once()
        run.task.peak_estimate_tion.assert_not_called()

    def test_ordinary_failure_continues_but_summary_remains_failed(self):
        run = Frames([])
        run.task.boss_fast = Mock(return_value=False)
        run.task.peak_estimate_tion = Mock(return_value=True)
        with self.assertRaisesRegex(RuntimeError, '首领挑战'):
            run.task.run()
        self.assertEqual(run.task.module_results, {
            '商店心愿单购买': 'skipped', '首领挑战': 'failed', '峰值推定': 'completed',
        })
        run.task.ensure_main.assert_called_once()

    def test_none_is_not_completion(self):
        run = Frames([])
        run.task.boss_fast = Mock(return_value=None)
        run.task.peak_estimate_tion = Mock(return_value=True)
        with self.assertRaises(RuntimeError):
            run.task.run()

    def test_unconfirmed_sweep_blocks_later_pages(self):
        run = Frames([])
        def pending():
            run.task._weekly_consumption_pending = True
            return False
        run.task.boss_fast = Mock(side_effect=pending)
        run.task.peak_estimate_tion = Mock()
        with self.assertRaises(RuntimeError):
            run.task.run()
        run.task.peak_estimate_tion.assert_not_called()
        run.task.ensure_main.assert_not_called()

    def test_all_selected_true_or_skipped_is_success(self):
        run = Frames([])
        run.task.boss_fast = Mock(return_value=True)
        run.task.peak_estimate_tion = Mock(return_value=True)
        run.task.run()
        self.assertEqual(run.task.module_results['首领挑战'], 'completed')
        self.assertEqual(run.task.module_results['峰值推定'], 'completed')

    def test_repeated_stalled_weekly_click_triggers_menu_recovery_on_third_attempt(self):
        run = Frames([
            commission_home(),
            orders_periodic('扩编实练'),
            orders_periodic('扩编实练'),
            orders_periodic('扩编实练'),
            orders_periodic('常规挑战', boss_done='已挑战次数：3/3', hold='0/3'),
            orders_periodic('常规挑战', boss_done='已挑战次数：3/3', hold='0/3'),
        ], entry=False)
        recover = Mock(return_value=True)
        run.task.executor.interaction = SimpleNamespace(recover_stalled_menu=recover)
        self.assertTrue(run.task.boss_fast())
        recover.assert_called_once_with()
        self.assertEqual(run.clicked, ['委托', '首领挑战', '首领挑战', '首领挑战'])


if __name__ == '__main__':
    unittest.main()
