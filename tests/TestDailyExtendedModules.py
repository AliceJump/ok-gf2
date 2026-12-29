"""Optional new modules preserve old configuration and daily ordering."""

import itertools
import unittest

from TestDailyModules import RoutineScenario
from src.tasks.ActivityCheckinScanMixin import CHECKIN_SCAN_LABEL, CHECKIN_SCAN_MODULE
from src.tasks.daily.DailyRoutineTask import DailyRoutineTask
from src.tasks.daily.defaults import DAILY_ROUTINE_DEFAULTS


class TestDailyExtendedModules(unittest.TestCase):
    def scenario(self, **kwargs):
        return RoutineScenario(modules=DailyRoutineTask.modules, **kwargs)

    def test_checkins_and_wishlist_positions_and_defaults(self):
        self.assertIs(DAILY_ROUTINE_DEFAULTS[CHECKIN_SCAN_LABEL], True)
        self.assertIs(DAILY_ROUTINE_DEFAULTS['周常任务'], True)
        self.assertIs(DAILY_ROUTINE_DEFAULTS['邮件与免费礼包'], False)
        self.assertEqual(DailyRoutineTask.modules[0][0], CHECKIN_SCAN_MODULE)
        self.assertEqual(DailyRoutineTask.modules[1][0], 'weekly_tasks')

    def test_checkins_first_and_pass_last_for_all_selections(self):
        ids = tuple(m[0] for m in DailyRoutineTask.modules)
        for flags in itertools.product((False, True), repeat=len(ids)):
            with self.subTest(flags=flags):
                selected = dict(zip(ids, flags))
                scenario = self.scenario(selected=selected)
                scenario.task.execute_module()
                expected = [key for key in ids if selected[key] and
                            (key != 'native_loop' or selected['activity_area'])]
                non_regular = {CHECKIN_SCAN_MODULE, 'community_daily', 'pass_rewards'}
                if ('pass_rewards' in expected and selected['native_loop']
                        and all(key in non_regular for key in expected)):
                    expected = [key for key in expected if key != 'pass_rewards']
                self.assertEqual(scenario.executed, expected)
                if CHECKIN_SCAN_MODULE in expected:
                    self.assertEqual(expected[0], CHECKIN_SCAN_MODULE)
                if 'weekly_tasks' in expected and 'activity_area' in expected:
                    self.assertLess(expected.index('weekly_tasks'), expected.index('activity_area'))
                if 'pass_rewards' in expected:
                    self.assertEqual(expected[-1], 'pass_rewards')
                scenario.assert_preserved(self)

    def test_failed_native_loop_blocks_later_modules(self):
        scenario = self.scenario(outcomes={'native_loop': False})
        scenario.children['native_loop'].recover_failed_loop.return_value = False
        self.assertFalse(scenario.task.execute_module())
        self.assertEqual(scenario.executed, [CHECKIN_SCAN_MODULE, 'weekly_tasks', 'activity_area', 'native_loop'])
        self.assertEqual(scenario.task.module_results['event_supply'], 'blocked')
        self.assertEqual(scenario.task.module_results['supplemental_rewards'], 'blocked')

    def test_warning_or_false_checkins_never_retry_or_block_other_modules(self):
        scenario = self.scenario(outcomes={CHECKIN_SCAN_MODULE: False})
        self.assertTrue(scenario.task.execute_module())
        self.assertEqual(scenario.executed.count(CHECKIN_SCAN_MODULE), 1)
        self.assertEqual(scenario.task.module_results[CHECKIN_SCAN_MODULE], 'skipped')
        self.assertEqual(scenario.task.module_results['weekly_tasks'], 'completed')
        self.assertEqual(scenario.task.module_results['supplemental_rewards'], 'completed')
        self.assertEqual(scenario.executed[-1], 'pass_rewards')

    def test_completed_checkins_alone_cannot_unlock_pass_when_regular_predecessor_fails(self):
        selected = {key: key in (CHECKIN_SCAN_MODULE, 'event_supply', 'pass_rewards')
                    for key, _, _ in DailyRoutineTask.modules}
        scenario = self.scenario(selected=selected, outcomes={CHECKIN_SCAN_MODULE: True, 'event_supply': False})
        self.assertTrue(scenario.task.execute_module())
        self.assertEqual(scenario.task.module_results[CHECKIN_SCAN_MODULE], 'completed')
        self.assertEqual(scenario.task.module_results['event_supply'], 'failed')
        self.assertEqual(scenario.task.module_results['pass_rewards'], 'blocked')


if __name__ == '__main__':
    unittest.main()
