"""Optional supply battle state/ticket accounting; no game/window input."""

import re
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ok import Box
from ok.task.exceptions import FinishedException, TaskDisabledException

from src.tasks.BaseGfTask import BaseGfTask
from src.tasks.SupplyBattleMixin import SupplyBattleMixin
from TestDailyModules import RoutineScenario


def label(name, x=.75, y=.8):
    return Box(x * 1920 - 20, y * 1080 - 12, 40, 24, name=name)


def labels(*names):
    return [label(name) for name in names]


def supplies(tickets):
    return [label('物资模式', .5, .08), label('IF-1-1', .3, .45),
            *([label(str(tickets), .96, .04)] if tickets is not None else [])]


def result(tickets=None, *, next_stage=False):
    return [label('任务完成', .5, .3), label('确认离开'),
            *([label('下一关', .55, .8)] if next_stage else []),
            *(supplies(tickets) if tickets is not None else [])]


def detail(tickets=3):
    return [*supplies(tickets), label('挑战目标', .82, .25),
            label('自律', .8, .94), label('挑战', .94, .94)]


class BattleTask(SupplyBattleMixin, BaseGfTask):
    pass


class BattleFrames:
    def __init__(self, frames, *, tickets=3):
        self.frames = frames
        self.index = -1
        self.events = []
        self.now = 0.
        self.initial = tickets
        executor = SimpleNamespace(scene=None, frame=None, method=SimpleNamespace(width=1920, height=1080),
                                   device_manager=SimpleNamespace(supported_ratio=None))
        self.task = BattleTask(executor, None)
        self.task.config = {'未通关关卡自动挑战': True}
        self.task.next_frame = Mock(side_effect=self.advance)
        self.task.ocr = Mock(side_effect=lambda **_: self.frames[min(self.index, len(self.frames) - 1)])
        self.task.sleep = Mock(side_effect=self.sleep)
        self.task.click = Mock(side_effect=self.click)
        self.task._supply_stage_boxes = Mock(side_effect=lambda boxes: [
            box for box in boxes if re.fullmatch(r'[A-Z]+-\d+-\d+', box.name)])
        self.task._supply_tickets = Mock(side_effect=lambda boxes: next((
            int(box.name) for box in boxes if box.name.isdigit() and box.x > 1800 and box.y < 100), None))
        self.task._supply_selected = Mock(return_value=True)
        self.task._supply_detail_cost = Mock(return_value=1)
        for name in ('info_set', 'log_info', 'log_error', 'screenshot'):
            setattr(self.task, name, Mock())
        for name in ('ensure_main', 'back', 'click_relative', 'send_key'):
            setattr(self.task, name, Mock(side_effect=AssertionError('Unexpected input: ' + name)))

    def advance(self):
        self.index += 1

    def sleep(self, seconds):
        self.now += seconds

    def click(self, box, **kwargs):
        self.events.append((self.index, box.name))
        self.now += kwargs.get('after_sleep', 0)

    def run(self):
        with patch('src.tasks.SupplyBattleMixin.time.monotonic', side_effect=lambda: self.now):
            return self.task._supply_run_optional_battle(label('挑战'), self.initial, 'IF-1-1')

    @property
    def clicked(self):
        return [name for _, name in self.events]


class TestActivitySupplyBattle(unittest.TestCase):
    def test_saved_auto_settings_win_and_two_fresh_list_balances(self):
        flow = BattleFrames([labels('资源加载中'), labels('作战开始'), labels('行动结束'),
                             result(), supplies(2), supplies(2)])
        actual = flow.run()
        self.assertTrue(actual.success)
        self.assertTrue(actual.returned_to_list)
        self.assertEqual((actual.remaining_tickets, actual.completed_stages, actual.submitted_stages), (2, 1, 1))
        self.assertEqual(flow.clicked, ['挑战', '作战开始', '确认离开'])
        self.assertEqual(flow.task._supply_battle_phase, 'returned')

    def test_missing_result_ticket_context_leaves_even_with_next_button(self):
        flow = BattleFrames([labels('作战开始'), result(next_stage=True), supplies(2), supplies(2)])
        self.assertTrue(flow.run().success)
        self.assertNotIn('下一关', flow.clicked)

    def test_zero_tickets_after_battle_never_starts_next(self):
        flow = BattleFrames([result(0, next_stage=True), supplies(0), supplies(0)], tickets=1)
        actual = flow.run()
        self.assertTrue(actual.success)
        self.assertEqual(actual.remaining_tickets, 0)
        self.assertNotIn('下一关', flow.clicked)

    def test_verified_next_requires_two_ticket_reads_and_new_battle_transition(self):
        first = result(2, next_stage=True)
        flow = BattleFrames([labels('战斗开始'), first, first, labels('资源加载中'),
                             labels('作战开始'), labels('行动完成'), result(), supplies(1), supplies(1)])
        actual = flow.run()
        self.assertTrue(actual.success)
        self.assertEqual((actual.completed_stages, actual.submitted_stages, actual.remaining_tickets), (2, 2, 1))
        self.assertEqual(flow.clicked, ['挑战', '战斗开始', '下一关', '作战开始', '确认离开'])
        self.assertEqual(flow.events[2][0], 2)

    def test_disabled_next_is_retried_three_times_then_returns_without_extra_debit(self):
        same = result(2, next_stage=True)
        flow = BattleFrames([same] * 11 + [supplies(2), supplies(2)])
        actual = flow.run()
        self.assertTrue(actual.success)
        self.assertEqual(flow.clicked.count('下一关'), 3)
        self.assertEqual((actual.completed_stages, actual.submitted_stages), (1, 2))
        self.assertEqual(flow.clicked[-1], '确认离开')

    def test_changed_result_does_not_repeat_next_or_count_same_win_twice(self):
        first = result(2, next_stage=True)
        changed = [*first, label('新提示', .4, .4)]
        flow = BattleFrames([first, first, changed, supplies(2), supplies(2)])
        actual = flow.run()
        self.assertTrue(actual.success)
        self.assertEqual(actual.completed_stages, 1)
        self.assertEqual(flow.clicked.count('下一关'), 1)

    def test_next_returning_to_list_without_transition_is_not_a_second_win(self):
        first = result(2, next_stage=True)
        flow = BattleFrames([first, first, supplies(2)])
        actual = flow.run()
        self.assertTrue(actual.success)
        self.assertTrue(actual.returned_to_list)
        self.assertEqual((actual.completed_stages, actual.submitted_stages), (1, 2))
        self.assertEqual(flow.clicked, ['挑战', '下一关'])

    def test_eight_stage_limit_is_independent_of_daily_ticket_allowance(self):
        frames = []
        for index in range(8):
            state = result(10 - index - 1, next_stage=True)
            frames.extend([labels('作战开始'), state, state])
        frames.extend([supplies(2), supplies(2)])
        flow = BattleFrames(frames, tickets=10)
        actual = flow.run()
        self.assertTrue(actual.success)
        self.assertEqual((actual.completed_stages, actual.submitted_stages), (8, 8))
        self.assertEqual(flow.clicked.count('下一关'), 7)

    def test_unknown_confirm_cannot_count_as_battle_success(self):
        flow = BattleFrames([labels('确认')])
        actual = flow.run()
        self.assertFalse(actual.success)
        self.assertFalse(actual.returned_to_list)
        self.assertEqual(flow.clicked, ['挑战'])
        self.assertEqual(flow.task._supply_battle_phase, 'submitted')

    def test_loss_takes_precedence_and_can_return_without_next(self):
        flow = BattleFrames([[*result(2, next_stage=True), label('战斗失败')], supplies(2), supplies(2)])
        actual = flow.run()
        self.assertFalse(actual.success)
        self.assertTrue(actual.returned_to_list)
        self.assertEqual(actual.completed_stages, 0)
        self.assertEqual(flow.clicked, ['挑战', '确认离开'])

    def test_undeployed_team_is_not_modified_or_started(self):
        for text in ('未部署任何人形', '0/4', '0/5', '0/6', '仍有可部署人形'):
            with self.subTest(text=text):
                flow = BattleFrames([labels('作战开始', text)])
                self.assertFalse(flow.run().success)
                self.assertEqual(flow.clicked, ['挑战'])

    def test_purchase_resource_prompt_never_gets_confirmation(self):
        for text in ('购买次数', '补充体力', '票券不足', '消耗坍塌晶条'):
            with self.subTest(text=text):
                flow = BattleFrames([[*result(), label(text, .5, .5)]])
                self.assertFalse(flow.run().success)
                self.assertEqual(flow.clicked, ['挑战'])

    def test_result_reward_closes_before_underlying_list_is_accepted(self):
        overlay = [label('获得道具', .5, .2), label('点击空白处关闭', .5, .9), *supplies(2)]
        flow = BattleFrames([result(), overlay, supplies(2), supplies(2)])
        self.assertTrue(flow.run().success)
        self.assertEqual(flow.clicked, ['挑战', '确认离开', '点击空白处关闭'])

    def test_ticket_change_or_unknown_balance_does_not_claim_completion(self):
        for values in ((2, 1), (3, 3), (0, 0), (None, None)):
            with self.subTest(values=values):
                flow = BattleFrames([result(), *(supplies(value) for value in values)])
                flow.task.supply_battle_max_frames = 3
                actual = flow.run()
                self.assertFalse(actual.success)
                if values in ((3, 3), (0, 0)):
                    self.assertTrue(actual.returned_to_list)
                else:
                    self.assertFalse(actual.returned_to_list)

    def test_verified_list_with_unreadable_tickets_allows_navigation_but_no_success(self):
        flow = BattleFrames([result(), supplies(None)])
        actual = flow.run()
        self.assertFalse(actual.success)
        self.assertTrue(actual.returned_to_list)
        self.assertIsNone(actual.remaining_tickets)
        self.assertEqual(flow.task._supply_battle_phase, 'returned')
        self.assertEqual(flow.clicked, ['挑战', '确认离开'])

    def test_default_disabled_no_ticket_and_existing_owned_battle_do_not_click(self):
        for phase, enabled, count in (('idle', False, 3), ('idle', True, 0),
                                      ('active', True, 3), ('submitted', True, 3), ('result', True, 3)):
            with self.subTest(phase=phase, enabled=enabled, count=count):
                flow = BattleFrames([[]], tickets=count)
                flow.task.config['未通关关卡自动挑战'] = enabled
                flow.task._supply_battle_phase = phase
                self.assertFalse(flow.run().success)
                self.assertEqual(flow.clicked, [])
                self.assertEqual(flow.task._supply_battle_phase, phase)

    def test_ambiguous_start_or_result_controls_do_not_click(self):
        for boxes in (labels('作战开始', '战斗开始'),
                      [*result(), label('确认', .4, .8)], [*result(), label('取消')]):
            with self.subTest(labels=[box.name for box in boxes]):
                flow = BattleFrames([boxes])
                self.assertFalse(flow.run().success)
                self.assertEqual(flow.clicked, ['挑战'])

    def test_backend_exception_after_challenge_or_next_keeps_ownership(self):
        for fail_on in ('挑战', '下一关'):
            with self.subTest(fail_on=fail_on):
                first = result(2, next_stage=True)
                flow = BattleFrames([first, first])
                def click(box, **kwargs):
                    if box.name == fail_on:
                        self.assertEqual(flow.task._supply_battle_phase, 'submitted')
                        raise RuntimeError('delivery uncertain')
                    flow.click(box, **kwargs)
                flow.task.click.side_effect = click
                with self.assertRaisesRegex(RuntimeError, 'delivery uncertain'):
                    flow.run()
                self.assertEqual(flow.task._supply_battle_phase, 'submitted')

    def test_cancellation_propagates_without_navigation(self):
        for exception in (TaskDisabledException, FinishedException):
            flow = BattleFrames([labels('行动完成')])
            flow.task.next_frame.side_effect = exception()
            with self.assertRaises(exception):
                flow.run()
            self.assertEqual(flow.clicked, ['挑战'])
            self.assertEqual(flow.task._supply_battle_phase, 'submitted')

    def test_deadline_after_ocr_prevents_start_click(self):
        flow = BattleFrames([labels('作战开始')])
        def read():
            flow.now = 901
            return labels('作战开始')
        flow.task.ocr.side_effect = read
        self.assertFalse(flow.run().success)
        self.assertEqual(flow.clicked, ['挑战'])

    def test_start_is_retried_from_each_fresh_frame_at_most_four_times(self):
        stages = [labels('作战开始') for _ in range(4)]
        flow = BattleFrames([*stages, result(), supplies(2), supplies(2)])
        self.assertTrue(flow.run().success)
        self.assertEqual(flow.clicked.count('作战开始'), 4)
        stuck = BattleFrames([labels('作战开始')])
        self.assertFalse(stuck.run().success)
        self.assertEqual(stuck.clicked.count('作战开始'), 4)
        self.assertEqual(stuck.task._supply_battle_phase, 'active')

    def test_dropped_challenge_returns_verified_list_without_claiming_a_win(self):
        flow = BattleFrames([supplies(3)])
        actual = flow.run()
        self.assertFalse(actual.success)
        self.assertTrue(actual.returned_to_list)
        self.assertEqual(actual.completed_stages, 0)
        self.assertEqual(actual.remaining_tickets, 3)
        self.assertGreaterEqual(flow.now, 5)
        self.assertEqual(flow.clicked, ['挑战'])

    def test_dropped_first_challenge_retries_current_verified_detail_then_wins(self):
        flow = BattleFrames([detail(), detail(), labels('资源加载中'), labels('作战开始'),
                             result(), supplies(2), supplies(2)])
        actual = flow.run()
        self.assertTrue(actual.success)
        self.assertEqual(actual.submitted_stages, 1)
        self.assertEqual(flow.clicked, ['挑战', '挑战', '作战开始', '确认离开'])
        self.assertEqual(flow.events[1][0], 1)

    def test_three_dropped_challenges_close_only_verified_detail_and_return_failure(self):
        flow = BattleFrames([detail()] * 6 + [supplies(3), supplies(3)])
        flow.task.back.side_effect = lambda **kwargs: flow.sleep(kwargs['after_sleep'])
        actual = flow.run()
        self.assertFalse(actual.success)
        self.assertTrue(actual.returned_to_list)
        self.assertEqual((actual.submitted_stages, actual.remaining_tickets), (1, 3))
        self.assertEqual(flow.clicked, ['挑战'] * 3)
        flow.task.back.assert_called_once()
        self.assertEqual(flow.task._supply_battle_phase, 'returned')

    def test_detail_cannot_be_mistaken_for_landing_list(self):
        flow = BattleFrames([result(), detail(2)])
        flow.task.supply_battle_max_frames = 5
        actual = flow.run()
        self.assertFalse(actual.returned_to_list)
        self.assertEqual(flow.task._supply_battle_phase, 'result')
        self.assertEqual(flow.clicked, ['挑战', '确认离开'])

    def test_challenge_retry_needs_same_selected_stage_cost_and_balance(self):
        for changed in ('selected', 'cost', 'balance'):
            with self.subTest(changed=changed):
                flow = BattleFrames([detail(2 if changed == 'balance' else 3)])
                flow.task.supply_battle_max_frames = 5
                if changed == 'selected':
                    flow.task._supply_selected.return_value = False
                elif changed == 'cost':
                    flow.task._supply_detail_cost.return_value = 2
                actual = flow.run()
                self.assertFalse(actual.returned_to_list)
                self.assertEqual(flow.clicked, ['挑战'])
                flow.task.back.assert_not_called()

    def test_selected_sidebar_hiding_tickets_still_allows_verified_challenge_retry(self):
        flow = BattleFrames([detail(None), detail(None), labels('作战开始'),
                             result(), supplies(2), supplies(2)])
        self.assertTrue(flow.run().success)
        self.assertEqual(flow.clicked, ['挑战', '挑战', '作战开始', '确认离开'])

    def test_missing_transition_has_entry_deadline_and_running_has_total_deadline(self):
        for state, expected_seconds in (([], 120), (labels('行动结束'), 900)):
            with self.subTest(state=state):
                flow = BattleFrames([state])
                actual = flow.run()
                self.assertFalse(actual.success)
                self.assertFalse(actual.returned_to_list)
                self.assertGreaterEqual(flow.now, expected_seconds)
                self.assertLess(flow.now, expected_seconds + 2)
                self.assertEqual(flow.clicked, ['挑战'])

    def test_labelled_locked_next_is_not_clicked(self):
        locked = [*result(2), label('下一关未解锁', .55, .8)]
        flow = BattleFrames([locked, supplies(2), supplies(2)])
        self.assertTrue(flow.run().success)
        self.assertEqual(flow.clicked, ['挑战', '确认离开'])

    def test_known_skip_prompt_is_confirmed_without_claiming_battle_result(self):
        prompt = [label('是否跳过本段动画', .5, .4), label('确认'), label('取消', .4, .8)]
        flow = BattleFrames([labels('作战开始'), [label('跳过', .9, .05)], prompt,
                             labels('行动结束'), result(), supplies(2), supplies(2)])
        self.assertTrue(flow.run().success)
        self.assertEqual(flow.clicked, ['挑战', '作战开始', '跳过', '确认', '确认离开'])

    def test_result_confirmation_is_retried_but_bounded(self):
        flow = BattleFrames([result()])
        actual = flow.run()
        self.assertFalse(actual.success)
        self.assertEqual(flow.clicked.count('确认离开'), 12)
        self.assertEqual(flow.task._supply_battle_phase, 'result')

    def test_unconfirmed_supply_combat_blocks_daily_recovery_and_account_switch(self):
        for phase in ('submitted', 'active', 'result'):
            with self.subTest(phase=phase):
                scenario = RoutineScenario(outcomes={'event_supply': False})
                child = scenario.children['event_supply']
                child._supply_battle_phase = phase
                self.assertFalse(scenario.task._recover_failed_module('event_supply', child))
                child.ensure_main.assert_not_called()
                with self.assertRaisesRegex(RuntimeError, '物资战斗'):
                    scenario.task._check_account_inputs_released([child])

    def test_returned_supply_combat_allows_ordinary_retry_recovery(self):
        for phase in ('idle', 'returned', None):
            with self.subTest(phase=phase):
                scenario = RoutineScenario(outcomes={'event_supply': False})
                child = scenario.children['event_supply']
                child._supply_battle_phase = phase
                self.assertTrue(scenario.task._recover_failed_module('event_supply', child))
                child.ensure_main.assert_called_once()

    def test_new_routine_does_not_navigate_before_reaching_unresolved_supply_module(self):
        for selected in (True, False):
            with self.subTest(supply_selected=selected):
                scenario = RoutineScenario(selected={'event_supply': selected})
                scenario.children['event_supply']._supply_battle_phase = 'active'
                scenario.children['event_supply'].recover_pending_supply_battle = Mock(return_value=False)
                self.assertFalse(scenario.task.execute_module())
                self.assertEqual(scenario.executed, [])
                for child in scenario.children.values():
                    child.ensure_main.assert_not_called()

    def test_manual_clean_navigation_return_is_reconciled_read_only(self):
        flow = BattleFrames([labels('战役推进', '限时开启', '活动层')])
        flow.task._supply_battle_phase = 'active'
        flow.task.is_main = Mock(return_value=True)
        self.assertTrue(flow.task.recover_pending_supply_battle())
        self.assertEqual(flow.task._supply_battle_phase, 'returned')
        self.assertEqual(flow.task.next_frame.call_count, 2)
        self.assertEqual(flow.task.is_main.call_count, 2)
        for call in flow.task.is_main.call_args_list:
            self.assertEqual(call.kwargs, {'esc': False})
        self.assertEqual(flow.clicked, [])
        flow.task.back.assert_not_called()

    def test_manual_clean_list_return_needs_two_matching_balances(self):
        flow = BattleFrames([supplies(2), supplies(1), supplies(1)])
        flow.task._supply_battle_phase = 'result'
        flow.task.is_main = Mock(side_effect=AssertionError('List is not navigation'))
        self.assertTrue(flow.task.recover_pending_supply_battle())
        self.assertEqual(flow.task.next_frame.call_count, 3)
        self.assertEqual(flow.task._supply_battle_phase, 'returned')
        self.assertEqual(flow.clicked, [])

    def test_manual_recovery_rejects_popups_or_combat_over_background_navigation(self):
        for blocker in ('确认', '取消', '是否退出作战', '游戏公告', '每日签到',
                        '行动完成', '资源加载中', '任务完成', '循环进行中'):
            with self.subTest(blocker=blocker):
                flow = BattleFrames([labels('战役推进', '限时开启', '活动层', blocker)])
                flow.task._supply_battle_phase = 'active'
                flow.task.is_main = Mock(return_value=True)
                self.assertFalse(flow.task.recover_pending_supply_battle())
                self.assertEqual(flow.task._supply_battle_phase, 'active')
                flow.task.is_main.assert_not_called()
                self.assertEqual(flow.clicked, [])

    def test_manual_recovery_rejects_sidebar_unknown_tickets_or_changing_pages(self):
        for frames in ([detail()], [supplies(None)], [supplies(1), supplies(2), supplies(1), supplies(2)]):
            with self.subTest(frames=frames):
                flow = BattleFrames(frames)
                flow.task._supply_battle_phase = 'submitted'
                flow.task.is_main = Mock(return_value=False)
                self.assertFalse(flow.task.recover_pending_supply_battle())
                self.assertEqual(flow.task._supply_battle_phase, 'submitted')
                self.assertEqual(flow.clicked, [])

    def test_manual_recovery_cancellation_and_capture_deadline_preserve_owned_phase(self):
        for error in (TaskDisabledException, FinishedException):
            with self.subTest(error=error):
                flow = BattleFrames([supplies(1)])
                flow.task._supply_battle_phase = 'active'
                flow.task.next_frame.side_effect = error()
                with self.assertRaises(error):
                    flow.task.recover_pending_supply_battle()
                self.assertEqual(flow.task._supply_battle_phase, 'active')
        flow = BattleFrames([supplies(1)])
        flow.task._supply_battle_phase = 'active'
        with patch('src.tasks.SupplyBattleMixin.time.monotonic', side_effect=[0, 0, 16]):
            self.assertFalse(flow.task.recover_pending_supply_battle())
        self.assertEqual(flow.task._supply_battle_phase, 'active')

    def test_new_routine_reconciles_manual_return_before_normal_execution(self):
        scenario = RoutineScenario()
        child = scenario.children['event_supply']
        child._supply_battle_phase = 'active'
        def recovered():
            self.assertEqual(scenario.executed, [])
            child._supply_battle_phase = 'returned'
            return True
        child.recover_pending_supply_battle = Mock(side_effect=recovered)
        self.assertTrue(scenario.task.execute_module())
        child.recover_pending_supply_battle.assert_called_once()
        self.assertIn('event_supply', scenario.executed)

    def test_failure_recovery_and_account_boundary_do_not_reconcile_just_submitted_combat(self):
        scenario = RoutineScenario()
        child = scenario.children['event_supply']
        child._supply_battle_phase = 'submitted'
        child.recover_pending_supply_battle = Mock(return_value=True)
        self.assertFalse(scenario.task._recover_failed_module('event_supply', child))
        with self.assertRaises(RuntimeError):
            scenario.task._check_account_inputs_released([child])
        child.recover_pending_supply_battle.assert_not_called()
        child.ensure_main.assert_not_called()


if __name__ == '__main__':
    unittest.main()
