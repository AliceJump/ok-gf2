"""Tests for EventRewardTask (限时活动签到) scanner, glow guards, and routine integration."""

from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import cv2
import numpy as np
from ok import Box
from ok.task.exceptions import TaskDisabledException

from TestDailyModules import RoutineScenario, make_task
from src.tasks.ActivityCheckinScanMixin import (
    CHECKIN_SCAN_LABEL,
    CHECKIN_SCAN_MODULE,
    detect_horizontal_card_checkin_claim,
    detect_vertical_checkin_claim,
    inspect_sidebar_entries,
)
from src.tasks.daily.DailyRoutineTask import DailyRoutineTask
from src.tasks.daily.EventRewardTask import EventRewardTask


W, H = 1920, 1080


def box(label, cx, cy, bw=0.05, bh=0.03):
    w = max(12, round(bw * W))
    h = max(12, round(bh * H))
    return Box(round(cx * W - w / 2), round(cy * H - h / 2), w, h, name=label)


def home_nav():
    return [box('活动', .688, .936), box('委托', .740, .937)]


def reward_dialog():
    return [box('获得道具', .50, .12), box('点击空白处关闭', .50, .89)]


def panel_tabs():
    return [box('新手', .082, .225), box('活动', .167, .225)]


def make_card_strip_frame(*, width=1024, height=561, claimed_days=(1, 2), glow_day=3,
                          glow_bgr=(40, 165, 255), top_only=False, bottom_only=False):
    """Synthesize a horizontal 01..07 card strip frame with controllable claimed/glow states."""
    frame = np.full((height, width, 3), 24, dtype=np.uint8)
    card_xs = [0.388, 0.460, 0.532, 0.606, 0.678, 0.751, 0.823]
    num_top, num_bot = 0.460, 0.506
    for idx, cx in enumerate(card_xs, 1):
        x1, x2 = round((cx - 0.032) * width), round((cx + 0.032) * width)
        by1, by2 = round((num_bot + 0.015) * height), round((num_bot + 0.175) * height)
        if idx in claimed_days:
            frame[by1:by2, x1:x2] = (65, 65, 65)
        else:
            frame[by1:by2, x1:x2] = (210, 210, 210)
        if idx == glow_day:
            ty1, ty2 = round((num_top - 0.036) * height), round((num_top - 0.005) * height)
            ly1, ly2 = round((num_bot + 0.240) * height), round((num_bot + 0.290) * height)
            if not bottom_only:
                frame[ty1:ty2, x1:x2] = glow_bgr
            if not top_only:
                frame[ly1:ly2, x1:x2] = glow_bgr
    boxes = [
        Box(round((cx - 0.015) * width), round(num_top * height),
            round(0.030 * width), round((num_bot - num_top) * height), name=f'{idx:02d}')
        for idx, cx in enumerate(card_xs, 1)
    ]
    return frame, boxes


class TestRealCheckinFixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from onnxocr.onnx_paddleocr import ONNXPaddleOcr

        cls.engine = ONNXPaddleOcr(use_angle_cls=False, use_openvino=True, use_npu=False)
        root = Path(__file__).parent / 'fixtures' / 'event_rewards'
        cls.rongguang = cv2.imread(str(root / 'rongguang_cards_20261217.png'))
        cls.huixiang = cv2.imread(str(root / 'huixiang_list_20261217.png'))

    def ocr_frame(self, frame):
        h, w = frame.shape[:2]
        executor = SimpleNamespace(
            scene=None, method=SimpleNamespace(width=w, height=h), frame=frame,
            device_manager=SimpleNamespace(supported_ratio=None), paused=False, debug=False,
            blocked_by_pause=lambda: False, ocr_po_translation=None, text_fix={},
            config={'ocr': {'default': {'lib': 'onnxocr'}}}, ocr_lib=lambda _: self.engine,
        )
        task = EventRewardTask(executor, None)
        return task.ocr(frame=frame), w, h

    def test_real_huixiang_list_detects_sidebar_badges_selection_and_claim(self):
        boxes, w, h = self.ocr_frame(self.huixiang)
        entries = inspect_sidebar_entries(boxes, w, h, frame=self.huixiang)
        by_name = {entry['name']: entry for entry in entries}
        self.assertIn('回响计划', by_name)
        self.assertIn('荣光议程', by_name)
        self.assertTrue(by_name['回响计划']['selected'])
        self.assertTrue(by_name['回响计划']['has_badge'])
        self.assertTrue(by_name['荣光议程']['has_badge'])
        self.assertFalse(by_name['荣光议程']['selected'])

        kind, day, target = detect_vertical_checkin_claim(boxes, w, h, frame=self.huixiang)
        self.assertEqual((kind, day), ('claim', '03'))
        self.assertIsNotNone(target)
        self.assertEqual(detect_horizontal_card_checkin_claim(boxes, w, h, frame=self.huixiang)[0], 'none')

        # Desaturating the orange button simulates a disabled button -> must not click.
        desat = cv2.cvtColor(cv2.cvtColor(self.huixiang, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
        self.assertEqual(detect_vertical_checkin_claim(boxes, w, h, frame=desat)[0], 'none')

    def test_real_rongguang_cards_detects_glowing_day03_and_rejects_unglowing_locked_cards(self):
        boxes, w, h = self.ocr_frame(self.rongguang)
        entries = inspect_sidebar_entries(boxes, w, h, frame=self.rongguang)
        by_name = {entry['name']: entry for entry in entries}
        self.assertIn('霁色协约', by_name)  # Leading single-letter OCR icon noise stripped.
        self.assertTrue(by_name['荣光议程']['selected'])
        self.assertFalse(by_name['回响计划']['selected'])

        kind, day, target = detect_horizontal_card_checkin_claim(boxes, w, h, frame=self.rongguang)
        self.assertEqual((kind, day), ('claim', '03'))
        self.assertAlmostEqual((target.x + target.width / 2) / w, 0.532, delta=0.02)
        self.assertAlmostEqual((target.y + target.height / 2) / h, 0.61, delta=0.03)
        self.assertEqual(detect_vertical_checkin_claim(boxes, w, h, frame=self.rongguang)[0], 'none')

        # Removing glow from card 03 simulates already-claimed/locked state: must return done.
        no_glow = self.rongguang.copy()
        x1, x2 = round(0.495 * w), round(0.570 * w)
        no_glow[round(0.42 * h):round(0.52 * h), x1:x2] = (35, 35, 35)
        no_glow[round(0.73 * h):round(0.82 * h), x1:x2] = (35, 35, 35)
        self.assertEqual(detect_horizontal_card_checkin_claim(boxes, w, h, frame=no_glow)[0], 'done')


class TestCheckinDetectorsAndGuards(unittest.TestCase):
    def test_horizontal_cards_support_alternate_glow_color_and_block_out_of_order_glare(self):
        # Alternate cyan glow on day 03 (reskinned event) is still detected.
        cyan_frame, boxes = make_card_strip_frame(claimed_days=(1, 2), glow_day=3, glow_bgr=(255, 220, 40))
        kind, day, _ = detect_horizontal_card_checkin_claim(boxes, 1024, 561, frame=cyan_frame)
        self.assertEqual((kind, day), ('claim', '03'))

        # Background orange glare on day 05 while day 03 is unclaimed without glow must NOT click day 05.
        glare_frame, boxes = make_card_strip_frame(claimed_days=(1, 2), glow_day=5)
        self.assertEqual(detect_horizontal_card_checkin_claim(boxes, 1024, 561, frame=glare_frame)[0], 'done')

        # Mild single-band bottom glare on the earliest unclaimed card (no top glow) must NOT misfire.
        bottom_glare, boxes = make_card_strip_frame(
            claimed_days=(1, 2, 3, 4), glow_day=5, bottom_only=True,
        )
        # Keep bottom strip partial (~22% warm pixels) like a stray bottom frame border, top is dark.
        fh, fw = bottom_glare.shape[:2]
        x1, x2 = round((0.678 - 0.032) * fw), round((0.678 + 0.032) * fw)
        ly1, ly2 = round((0.506 + 0.240) * fh), round((0.506 + 0.278) * fh)
        bottom_glare[ly1:ly2, x1:x2] = (24, 24, 24)
        self.assertEqual(detect_horizontal_card_checkin_claim(boxes, fw, fh, frame=bottom_glare)[0], 'done')

        # Last day 07 glowing after 01..06 all claimed is detected.
        last_frame, boxes = make_card_strip_frame(claimed_days=(1, 2, 3, 4, 5, 6), glow_day=7)
        self.assertEqual(detect_horizontal_card_checkin_claim(boxes, 1024, 561, frame=last_frame)[:2], ('claim', '07'))

        # All 7 days claimed returns done.
        all_done, boxes = make_card_strip_frame(claimed_days=(1, 2, 3, 4, 5, 6, 7), glow_day=None)
        self.assertEqual(detect_horizontal_card_checkin_claim(boxes, 1024, 561, frame=all_done)[0], 'done')

    def test_sidebar_filters_forbidden_payment_or_gacha_events(self):
        boxes = [
            *panel_tabs(),
            box('累充好礼', .10, .31),
            box('限定招募', .10, .39),
            box('星辉巡录', .10, .47),
            box('未知换皮签到', .10, .55),
        ]
        entries = inspect_sidebar_entries(boxes, W, H, frame=None)
        by_name = {entry['name']: entry for entry in entries}
        self.assertFalse(by_name['累充好礼']['candidate'])
        self.assertFalse(by_name['限定招募']['candidate'])
        self.assertFalse(by_name['星辉巡录']['candidate'])
        self.assertTrue(by_name['未知换皮签到']['candidate'])


class TestGenericActivityCheckinFlow(unittest.TestCase):
    def _make_scanner(self, frames):
        task = make_task(EventRewardTask)
        task.is_adb = Mock(return_value=False)
        task.log_warning = Mock()
        task.back = Mock()
        task.scroll_relative = Mock()
        task.checkin_claim_wait_seconds = 0.05
        state = {'idx': 0, 'clicks': [], 'scrolls': 0}

        def advance_frame():
            idx = min(state['idx'], len(frames) - 1)
            item = frames[idx]
            task.executor.frame = item[0]
            if item[0] is not None:
                h, w = item[0].shape[:2]
                task.executor.method = SimpleNamespace(width=w, height=h)
            else:
                task.executor.method = SimpleNamespace(width=W, height=H)
            return item[0]

        def next_frame():
            frame = advance_frame()
            if state['idx'] < len(frames) - 1:
                state['idx'] += 1
            return frame

        def read_ocr():
            idx = max(0, min(state['idx'] - 1, len(frames) - 1))
            return frames[idx][1]

        task.next_frame = Mock(side_effect=next_frame)
        task.ocr = Mock(side_effect=read_ocr)
        task.click = Mock(side_effect=lambda target, **kw: state['clicks'].append(getattr(target, 'name', target)))
        task.scroll_relative = Mock(side_effect=lambda *args, **kw: state.__setitem__('scrolls', state['scrolls'] + 1))
        return task, state

    def test_scans_arbitrary_reskinned_list_and_cards_skips_non_checkin_and_scrolls_to_bottom(self):
        sidebar_p1 = [
            *panel_tabs(),
            box('星辉补给站', .10, .32),  # unknown reskinned vertical list
            box('巧思茶歇', .10, .40),    # non-checkin activity -> 0 content clicks
            box('累充礼包', .10, .48),    # forbidden -> never clicked
        ]
        list_page_2claims = [
            *sidebar_p1,
            box('星辉补给站', .42, .68),
            box('02', .60, .28), box('领取', .82, .28),
            box('03', .60, .38), box('领取', .82, .38),
            box('04', .60, .48), box('未达成', .82, .48),
        ]
        list_page_1claim = [
            *sidebar_p1,
            box('星辉补给站', .42, .68),
            box('02', .60, .28), box('已领取', .82, .28),
            box('03', .60, .38), box('领取', .82, .38),
            box('04', .60, .48), box('未达成', .82, .48),
        ]
        list_page_done = [
            *sidebar_p1,
            box('星辉补给站', .42, .68),
            box('02', .60, .28), box('已领取', .82, .28),
            box('03', .60, .38), box('已领取', .82, .38),
            box('04', .60, .48), box('未达成', .82, .48),
        ]
        non_checkin_page = [
            *sidebar_p1,
            box('巧思茶歇', .45, .30),
            box('制作茶饮', .75, .80),
        ]
        # Second scrolled screen reveals an unknown reskinned horizontal card event
        card_frame, card_nums = make_card_strip_frame(claimed_days=(1, 2), glow_day=3)
        card_done_frame, _ = make_card_strip_frame(claimed_days=(1, 2, 3), glow_day=None)
        fw, fh = 1024, 561
        sb2 = [
            Box(round(.082 * fw), round(.225 * fh), 30, 18, name='新手'),
            Box(round(.167 * fw), round(.225 * fh), 30, 18, name='活动'),
            Box(round(.070 * fw), round(.380 * fh), 80, 18, name='周年庆典七日礼'),
        ]
        # Mark 周年庆典七日礼 as candidate via orange badge + selected bar when active (row center y ~ 0.396)
        card_frame_list = card_frame.copy()
        card_frame_list[round(.376 * fh):round(.416 * fh), round(.185 * fw):round(.215 * fw)] = (20, 110, 250)
        card_frame_sel = card_frame_list.copy()
        card_frame_sel[round(.370 * fh):round(.422 * fh), round(.135 * fw):round(.185 * fw)] = (200, 200, 200)
        card_frame_sel[round(.370 * fh):round(.422 * fh), round(.032 * fw):round(.044 * fw)] = (20, 120, 250)
        card_done_sel = card_done_frame.copy()
        card_done_sel[round(.370 * fh):round(.422 * fh), round(.135 * fw):round(.185 * fw)] = (200, 200, 200)
        card_done_sel[round(.370 * fh):round(.422 * fh), round(.032 * fw):round(.044 * fw)] = (20, 120, 250)

        frames = [
            (None, home_nav()),
            (None, sidebar_p1),          # open panel -> pick 星辉补给站
            (None, list_page_2claims),   # claim day 02
            (None, reward_dialog()),     # reward shown -> close
            (None, list_page_1claim),    # reward closed
            (None, list_page_1claim),    # claim day 03
            (None, reward_dialog()),     # reward shown -> close
            (None, list_page_done),      # reward closed
            (None, list_page_done),      # vertical list done
            (None, sidebar_p1),          # next candidate: 巧思茶歇
            (None, non_checkin_page),    # non-checkin -> 0 clicks, skip
            (None, sidebar_p1),          # page 1 exhausted -> scroll down
            (card_frame_list, sb2),      # page 2 -> pick 周年庆典七日礼
            (card_frame_sel, sb2 + card_nums),  # click glowing card 03
            (None, reward_dialog()),     # reward shown -> close
            (card_done_sel, sb2 + card_nums),   # reward closed
            (card_done_sel, sb2 + card_nums),   # card strip done
            (card_done_sel, sb2),        # page 2 exhausted -> scroll down
            (card_done_sel, sb2),        # unchanged signature -> bottom reached!
        ]
        task, state = self._make_scanner(frames)
        result = task.collect_activity_checkins()
        self.assertTrue(result['scanned'])
        self.assertEqual(result['claimed'], ['星辉补给站', '周年庆典七日礼'])
        self.assertEqual(result['warnings'], [])
        self.assertEqual(state['scrolls'], 2)
        self.assertNotIn('累充礼包', state['clicks'])
        self.assertNotIn('制作茶饮', state['clicks'])
        self.assertEqual(state['clicks'].count('领取'), 2)
        self.assertIn('签到卡片03', state['clicks'])
        task.log_error.assert_not_called()
        task.log_warning.assert_not_called()

    def test_horizontal_card_stops_when_sidebar_badge_clears_after_claim(self):
        # Regression for 2026-12-19 荣光议程: after claiming day 04, sidebar orange badge
        # disappears; even if card 05 has residual glare, scanner must stop cleanly without
        # clicking card 05 and must keep 荣光议程 recorded in claimed.
        fw, fh = 1024, 561
        sb = [
            Box(round(.082 * fw), round(.225 * fh), 30, 18, name='新手'),
            Box(round(.167 * fw), round(.225 * fh), 30, 18, name='活动'),
            Box(round(.070 * fw), round(.380 * fh), 80, 18, name='荣光议程'),
        ]
        card04_frame, card_nums = make_card_strip_frame(claimed_days=(1, 2, 3), glow_day=4)
        # Simulate card 05 having residual glare after day 04 is claimed, while sidebar badge cleared!
        card05_glare, _ = make_card_strip_frame(claimed_days=(1, 2, 3, 4), glow_day=5)
        for frame, has_badge in ((card04_frame, True), (card05_glare, False)):
            frame[round(.370 * fh):round(.422 * fh), round(.135 * fw):round(.185 * fw)] = (200, 200, 200)
            frame[round(.370 * fh):round(.422 * fh), round(.032 * fw):round(.044 * fw)] = (20, 120, 250)
            if has_badge:
                frame[round(.376 * fh):round(.416 * fh), round(.185 * fw):round(.215 * fw)] = (20, 110, 250)

        frames = [
            (None, home_nav()),
            (card04_frame, sb),
            (card04_frame, sb + card_nums),  # claim card 04
            (None, reward_dialog()),         # close reward dialog
            (card05_glare, sb + card_nums),  # reward closed
            (card05_glare, sb + card_nums),  # sidebar badge gone -> stop cleanly, no click on 05!
            (card05_glare, sb),              # scroll down
            (card05_glare, sb),              # bottom reached
        ]
        task, state = self._make_scanner(frames)
        result = task.collect_activity_checkins()
        self.assertTrue(result['scanned'])
        self.assertEqual(result['claimed'], ['荣光议程'])
        self.assertEqual(result['warnings'], [])
        self.assertIn('签到卡片04', state['clicks'])
        self.assertNotIn('签到卡片05', state['clicks'])
        task.log_warning.assert_not_called()

    def test_partial_claim_is_preserved_even_if_followup_card_warns(self):
        # Regression for bug where warning on card 05 returned early and dropped card 04 from claimed.
        fw, fh = 1024, 561
        sb = [
            Box(round(.082 * fw), round(.225 * fh), 30, 18, name='新手'),
            Box(round(.167 * fw), round(.225 * fh), 30, 18, name='活动'),
            Box(round(.070 * fw), round(.380 * fh), 80, 18, name='荣光议程'),
        ]
        card04_frame, card_nums = make_card_strip_frame(claimed_days=(1, 2, 3), glow_day=4)
        card05_frame, _ = make_card_strip_frame(claimed_days=(1, 2, 3, 4), glow_day=5)
        for frame in (card04_frame, card05_frame):
            frame[round(.370 * fh):round(.422 * fh), round(.135 * fw):round(.185 * fw)] = (200, 200, 200)
            frame[round(.370 * fh):round(.422 * fh), round(.032 * fw):round(.044 * fw)] = (20, 120, 250)
            frame[round(.376 * fh):round(.416 * fh), round(.185 * fw):round(.215 * fw)] = (20, 110, 250)

        frames = [
            (None, home_nav()),
            (card04_frame, sb),
            (card04_frame, sb + card_nums),  # claim card 04
            (None, reward_dialog()),         # close reward dialog
            (card05_frame, sb + card_nums),  # reward closed
            (card05_frame, sb + card_nums),  # badge still on & card 05 glows -> click 05, timeout warns
            (card05_frame, sb + card_nums),
            (card05_frame, sb),              # back to sidebar -> scroll down
            (card05_frame, sb),              # bottom reached
        ]
        task, _ = self._make_scanner(frames)
        result = task.collect_activity_checkins()
        self.assertEqual(result['claimed'], ['荣光议程'])
        self.assertEqual(len(result['warnings']), 1)
        self.assertIn('05', result['warnings'][0])
        self.assertIn('已领取：荣光议程', result['detail'])
        self.assertIn('警告：', result['detail'])

    def test_claim_timeout_or_modal_records_warning_and_skips_without_failing(self):
        sidebar = [
            *panel_tabs(),
            box('回响计划', .10, .38),
            box('战前补给', .10, .46),
        ]
        huixiang_page = [
            *sidebar,
            box('回响计划', .42, .68),
            box('03', .60, .28), box('领取', .82, .28),
            box('04', .60, .38), box('未达成', .82, .38),
        ]
        modal_frame = [*huixiang_page, box('确认购买', .55, .60)]
        supply_page = [
            *sidebar,
            box('战前补给', .42, .68),
            box('01', .60, .28), box('领取', .82, .28),
            box('02', .60, .38), box('未达成', .82, .38),
        ]
        supply_done = [
            *sidebar,
            box('战前补给', .42, .68),
            box('01', .60, .28), box('已领取', .82, .28),
            box('02', .60, .38), box('未达成', .82, .38),
        ]
        frames = [
            (None, home_nav()),
            (None, sidebar),
            (None, huixiang_page),
            (None, modal_frame),   # blocked -> warn + back + skip 回响计划
            (None, sidebar),       # continue to 战前补给
            (None, supply_page),   # claim 战前补给
            (None, reward_dialog()),
            (None, supply_done),
            (None, supply_done),
            (None, sidebar),       # scroll down
            (None, sidebar),       # bottom
        ]
        task, state = self._make_scanner(frames)
        result = task.collect_activity_checkins()
        self.assertEqual(result['claimed'], ['战前补给'])
        self.assertEqual(len(result['warnings']), 1)
        self.assertIn('回响计划', result['warnings'][0])
        self.assertNotIn('确认购买', state['clicks'])
        task.log_warning.assert_called()
        task.log_error.assert_not_called()

    def test_standalone_gui_run_succeeds_for_claimed_empty_warning_and_exception(self):
        # Claimed -> True + notify summary
        task_ok = make_task(EventRewardTask)
        task_ok.log_warning = Mock()
        task_ok.collect_activity_checkins = Mock(side_effect=lambda: (
            task_ok.info_set(CHECKIN_SCAN_LABEL, '已领取：回响计划'),
            {'scanned': True, 'claimed': ['回响计划'], 'warnings': [], 'returned_home': True,
             'detail': '已领取：回响计划'},
        )[1])
        task_ok.run()
        self.assertIn('已领取：回响计划', task_ok.log_info.call_args.args[0])

        # Empty day -> 'skipped', standalone run() finishes cleanly without raising
        task_empty = make_task(EventRewardTask)
        task_empty.log_warning = Mock()
        task_empty.collect_activity_checkins = Mock(side_effect=lambda: (
            task_empty.info_set(CHECKIN_SCAN_LABEL, '已扫描活动页，无可领签到项'),
            {'scanned': True, 'claimed': [], 'warnings': [], 'returned_home': True,
             'detail': '已扫描活动页，无可领签到项'},
        )[1])
        task_empty.run()
        self.assertIn('无可领签到项', task_empty.log_info.call_args.args[0])

        # Transient exception -> warning + 'skipped', standalone run() does not crash GUI
        task_err = make_task(EventRewardTask)
        task_err.log_warning = Mock()
        task_err.collect_activity_checkins = Mock(side_effect=RuntimeError('transient ocr glitch'))
        task_err.run()
        task_err.log_warning.assert_called_once()
        self.assertIn('警告：', task_err.info[CHECKIN_SCAN_LABEL])

        # Cancellation always propagates
        task_cancel = make_task(EventRewardTask)
        task_cancel.collect_activity_checkins = Mock(side_effect=TaskDisabledException())
        with self.assertRaises(TaskDisabledException):
            task_cancel.run()

    def test_routine_runs_checkins_first_honors_switch_and_never_blocks_on_warnings(self):
        all_ids = tuple(m[0] for m in DailyRoutineTask.modules)
        selected = dict.fromkeys(all_ids, False) | {
            CHECKIN_SCAN_MODULE: True, 'activity_area': True, 'pass_rewards': True,
        }
        scenario = RoutineScenario(modules=DailyRoutineTask.modules, selected=selected)
        task = scenario.task
        task.config['自动切换账号'] = True
        task.log_warning = Mock()
        def switch_once():
            scenario.events.append(('switch', 1))
            task._saved_account_list_exhausted = True
            return True

        task.switch_to_next_saved_account = Mock(side_effect=switch_once)
        child = scenario.children[CHECKIN_SCAN_MODULE]
        scan_results = iter([
            {'scanned': True, 'claimed': [], 'warnings': ['荣光议程：点击卡片 03 后未确认奖励弹窗，已跳过'],
             'returned_home': True, 'detail': '警告：荣光议程：点击卡片 03 后未确认奖励弹窗，已跳过'},
            {'scanned': True, 'claimed': ['回响计划', '荣光议程'], 'warnings': [],
             'returned_home': True, 'detail': '已领取：回响计划、荣光议程'},
        ])

        def fake_checkin_module():
            scenario.events.append(('module', CHECKIN_SCAN_MODULE))
            res = next(scan_results)
            child._last_checkin_result = res
            child.info_set(CHECKIN_SCAN_LABEL, res['detail'])
            return True if res['claimed'] else 'skipped'

        child.execute_module.side_effect = fake_checkin_module

        task.run()
        actions = [e for e in scenario.events if e[0] != 'sleep']
        self.assertEqual(actions, [
            ('module', CHECKIN_SCAN_MODULE), ('module', 'activity_area'), ('module', 'pass_rewards'),
            ('switch', 1),
            ('module', CHECKIN_SCAN_MODULE), ('module', 'activity_area'), ('module', 'pass_rewards'),
        ])
        self.assertEqual(task.account_results[0]['module_results'][CHECKIN_SCAN_MODULE], 'skipped')
        self.assertEqual(task.account_results[1]['module_results'][CHECKIN_SCAN_MODULE], 'completed')
        self.assertEqual(task.module_results[CHECKIN_SCAN_MODULE], 'completed')
        self.assertIn('荣光议程', task.info['账号1'])
        self.assertIn('回响计划、荣光议程', task.info['账号2'])

        # Disabling 限时活动签到 in DailyRoutineTask genuinely skips scanning.
        selected_off = dict.fromkeys(all_ids, False) | {'activity_area': True}
        scenario_off = RoutineScenario(modules=DailyRoutineTask.modules, selected=selected_off)
        scenario_off.task.run()
        scenario_off.children[CHECKIN_SCAN_MODULE].execute_module.assert_not_called()
        self.assertEqual(scenario_off.task.module_results[CHECKIN_SCAN_MODULE], 'skipped')

    def test_unexpected_exception_in_checkins_becomes_warning_while_cancellation_propagates(self):
        all_ids = tuple(m[0] for m in DailyRoutineTask.modules)
        selected = dict.fromkeys(all_ids, False) | {CHECKIN_SCAN_MODULE: True, 'pass_rewards': True}
        scenario = RoutineScenario(modules=DailyRoutineTask.modules, selected=selected)
        task = scenario.task
        task.log_warning = Mock()
        scenario.children[CHECKIN_SCAN_MODULE].execute_module.side_effect = RuntimeError('transient ocr glitch')
        self.assertIs(task.execute_module(), True)
        self.assertEqual(task.module_results[CHECKIN_SCAN_MODULE], 'skipped')
        self.assertEqual(task.module_results['pass_rewards'], 'completed')
        task.log_warning.assert_called_once()

        scenario2 = RoutineScenario(modules=DailyRoutineTask.modules, selected=selected)
        scenario2.children[CHECKIN_SCAN_MODULE].execute_module.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            scenario2.task.execute_module()

    def test_startup_login_session_gives_full_home_timeout_while_logged_in_keeps_short_timeout(self):
        sidebar = [*panel_tabs(), box('巧思茶歇', .10, .32), box('制作茶饮', .75, .80)]
        for pending, expected_timeout in ((True, 120), (False, 20)):
            with self.subTest(pending=pending):
                task, _ = self._make_scanner([(None, home_nav()), (None, sidebar), (None, sidebar), (None, sidebar)])
                task._home_login_session = {'pending': pending}
                recorded_timeouts = []

                def check_main(**kwargs):
                    recorded_timeouts.append(kwargs.get('time_out'))
                    return True

                task.ensure_main = Mock(side_effect=check_main)
                result = task.collect_activity_checkins()
                self.assertTrue(result['scanned'])
                self.assertEqual(recorded_timeouts[0], expected_timeout)


if __name__ == '__main__':
    unittest.main()
