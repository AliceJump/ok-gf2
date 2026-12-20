"""Two saved accounts run once each without game input or account identities."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from ok import Config
from ok.task.exceptions import FinishedException, TaskDisabledException

from TestDailyModules import MODULE_IDS, RoutineScenario, make_task
from src.tasks.daily.DailyRoutineTask import DailyRoutineTask
from src.tasks.daily.defaults import DAILY_ROUTINE_DEFAULTS


class TestDailyAccounts(unittest.TestCase):
    def scenario(self, *, total_accounts=2, **kwargs):
        scenario = RoutineScenario(**kwargs)
        scenario.task.config['自动切换账号'] = True
        scenario.parent_config_values = deepcopy(scenario.task.config)
        switched = [0]

        def switch():
            if switched[0] + 1 >= total_accounts:
                scenario.task._saved_account_list_exhausted = True
                return 'no_more_accounts'
            switched[0] += 1
            scenario.events.append(('switch', switched[0]))
            if switched[0] + 1 >= total_accounts:
                scenario.task._saved_account_list_exhausted = True
            return True

        scenario.task.switch_to_next_saved_account = Mock(side_effect=switch)
        return scenario

    def scripted_outcomes(self, scenario, module_id, outcomes):
        """Keep actual dispatch events while controlling successive attempts."""
        remaining = iter(outcomes)
        def execute():
            scenario.execute(module_id)
            outcome = next(remaining)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome
        scenario.children[module_id].execute_module.side_effect = execute

    def test_default_switch_is_enabled_and_is_not_a_game_module(self):
        task = make_task(DailyRoutineTask)
        self.assertIs(task.default_config['自动切换账号'], True)
        self.assertNotIn('自动切换账号', [option for _, option, _ in task.modules])

    def test_two_accounts_same_modules_once_and_no_return_switch(self):
        scenario = self.scenario()
        scenario.task.run()
        self.assertEqual(scenario.executed, list(MODULE_IDS) * 2)
        actions = [event for event in scenario.events if event[0] != 'sleep']
        self.assertEqual(actions, [('module', name) for name in MODULE_IDS]
                         + [('switch', 1)] + [('module', name) for name in MODULE_IDS])
        scenario.task.switch_to_next_saved_account.assert_called_once_with()
        self.assertEqual([entry['status'] for entry in scenario.task.account_results],
                         ['completed', 'completed'])
        self.assertIsNot(scenario.task.account_results[0]['module_results'],
                         scenario.task.account_results[1]['module_results'])
        self.assertIsNot(scenario.task.account_results[1]['module_results'],
                         scenario.task.module_results)
        self.assertIn('账号1', scenario.task.info)
        self.assertIn('账号2', scenario.task.info)
        scenario.task.log_info.assert_called_once_with('两个账号的所选日常模块已完成', notify=True)
        scenario.assert_preserved(self)

    def test_disabled_switch_keeps_single_account(self):
        for value in (False, None, 1, 'true'):
            with self.subTest(value=value):
                scenario = self.scenario()
                scenario.task.config['自动切换账号'] = value
                self.assertTrue(scenario.task.execute_module())
                self.assertEqual(scenario.executed, list(MODULE_IDS))
                scenario.task.switch_to_next_saved_account.assert_not_called()

    def test_missing_pass_entry_keeps_each_account_reason_without_retries(self):
        selected = dict.fromkeys(MODULE_IDS, False)
        selected['pass_rewards'] = True
        scenario = self.scenario(selected=selected)
        task = scenario.task
        child = scenario.children['pass_rewards']

        def check_pass():
            if not task.account_results:
                child.info_set('巡录领奖', '未显示巡录入口，本次跳过')
                return 'skipped'
            self.assertNotIn('巡录领奖', task.info)
            return True

        child.execute_module.side_effect = check_pass
        task.run()
        self.assertEqual(child.execute_module.call_count, 2)
        self.assertIn('未显示巡录入口', task.info['账号1'])
        self.assertIn('已确认完成', task.info['账号2'])
        self.assertNotIn('未显示巡录入口', task.info['账号2'])
        self.assertIn('未显示巡录入口', task.info['巡录领奖'])
        self.assertIn('已跳过', task.log_info.call_args.args[0])
        self.assertEqual([a['status'] for a in task.account_results], ['completed_with_skips', 'completed'])

    def test_only_pass_selected_and_unavailable_is_not_no_selection(self):
        selected = dict.fromkeys(MODULE_IDS, False)
        selected['pass_rewards'] = True
        scenario = self.scenario(selected=selected, outcomes={'pass_rewards': 'skipped'})
        scenario.task.run()
        self.assertEqual(scenario.executed, ['pass_rewards'] * 2)
        self.assertEqual(scenario.task.module_results['pass_rewards'], 'skipped')
        self.assertIn('本次跳过', scenario.task.info['账号1'])
        self.assertNotIn('未选择', scenario.task.log_info.call_args.args[0])

    def test_no_selected_modules_never_logs_out(self):
        scenario = self.scenario(selected=dict.fromkeys(MODULE_IDS, False))
        scenario.task.run()
        self.assertEqual(scenario.executed, [])
        scenario.task.switch_to_next_saved_account.assert_not_called()
        scenario.task.log_info.assert_called_once_with('未选择日常模块', notify=True)

    def test_recovered_failures_and_unselected_prerequisites_allow_second_account(self):
        cases = (
            {'outcomes': {'event_supply': False}},
            {'outcomes': {'activity_area': False}, 'activity_exhausted': True},
            {'outcomes': {'native_loop': False}},
            {'selected': {'activity_area': False}},
        )
        for kwargs in cases:
            with self.subTest(kwargs=kwargs):
                scenario = self.scenario(**kwargs)
                scenario.task.run()
                scenario.task.switch_to_next_saved_account.assert_called_once_with()
                self.assertEqual([a['status'] for a in scenario.task.account_results], ['completed_with_skips'] * 2)
                self.assertIn('部分任务失败或跳过', scenario.task.log_info.call_args.args[0])

    def test_first_account_exception_retries_then_second_account_keeps_failure_visible(self):
        scenario = self.scenario()
        supply = scenario.children['event_supply']
        error = RuntimeError('物资页面没有确认结果')
        self.scripted_outcomes(scenario, 'event_supply', [error, error, error, True])
        supply.ensure_main.side_effect = lambda: scenario.events.append(('home', 'event_supply')) or True

        scenario.task.run()

        self.assertEqual(supply.execute_module.call_count, 4)
        self.assertEqual(supply.ensure_main.call_count, 3)
        relevant = [event for event in scenario.events if event[0] in ('module', 'home', 'switch')]
        first_supply = relevant.index(('module', 'event_supply'))
        self.assertEqual(relevant[first_supply:first_supply + 7], [
            ('module', 'event_supply'), ('home', 'event_supply'),
            ('module', 'event_supply'), ('home', 'event_supply'),
            ('module', 'event_supply'), ('home', 'event_supply'),
            ('module', 'supplemental_rewards'),
        ])
        self.assertEqual([entry['status'] for entry in scenario.task.account_results],
                         ['completed_with_skips', 'completed'])
        self.assertEqual(scenario.task.account_results[0]['module_results']['event_supply'], 'failed')
        self.assertEqual(scenario.task.account_results[1]['module_results']['event_supply'], 'completed')
        self.assertEqual(scenario.task.module_results['event_supply'], 'failed')
        self.assertEqual(scenario.task.info['活动物资'], scenario.task.status_labels['failed'])
        scenario.task.switch_to_next_saved_account.assert_called_once_with()
        scenario.task.log_info.assert_called_once_with(
            '两个账号流程已结束，部分任务失败或跳过，请查看任务信息', notify=True)
        scenario.assert_preserved(self)

    def test_second_attempt_success_does_not_leave_a_false_failure(self):
        for first_outcome in (False, RuntimeError('临时加载失败')):
            with self.subTest(first_outcome=type(first_outcome).__name__):
                scenario = self.scenario()
                supply = scenario.children['event_supply']
                self.scripted_outcomes(scenario, 'event_supply', [first_outcome, True, True])
                supply.ensure_main.side_effect = lambda: scenario.events.append(('home', 'event_supply')) or True

                scenario.task.run()

                self.assertEqual(supply.execute_module.call_count, 3)
                supply.ensure_main.assert_called_once_with()
                relevant = [event for event in scenario.events if event[0] in ('module', 'home')]
                first_supply = relevant.index(('module', 'event_supply'))
                self.assertEqual(relevant[first_supply:first_supply + 4], [
                    ('module', 'event_supply'), ('home', 'event_supply'),
                    ('module', 'event_supply'), ('module', 'supplemental_rewards'),
                ])
                self.assertEqual([entry['status'] for entry in scenario.task.account_results],
                                 ['completed', 'completed'])
                self.assertEqual(scenario.task.module_results['event_supply'], 'completed')
                scenario.task.switch_to_next_saved_account.assert_called_once_with()
                scenario.task.log_info.assert_called_once_with('两个账号的所选日常模块已完成', notify=True)

    def test_each_accounts_failure_survives_worst_result_aggregation(self):
        scenario = self.scenario()
        self.scripted_outcomes(scenario, 'event_supply', [False, False, False, True])
        self.scripted_outcomes(scenario, 'pass_rewards', [True, False, False, False])

        self.assertTrue(scenario.task.execute_module())

        self.assertEqual([entry['status'] for entry in scenario.task.account_results],
                         ['completed_with_skips', 'completed_with_skips'])
        self.assertEqual(scenario.task.account_results[0]['module_results']['pass_rewards'], 'completed')
        self.assertEqual(scenario.task.account_results[1]['module_results']['event_supply'], 'completed')
        self.assertEqual(scenario.task.module_results['event_supply'], 'failed')
        self.assertEqual(scenario.task.module_results['pass_rewards'], 'failed')
        self.assertEqual(scenario.task.module_results['supplemental_rewards'], 'completed')
        scenario.task.switch_to_next_saved_account.assert_called_once_with()

    def test_exhausted_activity_uses_its_own_retry_budget_once_per_account(self):
        scenario = self.scenario(outcomes={'activity_area': False}, activity_exhausted=True)

        self.assertTrue(scenario.task.execute_module())

        self.assertEqual(scenario.children['activity_area'].execute_module.call_count, 2)
        self.assertEqual(scenario.children['activity_area'].ensure_main.call_count, 2)
        self.assertEqual(scenario.children['native_loop'].execute_module.call_count, 2)
        self.assertEqual([entry['status'] for entry in scenario.task.account_results],
                         ['completed_with_skips', 'completed_with_skips'])
        self.assertEqual(scenario.task.module_results['activity_area'], 'failed')
        scenario.task.switch_to_next_saved_account.assert_called_once_with()

    def test_single_account_run_reports_partial_failure_without_raising(self):
        scenario = self.scenario(outcomes={'event_supply': False})
        scenario.task.config['自动切换账号'] = False

        scenario.task.run()

        self.assertEqual(scenario.children['event_supply'].execute_module.call_count, 3)
        self.assertEqual(scenario.task.account_results[0]['status'], 'completed_with_skips')
        self.assertEqual(scenario.task.module_results['event_supply'], 'failed')
        self.assertEqual(scenario.task.module_results['pass_rewards'], 'completed')
        scenario.task.switch_to_next_saved_account.assert_not_called()
        scenario.task.log_info.assert_called_once_with(
            '日常流程已结束，部分任务失败或跳过，请查看任务信息', notify=True)

    def test_pass_failure_is_retried_then_skipped_on_both_accounts(self):
        scenario = self.scenario(outcomes={'pass_rewards': False})
        scenario.task.run()
        self.assertEqual(scenario.children['pass_rewards'].execute_module.call_count, 6)
        scenario.task.switch_to_next_saved_account.assert_called_once_with()
        self.assertEqual(scenario.task.module_results['pass_rewards'], 'failed')
        self.assertIn('部分任务失败或跳过', scenario.task.info['自动切换账号'])

    def test_first_blocked_loop_reports_module_reason_without_switch_failure(self):
        scenario = self.scenario(outcomes={'native_loop': False})
        scenario.children['native_loop'].recover_failed_loop.return_value = False
        self.assertFalse(scenario.task.execute_module())
        self.assertIn('账号1的游戏自主循环', scenario.task.info['自动切换账号'])
        scenario.task.log_info.assert_called_once()
        scenario.task.switch_to_next_saved_account.assert_not_called()
        self.assertEqual(scenario.task._account_switch_status, 'skipped')
        scenario.children['native_loop'].execute_module.assert_called_once_with()
        scenario.children['native_loop'].ensure_main.assert_not_called()
        scenario.children['native_loop'].can_retry_failed_loop.assert_not_called()
        self.assertEqual(scenario.task.account_results[0]['status'], 'failed')
        self.assertEqual(scenario.task.module_results['native_loop'], 'blocked')
        for module_id in ('event_supply', 'supplemental_rewards', 'pass_rewards'):
            scenario.children[module_id].execute_module.assert_not_called()
            self.assertEqual(scenario.task.module_results[module_id], 'blocked')

    def test_failed_return_home_stops_retry_and_prevents_logout(self):
        scenario = self.scenario(outcomes={'event_supply': False})
        supply = scenario.children['event_supply']
        supply.ensure_main.return_value = False

        self.assertFalse(scenario.task.execute_module())

        supply.execute_module.assert_called_once_with()
        supply.ensure_main.assert_called_once_with()
        self.assertEqual(scenario.task.account_results[0]['status'], 'failed')
        self.assertEqual(scenario.task.module_results['event_supply'], 'blocked')
        scenario.children['supplemental_rewards'].execute_module.assert_not_called()
        scenario.children['pass_rewards'].execute_module.assert_not_called()
        scenario.task.switch_to_next_saved_account.assert_not_called()

    def test_second_account_failure_retains_first_success_and_partial_summary(self):
        scenario = self.scenario()
        supply = scenario.children['event_supply']
        supply.execute_module.side_effect = [True, False, False, False]
        scenario.task.run()
        self.assertEqual([entry['status'] for entry in scenario.task.account_results],
                         ['completed', 'completed_with_skips'])
        self.assertEqual(scenario.task.account_results[0]['module_results']['event_supply'], 'completed')
        self.assertEqual(scenario.task.account_results[1]['module_results']['event_supply'], 'failed')
        self.assertEqual(supply.execute_module.call_count, 4)
        scenario.task.switch_to_next_saved_account.assert_called_once_with()

    def test_second_activity_failure_retries_locally_before_continuing_its_loop(self):
        scenario = self.scenario()
        scenario.children['activity_area'].execute_module.side_effect = [True, False, False, False]
        self.assertTrue(scenario.task.execute_module())
        self.assertEqual(scenario.children['native_loop'].execute_module.call_count, 2)
        self.assertEqual(scenario.task.account_results[0]['module_results']['native_loop'], 'completed')
        self.assertEqual(scenario.task.account_results[1]['module_results']['native_loop'], 'completed')
        self.assertFalse(scenario.children['activity_area'].activity_area_retries_exhausted)

    def test_module_selection_is_fixed_for_both_accounts(self):
        scenario = self.scenario()
        def switch():
            scenario.task.config['活动物资'] = False
            scenario.task._saved_account_list_exhausted = True
            return True
        scenario.task.switch_to_next_saved_account.side_effect = switch
        self.assertTrue(scenario.task.execute_module())
        self.assertEqual(scenario.executed, list(MODULE_IDS) * 2)

    def test_three_accounts_traverse_all_and_stop_when_no_more_accounts(self):
        scenario = self.scenario(total_accounts=3)
        # Also exercise the explicit 'no_more_accounts' return path on the 3rd check.
        calls = [0]

        def switch():
            calls[0] += 1
            if calls[0] <= 2:
                scenario.events.append(('switch', calls[0]))
                return True
            return 'no_more_accounts'

        scenario.task.switch_to_next_saved_account.side_effect = switch
        scenario.task.run()
        self.assertEqual(scenario.executed, list(MODULE_IDS) * 3)
        self.assertEqual(len(scenario.task.account_results), 3)
        self.assertEqual([entry['status'] for entry in scenario.task.account_results],
                         ['completed', 'completed', 'completed'])
        for key in ('账号1', '账号2', '账号3'):
            self.assertIn(key, scenario.task.info)
        scenario.task.log_info.assert_called_once_with('全部3个账号的所选日常模块已完成', notify=True)

    def test_single_saved_account_finishes_cleanly_when_no_more_accounts(self):
        scenario = self.scenario(total_accounts=1)
        scenario.task.run()
        self.assertEqual(scenario.executed, list(MODULE_IDS))
        self.assertEqual(len(scenario.task.account_results), 1)
        self.assertIn('无更多账号', scenario.task.info['自动切换账号'])
        scenario.task.log_info.assert_called_once_with('所选日常模块已完成', notify=True)

    def test_failed_switch_cannot_report_daily_success_or_start_second_account(self):
        for outcome in (False, None, 1, 'completed'):
            with self.subTest(outcome=outcome):
                scenario = self.scenario()
                scenario.task.switch_to_next_saved_account.side_effect = None
                scenario.task.switch_to_next_saved_account.return_value = outcome
                with self.assertRaisesRegex(RuntimeError, '自动切换账号'):
                    scenario.task.run()
                self.assertEqual(scenario.executed, list(MODULE_IDS))
                self.assertEqual(scenario.task.account_results[0]['status'], 'completed')
                scenario.task.log_info.assert_not_called()

    def test_switch_exception_is_preserved_with_first_account_summary(self):
        scenario = self.scenario()
        error = RuntimeError('未确认另一个已保存账号')
        scenario.task.switch_to_next_saved_account.side_effect = error
        with self.assertRaises(RuntimeError) as caught:
            scenario.task.execute_module()
        self.assertIs(caught.exception, error)
        self.assertEqual(scenario.executed, list(MODULE_IDS))
        self.assertEqual(scenario.task.account_results[0]['status'], 'completed')

    def test_cancelled_module_preserves_exception_and_partial_summary(self):
        for error in (TaskDisabledException(), FinishedException(), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                scenario = self.scenario(outcomes={'event_supply': error})
                with self.assertRaises(type(error)) as caught:
                    scenario.task.execute_module()
                self.assertIs(caught.exception, error)
                scenario.task.switch_to_next_saved_account.assert_not_called()
                self.assertEqual(scenario.task.account_results[0]['status'], 'interrupted')
                self.assertEqual(scenario.task.account_results[0]['module_results']['event_supply'], 'failed')
                self.assertIsNone(scenario.task._home_login_session)
                self.assertNotIn('自动切换账号', scenario.task.info)
                scenario.task.log_info.assert_not_called()

    def test_second_account_cancellation_preserves_first_account_failure_summary(self):
        for error in (TaskDisabledException(), FinishedException(), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                scenario = self.scenario()
                self.scripted_outcomes(scenario, 'pass_rewards', [False, False, False])
                self.scripted_outcomes(scenario, 'event_supply', [True, error])

                with self.assertRaises(type(error)) as caught:
                    scenario.task.execute_module()

                self.assertIs(caught.exception, error)
                self.assertEqual([entry['status'] for entry in scenario.task.account_results],
                                 ['completed_with_skips', 'interrupted'])
                first, second = scenario.task.account_results
                self.assertEqual(first['module_results']['event_supply'], 'completed')
                self.assertEqual(first['module_results']['pass_rewards'], 'failed')
                self.assertEqual(second['module_results']['event_supply'], 'failed')
                self.assertNotIn('pass_rewards', second['module_results'])
                self.assertEqual(scenario.task.module_results['event_supply'], 'failed')
                self.assertEqual(scenario.task.module_results['pass_rewards'], 'failed')
                self.assertIn('巡录领奖', scenario.task.info['账号1'])
                self.assertIn('执行中断', scenario.task.info['账号2'])
                self.assertEqual(scenario.children['event_supply'].execute_module.call_count, 2)
                self.assertEqual(scenario.children['pass_rewards'].execute_module.call_count, 3)
                scenario.children['supplemental_rewards'].execute_module.assert_called_once_with()
                scenario.task.switch_to_next_saved_account.assert_called_once_with()
                scenario.task.log_info.assert_not_called()
                self.assertIsNone(scenario.task._home_login_session)

    def test_cancellation_after_first_account_prevents_logout(self):
        scenario = self.scenario()
        error = TaskDisabledException()
        def sleep(_seconds):
            if scenario.task.account_results:
                raise error
        scenario.task.sleep.side_effect = sleep
        with self.assertRaises(TaskDisabledException) as caught:
            scenario.task.execute_module()
        self.assertIs(caught.exception, error)
        self.assertEqual(scenario.task.account_results[0]['status'], 'completed')
        scenario.task.switch_to_next_saved_account.assert_not_called()

    def test_cancellation_during_switch_prevents_second_account(self):
        scenario = self.scenario()
        error = TaskDisabledException()
        scenario.task.switch_to_next_saved_account.side_effect = error
        with self.assertRaises(TaskDisabledException) as caught:
            scenario.task.execute_module()
        self.assertIs(caught.exception, error)
        self.assertEqual(len(scenario.task.account_results), 1)
        self.assertEqual(scenario.executed, list(MODULE_IDS))

    def test_active_input_handle_is_not_deleted_or_followed_by_logout(self):
        scenario = self.scenario()
        marker = object()
        scenario.children['activity_area']._corner_active_hold = marker
        with self.assertRaisesRegex(RuntimeError, '按键尚未释放'):
            scenario.task.execute_module()
        self.assertIs(scenario.children['activity_area']._corner_active_hold, marker)
        scenario.task.switch_to_next_saved_account.assert_not_called()

    def test_failed_activity_with_unreleased_input_cannot_recover_or_switch(self):
        scenario = self.scenario(outcomes={'activity_area': False})
        activity = scenario.children['activity_area']
        marker = object()
        activity._corner_active_hold = marker

        self.assertFalse(scenario.task.execute_module())

        self.assertIs(activity._corner_active_hold, marker)
        activity.execute_module.assert_called_once_with()
        activity.ensure_main.assert_not_called()
        scenario.children['native_loop'].execute_module.assert_not_called()
        scenario.task.switch_to_next_saved_account.assert_not_called()
        self.assertEqual(scenario.task.account_results[0]['status'], 'failed')
        self.assertEqual(scenario.task.module_results['activity_area'], 'blocked')

    def test_account_observations_are_cleared_but_config_and_ownership_survive(self):
        scenario = self.scenario()
        first_session = []
        second_session = []
        sentinel = object()
        tasks = [scenario.task] + list(scenario.children.values())
        def execute(module_id):
            child = scenario.children[module_id]
            current = child._home_login_session
            if not scenario.task.account_results:
                first_session.append(current)
                if module_id == 'pass_rewards':
                    for task in tasks:
                        task._tea_entry_ready = True
                        task._activity_route_requires_reentry = True
                        task._loop_reentry = {'old': True}
                        task._supply_chapter_name = 'previous-account'
                        task._last_checkin_result = {'claimed': ['previous']}
                        task._shop_reentry = {'old': True}
                        task._saved_login_attempts = {'登录': 4}
                        task.custom_extension_state = sentinel
            else:
                second_session.append(current)
                self.assertFalse(current['pending'])
                for task in tasks:
                    self.assertFalse(task._tea_entry_ready)
                    self.assertFalse(task._activity_route_requires_reentry)
                    self.assertIsNone(task._loop_reentry)
                    self.assertIsNone(task._supply_chapter_name)
                    self.assertIsNone(task._last_checkin_result)
                    self.assertIsNone(task._shop_reentry)
                    self.assertEqual(task._saved_login_attempts, {})
                    self.assertIs(task.custom_extension_state, sentinel)
            return scenario.execute(module_id)
        for module_id, child in scenario.children.items():
            child.execute_module.side_effect = lambda module_id=module_id: execute(module_id)
        self.assertTrue(scenario.task.execute_module())
        self.assertTrue(all(session is first_session[0] for session in first_session))
        self.assertTrue(all(session is second_session[0] for session in second_session))
        self.assertIsNot(first_session[0], second_session[0])
        scenario.assert_preserved(self)

    def test_repeated_invocation_replaces_account_summaries(self):
        scenario = self.scenario()
        self.assertTrue(scenario.task.execute_module())
        scenario.task.config['自动切换账号'] = False
        self.assertTrue(scenario.task.execute_module())
        self.assertEqual(len(scenario.task.account_results), 1)
        self.assertNotIn('账号2', scenario.task.info)

    def test_sdk_adds_default_to_existing_config_and_preserves_explicit_false(self):
        for saved in ({'活动物资': False}, {'自动切换账号': False, '活动物资': False}):
            with self.subTest(saved=saved), tempfile.TemporaryDirectory(prefix='ok-gf2-two-account-') as folder:
                path = Path(folder, 'DailyRoutineTask.json')
                path.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
                config = Config('DailyRoutineTask', DAILY_ROUTINE_DEFAULTS, folder=folder)
                self.assertEqual(config, DAILY_ROUTINE_DEFAULTS | saved)
                self.assertIs(config['自动切换账号'], saved.get('自动切换账号', True))
                self.assertIs(config['活动物资'], False)
                self.assertEqual(json.loads(path.read_text(encoding='utf-8')), dict(config))


if __name__ == '__main__':
    unittest.main()
