"""Optional non-loop rewards: isolated configuration and no unrelated inputs."""

from copy import deepcopy
import itertools
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ok.task.exceptions import TaskDisabledException

from src.tasks.DailyTask import DailyTask
from src.tasks.daily.DailyRoutineTask import DailyRoutineTask
from src.tasks.daily.PassRewardTask import PassRewardTask
from src.tasks.daily.SupplementalRewardTask import SupplementalRewardTask
from TestDailyModules import MODULE_IDS, RoutineScenario
from TestRewardMailRetry import CLAIM, MailHarness


OPTIONS = ('邮件', '助战奖励', '每日免费礼包', '每周免费礼包')
FORBIDDEN = ('shopping', 'buy_others',
             'collect_friend_blessings', 'run_native_loop', 'dispatch',
             'claim_quest', 'guild', 'arena', 'battle', 'explore_claim')


def make_task():
    task = SupplementalRewardTask(SimpleNamespace(scene=None, current_task=None), None)
    task.config = deepcopy(task.default_config)
    for name in ('sleep', 'ensure_main', 'log_info', 'log_error', 'screenshot'):
        setattr(task, name, Mock())
    task.ensure_main.return_value = True
    task.collect_mail_rewards = Mock(return_value=True)
    task.collect_support_rewards = Mock(return_value=True)
    task.collect_free_shop_gifts = Mock(return_value=True)
    for name in FORBIDDEN + ('click', 'send_key', 'ocr', 'next_frame'):
        setattr(task, name, Mock(side_effect=AssertionError('Unexpected operation: ' + name)))
    return task


class TestDailySupplementalRewards(unittest.TestCase):
    def test_no_mailbox_and_missing_weekly_keep_skip_details(self):
        for daily in (False, True):
            task = make_task()
            task.config.update({'助战奖励': False, '每日免费礼包': daily})
            task._mail_skip_reason = '未确认邮箱页面，按设置跳过'
            task._weekly_gift_skip_reason = '首屏未发现周周乐补给箱，已跳过'
            self.assertEqual(task.execute_module(), True if daily else 'skipped')
            self.assertIn('未确认邮箱页面', task.info[task.name])
            self.assertIn('周周乐补给箱', task.info[task.name])
            self.assertEqual('其余所选项已确认' in task.info[task.name], daily)

    def test_three_unresponsive_mail_attempts_return_home_then_continue_support_and_free_gifts(self):
        flow = MailHarness()
        flow.task.config.update({'邮件': True, '助战奖励': True, '每日免费礼包': True, '每周免费礼包': True})

        def support():
            self.assertEqual(flow.task.ensure_main.call_count, 2)
            self.assertEqual(flow.positions.count(CLAIM), 3)
            return True

        flow.task.collect_support_rewards = Mock(side_effect=support)
        flow.task.collect_free_shop_gifts = Mock(return_value=True)
        with patch('src.tasks.RewardMixin.time.monotonic', side_effect=lambda: flow.now):
            self.assertTrue(SupplementalRewardTask.execute_module(flow.task))
        flow.task.collect_support_rewards.assert_called_once_with()
        flow.task.collect_free_shop_gifts.assert_called_once_with(daily=True, weekly=True)
        self.assertTrue(all(call.kwargs.get('x') == .2 and 'match' in call.kwargs
                            for call in flow.task.ocr.call_args_list))
        flow.task.log_error.assert_not_called()

    def test_unresponsive_mail_does_not_block_pass_or_the_second_account(self):
        selected = dict.fromkeys(MODULE_IDS, False)
        selected.update({'supplemental_rewards': True, 'pass_rewards': True})
        scenario = RoutineScenario(selected=selected)
        scenario.task.config['自动切换账号'] = True
        calls = []

        def supplement():
            flow = MailHarness()
            flow.task.config.update({'邮件': True, '助战奖励': True, '每日免费礼包': True, '每周免费礼包': True})
            flow.task.collect_support_rewards = Mock(side_effect=lambda: calls.append('support') or True)
            flow.task.collect_free_shop_gifts = Mock(side_effect=lambda **kw: calls.append('shop') or True)
            calls.append('mail')
            with patch('src.tasks.RewardMixin.time.monotonic', side_effect=lambda: flow.now):
                result = SupplementalRewardTask.execute_module(flow.task)
            self.assertEqual(flow.positions.count(CLAIM), 3)
            self.assertEqual(flow.task.ensure_main.call_count, 2)
            return result

        scenario.children['supplemental_rewards'].execute_module.side_effect = supplement
        scenario.children['pass_rewards'].execute_module.side_effect = lambda: calls.append('pass') or True
        def switch_once():
            calls.append('switch')
            scenario.task._saved_account_list_exhausted = True
            return True

        scenario.task.switch_to_next_saved_account = Mock(side_effect=switch_once)
        self.assertTrue(scenario.task.execute_module())
        self.assertEqual(calls, ['mail', 'support', 'shop', 'pass', 'switch', 'mail', 'support', 'shop', 'pass'])
        scenario.task.switch_to_next_saved_account.assert_called_once_with()
        self.assertEqual([entry['status'] for entry in scenario.task.account_results], ['completed', 'completed'])

    def test_new_module_is_opt_in_and_does_not_inherit_legacy_daily(self):
        task = make_task()
        self.assertNotIsInstance(task, DailyTask)
        self.assertEqual(set(task.default_config), set(OPTIONS))
        routine = DailyRoutineTask(SimpleNamespace(scene=None, current_task=None), None)
        self.assertIs(routine.default_config['邮件与免费礼包'], False)
        classes = [entry[2] for entry in routine.modules]
        self.assertEqual(classes[-2], SupplementalRewardTask)

    def test_each_selection_runs_only_its_selected_flows_in_order(self):
        for flags in itertools.product((False, True), repeat=4):
            with self.subTest(flags=flags):
                task = make_task()
                task.config.update(dict(zip(OPTIONS, flags)))
                original = deepcopy(task.config)
                calls = []
                task.collect_mail_rewards.side_effect = lambda: calls.append('mail') or True
                task.collect_support_rewards.side_effect = lambda: calls.append('support') or True
                task.collect_free_shop_gifts.side_effect = lambda **kwargs: calls.append(('shop', kwargs)) or True
                self.assertIs(task.execute_module(), any(flags))
                expected = []
                if flags[0]:
                    expected.append('mail')
                if flags[1]:
                    expected.append('support')
                if flags[2] or flags[3]:
                    expected.append(('shop', {'daily': flags[2], 'weekly': flags[3]}))
                self.assertEqual(calls, expected)
                self.assertEqual(task.config, original)
                for name in FORBIDDEN:
                    getattr(task, name).assert_not_called()

    def test_legacy_switches_do_not_authorize_extra_operations(self):
        task = make_task()
        task.config.update(dict.fromkeys(('动态祝福', '派遣', '领任务', '班组', '自主循环'), True))
        self.assertIs(task.execute_module(), True)
        task.collect_mail_rewards.assert_called_once_with()
        task.collect_support_rewards.assert_called_once_with()
        task.collect_free_shop_gifts.assert_called_once_with(daily=True, weekly=True)
        for name in FORBIDDEN:
            getattr(task, name).assert_not_called()

    def test_non_boolean_selections_never_trigger_game_work(self):
        for value in (None, 1, 'true', [], {'enabled': True}):
            with self.subTest(value=value):
                task = make_task()
                task.config = dict.fromkeys(OPTIONS, value)
                self.assertIs(task.execute_module(), False)
                task.collect_mail_rewards.assert_not_called()
                task.collect_support_rewards.assert_not_called()
                task.collect_free_shop_gifts.assert_not_called()

    def test_mail_incomplete_stops_before_support_and_shop_and_cannot_report_success(self):
        for outcome in (False, None, 1, 'complete'):
            with self.subTest(outcome=outcome):
                task = make_task()
                task.collect_mail_rewards.return_value = outcome
                with self.assertRaises(RuntimeError):
                    task.run()
                task.collect_support_rewards.assert_not_called()
                task.collect_free_shop_gifts.assert_not_called()
                task.log_info.assert_not_called()

    def test_support_incomplete_stops_before_shop_and_cannot_report_success(self):
        for outcome in (False, None, 1, 'complete'):
            with self.subTest(outcome=outcome):
                task = make_task()
                task.collect_support_rewards.return_value = outcome
                with self.assertRaises(RuntimeError):
                    task.run()
                task.collect_mail_rewards.assert_called_once_with()
                task.collect_free_shop_gifts.assert_not_called()
                task.log_info.assert_not_called()

    def test_shop_incomplete_is_not_truthy_success(self):
        for outcome in (False, None, 1, 'complete'):
            with self.subTest(outcome=outcome):
                task = make_task()
                task.collect_free_shop_gifts.return_value = outcome
                with self.assertRaises(RuntimeError):
                    task.run()
                task.log_info.assert_not_called()

    def test_cancellation_in_mail_does_not_start_support_or_shop(self):
        task = make_task()
        error = TaskDisabledException()
        task.collect_mail_rewards.side_effect = error
        with self.assertRaises(TaskDisabledException) as caught:
            task.execute_module()
        self.assertIs(caught.exception, error)
        task.collect_support_rewards.assert_not_called()
        task.collect_free_shop_gifts.assert_not_called()

    def test_cancellation_between_mail_and_support_prevents_support_and_shop_input(self):
        task = make_task()
        error = TaskDisabledException()
        task.sleep.side_effect = [None, error]
        with self.assertRaises(TaskDisabledException) as caught:
            task.execute_module()
        self.assertIs(caught.exception, error)
        task.collect_mail_rewards.assert_called_once_with()
        task.collect_support_rewards.assert_not_called()
        task.collect_free_shop_gifts.assert_not_called()

    def test_routine_supplement_failure_defers_pass_when_no_other_module_completed(self):
        for outcome in (False, None):
            with self.subTest(outcome=outcome):
                supplement = make_task()
                supplement.collect_mail_rewards.return_value = outcome
                routine = DailyRoutineTask(supplement.executor, None)
                routine.config = dict.fromkeys(routine.default_config, False)
                routine.config.update({'邮件与免费礼包': True, '巡录领奖': True})
                routine.sleep = Mock()
                rewards = SimpleNamespace(info={}, execute_module=Mock(return_value=True))
                routine.get_task_by_class = Mock(side_effect=lambda task_class: {
                    SupplementalRewardTask: supplement, PassRewardTask: rewards}.get(task_class))
                self.assertIs(routine.execute_module(), True)
                self.assertEqual(routine.module_results['supplemental_rewards'], 'failed')
                self.assertEqual(routine.module_results['pass_rewards'], 'blocked')
                self.assertEqual(routine.info['巡录领奖'], '前序日常均未完成，暂不领取')
                rewards.execute_module.assert_not_called()
                supplement.collect_support_rewards.assert_not_called()
                supplement.collect_free_shop_gifts.assert_not_called()

    def test_routine_completed_supplement_runs_pass_after_mail_support_and_shop(self):
        supplement = make_task()
        calls = []
        supplement.collect_mail_rewards.side_effect = lambda: calls.append('mail') or True
        supplement.collect_support_rewards.side_effect = lambda: calls.append('support') or True
        supplement.collect_free_shop_gifts.side_effect = lambda **kwargs: calls.append('shop') or True
        routine = DailyRoutineTask(supplement.executor, None)
        routine.config = dict.fromkeys(routine.default_config, False)
        routine.config.update({'邮件与免费礼包': True, '巡录领奖': True})
        routine.sleep = Mock()
        rewards = SimpleNamespace(info={}, execute_module=Mock(side_effect=lambda: calls.append('pass') or True))
        routine.get_task_by_class = Mock(side_effect=lambda task_class: {
            SupplementalRewardTask: supplement, PassRewardTask: rewards}.get(task_class))
        self.assertIs(routine.execute_module(), True)
        self.assertEqual(calls, ['mail', 'support', 'shop', 'pass'])
        self.assertEqual(routine.module_results['pass_rewards'], 'completed')


if __name__ == '__main__':
    unittest.main()
