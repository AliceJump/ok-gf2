"""Navigation gates and limits using fake OCR frames; no game interaction."""

from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from ok import Box
from ok.task.exceptions import TaskDisabledException

from src.tasks.ActivityNavigationMixin import ActivityNavigationMixin
from src.tasks.daily.ActivityAreaTask import ActivityAreaTask


WIDTH, HEIGHT = 1920, 1080


@dataclass
class TextBox:
    name: str
    x: float
    y: float
    width: float = 40
    height: float = 20


def label(text, x, y):
    return TextBox(text, x * WIDTH - 20, y * HEIGHT - 10)


def world(*extra, lounge=False):
    boxes = [label("Esc", 0.028, 0.09), label("F1", 0.63, 0.09),
             label("F2", 0.70, 0.09), label("F3", 0.76, 0.09)]
    if lounge:
        boxes.append(label("休憩大厅", 0.095, 0.15))
    return {"boxes": boxes + list(extra), "image": None}


def station(name="茶歇一刻", counter="0/1"):
    return world(label(name + " " + counter, 0.71, 0.464), label("F", 0.605, 0.465))


def travel_map(*extra, arrows=1, row=True, quick=True):
    boxes = [label("地图", 0.065, 0.14)]
    if quick:
        boxes.append(label("快捷前往", 0.795, 0.05))
    if row:
        boxes.append(label("休憩大厅", 0.795, 0.13))
    frame = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
    if arrows:
        frame[120:157, 1834:1871] = (77, 223, 255)
        # The black glyph leaves a connected yellow button background.
        frame[132:145, 1847:1856] = 0
    if arrows > 1:
        frame[120:157, 1792:1829] = (77, 223, 255)
    return {"boxes": boxes + list(extra), "image": frame}


def collapsed_travel_map(*extra, width=WIDTH, height=HEIGHT):
    """Observed 2026-09-26 layout, without the faint left map heading.

    The original capture stays under build/corner-navigation-live-20260926/
    runs/tea-corner-02/after.png; tests generate the small relevant geometry.
    """
    frame = np.zeros((height, width, 3), dtype=np.uint8)
    frame[round(height * .922):round(height * .967),
          round(width * .813):round(width * .978)] = (77, 223, 255)
    # Dark text/glyphs leave a broad, visibly yellow button background.
    frame[round(height * .938):round(height * .950),
          round(width * .884):round(width * .940)] = (35, 35, 35)
    quick = TextBox("快捷前往", width * .857, height * .929, width * .096, height * .030)
    return {"boxes": [quick, *extra], "image": frame}


class NavigationFrames(ActivityNavigationMixin):
    width, height = WIDTH, HEIGHT

    def __init__(self, frames, config=None):
        self.frames = frames
        self.index = -1
        self.frame = None
        self.config = config or {"喝水": "1.087-1.4-0.5", "吃饭": "1.0"}
        self.events = []
        self.info_set = Mock()
        self.log_error = Mock()
        self.screenshot = Mock()
        self.sleep = Mock()
        self.is_adb = Mock(return_value=False)
        self.after_ocr = None

    def next_frame(self):
        self.index += 1
        self.frame = self.frames[min(self.index, len(self.frames) - 1)]["image"]

    def ocr(self):
        if self.index < 0:
            raise AssertionError("OCR requires a fresh frame")
        if self.after_ocr:
            self.after_ocr()
        return self.frames[min(self.index, len(self.frames) - 1)]["boxes"]

    def send_key(self, key, **kwargs):
        self.events.append(("key", key, kwargs))

    def click(self, *args, **kwargs):
        self.events.append(("click", args, kwargs))

    @property
    def movement(self):
        return [event for event in self.events if event[0] == "key" and event[1] in "wasd"]


class TestActivityNavigation(unittest.TestCase):
    def test_existing_verified_prompt_stops_without_map_movement_or_food_input(self):
        for name in ("茶歇一刻", "美味烹调"):
            for count in ("0/1", "1/1"):
                with self.subTest(station=name, count=count):
                    flow = NavigationFrames([station(name, count)])
                    self.assertIs(flow.navigate_activity_station(name), True)
                    self.assertEqual(flow.events, [])
                    # Arrival is not a claim that the daily meal was completed.
                    flow.info_set.assert_called_with("活动层导航", "已到达" + name + "交互位置")

    def test_teleport_is_anchored_to_visible_lounge_row_and_unique_button(self):
        flow = NavigationFrames([world(), travel_map(), world(lounge=True), station()])
        self.assertIs(flow.navigate_activity_station("茶歇一刻"), True)
        self.assertEqual(flow.events[0][:2], ("key", "m"))
        click = flow.events[1]
        self.assertEqual(click[0], "click")
        self.assertAlmostEqual(click[1][0], (1834 + 18.5) / WIDTH)
        self.assertAlmostEqual(click[1][1], (120 + 18.5) / HEIGHT)
        self.assertEqual([event[1] for event in flow.movement], ["a"])
        self.assertLessEqual(flow.movement[0][2]["down_time"], 0.3)

    def test_already_open_map_does_not_toggle_m(self):
        flow = NavigationFrames([travel_map(), world(lounge=True), station("美味烹调")])
        self.assertIs(flow.navigate_activity_station("美味烹调"), True)
        self.assertNotIn("m", [event[1] for event in flow.events if event[0] == "key"])
        self.assertEqual([event[1] for event in flow.movement], ["s"])

    def test_observed_map_ocr_icon_and_triangle_do_not_require_missing_map_title(self):
        for heading in ("快捷前往", "🎯快捷前往", "😂快捷前往", "€快捷前往"):
            with self.subTest(heading=heading):
                observed = travel_map()
                observed["boxes"] = [label(heading, 0.7828, 0.048),
                                      label("休憩大厅▼", 0.7977, 0.1268),
                                      label("娱乐室", 0.7857, 0.3784),
                                      label("光影露台", 0.7914, 0.9217)]
                flow = NavigationFrames([observed, world(lounge=True), station()])
                self.assertIs(flow.navigate_activity_station("茶歇一刻"), True)
                self.assertEqual(flow.events[0][0], "click")
                self.assertEqual(len(flow.movement), 1)

    def test_fixed_heading_contains_match_accepts_ocr_decoration_on_verified_map(self):
        for heading in ("随机快捷前往", "X快捷前往", "😂😂快捷前往", "【快捷 前往】"):
            with self.subTest(heading=heading):
                observed = travel_map()
                observed["boxes"] = [label(heading, .79, .05), label("休憩大厅▼", .79, .13),
                                      label("娱乐室", .79, .38), label("光影露台", .79, .92)]
                flow = NavigationFrames([observed, world(lounge=True), station()])
                self.assertTrue(flow.navigate_activity_station("茶歇一刻"))
                self.assertEqual(flow.events[0][0], "click")

    def test_payment_heading_does_not_prove_an_expanded_map(self):
        for heading in ("购买快捷前往", "确认支付快捷前往"):
            with self.subTest(heading=heading):
                observed = travel_map()
                observed["boxes"] = [label(heading, .79, .05), label("休憩大厅▼", .79, .13),
                                      label("娱乐室", .79, .38), label("光影露台", .79, .92)]
                flow = NavigationFrames([observed])
                self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
                self.assertEqual(flow.events, [])

    def test_collapsed_map_uses_yellow_bottom_right_entry_at_multiple_resolutions(self):
        for width, height in ((1280, 720), (1920, 1080), (3838, 2133)):
            with self.subTest(size=(width, height)):
                observed = collapsed_travel_map(width=width, height=height)
                flow = NavigationFrames([observed])
                flow.width, flow.height = width, height
                flow.next_frame()
                self.assertTrue(flow._activity_nav_is_map(observed["boxes"]))
                self.assertIsNone(flow._activity_nav_lounge_row(observed["boxes"]))
                self.assertEqual(flow.events, [])

    def test_collapsed_map_opens_quick_travel_before_choosing_lounge(self):
        observed = collapsed_travel_map()
        flow = NavigationFrames([observed, travel_map(), world(lounge=True), station()])
        self.assertIs(flow.navigate_activity_station("茶歇一刻"), True)
        self.assertEqual(flow.events[0][0], "click")
        self.assertIs(flow.events[0][1][0], observed["boxes"][0])
        self.assertEqual(flow.events[1][0], "click")
        self.assertIsInstance(flow.events[1][1][0], float)
        self.assertNotIn("m", [event[1] for event in flow.events if event[0] == "key"])

    def test_collapsed_map_text_outside_bottom_right_does_not_authorize_input(self):
        for x, y in ((.45, .94), (.90, .50), (.79, .05), (.89, .84)):
            with self.subTest(text_position=(x, y)):
                observed = collapsed_travel_map()
                observed["boxes"] = [label("快捷前往", x, y)]
                flow = NavigationFrames([observed])
                self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
                self.assertEqual(flow.events, [])

    def test_collapsed_map_requires_yellow_at_the_entry_not_elsewhere(self):
        for position in ((.05, .12), (.80, .15), (.20, .92)):
            with self.subTest(button_position=position):
                observed = collapsed_travel_map()
                observed["image"][:] = 0
                x, y = position
                observed["image"][round(HEIGHT * y):round(HEIGHT * (y + .045)),
                                  round(WIDTH * x):round(WIDTH * (x + .165))] = (77, 223, 255)
                flow = NavigationFrames([observed])
                self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
                self.assertEqual(flow.events, [])

    def test_collapsed_map_missing_wrong_or_tiny_color_is_not_a_button(self):
        for color in ((0, 0, 0), (160, 160, 160), (240, 100, 30), "tiny-yellow"):
            with self.subTest(color=color):
                observed = collapsed_travel_map()
                observed["image"][:] = 0
                if color == "tiny-yellow":
                    observed["image"][1002:1008, 1730:1736] = (77, 223, 255)
                else:
                    observed["image"][995:1045, 1560:1880] = color
                flow = NavigationFrames([observed])
                self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
                self.assertEqual(flow.events, [])

    def test_collapsed_map_popup_over_background_button_blocks_all_input(self):
        for text in ("确认", "取消", "获得奖励", "点击空白处关闭", "是否前往"):
            with self.subTest(popup=text):
                observed = collapsed_travel_map(label(text, .5, .55))
                flow = NavigationFrames([observed])
                self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
                self.assertEqual(flow.events, [])

    def test_collapsed_map_duplicate_entry_is_never_clicked(self):
        for position in ((.89, .91), (.50, .50)):
            with self.subTest(duplicate_position=position):
                observed = collapsed_travel_map(label("快捷前往", *position))
                flow = NavigationFrames([observed])
                self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
                self.assertEqual(flow.events, [])

    def test_collapsed_map_text_without_a_valid_image_does_not_authorize_input(self):
        for image in (None, np.empty((0, 0, 3), dtype=np.uint8),
                      np.zeros((HEIGHT, WIDTH), dtype=np.uint8)):
            with self.subTest(shape=getattr(image, "shape", None)):
                observed = collapsed_travel_map()
                observed["image"] = image
                flow = NavigationFrames([observed])
                self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
                self.assertEqual(flow.events, [])

    def test_lone_quick_heading_and_lounge_do_not_prove_a_map(self):
        partial = {"boxes": [label("🎯快捷前往", 0.7828, 0.048),
                              label("休憩大厅▼", 0.7977, 0.1268)], "image": None}
        flow = NavigationFrames([partial])
        self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
        self.assertEqual(flow.events, [])

    def test_quick_travel_tab_can_be_opened_only_on_verified_map(self):
        collapsed = travel_map(label("快捷前往", 0.50, 0.90), row=False, quick=False, arrows=0)
        flow = NavigationFrames([collapsed, travel_map(), world(lounge=True), station()])
        self.assertIs(flow.navigate_activity_station("茶歇一刻"), True)
        self.assertIsInstance(flow.events[0][1][0], TextBox)
        self.assertEqual(flow.events[0][1][0].name, "快捷前往")

    def test_missing_or_ambiguous_yellow_button_never_teleports(self):
        for arrows in (0, 2):
            with self.subTest(arrows=arrows):
                flow = NavigationFrames([travel_map(arrows=arrows)])
                self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
                self.assertEqual(flow.events, [])
                flow.screenshot.assert_called_once()

    def test_wrong_or_duplicate_lounge_row_never_teleports(self):
        for frame in (travel_map(row=False),
                      travel_map(label("休憩大厅", 0.795, 0.4))):
            with self.subTest(labels=[box.name for box in frame["boxes"]]):
                flow = NavigationFrames([frame, frame])
                self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
                self.assertEqual(flow.movement, [])
                self.assertFalse(any(event[0] == "click" and isinstance(event[1][0], float)
                                     for event in flow.events))

    def test_popup_blocks_world_and_map_even_if_background_markers_remain(self):
        for frame in (world(label("确认", 0.5, 0.5)),
                      travel_map(label("点击空白处关闭", 0.5, 0.9))):
            with self.subTest(labels=[box.name for box in frame["boxes"]]):
                flow = NavigationFrames([frame])
                self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
                self.assertEqual(flow.events, [])

    def test_unknown_page_or_menu_never_moves(self):
        for frame in ({"boxes": [label("茶歇一刻0/1", 0.71, 0.464), label("F", 0.605, 0.465)],
                       "image": None}, world(label("制作", 0.8, 0.9))):
            with self.subTest(labels=[box.name for box in frame["boxes"]]):
                flow = NavigationFrames([frame])
                self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
                self.assertEqual(flow.events, [])

    def test_destination_requires_interaction_text_and_nearby_f(self):
        for frame in (world(),  # A coffee icon supplies no text evidence.
                      world(label("茶歇一刻0/1", 0.71, 0.464)),
                      world(label("茶歇一刻0/1", 0.71, 0.464), label("F", 0.2, 0.464)),
                      world(label("茶歇一刻0/1", 0.71, 0.464), label("F", 0.605, 0.7))):
            with self.subTest(labels=[box.name for box in frame["boxes"]]):
                flow = NavigationFrames([frame])
                self.assertFalse(flow._activity_nav_at_station(frame["boxes"], "茶歇一刻"))

    def test_wrong_post_teleport_location_prevents_all_walking(self):
        flow = NavigationFrames([travel_map(), world()])
        self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
        self.assertEqual(flow.movement, [])

    def test_known_loading_is_waited_without_extra_inputs(self):
        loading = {"boxes": [label("移动中", 0.5, 0.5)], "image": None}
        flow = NavigationFrames([travel_map(), loading, world(lounge=True), station()])
        self.assertIs(flow.navigate_activity_station("茶歇一刻"), True)
        flow.sleep.assert_called_once_with(0.25)
        self.assertEqual(len(flow.movement), 1)

    def test_unknown_screen_after_short_step_stops_before_next_step(self):
        flow = NavigationFrames([travel_map(), world(lounge=True),
                                 {"boxes": [], "image": None}])
        self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
        self.assertEqual(len(flow.movement), 1)

    def test_configured_route_exhaustion_is_not_success_and_never_searches_extra(self):
        flow = NavigationFrames([travel_map(), world(lounge=True), world()],
                                {"喝水": "0.4-0.5-0.6"})
        self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
        self.assertEqual([event[1] for event in flow.movement], ["a", "a", "w", "w", "d", "d"])
        for key, duration in (("a", 0.4), ("w", 0.5), ("d", 0.6)):
            self.assertAlmostEqual(sum(event[2]["down_time"] for event in flow.movement
                                       if event[1] == key), duration)
        self.assertTrue(all(event[2]["down_time"] <= 0.3 for event in flow.movement))
        self.assertNotIn("f", [event[1] for event in flow.events if event[0] == "key"])

    def test_maximum_supported_route_emits_at_most_sixteen_movement_steps(self):
        flow = NavigationFrames([travel_map(), world(lounge=True), world()], {"吃饭": "4.5"})
        self.assertIs(flow.navigate_activity_station("美味烹调"), False)
        self.assertEqual(len(flow.movement), 16)
        self.assertEqual(flow.movement[-1][1], "d")
        self.assertEqual(flow.movement[-1][2]["down_time"], 0.04)

    def test_invalid_or_over_budget_configuration_stops_before_input(self):
        cases = (("茶歇一刻", {"喝水": "1-2"}),
                 ("茶歇一刻", {"喝水": "5-1-1"}),
                 ("美味烹调", {"吃饭": "nan"}),
                 ("美味烹调", {"吃饭": "inf"}),
                 ("美味烹调", {"吃饭": -1}),
                 ("美味烹调", {"吃饭": True}))
        for target, config in cases:
            with self.subTest(target=target, config=config):
                flow = NavigationFrames([world()], config)
                self.assertIs(flow.navigate_activity_station(target), False)
                self.assertEqual(flow.events, [])

    def test_deadline_crossed_by_ocr_prevents_all_inputs(self):
        clock = SimpleNamespace(now=0)
        flow = NavigationFrames([world()])
        flow.after_ocr = lambda: setattr(clock, "now", 21)
        with patch("src.tasks.ActivityNavigationMixin.time.monotonic", side_effect=lambda: clock.now):
            self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
        self.assertEqual(flow.events, [])

    def test_deadline_is_rechecked_before_teleport(self):
        clock = SimpleNamespace(now=0)
        flow = NavigationFrames([travel_map()])

        def slow_button(_):
            clock.now = 21
            return (0.965, 0.13)

        flow._activity_nav_teleport_button = slow_button
        with patch("src.tasks.ActivityNavigationMixin.time.monotonic", side_effect=lambda: clock.now):
            self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
        self.assertEqual(flow.events, [])

    def test_cancellation_and_capture_errors_propagate_without_recovery_inputs(self):
        class Cancelled(Exception):
            pass

        for exception_type in (Cancelled, RuntimeError):
            with self.subTest(error=exception_type.__name__):
                flow = NavigationFrames([world()])
                error = exception_type("stop")
                flow.ocr = Mock(side_effect=error)
                with self.assertRaises(exception_type) as raised:
                    flow.navigate_activity_station("茶歇一刻")
                self.assertIs(raised.exception, error)
                self.assertEqual(flow.events, [])
                flow.screenshot.assert_not_called()

    def test_adb_and_unknown_station_do_not_send_pc_keys(self):
        flow = NavigationFrames([world()])
        flow.is_adb.return_value = True
        self.assertIs(flow.navigate_activity_station("茶歇一刻"), False)
        self.assertEqual(flow.events, [])
        with self.assertRaises(ValueError):
            flow.navigate_activity_station("未验证区域")


class TestActivityPromptRecovery(unittest.TestCase):
    """Recorded 14:50 tea row: full-frame OCR read its counter but missed F.

    The fixture is only client rectangle (2111,853)-(3262,1216) from the
    3838x2133 failure screenshot. It contains no UID/account area. Surrounding
    world state comes from explicit test HUD labels; F pixels use real OCR.
    """

    @classmethod
    def setUpClass(cls):
        from onnxocr.onnx_paddleocr import ONNXPaddleOcr
        cls.engine = ONNXPaddleOcr(use_angle_cls=False, use_openvino=True, use_npu=False)
        path = Path(__file__).parent / 'fixtures/activity_world/tea_prompt_20260927.png'
        crop = cv2.imread(str(path))
        cls.recorded = np.zeros((2133, 3838, 3), dtype=np.uint8)
        cls.recorded[853:1216, 2111:3262] = crop

    def recorded_task(self, *, width=3838, height=2133, prompt='茶歇一刻0/1'):
        frame = cv2.resize(self.recorded, (width, height), interpolation=cv2.INTER_AREA)
        executor = SimpleNamespace(
            scene=None, method=SimpleNamespace(width=width, height=height), frame=frame,
            device_manager=SimpleNamespace(supported_ratio=None), paused=False, debug=False,
            blocked_by_pause=lambda: False,
            ocr_po_translation=None, text_fix={}, config={'ocr': {'default': {'lib': 'onnxocr'}}},
            ocr_lib=lambda _: self.engine)
        task = ActivityAreaTask(executor, None)
        task.ocr = Mock(wraps=task.ocr)
        for name in ('next_frame', 'send_key', 'click', 'back', 'sleep'):
            setattr(task, name, Mock(side_effect=AssertionError('Prompt check must use its current frame')))
        sx, sy = width / 3838, height / 2133
        boxes = [Box(round(x * width), round(y * height), 10, 10, name=name)
                 for name, x, y in [('Esc', .028, .09), ('F1', .63, .09),
                                    ('F2', .70, .09), ('F3', .76, .09)]]
        # Exact full-frame OCR bounds from the saved failure.
        boxes.append(Box(round(2559 * sx), round(949 * sy), round(331 * sx), round(78 * sy),
                         name=prompt))
        return task, boxes

    def test_recorded_missing_f_uses_real_sdk_crop_ocr_without_new_frame(self):
        task, boxes = self.recorded_task()
        original = task.frame
        self.assertFalse(any(box.name == 'F' for box in boxes))
        self.assertTrue(task._activity_nav_at_station(boxes, '茶歇一刻'))
        task.ocr.assert_called_once()
        sample = task.ocr.call_args.kwargs['frame']
        self.assertLess(sample.shape[0], original.shape[0])
        self.assertLess(sample.shape[1], original.shape[1])
        self.assertIs(task.frame, original)
        task.next_frame.assert_not_called()
        task.send_key.assert_not_called()
        task.click.assert_not_called()

    def test_recorded_key_crop_scales_with_client_resolution(self):
        for width, height in ((1280, 720), (1920, 1080), (2560, 1440)):
            with self.subTest(size=(width, height)):
                task, boxes = self.recorded_task(width=width, height=height)
                self.assertTrue(task._activity_nav_at_station(boxes, '茶歇一刻'))
                task.ocr.assert_called_once()

    def test_full_frame_f_match_needs_no_fallback(self):
        task, boxes = self.recorded_task()
        boxes.append(Box(round(.602 * task.width), round(.455 * task.height), 25, 35, name='F'))
        self.assertTrue(task._activity_nav_at_station(boxes, '茶歇一刻'))
        task.ocr.assert_not_called()

    def test_used_tea_and_exact_meal_also_accept_nearby_recorded_f(self):
        for station_name, prompt in (('茶歇一刻', '茶歇一刻 1/1'), ('美味烹调', '美味烹调'),
                                      ('茶歇一刻', "【茶歇一刻 ０／１】'"), ('美味烹调', '【美味烹调】')):
            with self.subTest(prompt=prompt):
                task, boxes = self.recorded_task(prompt=prompt)
                self.assertTrue(task._activity_nav_at_station(boxes, station_name))
                task.ocr.assert_called_once()

    def test_no_exact_counter_or_wrong_station_cannot_request_local_ocr(self):
        for prompt in ('', '茶歇一刻', '茶歇一刻O/1', '茶歇一刻0/0', '茶歇一刻2/1',
                       '茶歇一刻0/1制作', '茶歇一刻0/1；美味烹调', '美味烹调'):
            with self.subTest(prompt=prompt):
                task, boxes = self.recorded_task(prompt=prompt)
                self.assertFalse(task._activity_nav_at_station(boxes, '茶歇一刻'))
                task.ocr.assert_not_called()

    def test_duplicate_prompts_do_not_request_fallback(self):
        task, boxes = self.recorded_task()
        boxes.append(Box(2559, 1049, 331, 78, name='茶歇一刻0/1'))
        self.assertFalse(task._activity_nav_at_station(boxes, '茶歇一刻'))
        task.ocr.assert_not_called()

    def test_notice_or_unknown_world_blocks_fallback(self):
        for title in ('游戏公告', '版本更新内容', '确认', None):
            with self.subTest(title=title):
                task, boxes = self.recorded_task()
                if title is None:
                    boxes = boxes[-1:]
                else:
                    boxes.append(Box(1000, 500, 300, 60, name=title))
                self.assertFalse(task._activity_nav_at_station(boxes, '茶歇一刻'))
                task.ocr.assert_not_called()

    def test_prompt_without_f_pixels_stays_unconfirmed(self):
        task, boxes = self.recorded_task()
        task.frame[round(.425 * task.height):round(.505 * task.height),
                   round(.575 * task.width):round(.635 * task.width)] = 0
        self.assertFalse(task._activity_nav_at_station(boxes, '茶歇一刻'))
        task.ocr.assert_called_once()

    def test_invalid_or_mismatched_frame_does_not_request_ocr(self):
        for frame in (None, np.zeros((1080, 1920, 3), np.uint8), np.zeros((2133, 3838), np.uint8)):
            with self.subTest(shape=getattr(frame, 'shape', None)):
                task, boxes = self.recorded_task()
                task.executor.frame = frame
                self.assertFalse(task._activity_nav_at_station(boxes, '茶歇一刻'))
                task.ocr.assert_not_called()

    def test_wrong_duplicate_or_outside_local_keys_are_rejected(self):
        for found in ([Box(10, 10, 25, 30, name='E')], [Box(10, 10, 25, 30, name='F1')],
                      [Box(-10, 10, 25, 30, name='F')],
                      [Box(10, 10, 25, 30, name='F'), Box(60, 10, 25, 30, name='F')]):
            with self.subTest(keys=[box.name for box in found]):
                task, boxes = self.recorded_task()
                task.ocr = Mock(return_value=found)
                self.assertFalse(task._activity_nav_at_station(boxes, '茶歇一刻'))

    def test_cancelled_local_ocr_propagates_without_input(self):
        task, boxes = self.recorded_task()
        cancelled = TaskDisabledException()
        task.ocr = Mock(side_effect=cancelled)
        with self.assertRaises(TaskDisabledException) as raised:
            task._activity_nav_at_station(boxes, '茶歇一刻')
        self.assertIs(raised.exception, cancelled)
        task.next_frame.assert_not_called()
        task.send_key.assert_not_called()


class TestStackedInteractionPrompt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from onnxocr.onnx_paddleocr import ONNXPaddleOcr

        cls.engine = ONNXPaddleOcr(use_angle_cls=False, use_openvino=True, use_npu=False)
        path = Path(__file__).parent / 'fixtures/activity_world/stacked_meal_prompt_20261217.png'
        crop = cv2.imread(str(path))
        cls.recorded = np.zeros((1053, 1918, 3), dtype=np.uint8)
        cls.recorded[421:632, 1055:1630] = crop

    def recorded_stacked_task(self, *, width=1918, height=1053):
        frame = cv2.resize(self.recorded, (width, height), interpolation=cv2.INTER_AREA)
        executor = SimpleNamespace(
            scene=None, method=SimpleNamespace(width=width, height=height), frame=frame,
            device_manager=SimpleNamespace(supported_ratio=None), paused=False, debug=False,
            blocked_by_pause=lambda: False,
            ocr_po_translation=None, text_fix={}, config={'ocr': {'default': {'lib': 'onnxocr'}}},
            ocr_lib=lambda _: self.engine)
        task = ActivityAreaTask(executor, None)
        task.ocr = Mock(wraps=task.ocr)
        for name in ('next_frame', 'send_key', 'click', 'back', 'sleep'):
            setattr(task, name, Mock(side_effect=AssertionError('Stacked check must use its current frame')))
        boxes = [Box(round(x * width), round(y * height), 10, 10, name=name)
                 for name, x, y in [('Esc', .028, .09), ('F1', .63, .09),
                                    ('F2', .70, .09), ('F3', .76, .09)]]
        # Exact relative boxes observed from 2026-12-17 PP-OCRv6 full-frame pass (no full-frame F).
        boxes.append(Box(round(.6679 * width), round(.4473 * height),
                         round(.0573 * width), round(.0332 * height), name='半夏衔雾'))
        boxes.append(Box(round(.6689 * width), round(.5176 * height),
                         round(.0553 * width), round(.0275 * height), name='美味烹调'))
        return task, boxes

    def test_recorded_20261217_stacked_meal_uses_real_local_f_on_sibling_row(self):
        for width, height in ((1280, 720), (1918, 1053), (2560, 1440)):
            with self.subTest(size=(width, height)):
                task, boxes = self.recorded_stacked_task(width=width, height=height)
                self.assertFalse(task._activity_nav_at_station(boxes, '美味烹调'))
                stacked = task._activity_nav_stacked_station(boxes, '美味烹调')
                self.assertIsNotNone(stacked)
                prompt, active = stacked
                self.assertEqual(prompt.name, '美味烹调')
                self.assertEqual(active.name, '半夏衔雾')

    def test_stacked_meal_below_or_tea_above_event_prompt_with_full_frame_f(self):
        flow = NavigationFrames([world()])
        meal_boxes = world(
            label('F', .605, .464),
            TextBox('半夏衔雾', .668 * WIDTH, .450 * HEIGHT, 110, 32),
            TextBox('美味烹调', .669 * WIDTH, .518 * HEIGHT, 110, 32),
        )['boxes']
        self.assertFalse(flow._activity_nav_at_station(meal_boxes, '美味烹调'))
        stacked = flow._activity_nav_stacked_station(meal_boxes, '美味烹调')
        self.assertIsNotNone(stacked)
        self.assertEqual((stacked[0].name, stacked[1].name), ('美味烹调', '半夏衔雾'))

        tea_boxes = world(
            TextBox('茶歇一刻0/1', .668 * WIDTH, .450 * HEIGHT, 140, 32),
            label('F', .605, .531),
            TextBox('女仆长之争?', .668 * WIDTH, .518 * HEIGHT, 140, 32),
        )['boxes']
        self.assertFalse(flow._activity_nav_at_station(tea_boxes, '茶歇一刻'))
        stacked_tea = flow._activity_nav_stacked_station(tea_boxes, '茶歇一刻')
        self.assertIsNotNone(stacked_tea)
        self.assertEqual((stacked_tea[0].name, stacked_tea[1].name), ('茶歇一刻0/1', '女仆长之争?'))

    def test_single_row_normal_prompt_returns_none_for_stacked(self):
        flow = NavigationFrames([station('美味烹调', '')])
        boxes = station('美味烹调', '')['boxes']
        self.assertTrue(flow._activity_nav_at_station(boxes, '美味烹调'))
        self.assertIsNone(flow._activity_nav_stacked_station(boxes, '美味烹调'))

    def test_stacked_prompt_rejects_missing_f_misaligned_column_and_popups(self):
        flow = NavigationFrames([world()])
        # Missing F everywhere
        no_f = world(
            TextBox('半夏衔雾', .668 * WIDTH, .450 * HEIGHT, 110, 32),
            TextBox('美味烹调', .669 * WIDTH, .518 * HEIGHT, 110, 32),
        )['boxes']
        self.assertIsNone(flow._activity_nav_stacked_station(no_f, '美味烹调'))
        # Misaligned left edge (> 0.04)
        misaligned = world(
            label('F', .460, .464),
            TextBox('半夏衔雾', .520 * WIDTH, .450 * HEIGHT, 110, 32),
            TextBox('美味烹调', .669 * WIDTH, .518 * HEIGHT, 110, 32),
        )['boxes']
        self.assertIsNone(flow._activity_nav_stacked_station(misaligned, '美味烹调'))
        # Popup blocker present
        blocked = world(
            label('确认', .5, .5),
            label('F', .605, .464),
            TextBox('半夏衔雾', .668 * WIDTH, .450 * HEIGHT, 110, 32),
            TextBox('美味烹调', .669 * WIDTH, .518 * HEIGHT, 110, 32),
        )['boxes']
        self.assertIsNone(flow._activity_nav_stacked_station(blocked, '美味烹调'))


if __name__ == "__main__":
    unittest.main()
