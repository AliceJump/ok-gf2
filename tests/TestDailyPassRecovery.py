"""Known reward cancellation can unblock retries and the second account."""

from copy import deepcopy
import unittest
from unittest.mock import Mock, patch

from ok import Box
from ok.task.exceptions import FinishedException, TaskDisabledException

from src.tasks.daily.PassRewardTask import PassRewardTask
from TestDailyModules import MODULE_IDS, RoutineScenario, make_task
from TestPassChoiceNextGlyph import CAPTURES, replay


def cancel_box(x=700):
    return Box(x, 800, 100, 40, name='取消')


def real_recovery(task):
    # General module scenarios replace this with a home-result stub. These
    # cases execute the real hook with frame/control observations substituted.
    task.recover_failed_pass_rewards = PassRewardTask.recover_failed_pass_rewards.__get__(task)
    task.next_frame = Mock()
    task.ocr = Mock(return_value=[])
    task._pass_choice_observation = Mock(side_effect=lambda boxes: boxes)
    task._pass_choice_cancel_control = Mock(return_value=None)
    task.click = Mock()
    task.collect_pass_level_rewards = Mock(side_effect=AssertionError('Recovery cannot select/open rewards'))
    task.collect_pass_rewards = Mock(side_effect=AssertionError('Recovery cannot claim rewards'))
    return task


class TestDailyPassRecovery(unittest.TestCase):
    def task(self):
        return real_recovery(make_task(PassRewardTask))

    def scenario(self):
        selected = dict.fromkeys(MODULE_IDS, False)
        selected['pass_rewards'] = True
        scenario = RoutineScenario(selected=selected)
        scenario.task.config['自动切换账号'] = True
        scenario.parent_config_values = deepcopy(scenario.task.config)
        scenario.task.switch_to_next_saved_account = Mock(return_value=True)
        real_recovery(scenario.children['pass_rewards'])
        return scenario

    def test_cancel_uses_fresh_frame_coordinates_then_verifies_navigation(self):
        task = self.task()
        first, second = cancel_box(700), cancel_box(720)
        pages = [['choice-first'], ['choice-moved'], ['pass-page']]
        events = []
        task.next_frame.side_effect = lambda: events.append('frame')
        task.ocr.side_effect = pages
        task._pass_choice_cancel_control.side_effect = [first, second, None]
        task.click.side_effect = lambda target, **kwargs: events.append(('cancel', target))
        task.ensure_main.side_effect = lambda: events.append('home') or True

        self.assertTrue(task.recover_failed_pass_rewards())

        self.assertEqual(events, ['frame', ('cancel', first), 'frame', ('cancel', second), 'frame', 'home'])
        self.assertEqual([call.args[0] for call in task._pass_choice_observation.call_args_list], pages)
        self.assertEqual(task.click.call_args_list[0].kwargs['after_sleep'], 1)
        self.assertEqual(task.click.call_args_list[1].kwargs['after_sleep'], 1.5)
        task.ensure_main.assert_called_once_with()
        task.collect_pass_level_rewards.assert_not_called()
        task.collect_pass_rewards.assert_not_called()

    def test_unknown_or_ambiguous_overlay_uses_normal_home_recovery(self):
        task = self.task()
        task.ocr.return_value = ['unowned-confirmation']
        self.assertTrue(task.recover_failed_pass_rewards())
        task.click.assert_not_called()
        task.ensure_main.assert_called_once_with()

    def test_both_real_choice_frames_cancel_before_simulated_home_recovery(self):
        for record in CAPTURES:
            with self.subTest(source=record['source']):
                task, full = replay(record)
                local_read = task.ocr.side_effect
                closed = False

                def read(*, frame=None, **kwargs):
                    if frame is None:
                        return [] if closed else full
                    return local_read(frame=frame, **kwargs)

                def cancel(target, **kwargs):
                    nonlocal closed
                    self.assertEqual(target.name, '取消')
                    closed = True  # The only simulated page transition here.

                task.ocr.side_effect = read
                task.next_frame = Mock()
                task.click.side_effect = cancel
                task.ensure_main = Mock(return_value=True)
                task.collect_pass_level_rewards = Mock()
                task.collect_pass_rewards = Mock()

                self.assertTrue(task.recover_failed_pass_rewards())

                task.click.assert_called_once()
                self.assertEqual(task.next_frame.call_count, 2)
                task.ensure_main.assert_called_once_with()
                task.collect_pass_level_rewards.assert_not_called()
                task.collect_pass_rewards.assert_not_called()
                task.log_error.assert_not_called()

    def test_four_unresponsive_cancels_keep_the_page_and_report_failure(self):
        task = self.task()
        task._pass_choice_cancel_control.return_value = cancel_box()
        self.assertFalse(task.recover_failed_pass_rewards())
        self.assertEqual(task.click.call_count, 4)
        self.assertEqual(task.next_frame.call_count, 5)
        task.ensure_main.assert_not_called()
        task.screenshot.assert_called_once_with('pass_daily_rewards_failed')
        self.assertIn('取消后仍未关闭', task.log_error.call_args.args[0])

    def test_slow_observation_cannot_issue_cancel_after_its_deadline(self):
        task = self.task()
        task._pass_choice_cancel_control.return_value = cancel_box()
        with patch('src.tasks.daily.PassRewardTask.time.monotonic', side_effect=[0, 31]):
            self.assertFalse(task.recover_failed_pass_rewards())
        task.click.assert_not_called()
        task.ensure_main.assert_not_called()

    def test_final_disappearance_still_requires_positive_home_result(self):
        for result in (False, None):
            with self.subTest(result=result):
                task = self.task()
                task._pass_choice_cancel_control.side_effect = [cancel_box(), None]
                task.ensure_main.return_value = result
                self.assertFalse(task.recover_failed_pass_rewards())
                task.click.assert_called_once()
                task.ensure_main.assert_called_once_with()

    def test_home_error_is_not_converted_to_a_recovery_success(self):
        task = self.task()
        error = RuntimeError('home not verified')
        task.ensure_main.side_effect = error
        with self.assertRaises(RuntimeError) as caught:
            task.recover_failed_pass_rewards()
        self.assertIs(caught.exception, error)

    def test_cancel_or_finished_during_observation_propagates_without_input(self):
        for error_type in (TaskDisabledException, FinishedException):
            with self.subTest(error=error_type.__name__):
                task = self.task()
                error = error_type()
                task.next_frame.side_effect = error
                with self.assertRaises(error_type) as caught:
                    task.recover_failed_pass_rewards()
                self.assertIs(caught.exception, error)
                task.click.assert_not_called()
                task.ensure_main.assert_not_called()

    def test_cancellation_after_a_cancel_click_does_not_retry_or_go_home(self):
        task = self.task()
        error = TaskDisabledException()
        task._pass_choice_cancel_control.return_value = cancel_box()
        task.next_frame.side_effect = [None, error]
        with self.assertRaises(TaskDisabledException) as caught:
            task.recover_failed_pass_rewards()
        self.assertIs(caught.exception, error)
        task.click.assert_called_once()
        task.ensure_main.assert_not_called()

    def test_three_failed_claims_cancel_and_return_home_before_switching_once(self):
        scenario = self.scenario()
        child = scenario.children['pass_rewards']
        events = []
        outcomes = iter([False, False, False, True])

        def attempt():
            scenario.execute('pass_rewards')
            events.append('attempt')
            return next(outcomes)

        child.execute_module.side_effect = attempt
        child._pass_choice_cancel_control.side_effect = [cancel_box(), None] * 3
        child.click.side_effect = lambda *args, **kwargs: events.append('cancel')
        child.ensure_main.side_effect = lambda: events.append('home') or True
        def switch_once():
            events.append('switch')
            scenario.task._saved_account_list_exhausted = True
            return True

        scenario.task.switch_to_next_saved_account.side_effect = switch_once

        scenario.task.run()

        self.assertEqual(events, ['attempt', 'cancel', 'home'] * 3 + ['switch', 'attempt'])
        scenario.task.switch_to_next_saved_account.assert_called_once_with()
        self.assertEqual([account['status'] for account in scenario.task.account_results],
                         ['completed_with_skips', 'completed'])
        self.assertEqual(scenario.task.account_results[0]['module_results']['pass_rewards'], 'failed')
        self.assertEqual(scenario.task.account_results[1]['module_results']['pass_rewards'], 'completed')
        self.assertEqual(scenario.task.module_results['pass_rewards'], 'failed')
        child.collect_pass_rewards.assert_not_called()

    def test_failed_recovery_blocks_logout_and_retains_the_actual_reason(self):
        scenario = self.scenario()
        child = scenario.children['pass_rewards']
        child.execute_module.return_value = False
        child.execute_module.side_effect = None
        child.ensure_main.side_effect = RuntimeError('return-home timeout')
        self.assertFalse(scenario.task.execute_module())
        child.execute_module.assert_called_once_with()
        scenario.task.switch_to_next_saved_account.assert_not_called()
        self.assertEqual(scenario.task.module_results['pass_rewards'], 'blocked')
        self.assertIn('未能确认安全返回导航页', scenario.task.info['自动切换账号'])
        self.assertIn('return-home timeout', scenario.task.log_error.call_args.args[0])

    def test_stuck_choice_does_not_start_another_claim_or_logout(self):
        scenario = self.scenario()
        child = scenario.children['pass_rewards']
        child.execute_module.side_effect = None
        child.execute_module.return_value = False
        child._pass_choice_cancel_control.return_value = cancel_box()
        self.assertFalse(scenario.task.execute_module())
        child.execute_module.assert_called_once_with()
        self.assertEqual(child.click.call_count, 4)
        child.ensure_main.assert_not_called()
        scenario.task.switch_to_next_saved_account.assert_not_called()

    def test_cancelled_recovery_never_turns_into_skip_and_logout(self):
        for error_type in (TaskDisabledException, FinishedException):
            with self.subTest(error=error_type.__name__):
                scenario = self.scenario()
                child = scenario.children['pass_rewards']
                child.execute_module.side_effect = None
                child.execute_module.return_value = False
                error = error_type()
                child.next_frame.side_effect = error
                with self.assertRaises(error_type) as caught:
                    scenario.task.execute_module()
                self.assertIs(caught.exception, error)
                child.execute_module.assert_called_once_with()
                child.click.assert_not_called()
                scenario.task.switch_to_next_saved_account.assert_not_called()


if __name__ == '__main__':
    unittest.main()
