"""New station navigation must authorize, not bypass, existing food checks.

Real ActivityAreaTask entry methods and do_food_flow run against simulated
screens. No capture, executor thread, or game input is initialized.
"""

import re
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ok import Box
from ok.task.exceptions import FinishedException, TaskDisabledException

from src.tasks.ActivityCornerNavigationMixin import ActivityCornerNavigationMixin
from src.tasks.daily.ActivityAreaTask import ActivityAreaTask


FREE_MEAL_NOTE = '常规菜品每日首次免费，与自研菜品效果不叠加'


def new_activity_task():
    task = ActivityAreaTask(SimpleNamespace(scene=None), None)
    # Deliberately unusable calibration makes a legacy timing fallback fail.
    task.config = {'茶歇行走校准': 'not-a-timed-route', '烹调行走校准': 'not-a-duration'}
    task.box = SimpleNamespace(top='top', bottom='bottom', bottom_right='bottom_right')
    task.sleep = Mock()
    task.next_frame = Mock()
    task.log_info = Mock()
    task.log_error = Mock()
    task.screenshot = Mock()
    task.press_keys_sequence = Mock(side_effect=AssertionError('Must not use old calibrated walking'))
    task._tea_walk_option = Mock(side_effect=AssertionError('Must not read old tea durations'))
    task._meal_walk_option = Mock(side_effect=AssertionError('Must not read old meal durations'))
    for name in ('click', 'click_with_key', 'send_key_down', 'ocr', 'back'):
        setattr(task, name, Mock(side_effect=AssertionError('Unexpected game operation: ' + name)))
    return task


class FoodNavigation:
    def __init__(self, *, meal=False, status='available', navigation=True, prompt=None):
        self.task = new_activity_task()
        self.meal = meal
        self.station = '美味烹调' if meal else '茶歇一刻'
        self.events = []
        self.screen = 0
        self.task.is_adb = Mock(return_value=False)
        self.task.food_daily_status = Mock(side_effect=[status, 'done'])
        self.task.return_to_activity_world = Mock(return_value=True)
        self.task.navigate_activity_station = Mock(side_effect=self.navigate)
        self.navigation = navigation
        if meal:
            self.screens = [[prompt or '美味烹调'], ['常规菜品', FREE_MEAL_NOTE, '下一步'],
                            ['02邀请人形', '确认邀请'], []]
        else:
            self.screens = [[prompt or '茶歇一刻 0/1'], ['经典饮品', '制作'], ['确认'], []]
        self.task.wait_ocr = Mock(side_effect=self.read)
        self.task.executor.method = SimpleNamespace(width=1920, height=1080)
        self.task.ocr = Mock(side_effect=lambda: [
            Box(*( (60, 100, 100, 30) if name == '经典饮品' else
                   (1600, 1000, 100, 30) if name == '制作' else (800, 400, 100, 30)), name=name)
            for name in self.screens[min(self.screen, len(self.screens) - 1)]])
        self.task.wait_click_ocr = Mock(side_effect=self.click_control)
        self.task.send_key = Mock(side_effect=self.send_key)
        # Separate result-animation behavior is covered by the food-flow tests.
        self.task._food_finish_result = Mock(return_value=True)
        self.task.is_free_layer = Mock(return_value=True)

    def navigate(self, station, *, from_entry=False):
        if from_entry:
            raise AssertionError('An arbitrary existing world must not grant fresh-entry navigation')
        self.events.append(('navigation', station))
        if isinstance(self.navigation, BaseException):
            raise self.navigation
        return self.navigation

    def read(self, match, **kwargs):
        if kwargs.get('time_out') == 0:
            raise AssertionError('Immediate checks must not invoke the SDK default ten-second wait')
        labels = self.screens[min(self.screen, len(self.screens) - 1)]
        patterns = match if isinstance(match, list) else [match]
        return [SimpleNamespace(name=label) for label in labels
                if any(pattern.search(label) if hasattr(pattern, 'search') else pattern in label
                       for pattern in patterns)]

    def click_control(self, match, **kwargs):
        found = self.read(match, **kwargs)
        if found:
            self.events.append(('click', found[0].name))
            self.screen += 1
        return found

    def send_key(self, key, **kwargs):
        if key != 'f':
            raise AssertionError('Unexpected interaction key: ' + key)
        self.events.append(('key', key))
        self.screen += 1

    def run(self, enter_func=None):
        return self.task.do_food_flow(
            enter_func=enter_func or (self.task.go_eat if self.meal else self.task.go_drink),
            entry_match=re.compile(self.station),
            main_btn='下一步' if self.meal else '制作',
            second_btn='确认邀请' if self.meal else '确认',
            skip_end_match=['前往战役' if self.meal else '饮品加成'],
            need_again_test=self.meal,
        )

    def assert_no_food_input(self, case):
        self.task.send_key.assert_not_called()
        self.task.wait_click_ocr.assert_not_called()
        self.task.click.assert_not_called()
        self.task.click_with_key.assert_not_called()
        self.task.press_keys_sequence.assert_not_called()
        self.task._food_finish_result.assert_not_called()


class TestDailyCornerIntegration(unittest.TestCase):
    def test_both_food_routes_consume_fresh_entry_permission(self):
        for entry, station in (('go_drink', '茶歇一刻'), ('go_eat', '美味烹调')):
            with self.subTest(entry=entry):
                task = new_activity_task()
                task._activity_area_entered()
                task.navigate_activity_station = Mock(return_value=True)
                self.assertTrue(getattr(task, entry)())
                task.navigate_activity_station.assert_called_once_with(station, from_entry=True)
                self.assertFalse(task._tea_entry_ready)

    def test_occluded_meal_hud_only_authorizes_navigation_until_fresh_status_is_read(self):
        for observed in ('available', 'done', 'unknown', 'failed'):
            with self.subTest(observed=observed):
                flow = FoodNavigation(meal=True, status='unknown')
                flow.task.food_daily_status.side_effect = ['unknown', observed, 'done']
                self.assertIs(flow.run(), observed in ('available', 'done'))
                flow.task.navigate_activity_station.assert_called_once_with('美味烹调', from_entry=False)
                if observed == 'available':
                    flow.task.send_key.assert_called_once_with('f', after_sleep=.5)
                    self.assertEqual(flow.task.food_daily_status.call_count, 3)
                else:
                    flow.assert_no_food_input(self)
                    self.assertEqual(flow.task.food_daily_status.call_count, 2)

    def test_station_entry_dispatches_to_new_corner_mixin_without_reading_calibration(self):
        for entry, station in (('go_drink', '茶歇一刻'), ('go_eat', '美味烹调')):
            for navigation in (True, False):
                with self.subTest(entry=entry, navigation=navigation):
                    task = new_activity_task()
                    with patch.object(ActivityCornerNavigationMixin, 'navigate_activity_station',
                                      autospec=True, return_value=navigation) as corner:
                        self.assertIs(getattr(task, entry)(after_sleep=1), navigation)
                    corner.assert_called_once_with(
                        task, station, from_entry=False)
                    task.press_keys_sequence.assert_not_called()
                    task._tea_walk_option.assert_not_called()
                    task._meal_walk_option.assert_not_called()

    def test_failed_new_navigation_blocks_F_and_every_menu_click(self):
        for meal in (False, True):
            with self.subTest(meal=meal):
                flow = FoodNavigation(meal=meal, navigation=False)
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.events, [('navigation', flow.station)])
                flow.task.navigate_activity_station.assert_called_once_with(
                    flow.station, from_entry=False)
                flow.task.next_frame.assert_not_called()
                flow.task.wait_ocr.assert_not_called()
                flow.assert_no_food_input(self)

    def test_daily_done_never_repeats_navigation_or_food_input(self):
        for meal in (False, True):
            with self.subTest(meal=meal):
                flow = FoodNavigation(meal=meal, status='done')
                self.assertIs(flow.run(), True)
                self.assertEqual(flow.events, [])
                flow.task.navigate_activity_station.assert_not_called()
                flow.task.food_daily_status.assert_called_once_with(is_drink=not meal)
                flow.assert_no_food_input(self)

    def test_failed_status_cannot_start_navigation(self):
        for meal, status in ((False, 'failed'), (True, 'failed')):
            with self.subTest(meal=meal, status=status):
                flow = FoodNavigation(meal=meal, status=status)
                self.assertIs(flow.run(), False)
                flow.task.navigate_activity_station.assert_not_called()
                flow.assert_no_food_input(self)

    def test_successful_navigation_continues_through_original_food_confirmation(self):
        for meal in (False, True):
            with self.subTest(meal=meal):
                flow = FoodNavigation(meal=meal)
                self.assertIs(flow.run(), True)
                self.assertEqual(flow.events, [
                    ('navigation', flow.station), ('key', 'f'),
                    ('click', '下一步' if meal else '制作'),
                    ('click', '确认邀请' if meal else '确认'),
                ])
                flow.task._food_finish_result.assert_called_once_with(is_drink=not meal)
                self.assertEqual(flow.task.food_daily_status.call_count, 2)
                flow.task.press_keys_sequence.assert_not_called()

    def test_arrival_alone_does_not_authorize_F_without_the_food_prompt(self):
        for meal in (False, True):
            with self.subTest(meal=meal):
                flow = FoodNavigation(meal=meal, prompt='不相关的交互点')
                self.assertIs(flow.run(), False)
                flow.task.navigate_activity_station.assert_called_once_with(
                    flow.station, from_entry=False)
                flow.assert_no_food_input(self)

    def test_arrival_with_already_used_tea_counter_does_not_open_menu(self):
        flow = FoodNavigation(prompt='茶歇一刻 1/1')
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.events, [('navigation', '茶歇一刻')])
        self.assertEqual(flow.task.food_daily_status.call_count, 2)
        flow.assert_no_food_input(self)

    def test_arrival_with_used_tea_counter_still_requires_blue_hud(self):
        for observed in ('available', 'unknown', 'failed'):
            with self.subTest(observed=observed):
                flow = FoodNavigation(prompt='茶歇一刻 1/1')
                flow.task.food_daily_status.side_effect = ['available', observed]
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.events, [('navigation', '茶歇一刻')])
                self.assertEqual(flow.task.food_daily_status.call_count, 2)
                flow.assert_no_food_input(self)

    def test_already_drunk_menu_recovers_world_and_only_blue_hud_completes(self):
        for observed in ('done', 'available', 'unknown', 'failed'):
            with self.subTest(observed=observed):
                flow = FoodNavigation()
                flow.screens[1] = ['今日已饮用', '制作']
                flow.task.food_daily_status.side_effect = ['available', observed]
                self.assertIs(flow.run(), observed == 'done')
                self.assertEqual(flow.events, [('navigation', '茶歇一刻'), ('key', 'f')])
                flow.task.return_to_activity_world.assert_called_once_with()
                self.assertEqual(flow.task.food_daily_status.call_count, 2)
                flow.task.wait_click_ocr.assert_not_called()
                flow.task._food_finish_result.assert_not_called()

    def test_already_drunk_menu_cannot_complete_when_world_recovery_fails(self):
        flow = FoodNavigation()
        flow.screens[1] = ['今日已饮用', '制作']
        flow.task.return_to_activity_world.return_value = False
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.events, [('navigation', '茶歇一刻'), ('key', 'f')])
        flow.task.food_daily_status.assert_called_once_with(is_drink=True)
        flow.task.wait_click_ocr.assert_not_called()

    def test_legacy_none_navigation_retains_prompt_and_confirmation_compatibility(self):
        for meal in (False, True):
            with self.subTest(meal=meal):
                flow = FoodNavigation(meal=meal)
                legacy_enter = Mock(return_value=None)
                self.assertIs(flow.run(enter_func=legacy_enter), True)
                legacy_enter.assert_called_once_with(after_sleep=1)
                flow.task.navigate_activity_station.assert_not_called()
                self.assertEqual(flow.events, [
                    ('key', 'f'), ('click', '下一步' if meal else '制作'),
                    ('click', '确认邀请' if meal else '确认'),
                ])

    def test_navigation_errors_and_cancellation_propagate_without_F_or_confirmation(self):
        for meal in (False, True):
            for exception_type in (RuntimeError, TaskDisabledException, FinishedException):
                with self.subTest(meal=meal, exception=exception_type.__name__):
                    error = exception_type('navigation stopped')
                    flow = FoodNavigation(meal=meal, navigation=error)
                    with self.assertRaises(exception_type) as caught:
                        flow.run()
                    self.assertIs(caught.exception, error)
                    flow.assert_no_food_input(self)

    def test_successful_navigation_does_not_skip_existing_payment_guard(self):
        for meal in (False, True):
            with self.subTest(meal=meal):
                flow = FoodNavigation(meal=meal)
                flow.screens[1].append('本次消耗付费资源')
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.events, [('navigation', flow.station), ('key', 'f')])
                flow.task.wait_click_ocr.assert_not_called()
                flow.task._food_finish_result.assert_not_called()


class TestStackedFoodActivation(unittest.TestCase):
    @staticmethod
    def _world_hud():
        return [
            Box(50, 90, 40, 20, name='Esc'),
            Box(1200, 90, 30, 20, name='F1'),
            Box(1340, 90, 30, 20, name='F2'),
            Box(1460, 90, 30, 20, name='F3'),
        ]

    @classmethod
    def _stacked_meal_boxes(cls, *, highlighted='半夏衔雾'):
        boxes = cls._world_hud()
        f_y = 490 if highlighted == '半夏衔雾' else 560
        boxes.extend([
            Box(1150, f_y, 24, 24, name='F'),
            Box(1282, 483, 110, 34, name='半夏衔雾'),
            Box(1284, 559, 108, 30, name='美味烹调'),
        ])
        return boxes

    @staticmethod
    def _make_stacked_flow(frames, *, foreground=False, stacked_station='美味烹调'):
        task = new_activity_task()
        task.is_adb = Mock(return_value=False)
        task.food_daily_status = Mock(side_effect=['available', 'done'])
        task.return_to_activity_world = Mock(return_value=True)

        def fake_nav(station, *, from_entry=False):
            task._activity_nav_last_arrived_stacked = stacked_station
            return True

        task.navigate_activity_station = Mock(side_effect=fake_nav)
        task.executor.method = SimpleNamespace(width=1920, height=1080)
        task.executor.interaction = SimpleNamespace(
            hwnd_window=SimpleNamespace(is_foreground=lambda: foreground)
        )
        task._food_finish_result = Mock(return_value=True)
        task.is_free_layer = Mock(return_value=True)
        state = {'index': 0, 'events': []}

        def current_boxes():
            return frames[min(state['index'], len(frames) - 1)]

        def read_ocr():
            return current_boxes()

        def wait_ocr(match, **kwargs):
            patterns = match if isinstance(match, list) else [match]
            return [b for b in current_boxes()
                    if any(p.search(b.name) if hasattr(p, 'search') else p in b.name for p in patterns)]

        def wait_click_ocr(match, **kwargs):
            found = wait_ocr(match, **kwargs)
            if found:
                state['events'].append(('click_ocr', found[0].name))
                state['index'] += 1
            return found

        def do_scroll(x, y, amount):
            state['events'].append(('scroll', amount))
            state['index'] += 1

        def do_click(target, **kwargs):
            state['events'].append(('click', getattr(target, 'name', target)))
            state['index'] += 1

        def do_send_key(key, **kwargs):
            state['events'].append(('key', key))
            state['index'] += 1

        def do_down(key):
            state['events'].append(('down', key))

        def do_up(key):
            state['events'].append(('up', key))

        task.ocr = Mock(side_effect=read_ocr)
        task.wait_ocr = Mock(side_effect=wait_ocr)
        task.wait_click_ocr = Mock(side_effect=wait_click_ocr)
        task.scroll_relative = Mock(side_effect=do_scroll)
        task.click = Mock(side_effect=do_click)
        task.send_key = Mock(side_effect=do_send_key)
        task.send_key_down = Mock(side_effect=do_down)
        task.send_key_up = Mock(side_effect=do_up)
        return task, state

    def test_stacked_meal_scrolls_down_then_presses_f(self):
        menu = [
            Box(200, 100, 100, 30, name='常规菜品'),
            Box(400, 950, 400, 30, name=FREE_MEAL_NOTE),
            Box(1400, 940, 120, 35, name='下一步'),
        ]
        invite = [Box(200, 100, 120, 30, name='02邀请人形'), Box(1400, 940, 120, 35, name='确认邀请')]
        frames = [
            self._stacked_meal_boxes(highlighted='半夏衔雾'),
            self._stacked_meal_boxes(highlighted='美味烹调'),
            menu,
            invite,
            [],
        ]
        task, state = self._make_stacked_flow(frames)
        ok = task.do_food_flow(
            enter_func=task.go_eat, entry_match=re.compile('美味烹调'),
            main_btn='下一步', second_btn='确认邀请',
            skip_end_match=['前往战役'], need_again_test=True,
        )
        self.assertIs(ok, True)
        self.assertEqual(state['events'], [
            ('scroll', -1), ('key', 'f'), ('click_ocr', '下一步'), ('click_ocr', '确认邀请'),
        ])

    def test_stacked_meal_stops_scrolling_when_f_unchanged_and_clicks_target_into_menu(self):
        menu = [
            Box(200, 100, 100, 30, name='常规菜品'),
            Box(400, 950, 400, 30, name=FREE_MEAL_NOTE),
            Box(1400, 940, 120, 35, name='下一步'),
        ]
        invite = [Box(200, 100, 120, 30, name='02邀请人形'), Box(1400, 940, 120, 35, name='确认邀请')]
        frames = [
            self._stacked_meal_boxes(highlighted='半夏衔雾'),
            self._stacked_meal_boxes(highlighted='半夏衔雾'),  # scroll did not move F
            menu,  # clicking 美味烹调 opens menu directly
            invite,
            [],
        ]
        task, state = self._make_stacked_flow(frames)
        ok = task.do_food_flow(
            enter_func=task.go_eat, entry_match=re.compile('美味烹调'),
            main_btn='下一步', second_btn='确认邀请',
            skip_end_match=['前往战役'], need_again_test=True,
        )
        self.assertIs(ok, True)
        self.assertEqual(state['events'], [
            ('scroll', -1), ('click', '美味烹调'), ('click_ocr', '下一步'), ('click_ocr', '确认邀请'),
        ])

    def test_stacked_meal_click_highlighting_row_then_presses_f(self):
        menu = [
            Box(200, 100, 100, 30, name='常规菜品'),
            Box(400, 950, 400, 30, name=FREE_MEAL_NOTE),
            Box(1400, 940, 120, 35, name='下一步'),
        ]
        invite = [Box(200, 100, 120, 30, name='02邀请人形'), Box(1400, 940, 120, 35, name='确认邀请')]
        frames = [
            self._stacked_meal_boxes(highlighted='半夏衔雾'),
            self._stacked_meal_boxes(highlighted='半夏衔雾'),  # scroll unchanged
            self._stacked_meal_boxes(highlighted='美味烹调'),  # click moved F highlight
            menu,
            invite,
            [],
        ]
        task, state = self._make_stacked_flow(frames)
        ok = task.do_food_flow(
            enter_func=task.go_eat, entry_match=re.compile('美味烹调'),
            main_btn='下一步', second_btn='确认邀请',
            skip_end_match=['前往战役'], need_again_test=True,
        )
        self.assertIs(ok, True)
        self.assertEqual(state['events'], [
            ('scroll', -1), ('click', '美味烹调'), ('key', 'f'),
            ('click_ocr', '下一步'), ('click_ocr', '确认邀请'),
        ])

    def test_stacked_meal_never_presses_f_on_wrong_row_when_both_scroll_and_click_fail(self):
        stuck = self._stacked_meal_boxes(highlighted='半夏衔雾')
        frames = [stuck, stuck, stuck]
        task, state = self._make_stacked_flow(frames)
        ok = task.do_food_flow(
            enter_func=task.go_eat, entry_match=re.compile('美味烹调'),
            main_btn='下一步', second_btn='确认邀请',
            skip_end_match=['前往战役'], need_again_test=False,
        )
        self.assertIs(ok, False)
        self.assertEqual(state['events'], [('scroll', -1), ('click', '美味烹调')])
        self.assertNotIn(('key', 'f'), state['events'])

    def test_stacked_meal_foreground_click_holds_and_releases_alt_even_on_error(self):
        stuck = self._stacked_meal_boxes(highlighted='半夏衔雾')
        task, state = self._make_stacked_flow([stuck, stuck], foreground=True)

        def broken_click(target, **kwargs):
            state['events'].append(('click', getattr(target, 'name', target)))
            raise RuntimeError('click failed')

        task.click = Mock(side_effect=broken_click)
        with self.assertRaisesRegex(RuntimeError, 'click failed'):
            task._activate_food_station('美味烹调')
        self.assertEqual(state['events'], [('scroll', -1), ('down', 'alt'), ('click', '美味烹调'), ('up', 'alt')])

    def test_single_row_meal_keeps_exact_original_f_only_path(self):
        single = [
            *self._world_hud(),
            Box(1150, 560, 24, 24, name='F'),
            Box(1284, 559, 108, 30, name='美味烹调'),
        ]
        menu = [
            Box(200, 100, 100, 30, name='常规菜品'),
            Box(400, 950, 400, 30, name=FREE_MEAL_NOTE),
            Box(1400, 940, 120, 35, name='下一步'),
        ]
        invite = [Box(200, 100, 120, 30, name='02邀请人形'), Box(1400, 940, 120, 35, name='确认邀请')]
        task, state = self._make_stacked_flow([single, menu, invite, []], stacked_station=None)
        ok = task.do_food_flow(
            enter_func=task.go_eat, entry_match=re.compile('美味烹调'),
            main_btn='下一步', second_btn='确认邀请',
            skip_end_match=['前往战役'], need_again_test=True,
        )
        self.assertIs(ok, True)
        self.assertIsNone(task._activity_nav_last_arrived_stacked)
        # Single-row arrival must not issue an extra pre-F ocr() call.
        self.assertEqual(task.ocr.call_count, 2)
        self.assertEqual(state['events'], [('key', 'f'), ('click_ocr', '下一步'), ('click_ocr', '确认邀请')])


if __name__ == '__main__':
    unittest.main()
