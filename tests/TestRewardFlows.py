"""Reward state transitions using OCR frame sequences; no GUI or game input."""

import itertools
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ok import Box
from ok.task.exceptions import FinishedException, TaskDisabledException

from src.tasks.DailyTask import DailyTask
from src.tasks.daily.SupplementalRewardTask import SupplementalRewardTask


def text_box(text, x=0.5, y=0.5):
    """Make an OCR result centered at a relative screen position."""
    return Box(round(x * 1920) - 40, round(y * 1080) - 10, 80, 20, name=text)


def executor_stub():
    return SimpleNamespace(scene=None, method=SimpleNamespace(width=1920, height=1080))


def support_page(amount='2,000 / 50,000', *, claim=True):
    boxes = [text_box('个人信息', 0.15, 0.1), text_box('助战人形', 0.35, 0.56)]
    if amount is not None:
        boxes.append(text_box(amount, 0.35, 0.74))
    if claim:
        boxes.append(text_box('领取', 0.55, 0.74))
    return boxes


def blessing_page(*extra):
    return [text_box('每日祝福次数', 0.1, 0.92), *extra]


def reward_popup():
    return [text_box('获得道具', 0.5, 0.15), text_box('点击空白处关闭', 0.5, 0.9)]


BLESS = text_box('一键祝福', 0.85, 0.9)
FLOW_NAMES = ('collect_mail_rewards', 'collect_support_rewards', 'collect_friend_blessings')
OCR_FLOW_NAMES = FLOW_NAMES[1:]
OPTIONS = ('邮件', '助战奖励', '动态祝福')


class RewardFrames:
    """Advance screenshots only on next_frame, repeating the final stuck frame."""

    def __init__(self, frames):
        self.frames = frames or [[]]
        self.index = -1
        self.events = []
        self.task = SupplementalRewardTask(executor_stub(), None)
        self.task.config = dict(self.task.default_config)
        self.task.is_adb = Mock(return_value=False)
        self.task.next_frame = Mock(side_effect=self.advance)
        self.task.ocr = Mock(side_effect=self.read)
        self.task.click = Mock(side_effect=lambda box, **kw: self.events.append(('click', self.index, box.name)))
        self.task.send_key = Mock(side_effect=lambda key, **kw: self.events.append(('key', key)))
        self.task.ensure_main = Mock(side_effect=lambda **kw: self.events.append(('home', self.index)))
        for name in ('sleep', 'log_info', 'log_error', 'info_set', 'screenshot'):
            setattr(self.task, name, Mock())

    def advance(self):
        self.index += 1
        self.events.append(('frame', self.index))
        return self.index

    def read(self):
        if self.index < 0:
            raise AssertionError('OCR must follow a fresh frame')
        self.events.append(('ocr', self.index))
        return self.frames[min(self.index, len(self.frames) - 1)]

    @property
    def clicked_names(self):
        return [call.args[0].name for call in self.task.click.call_args_list]


class TestRewardFlows(unittest.TestCase):


    def assert_failed(self, harness, flow_name):
        self.assertIs(getattr(harness.task, flow_name)(), False)
        harness.task.screenshot.assert_called_once()
        harness.task.log_error.assert_called_once()
        self.assertEqual(harness.task.ensure_main.call_count, 1)
        self.assertEqual(harness.task.next_frame.call_count, harness.task.reward_max_frames)
        self.assertEqual(harness.task.ocr.call_count, harness.task.next_frame.call_count)


    def test_support_and_blessing_no_feedback_do_not_repeat_claim(self):
        cases = (('collect_support_rewards', support_page(), '领取'),
                 ('collect_friend_blessings', blessing_page(BLESS), '一键祝福'))
        for flow_name, stuck_frame, expected in cases:
            with self.subTest(flow=flow_name):
                harness = RewardFrames([stuck_frame])
                self.assert_failed(harness, flow_name)
                self.assertEqual(harness.clicked_names, [expected])

    def test_closing_popup_without_return_to_known_page_is_not_success(self):
        pages = (support_page(), blessing_page(BLESS))
        for flow_name, page in zip(OCR_FLOW_NAMES, pages):
            with self.subTest(flow=flow_name):
                harness = RewardFrames([page, reward_popup(), []])
                self.assert_failed(harness, flow_name)
                self.assertEqual(harness.task.click.call_count, 2)

    def test_generic_close_popup_is_not_proof_of_rewards(self):
        pages = (support_page(), blessing_page(BLESS))
        for flow_name, page in zip(OCR_FLOW_NAMES, pages):
            for title in ('提示', '领取失败'):
                with self.subTest(flow=flow_name, title=title):
                    popup = [text_box(title, 0.5, 0.15), text_box('点击空白处关闭', 0.5, 0.9)]
                    harness = RewardFrames([page, popup, page])
                    self.assert_failed(harness, flow_name)
                    self.assertEqual(harness.task.click.call_count, 2)

    def test_reward_title_before_claim_is_not_proof_of_new_rewards(self):
        pages = (support_page(), blessing_page(BLESS))
        for flow_name, page in zip(OCR_FLOW_NAMES, pages):
            with self.subTest(flow=flow_name):
                harness = RewardFrames([page + [text_box('获得奖励', 0.5, 0.15)],
                                        [text_box('点击空白处关闭', 0.5, 0.9)], page])
                self.assert_failed(harness, flow_name)
                self.assertEqual(harness.task.click.call_count, 2)


    def test_support_confirms_profile_before_claiming_positive_income(self):
        unconfirmed = support_page()[1:]
        harness = RewardFrames([unconfirmed, support_page(), reward_popup(), support_page('0/50000')])
        self.assertIs(harness.task.collect_support_rewards(), True)
        self.assertEqual(harness.events[:2], [('home', -1), ('key', 'esc')])
        self.assertEqual(harness.clicked_names, ['领取', '点击空白处关闭'])
        self.assertIn(('click', 1, '领取'), harness.events)
        self.assertEqual(harness.task.ensure_main.call_count, 2)

    def test_zero_support_income_is_complete_without_clicking(self):
        harness = RewardFrames([support_page('0 / 50,000')])
        self.assertIs(harness.task.collect_support_rewards(), True)
        harness.task.click.assert_not_called()
        self.assertEqual(harness.task.ensure_main.call_count, 2)

    def test_partial_support_reward_does_not_complete_until_balance_is_zero(self):
        harness = RewardFrames([support_page(), reward_popup(), support_page('1,000/50,000'),
                                support_page('0/50,000')])
        self.assertIs(harness.task.collect_support_rewards(), True)
        self.assertEqual(harness.clicked_names, ['领取', '点击空白处关闭'])
        self.assertEqual(harness.events[-1], ('home', 3))

    def test_support_popup_and_profile_return_do_not_prove_full_collection(self):
        for final in (support_page('1,000/50,000'), support_page(None),
                      [text_box('个人信息', 0.15, 0.1)]):
            with self.subTest(final=[box.name for box in final]):
                harness = RewardFrames([support_page(), reward_popup(), final])
                self.assert_failed(harness, 'collect_support_rewards')
                self.assertEqual(harness.clicked_names, ['领取', '点击空白处关闭'])

    def test_support_empty_text_requires_current_profile_and_support_panel(self):
        for final in ([text_box('暂无可领取奖励')],
                      [text_box('个人信息', 0.15, 0.1), text_box('暂无可领取奖励')]):
            with self.subTest(final=[box.name for box in final]):
                harness = RewardFrames([support_page(claim=False), final])
                self.assert_failed(harness, 'collect_support_rewards')
                harness.task.click.assert_not_called()

    def test_support_refuses_missing_or_unproven_income(self):
        invalid_frames = {
            'no counter': support_page(None),
            'no support label': [box for box in support_page() if box.name != '助战人形'],
            'no profile': support_page()[1:],
            'malformed amount': support_page('O/50000'),
            'invalid zero capacity': support_page('0/0'),
            'zero on unknown page': [text_box('0/50000', 0.35, 0.74)],
        }
        for label, frame in invalid_frames.items():
            with self.subTest(case=label):
                harness = RewardFrames([frame])
                self.assert_failed(harness, 'collect_support_rewards')
                harness.task.click.assert_not_called()

    def test_support_rejects_claim_or_counter_outside_observed_panel(self):
        for target in ('领取', '2,000 / 50,000'):
            with self.subTest(target=target):
                frame = [text_box(box.name, 0.9, 0.2) if box.name == target else box
                         for box in support_page()]
                harness = RewardFrames([frame])
                self.assert_failed(harness, 'collect_support_rewards')
                harness.task.click.assert_not_called()

    def test_blessing_opens_tab_then_requires_daily_counter_before_click(self):
        tab = text_box('动态', 0.85, 0.05)
        harness = RewardFrames([[BLESS], [tab, BLESS], blessing_page(BLESS),
                                reward_popup(), blessing_page(text_box('3/3', 0.25, 0.92))])
        self.assertIs(harness.task.collect_friend_blessings(), True)
        self.assertEqual(harness.events[:2], [('home', -1), ('key', '`')])
        self.assertEqual(harness.clicked_names, ['动态', '一键祝福', '点击空白处关闭'])
        self.assertIn(('click', 2, '一键祝福'), harness.events)
        self.assertEqual(harness.task.ensure_main.call_count, 2)

    def test_blessing_without_confirmed_page_never_clicks_claim(self):
        harness = RewardFrames([[BLESS, text_box('暂无动态')]])
        self.assert_failed(harness, 'collect_friend_blessings')
        harness.task.click.assert_not_called()

    def test_blessing_empty_on_confirmed_page_completes_without_click(self):
        harness = RewardFrames([blessing_page(text_box('今日祝福次数已用尽'))])
        self.assertIs(harness.task.collect_friend_blessings(), True)
        harness.task.click.assert_not_called()

    def test_full_blessing_count_returns_home_without_clicking_gray_button(self):
        frames = (
            [text_box('每日祝福次数 3 / 3', 0.1, 0.92), BLESS],
            blessing_page(text_box('3 / 3', 0.25, 0.92), BLESS),
        )
        for frame in frames:
            with self.subTest(text=[box.name for box in frame]):
                harness = RewardFrames([frame])
                self.assertIs(harness.task.collect_friend_blessings(), True)
                harness.task.click.assert_not_called()
                self.assertEqual(harness.task.ensure_main.call_count, 2)
                harness.task.info_set.assert_any_call('动态祝福', '今日祝福次数已满')

    def test_full_blessing_counter_handles_ascii_and_chinese_thousands_separators(self):
        for count in ('1,000 / 1,000', '1，000 / 1，000', '1,000 / 1，000', '1000 / 1,000'):
            for combined in (False, True):
                with self.subTest(count=count, combined=combined):
                    frame = ([text_box('每日祝福次数 ' + count, 0.1, 0.92), BLESS] if combined
                             else blessing_page(text_box(count, 0.25, 0.92), BLESS))
                    harness = RewardFrames([frame])
                    self.assertIs(harness.task.collect_friend_blessings(), True)
                    harness.task.click.assert_not_called()

    def test_counter_fragments_and_malformed_separators_cannot_prove_completion(self):
        for count in ('1,003/3,000', '1，003/3，000', '1,000/2,000',
                      '1,00/1,00', '3,/3,', '3.3/3', '1/3/3'):
            for combined in (False, True):
                with self.subTest(count=count, combined=combined):
                    frame = ([text_box('每日祝福次数 ' + count, 0.1, 0.92)] if combined
                             else blessing_page(text_box(count, 0.25, 0.92)))
                    harness = RewardFrames([frame])
                    self.assert_failed(harness, 'collect_friend_blessings')
                    harness.task.click.assert_not_called()

    def test_partial_blessing_popup_does_not_prove_daily_completion(self):
        for final in (blessing_page(text_box('1/3', 0.25, 0.92), BLESS), blessing_page()):
            with self.subTest(final=[box.name for box in final]):
                harness = RewardFrames([blessing_page(BLESS), reward_popup(), final])
                self.assert_failed(harness, 'collect_friend_blessings')
                self.assertEqual(harness.clicked_names, ['一键祝福', '点击空白处关闭'])

    def test_partial_blessing_waits_for_full_counter_without_clicking_again(self):
        harness = RewardFrames([blessing_page(BLESS), reward_popup(),
                                blessing_page(text_box('1/3', 0.25, 0.92)),
                                blessing_page(text_box('3/3', 0.25, 0.92))])
        self.assertIs(harness.task.collect_friend_blessings(), True)
        self.assertEqual(harness.clicked_names, ['一键祝福', '点击空白处关闭'])
        self.assertEqual(harness.events[-1], ('home', 3))

    def test_blessing_empty_state_after_leaving_page_is_not_completion(self):
        harness = RewardFrames([blessing_page(), [text_box('已全部祝福')]])
        self.assert_failed(harness, 'collect_friend_blessings')
        harness.task.click.assert_not_called()

    def test_individual_blessing_buttons_do_not_trigger_an_unverified_new_flow(self):
        harness = RewardFrames([blessing_page(text_box('1/3', 0.25, 0.92),
                                             text_box('祝福', 0.85, 0.45),
                                             text_box('祝福', 0.85, 0.65))])
        self.assert_failed(harness, 'collect_friend_blessings')
        harness.task.click.assert_not_called()

    def test_completed_background_counter_does_not_bypass_an_open_reward_popup(self):
        cases = (('collect_support_rewards', support_page(), support_page('0/50,000')),
                 ('collect_friend_blessings', blessing_page(BLESS),
                  blessing_page(text_box('3/3', 0.25, 0.92))))
        for flow_name, initial, completed in cases:
            with self.subTest(flow=flow_name):
                harness = RewardFrames([initial, completed + reward_popup(), completed])
                self.assertIs(getattr(harness.task, flow_name)(), True)
                self.assertEqual(harness.clicked_names[-1], '点击空白处关闭')
                self.assertEqual(harness.events[-1], ('home', 2))

    def test_zero_blessing_denominator_is_not_a_completed_day(self):
        for count in ('0/0', '3/0'):
            for combined in (False, True):
                with self.subTest(count=count, combined=combined):
                    frame = ([text_box('每日祝福次数 ' + count, 0.1, 0.92)] if combined
                             else blessing_page(text_box(count, 0.25, 0.92)))
                    harness = RewardFrames([frame])
                    self.assert_failed(harness, 'collect_friend_blessings')
                    harness.task.click.assert_not_called()

    def test_incomplete_blessing_count_is_not_claimed_as_completed(self):
        for count in ('0/3', '2/3'):
            for combined in (False, True):
                with self.subTest(count=count, combined=combined):
                    frame = ([text_box('每日祝福次数 ' + count, 0.1, 0.92), BLESS] if combined
                             else blessing_page(text_box(count, 0.25, 0.92), BLESS))
                    harness = RewardFrames([frame])
                    self.assert_failed(harness, 'collect_friend_blessings')
                    self.assertEqual(harness.clicked_names, ['一键祝福'])

    def test_full_count_on_unverified_page_or_outside_panel_cannot_complete(self):
        frames = (
            [text_box('3/3', 0.25, 0.92)],
            [text_box('每日祝福次数 3/3', 0.1, 0.2)],
            [text_box('每日祝福次数', 0.1, 0.2), text_box('3/3', 0.25, 0.92)],
            blessing_page(text_box('3/3', 0.85, 0.92)),
            blessing_page(text_box('3/3', 0.25, 0.2)),
        )
        for frame in frames:
            with self.subTest(text=[(box.name, box.x, box.y) for box in frame]):
                harness = RewardFrames([frame])
                self.assert_failed(harness, 'collect_friend_blessings')
                harness.task.click.assert_not_called()

    def test_full_count_after_leaving_blessing_page_does_not_complete(self):
        harness = RewardFrames([blessing_page(), [text_box('3/3', 0.25, 0.92)]])
        self.assert_failed(harness, 'collect_friend_blessings')
        harness.task.click.assert_not_called()

    def test_stuck_dynamic_tab_is_not_clicked_repeatedly(self):
        harness = RewardFrames([[text_box('动态', 0.85, 0.05)]])
        self.assert_failed(harness, 'collect_friend_blessings')
        self.assertEqual(harness.clicked_names, ['动态'])

    def test_elapsed_timeout_stops_before_next_capture(self):
        for flow_name in OCR_FLOW_NAMES:
            with self.subTest(flow=flow_name):
                harness = RewardFrames([[]])
                with patch('src.tasks.RewardMixin.time.monotonic', side_effect=[0, 36]):
                    self.assertIs(getattr(harness.task, flow_name)(), False)
                harness.task.next_frame.assert_not_called()
                harness.task.click.assert_not_called()
                harness.task.screenshot.assert_called_once()

    def test_cancellation_propagates_unchanged_in_each_flow(self):
        pages = (support_page(), blessing_page(BLESS))
        for flow_name, page in zip(OCR_FLOW_NAMES, pages):
            for exception_type in (TaskDisabledException, FinishedException):
                for operation in ('ensure_main', 'send_key', 'next_frame', 'ocr', 'click', 'sleep'):
                    with self.subTest(flow=flow_name, error=exception_type.__name__, operation=operation):
                        harness = RewardFrames([page])
                        cancellation = exception_type()
                        getattr(harness.task, operation).side_effect = cancellation
                        with self.assertRaises(exception_type) as raised:
                            getattr(harness.task, flow_name)()
                        self.assertIs(raised.exception, cancellation)
                        harness.task.screenshot.assert_not_called()
                        harness.task.log_error.assert_not_called()


class TestDailyBattleRequirement(unittest.TestCase):
    def requires_battle(self, config):
        return DailyTask.requires_auto_battle(SimpleNamespace(config=config))

    def test_reward_and_noncombat_selections_do_not_require_auto_battle(self):
        config = {name: True for name in ('邮件', '助战奖励', '动态祝福', '情报和战前补给',
                                         '活动层', '购买免费礼包', '领任务',
                                         '大月卡', '探索领取', '社区每日')}
        config.update({'体力本': '军备解析', '尘烟': True, '刷钱本': True})
        self.assertFalse(self.requires_battle(config))

    def test_each_enabled_combat_parent_requires_confirmation(self):
        for name in ('活动自律', '班组', '闪耀星愿', '自动刷体力', '竞技场', '自主循环'):
            with self.subTest(task=name):
                self.assertTrue(self.requires_battle({name: True, '尘烟': False, '刷钱本': False}))

    def test_inactive_child_settings_do_not_enable_combat(self):
        for config in ({'班组': False, '尘烟': True},
                       {'自动刷体力': False, '刷钱本': True, '体力本': '定向'},
                       {'公共区/调度室': True, '自主循环': False}):
            with self.subTest(config=config):
                self.assertFalse(self.requires_battle(config))

    def test_auto_loop_requires_confirmation_independently_of_removed_parent(self):
        for config in ({'自主循环': True},
                       {'自主循环': True, '公共区/调度室': False},
                       {'自主循环': True, '自动刷体力': False, '竞技场': False, '班组': False}):
            with self.subTest(config=config):
                self.assertTrue(self.requires_battle(config))

    def test_unconfirmed_standalone_loop_stops_before_navigation_or_start(self):
        task = DailyTask(executor_stub(), None)
        task.config = {'自主循环': True, '公共区/调度室': False,
                       '已确认启用游戏内全局自动功能': False}
        task.ensure_main = Mock()
        task.auto_loop = Mock()
        with self.assertRaisesRegex(Exception, '全局自动战斗'):
            task.run()
        task.ensure_main.assert_not_called()
        task.auto_loop.assert_not_called()

    def test_reward_only_daily_run_bypasses_confirmation(self):
        task = DailyTask(executor_stub(), None)
        task.config = {'邮件': True, '助战奖励': True, '动态祝福': True}
        task.ensure_main = Mock()
        task.log_info = Mock()
        task.confirm_auto_battle_up = Mock(side_effect=AssertionError('Rewards do not need auto battle'))
        for name in ('mail', 'collect_support_rewards', 'collect_friend_blessings'):
            setattr(task, name, Mock(return_value=True))
        task.run()
        task.confirm_auto_battle_up.assert_not_called()
        task.mail.assert_called_once()
        task.collect_support_rewards.assert_called_once()
        task.collect_friend_blessings.assert_called_once()

    def test_unconfirmed_combat_daily_run_stops_before_game_actions(self):
        task = DailyTask(executor_stub(), None)
        task.config = {'活动自律': True, '已确认启用游戏内全局自动功能': False}
        task.ensure_main = Mock()
        task.activity = Mock()
        with self.assertRaisesRegex(Exception, '全局自动战斗'):
            task.run()
        task.ensure_main.assert_not_called()
        task.activity.assert_not_called()


if __name__ == '__main__':
    unittest.main()
