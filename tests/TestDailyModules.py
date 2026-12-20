"""Independent daily modules with real task classes and mocked game operations.

These tests never initialize capture, start an executor thread, or send game
input. Configuration loading is tested only in a temporary directory.
"""

from copy import deepcopy
import itertools
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ok import Box, Config, og
from ok.core.task_manager import TaskManager
from ok.task.TaskExecutor import TaskExecutor
from ok.task.exceptions import FinishedException, TaskDisabledException

from src.tasks.BaseGfTask import BaseGfTask
from src.tasks.daily.ActivityAreaTask import ActivityAreaTask
from src.tasks.daily.DailyRoutineTask import DailyRoutineTask
from src.tasks.daily.EventSupplyTask import EventSupplyTask
from src.tasks.daily.NativeLoopTask import NativeLoopTask
from src.tasks.daily.PassRewardTask import PassRewardTask
from src.tasks.daily.SupplementalRewardTask import SupplementalRewardTask
from src.tasks.daily.defaults import EVENT_SUPPLY_DEFAULTS, PASS_REWARD_DEFAULTS


MODULES = (
    ('activity_area', '活动区日常', ActivityAreaTask),
    ('native_loop', '游戏自主循环', NativeLoopTask),
    ('event_supply', '活动物资', EventSupplyTask),
    ('supplemental_rewards', '邮件与免费礼包', SupplementalRewardTask),
    ('pass_rewards', '巡录领奖', PassRewardTask),
)
MODULE_IDS = tuple(module_id for module_id, _, _ in MODULES)
LEGACY_SWITCHES = (
    '活动层', '自主循环', '活动自律', '大月卡', '社区每日', '邮件',
    '自动刷体力', '刷钱本', '竞技场', '班组', '助战奖励', '动态祝福',
    '领任务', '购买免费礼包', '探索领取', '闪耀星愿',
)
FORBIDDEN_IO = ('click', 'click_box', 'send_key', 'next_frame', 'ocr')
LEGACY_OPERATIONS = (
    'battle', 'arena', 'guild', 'shopping', 'claim_quest', 'community_daily',
    'collect_friend_blessings', 'explore_claim',
)


def make_task(task_class, executor=None):
    executor = executor or SimpleNamespace(scene=None, current_task=None)
    if not hasattr(executor, 'method'):
        executor.method = SimpleNamespace(width=1920, height=1080)
    task = task_class(executor, None)
    task.config = deepcopy(task.default_config)
    task.sleep = Mock()
    task.ensure_main = Mock(return_value=True)
    task.log_info = Mock()
    task.log_error = Mock()
    task.screenshot = Mock()
    if task_class is NativeLoopTask:
        # Resume behavior has its own screenshot/state tests. These scenarios
        # represent a fresh queue launch, whose activity prerequisite remains.
        task.try_resume_native_loop = Mock(return_value=None)
        task.recover_failed_loop = Mock(return_value=True)
        task.can_retry_failed_loop = Mock(return_value=True)
    elif task_class is PassRewardTask:
        # Dialog cancellation has its own frame/control tests. Routine
        # scenarios exercise only the verified navigation outcome here.
        task.recover_failed_pass_rewards = Mock(side_effect=lambda: task.ensure_main())
    for name in FORBIDDEN_IO + LEGACY_OPERATIONS:
        setattr(task, name, Mock(side_effect=AssertionError('Unexpected game operation: ' + name)))
    return task


class RoutineScenario:
    def __init__(self, selected=None, outcomes=None, activity_exhausted=None, modules=None):
        # This suite preserves the original five-module scenarios. Extended
        # graph tests pass the real class registry explicitly below.
        modules = tuple(modules or MODULES)
        self.modules = modules
        self.executor = SimpleNamespace(scene=None, current_task=None)
        self.task = make_task(DailyRoutineTask, self.executor)
        # These existing scenarios explicitly exercise one account. The
        # two-account orchestration has its own tests with the default enabled.
        self.task.config['自动切换账号'] = False
        self.task.modules = modules
        self.executor.current_task = self.task
        self.selected = dict.fromkeys((m[0] for m in modules), True)
        self.selected.update(selected or {})
        self.outcomes = outcomes or {}
        self.activity_exhausted = activity_exhausted
        self.events = []
        self.children = {}
        self.configs = {}
        self.config_values = {}
        self.infos = {}
        for module_id, key, task_class in modules:
            self.task.config[key] = self.selected[module_id]
            child = make_task(task_class, self.executor)
            child.config['test_module_identity'] = module_id
            child.info = {'previous_run': module_id}
            self.children[module_id] = child
            self.configs[module_id] = child.config
            self.config_values[module_id] = deepcopy(child.config)
            self.infos[module_id] = child.info
            child.execute_module = Mock(side_effect=lambda module_id=module_id: self.execute(module_id))
            child.run = Mock(side_effect=AssertionError('Routine must call execute_module, not standalone run'))
            child.enable = Mock(side_effect=AssertionError('Do not queue a child from the routine'))
            child.start = Mock(side_effect=AssertionError('Do not start a second executor task'))
            child.disable = Mock(side_effect=AssertionError('Do not change a child enabled state'))
        self.task.get_task_by_class = Mock(side_effect=self.lookup)
        self.task.sleep = Mock(side_effect=lambda seconds: self.events.append(('sleep', seconds)))
        self.task.ensure_main = Mock(side_effect=AssertionError('Each selected module owns its entry navigation'))
        self.parent_config = self.task.config
        self.parent_config_values = deepcopy(self.task.config)

    def lookup(self, task_class):
        for module_id, _, expected_class in self.modules:
            if task_class is expected_class:
                return self.children[module_id]
        raise AssertionError('Unexpected task class: ' + repr(task_class))

    def execute(self, module_id):
        child = self.children[module_id]
        if self.executor.current_task is not self.task:
            raise AssertionError('The running executor task must remain the routine')
        if child.config is not self.configs[module_id] or child.config != self.config_values[module_id]:
            raise AssertionError('A module must execute using its own unchanged configuration')
        self.events.append(('module', module_id))
        child.info['current_module'] = module_id
        if module_id == 'activity_area' and self.activity_exhausted is not None:
            child.activity_area_retries_exhausted = self.activity_exhausted
        outcome = self.outcomes.get(module_id, True)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    @property
    def executed(self):
        return [value for kind, value in self.events if kind == 'module']

    def assert_preserved(self, case):
        case.assertIs(self.executor.current_task, self.task)
        case.assertIs(self.task.config, self.parent_config)
        case.assertEqual(self.task.config, self.parent_config_values)
        for module_id, child in self.children.items():
            case.assertIs(child.config, self.configs[module_id])
            case.assertEqual(child.config, self.config_values[module_id])
            case.assertIs(child.info, self.infos[module_id])
            case.assertEqual(child.info, {'previous_run': module_id})
            child.enable.assert_not_called()
            child.start.assert_not_called()
            child.disable.assert_not_called()
            child.run.assert_not_called()


class TestDailyModules(unittest.TestCase):
    def test_routine_shares_login_entry_and_clears_child_context(self):
        scenario = RoutineScenario(selected=dict.fromkeys(MODULE_IDS, False))
        scenario.task.config['活动区日常'] = True
        child = scenario.children['activity_area']
        def execute():
            self.assertIs(child._home_login_session, scenario.task._home_login_session)
            self.assertTrue(child._home_login_session['pending'])
            return True
        child.execute_module.side_effect = execute
        self.assertTrue(scenario.task.execute_module())
        self.assertFalse(child._home_startup_pending)
        self.assertIsNone(child._home_login_session)
        self.assertIsNone(scenario.task._home_login_session)

    def test_standalone_module_marks_entry_and_clears_it_after_failure(self):
        task = make_task(ActivityAreaTask)
        def execute():
            self.assertTrue(task._home_login_session['pending'])
            return False
        task.execute_module = Mock(side_effect=execute)
        with self.assertRaises(RuntimeError):
            task.run()
        self.assertFalse(task._home_startup_pending)
        self.assertIsNone(task._home_login_session)

    def record_entry_probes(self, task, events, label):
        task.ensure_main = BaseGfTask.ensure_main.__get__(task)
        def wait(condition, **kwargs):
            events.append((label, task._home_login_probe_remaining))
            return True
        task.wait_until = Mock(side_effect=wait)

    def test_routine_only_first_navigation_may_probe_login_and_retries_do_not_rearm(self):
        scenario = RoutineScenario()
        probes = []
        for module_id, child in scenario.children.items():
            self.record_entry_probes(child, probes, module_id)
            def execute(child=child):
                self.assertTrue(child.ensure_main())
                self.assertTrue(child.ensure_main())
                return True
            child.execute_module.side_effect = execute
        self.assertTrue(scenario.task.execute_module())
        self.assertEqual(probes, [(module_id, 4 if index == 0 and attempt == 0 else 0)
                                  for index, module_id in enumerate(MODULE_IDS)
                                  for attempt in range(2)])
        for child in scenario.children.values():
            self.assertIsNone(child._home_login_session)
            self.assertFalse(child._home_login_pending)

    def test_loop_result_fade_then_home_does_not_trigger_login_click_bursts(self):
        scenario = RoutineScenario(selected={'event_supply': False,
                                             'supplemental_rewards': False,
                                             'pass_rewards': False})
        activity = scenario.children['activity_area']
        loop = scenario.children['native_loop']
        probes = []
        self.record_entry_probes(activity, probes, 'activity')
        activity.execute_module.side_effect = lambda: activity.ensure_main()
        loop.ensure_main = BaseGfTask.ensure_main.__get__(loop)
        loop.ocr = Mock(side_effect=[[], [Box(1600, 200, 200, 40, name='整备室'),
                                         Box(1600, 300, 200, 40, name='活动层')]])
        loop.find_one = Mock(return_value=None)
        loop.next_frame = Mock()
        loop.back = Mock()
        loop.click = Mock()
        def wait(condition, **kwargs):
            self.assertFalse(condition())  # Brief transition after returning.
            return condition()  # First clean navigation is sufficient.
        loop.wait_until = Mock(side_effect=wait)
        loop.execute_module.side_effect = lambda: loop.ensure_main(time_out=60)
        self.assertTrue(scenario.task.execute_module())
        loop.click.assert_not_called()
        loop.back.assert_called_once()
        self.assertEqual(loop.ocr.call_count, 2)

    def test_exhausted_activity_without_navigation_cannot_leave_probe_for_loop_result(self):
        from TestAutoLoop import Frames, label, loop_page, summary
        scenario = RoutineScenario(
            selected={'event_supply': False, 'supplemental_rewards': False,
                      'pass_rewards': False},
            outcomes={'activity_area': False}, activity_exhausted=True)
        running = [label('循环进行中——', .5, .93)]
        flow = Frames([loop_page(), running, summary(), summary()])
        loop = flow.task
        loop.execute_module = loop.run_native_loop
        scenario.children['native_loop'] = loop
        probes = []
        self.record_entry_probes(loop, probes, 'loop-result')
        # Activity stopped before any ensure_main, so only recognition of the
        # actual loop page can consume the unused initial login opportunity.
        self.assertTrue(scenario.task.execute_module())
        self.assertEqual(scenario.task.module_results['native_loop'], 'completed')
        self.assertEqual(probes, [('loop-result', 0)])
        self.assertIsNone(loop._home_login_session)

    def test_new_routine_invocation_rearms_once_even_when_first_modules_are_skipped(self):
        scenario = RoutineScenario(selected=dict.fromkeys(MODULE_IDS, False))
        scenario.task.config['巡录领奖'] = True
        child = scenario.children['pass_rewards']
        probes = []
        self.record_entry_probes(child, probes, 'pass')
        child.execute_module.side_effect = lambda: child.ensure_main()
        for _ in range(2):
            self.assertTrue(scenario.task.execute_module())
            self.assertIsNone(scenario.task._home_login_session)
        self.assertEqual(probes, [('pass', 4), ('pass', 4)])

    def test_standalone_new_invocation_has_one_probe_and_clears_stale_login_flags(self):
        task = make_task(EventSupplyTask)
        probes = []
        self.record_entry_probes(task, probes, 'supply')
        def execute():
            self.assertFalse(task._home_login_pending)
            task.ensure_main()
            task.ensure_main()
            task._home_login_pending = True
            return True
        task.execute_module = Mock(side_effect=execute)
        for _ in range(2):
            task.run()
            self.assertIsNone(task._home_login_session)
            self.assertFalse(task._home_login_pending)
        self.assertEqual(probes, [('supply', 4), ('supply', 0)] * 2)

    def test_cancelled_child_detaches_shared_probe_and_next_invocation_starts_fresh(self):
        scenario = RoutineScenario(selected=dict.fromkeys(MODULE_IDS, False))
        scenario.task.config['活动区日常'] = True
        child = scenario.children['activity_area']
        probes = []
        self.record_entry_probes(child, probes, 'activity')
        def cancelled():
            child.ensure_main()
            child._home_login_pending = True
            raise TaskDisabledException()
        child.execute_module.side_effect = cancelled
        with self.assertRaises(TaskDisabledException):
            scenario.task.execute_module()
        self.assertIsNone(child._home_login_session)
        self.assertIsNone(scenario.task._home_login_session)
        self.assertFalse(child._home_login_pending)
        child.execute_module.side_effect = lambda: child.ensure_main()
        self.assertTrue(scenario.task.execute_module())
        self.assertEqual(probes, [('activity', 4), ('activity', 4)])

    def test_native_standalone_result_return_reuses_consumed_activity_entry(self):
        task = make_task(NativeLoopTask)
        activity = make_task(ActivityAreaTask, task.executor)
        task.get_task_by_class = Mock(return_value=activity)
        probes = []
        self.record_entry_probes(activity, probes, 'activity')
        self.record_entry_probes(task, probes, 'loop-result')
        activity.execute_module = Mock(side_effect=lambda: activity.ensure_main())
        task.execute_module = Mock(side_effect=lambda: task.ensure_main())
        task.run()
        self.assertEqual(probes, [('activity', 4), ('loop-result', 0)])
        self.assertIsNone(task._home_login_session)
        self.assertIsNone(activity._home_login_session)

    def test_existing_loop_resume_return_never_receives_login_probe(self):
        task = make_task(NativeLoopTask)
        probes = []
        self.record_entry_probes(task, probes, 'resume-result')
        task.try_resume_native_loop.side_effect = lambda: task.ensure_main()
        task.get_task_by_class = Mock(side_effect=AssertionError('Do not restart activity'))
        task.run()
        self.assertEqual(probes, [('resume-result', 0)])
        self.assertIsNone(task._home_login_session)

    def test_routine_exposes_new_module_switches_without_legacy_business_switches(self):
        task = make_task(DailyRoutineTask)
        for _, key, _ in MODULES:
            self.assertIs(type(task.default_config[key]), bool)
        self.assertFalse(set(LEGACY_SWITCHES).intersection(task.default_config))

    def test_all_module_selection_combinations_obey_the_single_stamina_dependency(self):
        for flags in itertools.product((False, True), repeat=len(MODULES)):
            with self.subTest(flags=flags):
                selected = dict(zip(MODULE_IDS, flags))
                scenario = RoutineScenario(selected)
                blocked = selected['native_loop'] and not selected['activity_area']
                completed_before_pass = [module_id for module_id in MODULE_IDS[:-1]
                                         if selected[module_id]
                                         and not (module_id == 'native_loop' and blocked)]
                pass_blocked = (selected['pass_rewards'] and any(flags[:-1])
                                and not completed_before_pass)
                self.assertIs(scenario.task.execute_module(), True)
                expected = completed_before_pass + (
                    ['pass_rewards'] if selected['pass_rewards'] and not pass_blocked else [])
                self.assertEqual(scenario.executed, expected)
                for module_id in MODULE_IDS:
                    status = ('skipped' if not selected[module_id] else
                              'blocked' if (module_id == 'native_loop' and blocked
                                            or module_id == 'pass_rewards' and pass_blocked)
                              else 'completed')
                    self.assertEqual(scenario.task.module_results[module_id], status)
                scenario.assert_preserved(self)

    def test_every_non_true_result_exhausts_three_attempts_without_false_success(self):
        for module_id in MODULE_IDS:
            for outcome in (False, None, 0, 1, '', 'completed', [], {'success': True}):
                with self.subTest(module=module_id, outcome=outcome):
                    scenario = RoutineScenario(outcomes={module_id: outcome})
                    self.assertTrue(scenario.task.execute_module())
                    expected = [name for name in MODULE_IDS for _ in range(3 if name == module_id else 1)]
                    self.assertEqual(scenario.executed, expected)
                    self.assertEqual(scenario.task.module_results[module_id], 'failed')
                    self.assertEqual(scenario.children[module_id].ensure_main.call_count, 3)
                    scenario.assert_preserved(self)

    def test_failed_activity_still_allows_independent_supply_and_pass_modules(self):
        scenario = RoutineScenario(outcomes={'activity_area': False})
        self.assertIs(scenario.task.execute_module(), True)
        self.assertEqual(scenario.executed, ['activity_area'] * 3 + ['native_loop', 'event_supply', 'supplemental_rewards', 'pass_rewards'])
        self.assertEqual(scenario.task.module_results, {
            'activity_area': 'failed', 'native_loop': 'completed',
            'event_supply': 'completed', 'supplemental_rewards': 'completed', 'pass_rewards': 'completed',
        })

    def test_activity_exhausted_this_run_allows_native_but_keeps_routine_failed(self):
        for outcome in (False, None):
            with self.subTest(outcome=outcome):
                scenario = RoutineScenario(
                    selected={'event_supply': False, 'supplemental_rewards': False},
                    outcomes={'activity_area': outcome}, activity_exhausted=True)
                scenario.task.run()
                self.assertEqual(scenario.executed, ['activity_area', 'native_loop', 'pass_rewards'])
                self.assertEqual(scenario.task.module_results['activity_area'], 'failed')
                self.assertEqual(scenario.task.module_results['native_loop'], 'completed')
                self.assertEqual(scenario.task.module_results['pass_rewards'], 'completed')
                self.assertIn('失败后跳过', scenario.task.info['活动区日常'])
                self.assertIn('部分任务失败或跳过', scenario.task.log_info.call_args.args[0])
                scenario.assert_preserved(self)

    def test_exhausted_marker_must_be_strict_true_for_this_run(self):
        for marker in (False, None, 1, 'true', [], {'exhausted': True}):
            with self.subTest(marker=marker):
                scenario = RoutineScenario(
                    selected={'event_supply': False, 'supplemental_rewards': False},
                    outcomes={'activity_area': False}, activity_exhausted=marker)
                self.assertIs(scenario.task.execute_module(), True)
                self.assertEqual(scenario.executed, ['activity_area'] * 3 + ['native_loop', 'pass_rewards'])
                self.assertEqual(scenario.task.module_results['native_loop'], 'completed')
                self.assertEqual(scenario.task.module_results['pass_rewards'], 'completed')

    def test_previous_run_exhaustion_cannot_unlock_native_after_unmarked_failure(self):
        scenario = RoutineScenario(outcomes={'activity_area': False}, activity_exhausted=True)
        self.assertIs(scenario.task.execute_module(), True)
        self.assertIn('native_loop', scenario.executed)
        scenario.events.clear()
        scenario.activity_exhausted = None
        self.assertIs(scenario.children['activity_area'].activity_area_retries_exhausted, True)
        self.assertIs(scenario.task.execute_module(), True)
        self.assertEqual(scenario.executed, ['activity_area'] * 3 + ['native_loop', 'event_supply',
                                             'supplemental_rewards', 'pass_rewards'])
        self.assertIs(scenario.children['activity_area'].activity_area_retries_exhausted, False)
        self.assertEqual(scenario.task.module_results['native_loop'], 'completed')

    def test_submitted_supply_never_restarts_on_uncertain_result_or_input_exception(self):
        for outcome in (False, RuntimeError('confirmation delivery uncertain')):
            with self.subTest(outcome=outcome):
                scenario = RoutineScenario(outcomes={'event_supply': outcome})
                supply = scenario.children['event_supply']

                def submit():
                    supply._supply_sweep_submitted = True
                    return scenario.execute('event_supply')

                supply.execute_module.side_effect = submit
                self.assertTrue(scenario.task.execute_module())
                supply.execute_module.assert_called_once()
                supply.ensure_main.assert_called_once()
                self.assertEqual(scenario.task.module_results['event_supply'], 'failed')
                self.assertEqual(scenario.task.module_results['supplemental_rewards'], 'completed')
                scenario.task._reset_account_state_after_switch()
                self.assertIs(supply._supply_sweep_submitted, False)

    def test_unselected_activity_cannot_reuse_previous_exhaustion(self):
        scenario = RoutineScenario(selected={'activity_area': False, 'event_supply': False,
                                             'supplemental_rewards': False})
        scenario.children['activity_area'].activity_area_retries_exhausted = True
        self.assertIs(scenario.task.execute_module(), True)
        self.assertEqual(scenario.executed, [])
        self.assertEqual(scenario.task.module_results['activity_area'], 'skipped')
        self.assertEqual(scenario.task.module_results['native_loop'], 'blocked')
        self.assertEqual(scenario.task.module_results['pass_rewards'], 'blocked')

    def test_all_previous_modules_failed_defers_pass_but_finishes_the_account(self):
        for exhausted in (False, True):
            with self.subTest(exhausted=exhausted):
                scenario = RoutineScenario(outcomes=dict.fromkeys(MODULE_IDS[:-1], False), activity_exhausted=exhausted)
                self.assertTrue(scenario.task.execute_module())
                expected = ['activity_area'] * (1 if exhausted else 3)
                expected += [name for name in MODULE_IDS[1:-1] for _ in range(3)]
                self.assertEqual(scenario.executed, expected)
                self.assertEqual(scenario.task.module_results['pass_rewards'], 'blocked')
                self.assertEqual(scenario.task.info['巡录领奖'], '前序日常均未完成，暂不领取')
                scenario.children['pass_rewards'].execute_module.assert_not_called()
                scenario.assert_preserved(self)

    def test_entry_failure_recovers_before_independent_modules_continue(self):
        scenario = RoutineScenario(outcomes={'activity_area': False, 'native_loop': False, 'supplemental_rewards': False}, activity_exhausted=True)
        self.assertTrue(scenario.task.execute_module())
        self.assertEqual(scenario.executed, ['activity_area'] + ['native_loop'] * 3 + ['event_supply'] + ['supplemental_rewards'] * 3 + ['pass_rewards'])
        self.assertEqual(scenario.task.module_results['pass_rewards'], 'completed')

    def test_pass_only_selection_runs_without_prior_modules(self):
        selected = dict.fromkeys(MODULE_IDS, False)
        selected['pass_rewards'] = True
        scenario = RoutineScenario(selected=selected)
        self.assertIs(scenario.task.execute_module(), True)
        self.assertEqual(scenario.executed, ['pass_rewards'])
        self.assertEqual(scenario.task.module_results['pass_rewards'], 'completed')
        scenario.assert_preserved(self)

    def test_exhaustion_marker_does_not_swallow_activity_cancellation(self):
        scenario = RoutineScenario(outcomes={'activity_area': TaskDisabledException()},
                                   activity_exhausted=True)
        with self.assertRaises(TaskDisabledException):
            scenario.task.execute_module()
        self.assertEqual(scenario.executed, ['activity_area'])
        scenario.children['native_loop'].execute_module.assert_not_called()
        scenario.children['pass_rewards'].execute_module.assert_not_called()
        scenario.assert_preserved(self)

    def test_previous_run_activity_success_cannot_unlock_a_later_run(self):
        scenario = RoutineScenario()
        self.assertIs(scenario.task.execute_module(), True)
        scenario.events.clear()
        scenario.task.config['活动区日常'] = False
        scenario.parent_config_values = deepcopy(scenario.task.config)
        self.assertIs(scenario.task.execute_module(), True)
        self.assertEqual(scenario.executed, ['event_supply', 'supplemental_rewards', 'pass_rewards'])
        self.assertEqual(scenario.task.module_results['activity_area'], 'skipped')
        self.assertEqual(scenario.task.module_results['native_loop'], 'blocked')
        scenario.assert_preserved(self)

    def test_routine_runs_activity_exactly_once_and_never_invokes_native_standalone_run(self):
        scenario = RoutineScenario()
        self.assertIs(scenario.task.execute_module(), True)
        self.assertEqual(scenario.executed, list(MODULE_IDS))
        for child in scenario.children.values():
            child.execute_module.assert_called_once_with()
        scenario.assert_preserved(self)

    def test_legacy_switches_cannot_enable_unselected_modules_or_manual_fallback(self):
        scenario = RoutineScenario(dict.fromkeys(MODULE_IDS, False))
        scenario.task.config.update(dict.fromkeys(LEGACY_SWITCHES, True))
        scenario.parent_config_values = deepcopy(scenario.task.config)
        self.assertIs(scenario.task.execute_module(), True)
        self.assertEqual(scenario.executed, [])
        for name in LEGACY_OPERATIONS:
            getattr(scenario.task, name).assert_not_called()
        scenario.assert_preserved(self)

    def test_failed_native_loop_never_falls_back_to_manual_combat(self):
        scenario = RoutineScenario(outcomes={'native_loop': False})
        scenario.children['native_loop'].recover_failed_loop.return_value = False
        self.assertIs(scenario.task.execute_module(), False)
        self.assertEqual(scenario.executed, ['activity_area', 'native_loop'])
        for task in (scenario.task, *scenario.children.values()):
            for name in LEGACY_OPERATIONS:
                getattr(task, name).assert_not_called()

    def test_unconfirmed_native_loop_blocks_selected_followups_without_entry_navigation(self):
        for flags in itertools.product((False, True), repeat=3):
            with self.subTest(followups=flags):
                selected = dict(zip(MODULE_IDS[2:], flags))
                scenario = RoutineScenario(selected=selected, outcomes={'native_loop': False})
                scenario.children['native_loop'].recover_failed_loop.return_value = False
                self.assertIs(scenario.task.execute_module(), False)
                self.assertEqual(scenario.executed, ['activity_area', 'native_loop'])
                self.assertEqual(scenario.task.module_results['native_loop'], 'blocked')
                for module_id, option, _ in MODULES[2:]:
                    enabled = selected[module_id]
                    self.assertEqual(scenario.task.module_results[module_id],
                                     'blocked' if enabled else 'skipped')
                    self.assertEqual(scenario.task.info[option],
                                     '前序任务未安全返回导航，暂不切换页面' if enabled else '按配置跳过')
                    child = scenario.children[module_id]
                    child.execute_module.assert_not_called()
                    child.ensure_main.assert_not_called()
                scenario.task.ensure_main.assert_not_called()
                scenario.assert_preserved(self)

    def test_failed_native_run_reports_all_selected_blocked_modules_without_success_notice(self):
        scenario = RoutineScenario(outcomes={'native_loop': None})
        scenario.children['native_loop'].recover_failed_loop.return_value = False
        with self.assertRaisesRegex(RuntimeError, '游戏自主循环、活动物资、邮件与免费礼包、巡录领奖'):
            scenario.task.run()
        self.assertEqual(scenario.executed, ['activity_area', 'native_loop'])
        self.assertEqual(scenario.task.module_results, {
            'activity_area': 'completed', 'native_loop': 'blocked',
            'event_supply': 'blocked', 'supplemental_rewards': 'blocked', 'pass_rewards': 'blocked',
        })
        scenario.task.log_info.assert_not_called()
        scenario.assert_preserved(self)

    def test_previous_native_failure_does_not_block_when_later_skipped_or_prerequisite_blocked(self):
        for disabled_option in ('游戏自主循环', '活动区日常'):
            with self.subTest(disabled_option=disabled_option):
                scenario = RoutineScenario(outcomes={'native_loop': False})
                scenario.children['native_loop'].recover_failed_loop.return_value = False
                self.assertIs(scenario.task.execute_module(), False)
                self.assertEqual(scenario.executed, ['activity_area', 'native_loop'])
                scenario.events.clear()
                scenario.task.config[disabled_option] = False
                scenario.parent_config_values = deepcopy(scenario.task.config)
                skipped = disabled_option == '游戏自主循环'
                self.assertIs(scenario.task.execute_module(), True)
                expected = ['activity_area'] if skipped else []
                self.assertEqual(scenario.executed,
                                 expected + ['event_supply', 'supplemental_rewards', 'pass_rewards'])
                self.assertEqual(scenario.task.module_results['native_loop'],
                                 'skipped' if skipped else 'blocked')
                for module_id, _, _ in MODULES[2:]:
                    self.assertEqual(scenario.task.module_results[module_id], 'completed')
                scenario.assert_preserved(self)

    def test_module_exception_and_cancellation_propagate_with_info_restored(self):
        for module_index, module_id in enumerate(MODULE_IDS):
            for exception_type in (TaskDisabledException, FinishedException, KeyboardInterrupt, SystemExit):
                with self.subTest(module=module_id, exception=exception_type.__name__):
                    error = exception_type('stop here')
                    scenario = RoutineScenario(outcomes={module_id: error})
                    with self.assertRaises(exception_type) as caught:
                        scenario.task.execute_module()
                    self.assertIs(caught.exception, error)
                    self.assertEqual(scenario.executed, list(MODULE_IDS[:module_index + 1]))
                    scenario.assert_preserved(self)

    def test_every_called_module_has_a_positive_sleep_boundary_before_it(self):
        scenario = RoutineScenario()
        self.assertIs(scenario.task.execute_module(), True)
        boundary_seen = False
        for kind, value in scenario.events:
            if kind == 'sleep':
                self.assertGreater(value, 0)
                boundary_seen = True
            else:
                self.assertTrue(boundary_seen, 'Missing pause/cancel check before ' + value)
                boundary_seen = False

    def test_cancellation_at_module_boundary_prevents_the_next_module(self):
        for stop_index in range(1, len(MODULES) + 1):
            with self.subTest(boundary=stop_index):
                scenario = RoutineScenario()
                error = TaskDisabledException()
                calls = []

                def sleep(seconds):
                    self.assertGreater(seconds, 0)
                    calls.append(seconds)
                    if len(scenario.executed) == stop_index - 1:
                        raise error

                scenario.task.sleep.side_effect = sleep
                with self.assertRaises(TaskDisabledException) as caught:
                    scenario.task.execute_module()
                self.assertIs(caught.exception, error)
                self.assertEqual(scenario.executed, list(MODULE_IDS[:stop_index - 1]))
                scenario.assert_preserved(self)

    def test_routine_run_cannot_report_false_none_or_truthy_non_bool_as_success(self):
        for outcome in (False, None, 1, 'completed'):
            with self.subTest(outcome=outcome):
                task = make_task(DailyRoutineTask)
                task.execute_module = Mock(return_value=outcome)
                with self.assertRaises(RuntimeError):
                    task.run()
                task.execute_module.assert_called_once_with()

    def test_routine_run_does_not_swallow_cancellation(self):
        for exception_type in (TaskDisabledException, FinishedException):
            task = make_task(DailyRoutineTask)
            error = exception_type()
            task.execute_module = Mock(side_effect=error)
            with self.assertRaises(exception_type) as caught:
                task.run()
            self.assertIs(caught.exception, error)

    def test_supply_and_pass_entries_delegate_to_their_own_business_flow(self):
        for task_class, operation in ((EventSupplyTask, 'collect_current_activity_supplies'),
                                      (PassRewardTask, 'collect_pass_rewards')):
            for outcome in (True, False, None):
                with self.subTest(task=task_class.__name__, outcome=outcome):
                    task = make_task(task_class)
                    events = []
                    if task_class is PassRewardTask:
                        task.next_frame = Mock()
                        task.ocr = Mock(return_value=[])
                    task.ensure_main.side_effect = lambda **kwargs: events.append('home')
                    method = Mock(side_effect=lambda: events.append('business') or outcome)
                    setattr(task, operation, method)
                    self.assertIs(task.execute_module(), outcome is True)
                    # The existing supply flow owns its initial home recovery.
                    expected = ['business'] if task_class is EventSupplyTask else ['home', 'business']
                    self.assertEqual(events, expected)
                    method.assert_called_once_with()

    def test_pass_entry_finishes_open_choice_before_home_or_daily_checks(self):
        for resumed in (True, False, None):
            with self.subTest(resumed=resumed):
                task = make_task(PassRewardTask)
                task.executor.method = SimpleNamespace(width=1920, height=1080)
                task.next_frame = Mock()
                task.ocr = Mock(return_value=[
                    SimpleNamespace(name='拂晓之光补给包', x=860, y=260, width=200, height=30),
                    SimpleNamespace(name='请在以上奖励中选择1项', x=800, y=710, width=320, height=30),
                ])
                events = []
                task.collect_pass_level_rewards = Mock(side_effect=lambda: events.append('choice') or resumed)
                task.ensure_main.side_effect = lambda **kwargs: events.append('home')
                task.collect_pass_rewards = Mock(side_effect=lambda: events.append('daily_and_voyage') or True)
                self.assertIs(task.execute_module(), resumed is True)
                self.assertEqual(events, ['choice', 'home', 'daily_and_voyage'] if resumed is True else ['choice'])

    def test_native_module_entry_runs_only_the_loop_for_diagnostics(self):
        task = make_task(NativeLoopTask)
        task.get_task_by_class = Mock(side_effect=AssertionError('Raw module entry must not repeat activity'))
        events = []
        task.ensure_main.side_effect = lambda **kwargs: events.append('home')
        task.run_native_loop = Mock(side_effect=lambda: events.append('loop') or True)
        self.assertIs(task.execute_module(), True)
        self.assertEqual(events, ['loop'])
        task.ensure_main.assert_not_called()
        task.get_task_by_class.assert_not_called()

    def test_native_standalone_run_cannot_bypass_activity_prerequisite(self):
        for outcome in (True, False, None, 1, 'completed'):
            with self.subTest(activity_result=outcome):
                executor = SimpleNamespace(scene=None, current_task=None)
                task = make_task(NativeLoopTask, executor)
                executor.current_task = task
                activity = make_task(ActivityAreaTask, executor)
                original_info = activity.info
                original_config = activity.config
                original_values = deepcopy(activity.config)
                events = []
                activity.execute_module = Mock(side_effect=lambda: events.append('activity') or outcome)
                task.execute_module = Mock(side_effect=lambda: events.append('loop') or True)
                task.get_task_by_class = Mock(return_value=activity)
                if outcome is True:
                    task.run()
                    self.assertEqual(events, ['activity', 'loop'])
                else:
                    with self.assertRaises(RuntimeError):
                        task.run()
                    self.assertEqual(events, ['activity'])
                    task.execute_module.assert_not_called()
                self.assertEqual(task.get_task_by_class.call_count, 2)
                task.get_task_by_class.assert_called_with(ActivityAreaTask)
                self.assertIs(activity.info, original_info)
                self.assertIs(activity.config, original_config)
                self.assertEqual(activity.config, original_values)
                self.assertIs(executor.current_task, task)

    def test_native_standalone_activity_cancellation_never_starts_loop(self):
        for exception_type in (TaskDisabledException, FinishedException, KeyboardInterrupt):
            task = make_task(NativeLoopTask)
            activity = make_task(ActivityAreaTask, task.executor)
            original_info = activity.info
            error = exception_type()
            activity.execute_module = Mock(side_effect=error)
            task.get_task_by_class = Mock(return_value=activity)
            task.execute_module = Mock(return_value=True)
            with self.assertRaises(exception_type) as caught:
                task.run()
            self.assertIs(caught.exception, error)
            self.assertIs(activity.info, original_info)
            task.execute_module.assert_not_called()

    def test_native_standalone_exhaustion_allows_loop_without_hiding_activity_failure(self):
        for activity_result in (False, None):
            for loop_result in (True, False, None):
                with self.subTest(activity=activity_result, loop=loop_result):
                    task = make_task(NativeLoopTask)
                    activity = make_task(ActivityAreaTask, task.executor)
                    events = []

                    def execute_activity():
                        events.append('activity')
                        activity.activity_area_retries_exhausted = True
                        return activity_result

                    activity.execute_module = Mock(side_effect=execute_activity)
                    task.get_task_by_class = Mock(return_value=activity)
                    task.execute_module = Mock(side_effect=lambda: events.append('loop') or loop_result)
                    expected = '游戏自主循环已完成' if loop_result is True else '游戏自主循环也未确认完成'
                    with self.assertRaisesRegex(RuntimeError, expected):
                        task.run()
                    self.assertEqual(events, ['activity', 'loop'])
                    self.assertIn('重试已耗尽', task.info['活动区日常'])
                    task.log_info.assert_not_called()

    def test_native_standalone_clears_previous_exhaustion_before_activity(self):
        task = make_task(NativeLoopTask)
        activity = make_task(ActivityAreaTask, task.executor)
        activity.activity_area_retries_exhausted = True
        activity.execute_module = Mock(return_value=False)
        task.get_task_by_class = Mock(return_value=activity)
        task.execute_module = Mock(return_value=True)
        with self.assertRaisesRegex(RuntimeError, '未开始游戏自主循环'):
            task.run()
        self.assertIs(activity.activity_area_retries_exhausted, False)
        task.execute_module.assert_not_called()

    def test_native_standalone_requires_strict_true_exhaustion_marker(self):
        for marker in (False, None, 1, 'true'):
            with self.subTest(marker=marker):
                task = make_task(NativeLoopTask)
                activity = make_task(ActivityAreaTask, task.executor)

                def execute_activity():
                    activity.activity_area_retries_exhausted = marker
                    return False

                activity.execute_module = Mock(side_effect=execute_activity)
                task.get_task_by_class = Mock(return_value=activity)
                task.execute_module = Mock(return_value=True)
                with self.assertRaisesRegex(RuntimeError, '未开始游戏自主循环'):
                    task.run()
                task.execute_module.assert_not_called()

    def test_native_standalone_cancel_after_exhaustion_still_propagates(self):
        for cancel_in in ('activity', 'loop'):
            with self.subTest(cancel_in=cancel_in):
                task = make_task(NativeLoopTask)
                activity = make_task(ActivityAreaTask, task.executor)
                error = TaskDisabledException()

                def execute_activity():
                    activity.activity_area_retries_exhausted = True
                    if cancel_in == 'activity':
                        raise error
                    return False

                activity.execute_module = Mock(side_effect=execute_activity)
                task.get_task_by_class = Mock(return_value=activity)
                task.execute_module = Mock(side_effect=error)
                with self.assertRaises(TaskDisabledException) as caught:
                    task.run()
                self.assertIs(caught.exception, error)
                if cancel_in == 'activity':
                    task.execute_module.assert_not_called()
                else:
                    task.execute_module.assert_called_once_with()

    def test_native_standalone_existing_loop_only_resumes(self):
        for resumed in (True, False):
            with self.subTest(resumed=resumed):
                task = make_task(NativeLoopTask)
                task.try_resume_native_loop.return_value = resumed
                task.get_task_by_class = Mock(side_effect=AssertionError('Do not repeat activity'))
                task.execute_module = Mock(side_effect=AssertionError('Do not start a new loop'))
                if resumed:
                    task.run()
                    task.log_info.assert_called_once()
                else:
                    with self.assertRaisesRegex(RuntimeError, '未重新启动'):
                        task.run()
                    task.log_info.assert_not_called()
                task.get_task_by_class.assert_not_called()
                task.execute_module.assert_not_called()

    def test_event_supply_automatic_entry_ignores_legacy_activity_name(self):
        task = make_task(EventSupplyTask)
        self.assertEqual(task.default_config, EVENT_SUPPLY_DEFAULTS)
        self.assertNotIn('活动名称', task.config_description)
        task.config = Mock()
        task.config.get.side_effect = AssertionError('Do not read a configured activity name')
        task._supply_open_current_event = Mock(return_value=True)
        self.assertIs(task._supply_open_event(123), True)
        task._supply_open_current_event.assert_called_once_with(123)
        task.config.get.assert_not_called()

    def test_activity_action_selections_are_collected_into_one_visit(self):
        actions = (('茶歇一刻', 'tea'), ('美味烹调', 'meal'),
                   ('栽培与浇水', 'cultivation'), ('逸趣奖励', 'leisure'))
        for flags in itertools.product((False, True), repeat=4):
            with self.subTest(flags=flags):
                task = make_task(ActivityAreaTask)
                for (option, _), enabled in zip(actions, flags):
                    task.config[option] = enabled
                before = deepcopy(task.config)
                task.run_activity_area = Mock(return_value=True)
                task.next_frame = Mock()
                task.ocr = Mock(return_value=[])
                task._food_is_world = Mock(return_value=False)
                selected = [action for (_, action), enabled in zip(actions, flags) if enabled]
                self.assertIs(task.execute_module(), bool(selected))
                if selected:
                    task.ensure_main.assert_called_once()
                    task.run_activity_area.assert_called_once_with(selected, max_retries=3, start_in_world=False)
                else:
                    task.ensure_main.assert_not_called()
                    task.run_activity_area.assert_not_called()
                self.assertEqual(task.config, before)

    def test_empty_activity_selection_blocks_native_even_when_parent_activity_enabled(self):
        scenario = RoutineScenario()
        activity = scenario.children['activity_area']
        for option, _ in ActivityAreaTask.actions:
            activity.config[option] = False
        scenario.config_values['activity_area'] = deepcopy(activity.config)
        activity.execute_module = ActivityAreaTask.execute_module.__get__(activity)
        activity.run_activity_area = Mock(side_effect=AssertionError('No actions were selected'))
        self.assertIs(scenario.task.execute_module(), True)
        self.assertEqual(scenario.executed, ['event_supply', 'supplemental_rewards', 'pass_rewards'])
        self.assertEqual(scenario.task.module_results['activity_area'], 'failed')
        self.assertEqual(scenario.task.module_results['native_loop'], 'blocked')
        self.assertEqual(activity.ensure_main.call_count, 3)
        scenario.assert_preserved(self)

    def test_activity_and_native_business_results_are_strict_booleans(self):
        for task_class, operation in ((ActivityAreaTask, 'run_activity_area'),
                                      (NativeLoopTask, 'run_native_loop')):
            for outcome in (True, False, None, 1, 'completed'):
                with self.subTest(task=task_class.__name__, outcome=outcome):
                    task = make_task(task_class)
                    setattr(task, operation, Mock(return_value=outcome))
                    if task_class is ActivityAreaTask:
                        task.next_frame = Mock()
                        task.ocr = Mock(return_value=[])
                        task._food_is_world = Mock(return_value=False)
                    self.assertIs(task.execute_module(), outcome is True)

    def test_every_module_checks_pause_and_cancellation_before_any_game_work(self):
        for _, _, task_class in MODULES:
            with self.subTest(task=task_class.__name__):
                task = make_task(task_class)
                error = TaskDisabledException()
                task.sleep.side_effect = error
                for operation in ('run_activity_area', 'run_native_loop',
                                  'collect_current_activity_supplies', 'collect_pass_rewards',
                                  'collect_mail_rewards', 'collect_free_shop_gifts'):
                    setattr(task, operation, Mock(side_effect=AssertionError('Cancelled before entry')))
                with self.assertRaises(TaskDisabledException) as caught:
                    task.execute_module()
                self.assertIs(caught.exception, error)
                self.assertGreater(task.sleep.call_args.args[0], 0)
                task.ensure_main.assert_not_called()

    def test_sdk_hydrates_pass_weapon_defaults_without_overwriting_existing_preference(self):
        for saved in ({}, {'标准武器自选': '测试紫色武器'}, {'远行守护自选': '测试金色武器'}):
            with self.subTest(saved=saved), tempfile.TemporaryDirectory(prefix='ok-gf2-pass-config-') as folder:
                path = Path(folder, 'PassRewardTask.json')
                path.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
                config = Config('PassRewardTask', PASS_REWARD_DEFAULTS, folder=folder)
                expected = PASS_REWARD_DEFAULTS | saved
                self.assertEqual(config, expected)
                self.assertEqual(json.loads(path.read_text(encoding='utf-8')), expected)

    def test_sdk_hydrates_optional_event_keyword_and_preserves_user_input(self):
        for saved in ({}, {'活动名称关键词': '静默突触'}):
            with self.subTest(saved=saved), tempfile.TemporaryDirectory(prefix='ok-gf2-event-config-') as folder:
                path = Path(folder, 'EventSupplyTask.json')
                path.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
                config = Config('EventSupplyTask', EVENT_SUPPLY_DEFAULTS, folder=folder)
                expected = EVENT_SUPPLY_DEFAULTS | saved
                self.assertEqual(config, expected)
                self.assertEqual(json.loads(path.read_text(encoding='utf-8')), expected)

    def test_sdk_registration_creates_independent_configs_and_reloads_saved_module_options(self):
        classes = (DailyRoutineTask, ActivityAreaTask, NativeLoopTask, EventSupplyTask,
                   SupplementalRewardTask, PassRewardTask)
        registrations = [[cls.__module__, cls.__name__] for cls in classes]
        app = SimpleNamespace(debug=False, locale=SimpleNamespace(name=lambda: 'zh_CN'))

        def register():
            # Skip TaskExecutor.__init__: it creates capture/OCR infrastructure.
            # Real registry initialization and Config hydration still run.
            executor = TaskExecutor.__new__(TaskExecutor)
            executor.current_task = None
            manager = TaskManager(executor, app, onetime_tasks=registrations)
            return manager, executor

        with tempfile.TemporaryDirectory(prefix='ok-gf2-module-config-') as folder:
            old_path = Path(folder, 'DailyTask.json')
            old_bytes = b'{"legacy_choice": false, "calibration": "keep"}\n'
            old_path.write_bytes(old_bytes)
            with patch.object(Config, 'config_folder', folder), \
                    patch.object(og, 'config', {'custom_tasks': False}), \
                    patch.object(TaskManager, 'load_user_tasks'), \
                    patch.object(TaskManager, 'load_imported_tasks'):
                _, executor = register()
                tasks = [executor.get_task_by_class(cls) for cls in classes]
                self.assertEqual(len({id(task.config) for task in tasks}), len(classes))
                for cls, task in zip(classes, tasks):
                    self.assertIs(type(task), cls)
                    self.assertIs(task.executor, executor)
                    self.assertIs(type(task.config), Config)
                    config_path = Path(folder, cls.__name__ + '.json')
                    self.assertEqual(Path(task.config.config_file), config_path)
                    self.assertEqual(json.loads(config_path.read_text(encoding='utf-8')), task.default_config)
                routine, area, native, supply, supplements, rewards = tasks
                self.assertEqual(native.config, {})
                self.assertEqual(rewards.config, PASS_REWARD_DEFAULTS)
                rewards.config['拂晓之光补给包奖励'] = '数据链路'
                rewards.config['标准武器自选'] = '测试紫色武器'
                rewards.config['远行守护自选'] = '测试金色武器'
                area.config['茶歇一刻'] = False
                area.config['栽培与浇水'] = False
                self.assertEqual(supply.config, EVENT_SUPPLY_DEFAULTS)
                supply.config['活动名称关键词'] = '静默突触'
                self.assertNotIn('活动名称', supply.config_description)
                self.assertIs(routine.config['邮件与免费礼包'], False)
                supplements.config['每周免费礼包'] = False
                routine.config['巡录领奖'] = False
                # Simulate an existing package's retired calibration fields.
                # SDK hydration must remove these while preserving real choices.
                area_path = Path(folder, 'ActivityAreaTask.json')
                old_area = dict(area.config) | {'茶歇行走校准': '0.3-0.4-0.5', '烹调行走校准': '2.5'}
                area_path.write_text(json.dumps(old_area, ensure_ascii=False), encoding='utf-8')
                other_bytes = {path: path.read_bytes() for path in Path(folder).glob('*.json')
                               if path != area_path}
                _, reloaded = register()
                loaded_area = reloaded.get_task_by_class(ActivityAreaTask)
                self.assertIs(loaded_area.config['茶歇一刻'], False)
                self.assertIs(loaded_area.config['栽培与浇水'], False)
                self.assertIs(loaded_area.config['美味烹调'], True)
                self.assertIs(loaded_area.config['逸趣奖励'], True)
                for key in ('茶歇行走校准', '烹调行走校准'):
                    self.assertNotIn(key, loaded_area.config)
                    self.assertNotIn(key, loaded_area.default_config)
                    self.assertNotIn(key, loaded_area.config_description)
                self.assertEqual(json.loads(area_path.read_text(encoding='utf-8')), dict(loaded_area.config))
                for path, raw in other_bytes.items():
                    self.assertEqual(path.read_bytes(), raw)
                self.assertEqual(reloaded.get_task_by_class(EventSupplyTask).config,
                                 dict(EVENT_SUPPLY_DEFAULTS, 活动名称关键词='静默突触'))
                self.assertIs(reloaded.get_task_by_class(DailyRoutineTask).config['巡录领奖'], False)
                self.assertIs(reloaded.get_task_by_class(SupplementalRewardTask).config['每周免费礼包'], False)
                self.assertIs(reloaded.get_task_by_class(DailyRoutineTask).config['邮件与免费礼包'], False)
                self.assertEqual(reloaded.get_task_by_class(NativeLoopTask).config, {})
                self.assertEqual(reloaded.get_task_by_class(PassRewardTask).config, {
                    '拂晓之光补给包奖励': '数据链路',
                    '标准武器自选': '测试紫色武器', '远行守护自选': '测试金色武器',
                })
                self.assertEqual(old_path.read_bytes(), old_bytes)


if __name__ == '__main__':
    unittest.main()
