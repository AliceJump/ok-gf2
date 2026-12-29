"""Unified WeeklyTask scheduling, per-subtask state persistence, and routine integration tests."""

import json
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from src.tasks.daily.DailyRoutineTask import DailyRoutineTask
from src.tasks.daily.defaults import DAILY_ROUTINE_DEFAULTS, WEEKLY_TASK_DEFAULTS, WISHLIST_WEEKDAYS
from src.tasks.daily.PassRewardTask import PassRewardTask
from src.tasks.daily.WeeklyTask import WeeklyTask, game_clock
from src.tasks.SavedAccountRecognition import account_slot_from_uid


def make_weekly_task(config_dir, *, now=None, weekday='周一', respect_schedule=True):
    executor = SimpleNamespace(
        scene=None,
        current_task=None,
        config={'config_folder': str(config_dir)},
        method=SimpleNamespace(width=1920, height=1080),
    )
    task = WeeklyTask(executor, None)
    task.config = deepcopy(task.default_config)
    task.config['执行日期'] = weekday
    task._weekly_respect_schedule = respect_schedule
    task.sleep = Mock()
    task.ensure_main = Mock(return_value=True)
    task.log_info = Mock()
    task.log_error = Mock()
    task.screenshot = Mock()
    task.collect_shop_wishlist = Mock(return_value=True)
    task.boss_fast = Mock(return_value=True)
    task.peak_estimate_tion = Mock(return_value=True)
    if now is not None:
        task._weekly_now = Mock(return_value=now)
    return task


class TestWeeklyTaskScheduling(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='ok-gf2-weekly-')
        self.addCleanup(temporary.cleanup)
        self.cfg_dir = Path(temporary.name)

    def test_placed_after_checkins_in_daily_routine_with_weekday_dropdown_metadata(self):
        self.assertEqual(DailyRoutineTask.modules[1], ('weekly_tasks', '周常任务', WeeklyTask))
        self.assertIs(DAILY_ROUTINE_DEFAULTS['周常任务'], True)
        self.assertEqual(WEEKLY_TASK_DEFAULTS, {
            '执行日期': '周一',
            '商店心愿单购买': True,
            '首领挑战': True,
            '峰值推定': True,
        })
        task = make_weekly_task(self.cfg_dir)
        self.assertEqual(task.config_type['执行日期']['type'], 'drop_down')
        self.assertEqual(tuple(task.config_type['执行日期']['options']), WISHLIST_WEEKDAYS)

    def test_game_clock_uses_0500_reset_boundary(self):
        # 2026-12-14 is Monday; 04:59 still belongs to previous Sunday (ISO week 50).
        before_reset = datetime(2026, 12, 14, 4, 59)
        after_reset = datetime(2026, 12, 14, 5, 0)
        self.assertEqual(game_clock(before_reset), ('周日', '2026-W50'))
        self.assertEqual(game_clock(after_reset), ('周一', '2026-W51'))

    def test_routine_mode_skips_on_non_configured_weekday_while_standalone_runs_immediately(self):
        # 2026-12-15 12:00 is Tuesday while configured for Monday.
        tuesday = datetime(2026, 12, 15, 12, 0)
        scheduled = make_weekly_task(self.cfg_dir, now=tuesday, weekday='周一', respect_schedule=True)
        self.assertEqual(scheduled.execute_module(), 'skipped')
        scheduled.collect_shop_wishlist.assert_not_called()
        scheduled.boss_fast.assert_not_called()
        scheduled.peak_estimate_tion.assert_not_called()
        self.assertIn('配置为周一执行', scheduled.info['周常任务'])

        # Standalone WeeklyTask (default _weekly_respect_schedule=False) runs selected subtasks immediately.
        standalone = make_weekly_task(self.cfg_dir, now=tuesday, weekday='周一', respect_schedule=False)
        standalone.run()
        standalone.collect_shop_wishlist.assert_called_once_with()
        standalone.boss_fast.assert_called_once_with()
        standalone.peak_estimate_tion.assert_called_once_with()

    def test_runs_once_per_week_per_subtask_and_reruns_next_week(self):
        monday_w51 = datetime(2026, 12, 14, 10, 0)
        monday_w52 = datetime(2026, 12, 21, 10, 0)

        first = make_weekly_task(self.cfg_dir, now=monday_w51, weekday='周一', respect_schedule=True)
        self.assertIs(first.execute_module(), True)
        first.collect_shop_wishlist.assert_called_once_with()
        first.boss_fast.assert_called_once_with()
        first.peak_estimate_tion.assert_called_once_with()

        second_same_day = make_weekly_task(self.cfg_dir, now=datetime(2026, 12, 14, 18, 0), weekday='周一', respect_schedule=True)
        self.assertEqual(second_same_day.execute_module(), 'skipped')
        second_same_day.collect_shop_wishlist.assert_not_called()
        second_same_day.boss_fast.assert_not_called()
        second_same_day.peak_estimate_tion.assert_not_called()
        self.assertIn('2026-W51', second_same_day.info['周常任务'])

        next_week = make_weekly_task(self.cfg_dir, now=monday_w52, weekday='周一', respect_schedule=True)
        self.assertIs(next_week.execute_module(), True)
        next_week.collect_shop_wishlist.assert_called_once_with()
        next_week.boss_fast.assert_called_once_with()
        next_week.peak_estimate_tion.assert_called_once_with()

    def test_partial_failure_records_completed_subtasks_and_retries_only_failed_one(self):
        monday_w51 = datetime(2026, 12, 14, 10, 0)
        first = make_weekly_task(self.cfg_dir, now=monday_w51, weekday='周一', respect_schedule=True)
        first.boss_fast.return_value = False
        self.assertIs(first.execute_module(), False)
        first.collect_shop_wishlist.assert_called_once_with()
        first.peak_estimate_tion.assert_called_once_with()

        # Retry on the same week skips already-completed wishlist & peak, runs only boss_fast.
        retry = make_weekly_task(self.cfg_dir, now=monday_w51, weekday='周一', respect_schedule=True)
        self.assertIs(retry.execute_module(), True)
        retry.collect_shop_wishlist.assert_not_called()
        retry.peak_estimate_tion.assert_not_called()
        retry.boss_fast.assert_called_once_with()

    def test_reads_legacy_shop_wishlist_state_to_avoid_same_week_repurchase(self):
        monday_w51 = datetime(2026, 12, 14, 10, 0)
        legacy_path = self.cfg_dir / '_shop_wishlist_state.json'
        legacy_path.write_text(json.dumps({
            'slots': {
                'account_1': {'week': '2026-W51', 'weekday': '周一', 'completed_at': '2026-12-14T08:00:00'},
            },
        }, ensure_ascii=False), encoding='utf-8')

        task = make_weekly_task(self.cfg_dir, now=monday_w51, weekday='周一', respect_schedule=True)
        self.assertIs(task.execute_module(), True)
        task.collect_shop_wishlist.assert_not_called()
        task.boss_fast.assert_called_once_with()
        task.peak_estimate_tion.assert_called_once_with()

    def test_invalid_weekday_configuration_fails_without_running(self):
        task = make_weekly_task(self.cfg_dir, now=datetime(2026, 12, 14, 10, 0), weekday='每周', respect_schedule=True)
        self.assertIs(task.execute_module(), False)
        task.collect_shop_wishlist.assert_not_called()
        task.boss_fast.assert_not_called()
        task.peak_estimate_tion.assert_not_called()

    def test_two_accounts_track_weekly_completion_independently_in_routine(self):
        monday_w51 = datetime(2026, 12, 14, 10, 0)
        weekly = make_weekly_task(self.cfg_dir, now=monday_w51, weekday='周一', respect_schedule=False)
        pass_task = PassRewardTask(weekly.executor, None)
        pass_task.config = deepcopy(pass_task.default_config)
        pass_task.execute_module = Mock(return_value=True)
        pass_task.sleep = Mock()

        active_uid = ['10000101']
        weekly.identify_current_account_uid = Mock(side_effect=lambda: active_uid[0])

        routine = DailyRoutineTask(weekly.executor, None)
        routine.config = dict.fromkeys(routine.default_config, False)
        routine.config.update({'周常任务': True, '巡录领奖': True, '自动切换账号': True})
        routine.sleep = Mock()
        routine.ensure_main = Mock(return_value=True)

        def switch_account():
            active_uid[0] = '10000102' if active_uid[0] == '10000101' else '10000101'
            routine._current_account_uid = active_uid[0]
            routine._saved_account_list_exhausted = True
            return True

        routine.switch_to_next_saved_account = Mock(side_effect=switch_account)
        routine.get_task_by_class = Mock(side_effect=lambda cls: {
            WeeklyTask: weekly,
            PassRewardTask: pass_task,
        }.get(cls))

        # First full run on Monday (A -> B): both accounts run once; account B reuses switched UID cache.
        self.assertIs(routine.execute_module(), True)
        self.assertEqual(weekly.collect_shop_wishlist.call_count, 2)
        self.assertEqual(weekly.boss_fast.call_count, 2)
        self.assertEqual(weekly.peak_estimate_tion.call_count, 2)
        self.assertEqual(weekly.identify_current_account_uid.call_count, 1)
        self.assertEqual([a['module_results']['weekly_tasks'] for a in routine.account_results],
                         ['completed', 'completed'])
        self.assertFalse(weekly._weekly_respect_schedule)
        self.assertFalse(weekly._weekly_require_stable_account)

        # Stored state uses hashed slots and never writes raw UIDs to disk.
        raw_state = (self.cfg_dir / '_weekly_state.json').read_text(encoding='utf-8')
        self.assertNotIn('10000101', raw_state)
        self.assertNotIn('10000102', raw_state)
        state = json.loads(raw_state)
        self.assertEqual(set(state['slots'].keys()),
                         {account_slot_from_uid('10000101'), account_slot_from_uid('10000102')})

        # Second run later the same Monday (starting on B -> A): both accounts skip without re-running.
        weekly.collect_shop_wishlist.reset_mock()
        weekly.boss_fast.reset_mock()
        weekly.peak_estimate_tion.reset_mock()
        self.assertIs(routine.execute_module(), True)
        weekly.collect_shop_wishlist.assert_not_called()
        weekly.boss_fast.assert_not_called()
        weekly.peak_estimate_tion.assert_not_called()
        self.assertEqual([a['module_results']['weekly_tasks'] for a in routine.account_results],
                         ['skipped', 'skipped'])

    def test_reverse_order_rerun_after_second_account_failure_retries_only_failed_account(self):
        monday_w51 = datetime(2026, 12, 14, 10, 0)
        weekly = make_weekly_task(self.cfg_dir, now=monday_w51, weekday='周一', respect_schedule=False)
        pass_task = PassRewardTask(weekly.executor, None)
        pass_task.config = deepcopy(pass_task.default_config)
        pass_task.execute_module = Mock(return_value=True)
        pass_task.sleep = Mock()

        active_uid = ['10000101']
        run_log = []
        fail_b_wishlist = [True]

        def run_wishlist():
            run_log.append((active_uid[0], '商店心愿单购买'))
            if active_uid[0] == '10000102' and fail_b_wishlist[0]:
                return False
            return True

        def run_boss():
            run_log.append((active_uid[0], '首领挑战'))
            return True

        def run_peak():
            run_log.append((active_uid[0], '峰值推定'))
            return True

        weekly.collect_shop_wishlist.side_effect = run_wishlist
        weekly.boss_fast.side_effect = run_boss
        weekly.peak_estimate_tion.side_effect = run_peak
        weekly.identify_current_account_uid = Mock(side_effect=lambda: active_uid[0])

        routine = DailyRoutineTask(weekly.executor, None)
        routine.config = dict.fromkeys(routine.default_config, False)
        routine.config.update({'周常任务': True, '巡录领奖': True, '自动切换账号': True})
        routine.sleep = Mock()
        routine.ensure_main = Mock(return_value=True)

        def switch_account():
            active_uid[0] = '10000102' if active_uid[0] == '10000101' else '10000101'
            routine._current_account_uid = active_uid[0]
            routine._saved_account_list_exhausted = True
            return True

        routine.switch_to_next_saved_account = Mock(side_effect=switch_account)
        routine.get_task_by_class = Mock(side_effect=lambda cls: {
            WeeklyTask: weekly,
            PassRewardTask: pass_task,
        }.get(cls))

        # Run 1 (A -> B): A completes all 3; B fails wishlist across 3 attempts while finishing boss & peak.
        self.assertIs(routine.execute_module(), True)
        self.assertEqual([a['module_results']['weekly_tasks'] for a in routine.account_results],
                         ['completed', 'failed'])
        self.assertEqual(active_uid[0], '10000102')  # Client remains on account B.

        # Run 2 (B -> A reverse order): B retries ONLY its failed wishlist; A skips completely.
        run_log.clear()
        fail_b_wishlist[0] = False
        self.assertIs(routine.execute_module(), True)
        self.assertEqual(run_log, [('10000102', '商店心愿单购买')])
        self.assertEqual([a['module_results']['weekly_tasks'] for a in routine.account_results],
                         ['completed', 'skipped'])

    def test_two_account_mode_refuses_positional_fallback_when_uid_unavailable(self):
        monday_w51 = datetime(2026, 12, 14, 10, 0)
        weekly = make_weekly_task(self.cfg_dir, now=monday_w51, weekday='周一', respect_schedule=True)
        weekly._weekly_require_stable_account = True
        weekly.identify_current_account_uid = Mock(return_value=None)

        self.assertIs(weekly.execute_module(), False)
        weekly.collect_shop_wishlist.assert_not_called()
        weekly.boss_fast.assert_not_called()
        weekly.peak_estimate_tion.assert_not_called()
        self.assertIn('未能确认当前账号身份', weekly.info['周常任务'])
        self.assertFalse((self.cfg_dir / '_weekly_state.json').exists())

    def test_non_configured_weekday_skips_without_identifying_uid(self):
        tuesday = datetime(2026, 12, 15, 10, 0)
        weekly = make_weekly_task(self.cfg_dir, now=tuesday, weekday='周一', respect_schedule=True)
        weekly._weekly_require_stable_account = True
        weekly.identify_current_account_uid = Mock(side_effect=AssertionError('should not read UID'))

        self.assertEqual(weekly.execute_module(), 'skipped')
        weekly.identify_current_account_uid.assert_not_called()

    def test_periodic_skip_does_not_retry_or_unlock_pass_after_failed_predecessor(self):
        # Tuesday while configured for Monday -> weekly_tasks returns 'skipped' in routine.
        weekly = make_weekly_task(self.cfg_dir, now=datetime(2026, 12, 15, 10, 0), weekday='周一', respect_schedule=False)
        supply = SimpleNamespace(info={}, execute_module=Mock(return_value=False), ensure_main=Mock(return_value=True))
        pass_task = SimpleNamespace(info={}, execute_module=Mock(return_value=True))

        routine = DailyRoutineTask(weekly.executor, None)
        routine.config = dict.fromkeys(routine.default_config, False)
        routine.config.update({'周常任务': True, '活动物资': True, '巡录领奖': True})
        routine.sleep = Mock()
        from src.tasks.daily.EventSupplyTask import EventSupplyTask
        routine.get_task_by_class = Mock(side_effect=lambda cls: {
            WeeklyTask: weekly,
            EventSupplyTask: supply,
            PassRewardTask: pass_task,
        }.get(cls))

        self.assertIs(routine.execute_module(), True)
        weekly.collect_shop_wishlist.assert_not_called()
        self.assertEqual(routine.module_results['weekly_tasks'], 'skipped')
        self.assertEqual(routine.module_results['event_supply'], 'failed')
        self.assertEqual(routine.module_results['pass_rewards'], 'blocked')
        pass_task.execute_module.assert_not_called()


if __name__ == '__main__':
    unittest.main()
