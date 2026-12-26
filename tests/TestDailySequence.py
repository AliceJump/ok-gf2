"""Daily orchestration with real task methods and simulated child operations."""

import itertools
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from ok.task.exceptions import FinishedException, TaskDisabledException

from src.tasks.DailyTask import DailyTask


LOOP_COVERED = ('自动刷体力', '竞技场', '班组', '助战奖励', '动态祝福', '领任务')
LOOP_STATUS = '由游戏内自主循环处理（沿用游戏队列）'
NATIVE_CHAIN = ('活动层', '自主循环', '活动自律', '大月卡')
OTHER_BRANCHES = ('社区每日', '邮件', '情报和战前补给', '购买免费礼包', '探索领取', '闪耀星愿')
OTHER_STATUS = '自主循环基础流程未包含（保留原选项）'


class DailySequence:
    def __init__(self, config=None, results=None):
        executor = SimpleNamespace(scene=None, method=SimpleNamespace(width=1920, height=1080))
        self.task = DailyTask(executor, None)
        self.task.config = {'已确认启用游戏内全局自动功能': True} | (config or {})
        self.results = results or {}
        self.events = []
        self.statuses = {}
        self.operations = {}
        for key, operation in self.task.daily_steps():
            mocked = Mock(side_effect=lambda key=key: self.execute(key))
            self.operations[key] = mocked
            setattr(self.task, operation.__name__, mocked)
        self.task.ensure_main = Mock(side_effect=lambda **kw: self.events.append(('home', None)))
        self.task.info_set = Mock(side_effect=lambda key, value: self.statuses.__setitem__(key, value))
        self.task.log_info = Mock()
        # A scheduler test must never escape into live capture or game input.
        for name in ('click', 'click_box', 'send_key', 'next_frame', 'ocr'):
            setattr(self.task, name, Mock(side_effect=AssertionError('Unexpected game I/O: ' + name)))

    def execute(self, key):
        self.events.append(('task', key))
        result = self.results.get(key, True)
        if isinstance(result, BaseException):
            raise result
        return result

    @property
    def executed(self):
        return [key for event, key in self.events if event == 'task']


class TestDailySequence(unittest.TestCase):
    def assert_no_game_input(self, sequence):
        sequence.task.ensure_main.assert_not_called()
        for name in ('click', 'click_box', 'send_key', 'next_frame', 'ocr'):
            getattr(sequence.task, name).assert_not_called()

    def test_steps_have_unique_configuration_keys_and_callable_operations(self):
        task = DailyTask(SimpleNamespace(scene=None), None)
        steps = task.daily_steps()
        keys = [key for key, _ in steps]
        self.assertEqual(len(keys), len(set(keys)))
        for key, operation in steps:
            with self.subTest(key=key):
                self.assertIn(key, task.default_config)
                self.assertTrue(callable(operation))

    def test_final_rewards_follow_exploration_star_wish_and_friend_blessings(self):
        sequence = DailySequence()
        sequence.task.config.update(dict.fromkeys(sequence.operations, True))
        sequence.task.config['自主循环'] = False
        sequence.task.run()
        self.assertEqual(sequence.executed[-2:], ['领任务', '大月卡'])
        for source in ('探索领取', '闪耀星愿', '助战奖励', '动态祝福'):
            for reward in ('领任务', '大月卡'):
                with self.subTest(source=source, reward=reward):
                    self.assertLess(sequence.executed.index(source), sequence.executed.index(reward))
        for name, operation in sequence.operations.items():
            if name == '自主循环':
                operation.assert_not_called()
            else:
                operation.assert_called_once()

    def test_activity_floor_precedes_manual_combat_when_loop_is_disabled(self):
        sequence = DailySequence()
        sequence.task.config.update(dict.fromkeys(sequence.operations, True))
        sequence.task.config['自主循环'] = False
        sequence.task.run()
        floor_index = sequence.executed.index('活动层')
        for name in ('活动自律', '自动刷体力', '竞技场', '班组', '闪耀星愿'):
            with self.subTest(task=name):
                self.assertLess(floor_index, sequence.executed.index(name))

    def test_native_mode_runs_only_the_four_ordered_basic_steps(self):
        sequence = DailySequence()
        sequence.task.config.update(dict.fromkeys(sequence.operations, True))
        before = dict(sequence.task.config)
        sequence.task.run()
        self.assertEqual(sequence.executed, list(NATIVE_CHAIN))
        self.assertEqual(sequence.task.ensure_main.call_count, 4)
        self.assertEqual(sequence.task.config, before)
        for key in LOOP_COVERED:
            sequence.operations[key].assert_not_called()
            self.assertEqual(sequence.statuses[key], LOOP_STATUS)
        for key in OTHER_BRANCHES:
            sequence.operations[key].assert_not_called()
            self.assertEqual(sequence.statuses[key], OTHER_STATUS)

    def test_native_mode_honors_each_basic_switch_and_preserves_all_saved_values(self):
        for flags in itertools.product((False, True), repeat=3):
            with self.subTest(flags=flags):
                options = dict.fromkeys(OTHER_BRANCHES + LOOP_COVERED, True) | {'自主循环': True}
                options.update(dict(zip(('活动层', '活动自律', '大月卡'), flags)))
                sequence = DailySequence(options)
                before = dict(sequence.task.config)
                sequence.task.run()
                expected = [key for key in NATIVE_CHAIN if options[key]]
                self.assertEqual(sequence.executed, expected)
                self.assertEqual(sequence.task.ensure_main.call_count, len(expected))
                self.assertEqual(sequence.task.config, before)
                for key in NATIVE_CHAIN:
                    self.assertEqual(sequence.operations[key].call_count, int(options[key]))
                    if not options[key]:
                        self.assertEqual(sequence.statuses[key], '按配置跳过')

    def test_legacy_default_options_do_not_insert_branches_into_native_mode(self):
        sequence = DailySequence()
        sequence.task.config.update(sequence.task.default_config)
        sequence.task.config.update({'自主循环': True, '已确认启用游戏内全局自动功能': True})
        before = dict(sequence.task.config)
        sequence.task.run()
        self.assertEqual(sequence.executed, list(NATIVE_CHAIN))
        self.assertEqual(sequence.task.config, before)
        for key in OTHER_BRANCHES:
            sequence.operations[key].assert_not_called()
            self.assertEqual(sequence.statuses[key], OTHER_STATUS)

    def test_old_branch_failures_cannot_block_the_native_basic_chain(self):
        sequence = DailySequence(dict.fromkeys(NATIVE_CHAIN + OTHER_BRANCHES, True),
                                 {key: RuntimeError('Legacy branch must not execute') for key in OTHER_BRANCHES})
        sequence.task.run()
        self.assertEqual(sequence.executed, list(NATIVE_CHAIN))
        sequence.task.log_info.assert_called_once_with('所选日常已完成', notify=True)

    def test_failed_basic_steps_are_reported_after_remaining_basic_steps(self):
        sequence = DailySequence(dict.fromkeys(NATIVE_CHAIN + OTHER_BRANCHES, True),
                                 {'活动层': False, '活动自律': None})
        with self.assertRaises(RuntimeError) as caught:
            sequence.task.run()
        self.assertEqual(sequence.executed, list(NATIVE_CHAIN))
        self.assertIn('未完成：活动层', str(caught.exception))
        self.assertIn('完成状态未确认：活动自律', str(caught.exception))
        self.assertNotIn('邮件', str(caught.exception))
        sequence.task.log_info.assert_not_called()

    def test_obsolete_dispatch_ui_is_removed_without_replacing_saved_loop_choice(self):
        for enabled in (False, True):
            with self.subTest(loop=enabled):
                sequence = DailySequence({'自主循环': enabled, '公共区/调度室': False})
                before = dict(sequence.task.config)
                for mapping in (sequence.task.default_config, sequence.task.config_description,
                                sequence.task.default_config_group, sequence.task.config_type):
                    self.assertNotIn('公共区/调度室', mapping)
                self.assertNotIn('自主循环跳过项', sequence.task.default_config_group)
                self.assertIn('浇水', sequence.task.config_description['活动层'])
                sequence.task.run()
                self.assertEqual(sequence.task.config, before)
                self.assertEqual(sequence.executed, ['自主循环'] if enabled else [])

    def test_disabled_tasks_are_recorded_without_running_them(self):
        sequence = DailySequence({'邮件': True, '大月卡': True, '班组': False, '尘烟': True})
        sequence.task.run()
        self.assertEqual(sequence.executed, ['邮件', '大月卡'])
        for key, operation in sequence.operations.items():
            if key in ('邮件', '大月卡'):
                operation.assert_called_once()
                self.assertEqual(sequence.statuses[key], '已确认完成')
            else:
                operation.assert_not_called()
                self.assertEqual(sequence.statuses[key], '按配置跳过')
        self.assertEqual(sequence.task.ensure_main.call_count, 2)

    def test_no_selection_does_not_capture_navigate_or_run_tasks(self):
        sequence = DailySequence()
        sequence.task.run()
        self.assertEqual(sequence.executed, [])
        self.assert_no_game_input(sequence)
        sequence.task.log_info.assert_called_once_with('未选择日常项目', notify=True)

    def test_community_only_does_not_access_the_game(self):
        sequence = DailySequence({'社区每日': True})
        sequence.task.run()
        self.assertEqual(sequence.executed, ['社区每日'])
        self.assert_no_game_input(sequence)
        self.assertEqual(sequence.statuses['社区每日'], '已确认完成')

    def test_failed_community_only_still_has_no_game_actions(self):
        sequence = DailySequence({'社区每日': True}, {'社区每日': False})
        with self.assertRaisesRegex(RuntimeError, '未完成：社区每日'):
            sequence.task.run()
        self.assert_no_game_input(sequence)
        sequence.task.log_info.assert_not_called()

    def test_game_steps_each_have_a_home_check_but_community_does_not(self):
        sequence = DailySequence({'社区每日': True, '邮件': True, '活动层': True, '领任务': True})
        sequence.task.run()
        self.assertEqual(sequence.events, [
            ('task', '社区每日'),
            ('home', None), ('task', '邮件'),
            ('home', None), ('task', '活动层'),
            ('home', None), ('task', '领任务'),
        ])

    def test_loop_skips_all_six_manual_steps_and_old_parent_false_does_not_disable_it(self):
        sequence = DailySequence(dict.fromkeys(LOOP_COVERED, True) |
                                 {'自主循环': True, '公共区/调度室': False, '邮件': True})
        sequence.task.run()
        self.assertEqual(sequence.executed, ['自主循环'])
        self.assertEqual(sequence.task.ensure_main.call_count, 1)
        self.assertEqual(sequence.statuses['邮件'], OTHER_STATUS)
        for key in LOOP_COVERED:
            self.assertEqual(sequence.statuses[key], LOOP_STATUS)
            sequence.operations[key].assert_not_called()

    def test_loop_owns_six_tasks_even_when_old_manual_switches_are_off(self):
        sequence = DailySequence(dict.fromkeys(LOOP_COVERED, False) | {'自主循环': True})
        sequence.task.run()
        self.assertEqual(sequence.executed, ['自主循环'])
        sequence.task.ensure_main.assert_called_once()
        for key in LOOP_COVERED:
            self.assertEqual(sequence.statuses[key], LOOP_STATUS)
            sequence.operations[key].assert_not_called()

    def test_disabled_loop_keeps_all_selected_manual_fallbacks(self):
        sequence = DailySequence(dict.fromkeys(LOOP_COVERED, True) | {'自主循环': False})
        sequence.task.run()
        self.assertEqual(sequence.executed, list(LOOP_COVERED))
        self.assertEqual(sequence.task.ensure_main.call_count, 6)
        sequence.operations['自主循环'].assert_not_called()
        for key in LOOP_COVERED:
            sequence.operations[key].assert_called_once()
            self.assertEqual(sequence.statuses[key], '已确认完成')

    def test_failed_or_unverified_loop_never_triggers_automatic_manual_fallback(self):
        for result in (False, None):
            with self.subTest(result=result):
                sequence = DailySequence(dict.fromkeys(LOOP_COVERED, True) |
                                         {'自主循环': True, '大月卡': True}, {'自主循环': result})
                with self.assertRaisesRegex(RuntimeError, '自主循环'):
                    sequence.task.run()
                self.assertEqual(sequence.executed, ['自主循环', '大月卡'])
                for key in LOOP_COVERED:
                    self.assertEqual(sequence.statuses[key], LOOP_STATUS)
                    sequence.operations[key].assert_not_called()
                sequence.task.log_info.assert_not_called()

    def test_false_and_none_have_distinct_failure_status_and_no_success_notice(self):
        for result, status, summary in ((False, '未完成', '未完成：邮件'),
                                        (None, '已执行，完成状态未确认', '完成状态未确认：邮件')):
            with self.subTest(result=result):
                sequence = DailySequence({'邮件': True}, {'邮件': result})
                with self.assertRaisesRegex(RuntimeError, summary):
                    sequence.task.run()
                self.assertEqual(sequence.statuses['邮件'], status)
                sequence.task.log_info.assert_not_called()

    def test_truthy_non_boolean_result_does_not_count_as_verified_success(self):
        for result in (1, 'done', {'done': True}):
            with self.subTest(result=result):
                sequence = DailySequence({'邮件': True}, {'邮件': result})
                with self.assertRaisesRegex(RuntimeError, '完成状态未确认：邮件'):
                    sequence.task.run()
                sequence.task.log_info.assert_not_called()

    def test_failure_and_unverified_result_do_not_prevent_final_reward_steps(self):
        sequence = DailySequence(
            {key: True for key in ('活动层', '探索领取', '闪耀星愿', '领任务', '大月卡')},
            {'活动层': False, '闪耀星愿': None},
        )
        with self.assertRaises(RuntimeError) as raised:
            sequence.task.run()
        self.assertIn('未完成：活动层', str(raised.exception))
        self.assertIn('完成状态未确认：闪耀星愿', str(raised.exception))
        self.assertEqual(sequence.executed, ['活动层', '探索领取', '闪耀星愿', '领任务', '大月卡'])
        self.assertEqual(sequence.statuses['领任务'], '已确认完成')
        self.assertEqual(sequence.statuses['大月卡'], '已确认完成')
        sequence.task.log_info.assert_not_called()

    def test_exceptions_and_cancellation_propagate_unchanged_and_stop_later_steps(self):
        for exception_type in (RuntimeError, TaskDisabledException, FinishedException):
            with self.subTest(error=exception_type.__name__):
                error = exception_type('original child failure')
                sequence = DailySequence({'邮件': True, '活动层': True, '领任务': True, '大月卡': True},
                                         {'活动层': error})
                with self.assertRaises(exception_type) as raised:
                    sequence.task.run()
                self.assertIs(raised.exception, error)
                self.assertEqual(sequence.executed, ['邮件', '活动层'])
                sequence.operations['领任务'].assert_not_called()
                sequence.operations['大月卡'].assert_not_called()
                sequence.task.log_info.assert_not_called()

    def test_home_recovery_failure_or_cancellation_prevents_child_execution(self):
        for exception_type in (RuntimeError, TaskDisabledException, FinishedException):
            with self.subTest(error=exception_type.__name__):
                error = exception_type('original home failure')
                sequence = DailySequence({'邮件': True, '领任务': True})
                sequence.task.ensure_main.side_effect = error
                with self.assertRaises(exception_type) as raised:
                    sequence.task.run()
                self.assertIs(raised.exception, error)
                self.assertEqual(sequence.executed, [])
                sequence.task.log_info.assert_not_called()

    def test_verified_selected_steps_emit_one_success_notice(self):
        sequence = DailySequence({'邮件': True, '领任务': True, '大月卡': True})
        sequence.task.run()
        sequence.task.log_info.assert_called_once_with('所选日常已完成', notify=True)


if __name__ == '__main__':
    unittest.main()
