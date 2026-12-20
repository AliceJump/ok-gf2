"""Corner navigation from synthetic video/OCR only; no window or game input."""

from dataclasses import dataclass
from contextlib import contextmanager
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from src.tasks.ActivityCornerNavigationMixin import ActivityCornerNavigationMixin


WIDTH, HEIGHT = 960, 540
MODULE = 'src.tasks.ActivityCornerNavigationMixin'


def textured_scene():
    random = np.random.default_rng(60926)
    gray = random.integers(35, 190, (HEIGHT // 4, WIDTH // 4), dtype=np.uint8)
    gray = cv2.resize(gray, (WIDTH, HEIGHT), interpolation=cv2.INTER_CUBIC)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


@dataclass
class TextBox:
    name: str
    x: float
    y: float
    width: float = 30
    height: float = 16


def label(text, x, y):
    return TextBox(text, x * WIDTH - 15, y * HEIGHT - 8)


def world_boxes(*, lounge=False, station=None):
    boxes = [label('Esc', .03, .09), label('F1', .63, .09),
             label('F2', .70, .09), label('F3', .76, .09)]
    if lounge:
        boxes.append(label('休憩大厅', .095, .15))
    if station:
        boxes.extend((label(station + ('0/1' if station == '茶歇一刻' else ''), .71, .464),
                      label('F', .605, .465)))
    return boxes


class CornerFrames(ActivityCornerNavigationMixin):
    """Inputs change scenes; every observation has its own fresh image."""

    width, height = WIDTH, HEIGHT

    def __init__(self, target='茶歇一刻', *, adjustments=1, start='world', arrival_round=1, fresh_entry=False):
        self.target = target
        self.wall_key = 'w' if target == '茶歇一刻' else 's'
        self.adjust_key = 'd' if target == '茶歇一刻' else 'w'
        self.adjustments = adjustments
        self.arrival_round = arrival_round
        self.scene = start
        self.reentered = False
        self.fresh_entry = fresh_entry
        self.entry_count = 0
        self.round_wall_holds = 0
        self.round_adjust_holds = 0
        self.lounge_visible = True
        self.arrow_count = 1
        self.scroll_holds = 0
        self.scroll_lounge_after = 0
        self.frame = None
        self.boxes = []
        self.frame_id = 0
        self.last_input_frame = -1
        self.ocr_frame = -1
        self.ocr_frames = []
        self.wall_holds = 0
        self.adjust_holds = 0
        self.events = []
        self.clock = SimpleNamespace(now=0.0)
        self.base_image = textured_scene()
        self.transform_screen = None
        self.after_ocr = None
        self.after_key = None
        self.after_wait = None
        self.held_key = None
        self.holds = []
        self.hold_events = []
        self.observations = []
        self.animate_hud = True
        self.config = {}
        self.box = SimpleNamespace(right='right')
        self.ensure_main = Mock(side_effect=self.recover_home)
        self.wait_click_ocr = Mock(side_effect=self.enter_activity)
        self.is_free_layer = Mock(return_value=True)
        self.return_to_activity_world = Mock(return_value=True)
        self.info_set = Mock()
        self.log_error = Mock()
        self.screenshot = Mock()
        self.is_adb = Mock(return_value=False)
        self._corner_similarity = Mock(wraps=ActivityCornerNavigationMixin._corner_similarity)
        for name in ('move', 'move_mouse', 'move_relative', 'drag', 'mouse_drag', 'swipe',
                     'press_keys_sequence', 'back'):
            setattr(self, name, Mock(side_effect=AssertionError('Forbidden navigation I/O: ' + name)))

    def next_frame(self):
        self.frame_id += 1
        if self.frame_id > 160:
            raise AssertionError('Navigation exceeded the test observation budget')
        self.clock.now += .01
        self.observations.append((self.frame_id, self.clock.now, self.held_key))
        self.frame = self.base_image.copy()
        if self.animate_hud:
            # Cosmetic HUD updates do not participate in route completion.
            self.frame[0, 0, 0] = self.frame_id % 256
        if self.scene == 'map':
            self.boxes = [label('地图', .065, .14), label('快捷前往', .795, .05),
                          label('休憩大厅' if self.scroll_holds >= self.scroll_lounge_after
                                else '娱乐室', .795, .13)]
            if self.arrow_count:
                self.frame[57:84, 918:945] = (77, 223, 255)
            if self.arrow_count > 1:
                self.frame[57:84, 888:915] = (77, 223, 255)
        else:
            arrived = (self.scene == 'station' or
                       self.entry_count + int(self.fresh_entry) >= self.arrival_round and self.adjustments is not None
                       and self.round_adjust_holds >= self.adjustments)
            self.boxes = world_boxes(lounge=self.reentered and self.lounge_visible,
                                     station=self.target if arrived else None)
        if self.transform_screen:
            self.frame, self.boxes = self.transform_screen(self, self.frame, self.boxes)
        self.events.append(('frame', self.frame_id))
        return self.frame

    def ocr(self, *args, **kwargs):
        if self.frame_id == 0:
            raise AssertionError('OCR was used before a fresh capture')
        self.ocr_frame = self.frame_id
        self.ocr_frames.append(self.frame_id)
        if self.after_ocr:
            self.after_ocr()
        return self.boxes

    def before_input(self):
        if self.frame_id <= self.last_input_frame or self.ocr_frame != self.frame_id:
            raise AssertionError('Each input requires fresh frame and HUD verification')
        self.last_input_frame = self.frame_id

    def send_key(self, key, **kwargs):
        # Main travel is recorded once on context entry. Map actions and
        # every correction require a fresh, verified scene before keydown.
        main_hold = kwargs.get('down_time') == 0
        if main_hold and key == self.wall_key and self.round_wall_holds:
            if self.round_adjust_holds:
                raise AssertionError('Main travel restarted without resetting the lounge anchor')
        else:
            self.before_input()
        if key.lower() == 'f':
            raise AssertionError('Navigation must never interact with food')
        self.events.append(('key', key, kwargs, self.frame_id, tuple(self.ocr_frames)))
        if key == 'm':
            raise AssertionError('Map key is forbidden')
        elif main_hold and key == self.wall_key:
            if not (self.reentered or self.fresh_entry):
                raise AssertionError('Walking started without lounge reentry')
            self.wall_holds += 1
            self.round_wall_holds += 1
        elif key == self.adjust_key:
            self.adjust_holds += 1
            self.round_adjust_holds += 1
        else:
            raise AssertionError('Unexpected navigation key: ' + key)
        self.clock.now += kwargs.get('down_time', 0) + kwargs.get('after_sleep', 0)
        if self.after_key:
            self.after_key(self)

    def _corner_key(self, key, duration):
        self.send_key(key, down_time=duration)

    @contextmanager
    def _corner_hold_key(self, key, *, deadline=None):
        """Mock only the input boundary; real image comparison still runs."""
        if self.held_key is not None:
            raise AssertionError('Movement holds must not overlap')
        self.send_key(key, down_time=0)
        event = self.events[-1]
        started = self.clock.now
        record = {'key': key, 'start': started, 'waits': [], 'frames': [], 'checks': 0}
        self.holds.append(record)
        self.held_key = key
        self.hold_events.append(('down', key, started))

        def checkpoint():
            if self.held_key != key:
                raise AssertionError('Sampling checkpoint after premature release')
            record['checks'] += 1

        def wait(seconds):
            checkpoint()
            record['waits'].append(seconds)
            self.clock.now += seconds
            if self.after_wait:
                self.after_wait(self)

        try:
            yield SimpleNamespace(wait=wait, checkpoint=checkpoint)
        finally:
            record['end'] = self.clock.now
            record['frames'] = [entry for entry in self.observations
                                if started <= entry[1] <= self.clock.now and entry[2] == key]
            event[2]['down_time'] = self.clock.now - started
            self.held_key = None
            self.hold_events.append(('up', key, self.clock.now))

    def recover_home(self, **kwargs):
        self.events.append(('home', kwargs))
        self.scene = 'home'
        return True

    def enter_activity(self, *, match, **kwargs):
        if match != '活动层' or self.scene != 'home':
            raise AssertionError('Reentry requires a confirmed navigation page')
        self.events.append(('enter', kwargs))
        self.scene = 'world'
        self.reentered = True
        self.entry_count += 1
        self.round_wall_holds = 0
        self.round_adjust_holds = 0
        return True

    def click(self, *args, **kwargs):
        raise AssertionError('Map/teleport clicks are forbidden')

    def scroll_relative(self, *args, **kwargs):
        raise AssertionError('Map scrolling is forbidden')

    def sleep(self, seconds):
        if self.held_key is not None:
            raise AssertionError('SDK sleep must not run while holding movement')
        self.clock.now += seconds

    @property
    def movement(self):
        return [event for event in self.events if event[0] == 'key' and event[1] != 'm']

    @property
    def adjustments_made(self):
        return [event for event in self.movement if event[1] == self.adjust_key and event[2]['down_time'] <= .5]

    @property
    def movement_rounds(self):
        rounds = []
        for event in self.events:
            if event[0] == 'enter':
                rounds.append([])
            elif event[0] == 'key' and event[1] != 'm':
                if not rounds:
                    rounds.append([])
                rounds[-1].append(event)
        return rounds

    def run(self):
        with patch(MODULE + '.time.monotonic', side_effect=lambda: self.clock.now):
            return self.navigate_activity_station(self.target, from_entry=self.fresh_entry)


class TestCornerFreshEntry(unittest.TestCase):
    def test_fresh_meal_entry_walks_s_then_w_without_resetting_again(self):
        flow = CornerFrames('美味烹调', fresh_entry=True)
        self.assertTrue(flow.run())
        self.assertEqual(flow.entry_count, 0)
        flow.ensure_main.assert_not_called()
        self.assertEqual(flow.wall_holds, 1)
        self.assertEqual(flow.holds[0]['key'], 's')
        self.assertEqual([event[1] for event in flow.movement[-1:]], ['w'])
        self.assertIsNone(flow._activity_nav_last_arrived_stacked)

    def test_first_route_walks_w_then_d_without_map_or_clicks(self):
        flow = CornerFrames(fresh_entry=True)
        self.assertTrue(flow.run())
        self.assertFalse(any(e[0] in ('click', 'scroll') or e[:2] == ('key', 'm') for e in flow.events))
        self.assertEqual(flow.entry_count, 0)
        self.assertEqual(flow.wall_holds, 1)
        self.assertGreaterEqual(flow.holds[0]['end'] - flow.holds[0]['start'], 12)
        self.assertEqual(len(flow.adjustments_made), 1)

    def test_direct_route_failure_resets_once_and_rechecks_wall_stability(self):
        flow = CornerFrames(fresh_entry=True, arrival_round=2)
        self.assertTrue(flow.run())
        self.assertEqual(flow.entry_count, 1)
        self.assertEqual(flow.ensure_main.call_count, 1)
        self.assertEqual(len(flow.movement_rounds), 2)
        self.assertEqual(flow.wall_holds, 2)
        self.assertTrue(all(12 <= hold['end'] - hold['start'] < 13 for hold in flow.holds))

    def test_existing_world_without_entry_permission_still_resets(self):
        flow = CornerFrames()
        self.assertTrue(flow.run())
        self.assertEqual(flow.entry_count, 1)

    def test_failed_route_cannot_reuse_lingering_prompt_or_old_entry_permission(self):
        for station in ('茶歇一刻', '美味烹调'):
            with self.subTest(station=station):
                flow = CornerFrames(station, fresh_entry=True)
                flow.transform_screen = lambda task, image, boxes: (np.zeros_like(image), boxes)
                self.assertFalse(flow.run())
                self.assertTrue(flow._activity_route_requires_reentry)
                flow.transform_screen = None
                flow.scene = 'station'
                self.assertTrue(flow.run())
                flow.ensure_main.assert_called_once()
                self.assertEqual(flow.entry_count, 1)
                self.assertFalse(flow._activity_route_requires_reentry)

    def test_verified_current_station_needs_no_reentry_without_route_failure(self):
        flow = CornerFrames('美味烹调', start='station')
        self.assertTrue(flow.run())
        flow.ensure_main.assert_not_called()
        self.assertEqual(flow.movement, [])

    def test_entry_permission_does_not_walk_through_a_popup(self):
        for name in ('确认', '公告', '系统公告', '是否退出游戏？'):
            with self.subTest(name=name):
                flow = CornerFrames(fresh_entry=True)
                flow.transform_screen = lambda task, frame, boxes: (frame, boxes + [label(name, .5, .5)])
                self.assertFalse(flow.run())
                self.assertEqual(flow.movement, [])


class TestCornerSimilarity(unittest.TestCase):
    """Right-side scenery correlation while the movement key remains pressed."""

    def setUp(self):
        self.frame = textured_scene()

    def similarity(self, previous, current):
        return ActivityCornerNavigationMixin._corner_similarity(previous, current)

    def test_textured_background_translation_is_movement(self):
        for x, y in ((16, 0), (0, -12), (12, 8)):
            with self.subTest(x=x, y=y):
                translated = cv2.warpAffine(self.frame, np.float32([[1, 0, x], [0, 1, y]]),
                                           (WIDTH, HEIGHT), borderMode=cv2.BORDER_REFLECT)
                self.assertLessEqual(self.similarity(self.frame, translated), .90)

    def test_same_textured_background_is_stable(self):
        self.assertGreaterEqual(self.similarity(self.frame, self.frame.copy()), .99)

    def test_global_light_change_does_not_invent_translation(self):
        brighter = np.clip(self.frame.astype(np.float32) * 1.05 + 14, 0, 255).astype(np.uint8)
        self.assertGreaterEqual(self.similarity(self.frame, brighter), .90)

    def test_left_characters_and_fixed_hud_do_not_change_right_scenery_score(self):
        animated = self.frame.copy()
        animated[:int(HEIGHT * .12)] = (220, 80, 10)
        animated[int(HEIGHT * .92):] = (15, 100, 220)
        animated[:, :WIDTH // 2] = 255 - animated[:, :WIDTH // 2]
        self.assertGreaterEqual(self.similarity(self.frame, animated), .99)

    def test_detailed_left_half_cannot_validate_featureless_right_half(self):
        sparse = self.frame.copy()
        sparse[:, WIDTH // 2:] = 127
        self.assertIsNone(self.similarity(sparse, sparse.copy()))

    def test_changed_right_half_is_rejected_even_when_left_half_is_identical(self):
        animated = self.frame.copy()
        animated[:, WIDTH // 2:] = 255 - animated[:, WIDTH // 2:]
        score = self.similarity(self.frame, animated)
        self.assertIsNotNone(score)
        self.assertLessEqual(score, .90)

    def test_invalid_black_and_low_texture_frames_are_unknown(self):
        for invalid in (None, np.zeros_like(self.frame), np.full_like(self.frame, 127),
                        np.empty((0, 0, 3), dtype=np.uint8), self.frame[:200],
                        np.zeros((HEIGHT, WIDTH), dtype=np.uint8)):
            with self.subTest(shape=getattr(invalid, 'shape', None)):
                self.assertIsNone(self.similarity(self.frame, invalid))
                self.assertIsNone(self.similarity(invalid, self.frame))
        black = np.zeros_like(self.frame)
        self.assertIsNone(self.similarity(black, black.copy()))
        flat = np.full_like(self.frame, 127)
        self.assertIsNone(self.similarity(flat, flat.copy()))


class TestActivityCornerNavigation(unittest.TestCase):
    def assert_bounded_movement(self, flow):
        for event in flow.movement:
            self.assertGreater(event[2].get('down_time', 0), 0)
            limit = flow.corner_max_travel_seconds[flow.target] + .1 if event[1] == flow.wall_key else .5
            self.assertLessEqual(event[2]['down_time'], limit)
        self.assertLessEqual(len(flow.movement), 10 if flow.target == '茶歇一刻' else 12)
        self.assertLessEqual(flow.entry_count, 2)
        self.assertFalse(any(event[0] == 'key' and event[1].lower() == 'f' for event in flow.events))
        self.assertIsNone(flow.held_key)
        self.assertEqual([event[0] for event in flow.hold_events], ['down', 'up'] * len(flow.holds))

    def assert_full_main_travel(self, flow, *, rounds=1, stable=True):
        self.assertEqual(len(flow.movement_rounds), rounds)
        self.assertEqual(len(flow.holds), rounds)
        for steps, hold in zip(flow.movement_rounds, flow.holds):
            expected_seconds = 10 if flow.target == '茶歇一刻' else 4
            wall_steps = [step for step in steps if step[1] == flow.wall_key and step[2]['down_time'] > .5]
            self.assertEqual(len(wall_steps), 1, 'Main travel has one keydown and one keyup')
            self.assertGreaterEqual(wall_steps[0][2]['down_time'], expected_seconds)
            self.assertEqual(hold['waits'][0], expected_seconds)
            self.assertGreaterEqual(hold['frames'][0][1] - hold['start'], expected_seconds)
            if stable:
                self.assertEqual(len(hold['frames']), 3)
                self.assertEqual(hold['waits'], [expected_seconds, 1.0, 1.0])
                self.assertGreaterEqual(wall_steps[0][2]['down_time'], expected_seconds + 2)
            for correction in (step for step in steps if step[1] == flow.adjust_key and step[2]['down_time'] <= .5):
                self.assertGreater(correction[3], hold['frames'][-1][0])
                self.assertAlmostEqual(correction[2]['down_time'], .15)
        self.assert_bounded_movement(flow)

    def test_existing_verified_prompt_needs_no_map_or_movement(self):
        for station in ('茶歇一刻', '美味烹调'):
            with self.subTest(station=station):
                flow = CornerFrames(station, start='station')
                self.assertIs(flow.run(), True)
                self.assertEqual([event for event in flow.events if event[0] != 'frame'], [])
                flow._corner_similarity.assert_not_called()

    def test_tea_reenters_then_moves_w_to_wall_before_up_to_three_d_taps(self):
        for adjustment_count in (1, 2, 3):
            with self.subTest(adjustments=adjustment_count):
                flow = CornerFrames(adjustments=adjustment_count)
                self.assertIs(flow.run(), True)
                actions = [event for event in flow.events if event[0] != 'frame']
                self.assertEqual(actions[0][0], 'home')
                self.assertEqual(actions[1][0], 'enter')
                self.assertEqual(flow.adjust_holds, adjustment_count)
                self.assertEqual([event[1] for event in flow.movement[-adjustment_count:]],
                                 ['d'] * adjustment_count)
                self.assert_full_main_travel(flow)

    def test_meal_reenters_then_moves_s_to_wall_before_up_to_three_w_taps(self):
        flow = CornerFrames('美味烹调', adjustments=3, start='map')
        self.assertIs(flow.run(), True)
        self.assertFalse(any(event[0] == 'key' and event[1] == 'm' for event in flow.events))
        self.assertEqual(flow.adjust_holds, 3)
        self.assertEqual([event[1] for event in flow.movement[-3:]], ['w'] * 3)
        self.assert_full_main_travel(flow)

    def test_first_main_capture_waits_for_minimum_and_all_stability_samples_keep_key_down(self):
        for target, minimum in (('茶歇一刻', 10), ('美味烹调', 4)):
            with self.subTest(target=target):
                flow = CornerFrames(target)

                def transform(current, image, boxes):
                    if current.held_key is not None:
                        if current.clock.now - current.holds[-1]['start'] < minimum:
                            raise AssertionError('Captured before minimum travel time')
                        self.assertEqual(current.held_key, current.wall_key)
                    return image, boxes

                flow.transform_screen = transform
                self.assertIs(flow.run(), True)
                self.assert_full_main_travel(flow)

    def test_two_adjustment_budgets_exhausted_is_failure_not_arrival(self):
        for station, maximum in (('茶歇一刻', 3), ('美味烹调', 3)):
            with self.subTest(station=station):
                flow = CornerFrames(station, adjustments=None)
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.adjust_holds, maximum * 2)
                self.assert_full_main_travel(flow, rounds=2)

    def test_retry_resets_lounge_and_requires_new_stable_observations(self):
        for station, maximum in (('茶歇一刻', 3), ('美味烹调', 3)):
            with self.subTest(station=station):
                flow = CornerFrames(station, adjustments=2, arrival_round=2)
                self.assertIs(flow.run(), True)
                self.assertEqual(flow.entry_count, 2)
                self.assertEqual(flow.adjust_holds, maximum + 2)
                self.assertEqual(flow.ensure_main.call_count, 2)
                self.assertEqual([sum(step[1] == flow.adjust_key and step[2]['down_time'] <= .5 for step in steps)
                                  for steps in flow.movement_rounds], [maximum, 2])
                self.assert_full_main_travel(flow, rounds=2)

    def test_last_nudge_requires_valid_known_world_before_retry(self):
        for station, maximum in (('茶歇一刻', 3), ('美味烹调', 3)):
            for invalid in ('popup', 'unknown', 'black'):
                with self.subTest(station=station, invalid=invalid):
                    flow = CornerFrames(station, adjustments=None)

                    def transform(current, image, boxes):
                        if current.adjust_holds == maximum:
                            if invalid == 'popup':
                                boxes = boxes + [label('确认', .50, .60)]
                            elif invalid == 'unknown':
                                boxes = []
                            else:
                                image = np.zeros_like(image)
                        return image, boxes

                    flow.transform_screen = transform
                    self.assertIs(flow.run(), False)
                    self.assertEqual(flow.adjust_holds, maximum)
                    self.assertEqual(flow.entry_count, 1)
                    self.assertEqual(flow.ensure_main.call_count, 1)
                    self.assert_full_main_travel(flow)


    def test_reentry_failure_never_starts_another_main_hold(self):
        for operation in ('ensure_main', 'wait_click_ocr', 'is_free_layer', 'return_to_activity_world'):
            with self.subTest(operation=operation):
                flow = CornerFrames(adjustments=None)
                original = getattr(flow, operation).side_effect
                calls = 0
                def operation_result(*args, **kwargs):
                    nonlocal calls
                    calls += 1
                    return (original(*args, **kwargs) if callable(original) else True) if calls == 1 else False
                getattr(flow, operation).side_effect = operation_result
                self.assertFalse(flow.run())
                self.assertEqual(flow.wall_holds, 1)
                self.assertEqual(flow.adjust_holds, 3)
                self.assertFalse(any(e[:2] == ('key', 'm') or e[0] == 'scroll' for e in flow.events))

    def test_reentry_home_error_propagates_without_another_key_or_entry(self):
        flow = CornerFrames()
        error = RuntimeError('home was not confirmed')
        flow.ensure_main.side_effect = error
        with self.assertRaises(RuntimeError) as raised:
            flow.run()
        self.assertIs(raised.exception, error)
        flow.wait_click_ocr.assert_not_called()
        self.assertEqual(flow.movement, [])

    def test_unknown_existing_page_can_only_walk_after_home_and_verified_reentry(self):
        flow = CornerFrames(start='map')
        self.assertTrue(flow.run())
        self.assertEqual([e[0] for e in flow.events if e[0] != 'frame'][:2], ['home', 'enter'])
        self.assertEqual(flow.scroll_holds, 0)
        self.assertFalse(any(e[:2] == ('key', 'm') for e in flow.events))

    def test_second_round_shares_original_deadline(self):
        for station, maximum in (('茶歇一刻', 3), ('美味烹调', 3)):
            with self.subTest(station=station):
                flow = CornerFrames(station, adjustments=1, arrival_round=2)

                def after_key(current):
                    if (current.entry_count == 1 and current.adjust_holds == maximum
                            and current.events[-1][1] == current.adjust_key):
                        current.clock.now = 85

                flow.after_key = after_key
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.entry_count, 2)
                self.assertGreater(flow.round_wall_holds, 0)
                self.assertEqual(flow.round_wall_holds, 1)
                self.assertEqual(flow.round_adjust_holds, 0)
                self.assertGreaterEqual(flow.clock.now, 90)
                self.assertLess(flow.clock.now, 90.1)
                self.assert_bounded_movement(flow)

    def test_cancellation_at_retry_boundary_or_during_retry_propagates(self):
        class Cancelled(Exception):
            pass

        for where in ('last_nudge_observation', 'second_main_travel'):
            with self.subTest(where=where):
                flow = CornerFrames(adjustments=None)
                error = Cancelled('Stop during retry')

                def after_ocr():
                    if flow.entry_count == 1 and flow.adjust_holds == 3:
                        raise error

                def after_wait(current):
                    if current.entry_count == 2:
                        raise error

                if where == 'last_nudge_observation':
                    flow.after_ocr = after_ocr
                else:
                    flow.after_wait = after_wait
                with self.assertRaises(Cancelled) as raised:
                    flow.run()
                self.assertIs(raised.exception, error)
                self.assertEqual(flow.entry_count, 1 if where == 'last_nudge_observation' else 2)
                self.assertEqual(flow.adjust_holds, 3)
                if where == 'second_main_travel':
                    self.assertEqual(flow.round_wall_holds, 1)
                flow.back.assert_not_called()
                self.assertEqual(flow.ensure_main.call_count, flow.entry_count)
                flow.log_error.assert_not_called()
                self.assert_bounded_movement(flow)

    def test_static_background_releases_after_two_stable_comparisons(self):
        flow = CornerFrames()
        flow.animate_hud = False
        self.assertIs(flow.run(), True)
        self.assertEqual(flow._corner_similarity.call_count, 2)
        self.assert_full_main_travel(flow)

    def test_popup_or_unknown_hud_after_main_travel_blocks_adjustment(self):
        for popup in (False, True):
            with self.subTest(popup=popup):
                flow = CornerFrames()

                def transform(current, image, boxes):
                    if current.wall_holds:
                        boxes = boxes + [label('确认', .5, .6)] if popup else []
                    return image, boxes

                flow.transform_screen = transform
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.adjust_holds, 0)
                self.assert_full_main_travel(flow, stable=False)

    def test_each_adjustment_observes_a_new_frame_before_the_next_input(self):
        for invalid in ('popup', 'black', 'unknown'):
            with self.subTest(invalid=invalid):
                flow = CornerFrames(adjustments=None)

                def transform(current, image, boxes):
                    if current.adjust_holds:
                        if invalid == 'popup':
                            boxes = boxes + [label('取消', .5, .6)]
                        elif invalid == 'black':
                            image = np.zeros_like(image)
                        else:
                            boxes = []
                    return image, boxes

                flow.transform_screen = transform
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.adjust_holds, 1)
                self.assert_full_main_travel(flow)

    def test_archive_cultivation_and_food_panels_block_background_world_hud(self):
        for panel in ('菜品档案', '栽培', '种植奖励', '用餐效果', '饮用效果', '饮品加成'):
            for station_visible in (False, True):
                with self.subTest(panel=panel, station_visible=station_visible):
                    flow = CornerFrames(start='station' if station_visible else 'world')
                    flow.transform_screen = lambda current, image, boxes: (
                        image, boxes + [label(panel, .45, .30)])
                    self.assertIs(flow.run(), False)
                    self.assertEqual(flow.movement, [])

    def test_trusted_prompt_after_main_travel_needs_no_extra_nudge(self):
        flow = CornerFrames()

        def transform(current, image, boxes):
            if current.wall_holds:
                boxes = world_boxes(station=current.target)
            return image, boxes

        flow.transform_screen = transform
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.adjust_holds, 0)
        self.assert_full_main_travel(flow)

    def test_invalid_frame_cannot_be_rescued_by_stale_station_ocr(self):
        for bad in (None, np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)):
            with self.subTest(frame_is_none=bad is None):
                flow = CornerFrames(start='station')
                flow.transform_screen = lambda current, image, boxes: (bad, boxes)
                self.assertIs(flow.run(), False)
                self.assertEqual([event for event in flow.events if event[0] != 'frame'], [])

    def test_invalid_frame_after_walking_stops_before_adjustment(self):
        flow = CornerFrames()
        flow.transform_screen = lambda current, image, boxes: (
            np.zeros_like(image) if current.wall_holds else image, boxes)
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.adjust_holds, 0)
        self.assert_full_main_travel(flow, stable=False)

    def test_station_title_without_nearby_f_is_not_arrival(self):
        flow = CornerFrames()
        flow.transform_screen = lambda current, image, boxes: (
            image, [box for box in boxes if box.name != 'F'])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.adjust_holds, 6)







    def test_reentry_black_loading_recovers_after_two_valid_lounge_frames(self):
        flow = CornerFrames()
        black_frames = []
        lounge_frames = []

        def transform(current, image, boxes):
            if current.reentered and not current.wall_holds:
                if len(black_frames) < 2:
                    black_frames.append(current.frame_id)
                    # Even stale target OCR must be ignored while loading.
                    return np.zeros_like(image), world_boxes(lounge=True, station=current.target)
                lounge_frames.append(current.frame_id)
            return image, boxes

        flow.transform_screen = transform
        self.assertIs(flow.run(), True)
        self.assertEqual(len(black_frames), 2)
        self.assertEqual(len(lounge_frames), 2)
        self.assertEqual(flow.movement[0][3], lounge_frames[-1])
        self.assertTrue(set(black_frames).isdisjoint(flow.ocr_frames))
        self.assertEqual(sum(event[0] == 'enter' for event in flow.events), 1)
        self.assert_bounded_movement(flow)

    def test_permanent_reentry_loading_stops_without_walking(self):
        for loading in ('移动中', '加载中', 'black', 'flat'):
            with self.subTest(loading=loading):
                flow = CornerFrames()
                loading_frames = []

                def transform(current, image, boxes):
                    if current.reentered:
                        loading_frames.append(current.frame_id)
                        if loading in ('black', 'flat'):
                            return np.full_like(image, 0 if loading == 'black' else 127), boxes
                        return image, boxes + [label(loading, .5, .5)]
                    return image, boxes

                flow.transform_screen = transform
                self.assertIs(flow.run(), False)
                self.assertEqual(flow.movement, [])
                self.assertGreater(len(loading_frames), 1)
                self.assertLessEqual(len(loading_frames), 30)
                self.assertEqual(sum(event[0] == 'enter' for event in flow.events), 1)
                if loading in ('black', 'flat'):
                    self.assertTrue(set(loading_frames).isdisjoint(flow.ocr_frames))

    def test_deadline_during_ocr_prevents_input(self):
        flow = CornerFrames()
        flow.after_ocr = lambda: setattr(flow.clock, 'now', 1000)
        self.assertIs(flow.run(), False)
        self.assertEqual([event for event in flow.events if event[0] != 'frame'], [])

    def test_deadline_during_held_observation_releases_before_adjustment(self):
        flow = CornerFrames()

        def after_ocr():
            if flow.held_key is not None:
                flow.clock.now = 90

        flow.after_ocr = after_ocr
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.wall_holds, 1)
        self.assertEqual(flow.adjust_holds, 0)
        self.assertIsNone(flow.held_key)
        self.assertEqual([event[0] for event in flow.hold_events], ['down', 'up'])

    def test_cancellation_during_main_travel_propagates_before_further_input(self):
        class Cancelled(Exception):
            pass

        flow = CornerFrames()
        error = Cancelled('Stop during continuous main travel')

        def after_wait(current):
            raise error

        flow.after_wait = after_wait
        with self.assertRaises(Cancelled) as raised:
            flow.run()
        self.assertIs(raised.exception, error)
        self.assertEqual(flow.wall_holds, 1)
        self.assertEqual(flow.adjust_holds, 0)
        self.assert_bounded_movement(flow)
        flow.back.assert_not_called()
        self.assertEqual(flow.ensure_main.call_count, flow.entry_count)

    def test_cancellation_and_capture_errors_propagate_without_recovery(self):
        class Cancelled(Exception):
            pass

        for error_type in (Cancelled, RuntimeError):
            for where in ('next_frame', 'ocr', 'send_key'):
                with self.subTest(error=error_type.__name__, where=where):
                    flow = CornerFrames()
                    error = error_type('synthetic interruption')
                    setattr(flow, where, Mock(side_effect=error))
                    with self.assertRaises(error_type) as raised:
                        flow.run()
                    self.assertIs(raised.exception, error)
                    if where == 'send_key':
                        flow.screenshot.assert_called_once_with('corner_navigation_entry')
                        self.assertEqual(flow.ensure_main.call_count, 1)
                        self.assertEqual(flow.entry_count, 1)
                    else:
                        flow.screenshot.assert_not_called()
                        flow.ensure_main.assert_not_called()

    def test_unknown_station_and_adb_send_no_pc_input(self):
        flow = CornerFrames()
        with self.assertRaises(ValueError):
            flow.navigate_activity_station('未知区域')
        self.assertEqual(flow.events, [])
        flow.is_adb.return_value = True
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.movement, [])


class TestContinuousCornerTravel(unittest.TestCase):
    def scene_sequence(self, offsets):
        flow = CornerFrames(fresh_entry=True)
        observations = []

        def transform(current, frame, boxes):
            if current.held_key is not None:
                index = len(observations)
                observations.append((current.clock.now, current.held_key))
                offset = offsets[min(index, len(offsets) - 1)]
                frame = np.roll(frame, offset, axis=1)
            return frame, boxes

        flow.transform_screen = transform
        return flow, observations

    def test_moving_samples_extend_one_continuous_hold_until_two_stable_pairs(self):
        flow, observations = self.scene_sequence([0, 16, 32, 32, 32])
        self.assertTrue(flow.run())
        self.assertEqual(flow.wall_holds, 1)
        self.assertEqual(len(observations), 5)
        self.assertTrue(all(key == 'w' for _, key in observations))
        self.assertGreaterEqual(flow.holds[0]['end'] - flow.holds[0]['start'], 14)
        self.assertEqual(flow.holds[0]['waits'], [10, 1, 1, 1, 1])
        self.assertEqual([event[0] for event in flow.hold_events], ['down', 'up'])
        self.assertGreater(flow.adjustments_made[0][3], flow.holds[0]['frames'][-1][0])

    def test_one_stable_pair_followed_by_movement_does_not_start_d(self):
        flow, observations = self.scene_sequence([0, 0, 16, 16, 16])
        self.assertTrue(flow.run())
        self.assertEqual(len(observations), 5)
        self.assertEqual(flow._corner_similarity.call_count, 4)
        self.assertGreaterEqual(flow.holds[0]['end'] - flow.holds[0]['start'], 14)
        self.assertEqual(flow.adjust_holds, 1)

    def test_continuous_movement_exhausts_hold_limit_without_d_or_map_retry(self):
        flow, observations = self.scene_sequence(list(range(0, WIDTH * 2, 16)))
        self.assertFalse(flow.run())
        self.assertEqual(flow.wall_holds, 1)
        self.assertEqual(flow.adjust_holds, 0)
        self.assertEqual(flow.entry_count, 0)
        self.assertGreater(len(observations), 20)
        self.assertGreaterEqual(flow.holds[0]['end'] - flow.holds[0]['start'], 40)
        self.assertLess(flow.holds[0]['end'] - flow.holds[0]['start'], 40.1)
        self.assertEqual([event[0] for event in flow.hold_events], ['down', 'up'])

    def test_same_blurred_frames_cannot_authorize_d(self):
        flow = CornerFrames(fresh_entry=True)
        blurred = cv2.GaussianBlur(flow.base_image, (35, 35), 12)
        self.assertTrue(flow._corner_frame_valid(blurred))
        self.assertIsNone(ActivityCornerNavigationMixin._corner_similarity(blurred, blurred))
        flow.transform_screen = lambda current, frame, boxes: (
            blurred if current.held_key else frame, boxes)
        self.assertFalse(flow.run())
        self.assertEqual(flow.wall_holds, 1)
        self.assertEqual(flow.adjust_holds, 0)
        self.assertGreater(flow._corner_similarity.call_count, 20)
        self.assertIsNone(flow.held_key)

    def test_threshold_requires_two_consecutive_strictly_above_ninety_percent(self):
        flow = CornerFrames(fresh_entry=True)
        flow._corner_similarity.side_effect = [.901, .90, .901, .899, .901, .901]
        self.assertTrue(flow.run())
        self.assertEqual(flow._corner_similarity.call_count, 6)
        self.assertEqual(len(flow.holds[0]['frames']), 7)
        self.assertEqual(flow.adjust_holds, 1)
        self.assertEqual(flow.holds[0]['waits'], [10] + [1] * 6)
        messages = [call.args[1] for call in flow.info_set.call_args_list
                    if call.args[0] == '靠墙画面检测']
        self.assertTrue(any('90.0%' in message for message in messages))
        self.assertTrue(any('89.9%' in message for message in messages))

    def test_at_or_below_ninety_and_unknown_never_release_early_or_authorize_d(self):
        for score in (.90, .899, None):
            with self.subTest(similarity=score):
                flow = CornerFrames(fresh_entry=True)
                observations = []

                def similarity(previous, current):
                    observations.append((flow.held_key, flow.adjust_holds, len(flow.hold_events)))
                    return score

                flow._corner_similarity.side_effect = similarity
                self.assertFalse(flow.run())
                self.assertGreater(len(observations), 20)
                self.assertTrue(all(observed == ('w', 0, 1) for observed in observations))
                self.assertEqual(flow.wall_holds, 1)
                self.assertEqual(flow.adjust_holds, 0)
                self.assertEqual(flow.entry_count, 0)
                self.assertGreaterEqual(flow.holds[0]['end'] - flow.holds[0]['start'], 40)
                self.assertEqual([event[0] for event in flow.hold_events], ['down', 'up'])

    def test_animated_left_half_does_not_extend_continuous_hold(self):
        flow = CornerFrames(fresh_entry=True)

        def animate_left(current, frame, boxes):
            if current.held_key and current.frame_id % 2:
                frame[:, :WIDTH // 2] = 255 - frame[:, :WIDTH // 2]
            return frame, boxes

        flow.transform_screen = animate_left
        self.assertTrue(flow.run())
        self.assertEqual(flow._corner_similarity.call_count, 2)
        self.assertEqual(len(flow.holds[0]['frames']), 3)
        self.assertEqual(flow.holds[0]['waits'], [10, 1, 1])
        self.assertGreaterEqual(flow.holds[0]['end'] - flow.holds[0]['start'], 12)
        self.assertEqual(flow.wall_holds, 1)
        self.assertEqual(flow.adjust_holds, 1)
        self.assertGreater(flow.adjustments_made[0][3], flow.holds[0]['frames'][-1][0])

    def test_stacked_meal_prompt_arrives_without_reentry_click_or_scroll(self):
        flow = CornerFrames('美味烹调', fresh_entry=True, adjustments=1)

        def inject_stacked(current, frame, boxes):
            if any(b.name == '美味烹调' for b in boxes):
                filtered = [b for b in boxes if b.name not in ('美味烹调', 'F')]
                filtered.extend((
                    label('F', .605, .464),
                    TextBox('半夏衔雾', .668 * WIDTH, .450 * HEIGHT, 60, 18),
                    TextBox('美味烹调', .669 * WIDTH, .518 * HEIGHT, 60, 18),
                ))
                return frame, filtered
            return frame, boxes

        flow.transform_screen = inject_stacked
        self.assertTrue(flow.run())
        self.assertEqual(flow.entry_count, 0)
        flow.ensure_main.assert_not_called()
        self.assertEqual(flow.wall_holds, 1)
        self.assertEqual(flow.adjust_holds, 1)
        self.assertFalse(flow._activity_route_requires_reentry)
        self.assertEqual(flow._activity_nav_last_arrived_stacked, '美味烹调')


if __name__ == '__main__':
    unittest.main()
