"""Heat Death entry: real menu/overview OCR; later sweep frames are simulated."""

import json
from pathlib import Path
from types import SimpleNamespace
import unittest

import numpy as np
from ok import Box
from ok.task.exceptions import TaskDisabledException

from src.tasks.ActivitySupplyMixin import ActivitySupplyMixin, HEATDEATH_NAME, OPEN_EVENT_CARD, _supported_event_name
from src.tasks.PopupRecoveryMixin import PopupRecoveryMixin
from src.tasks.daily.EventSupplyTask import EventSupplyTask
from TestActivitySupply import label, stages, modal, reward
from TestActivitySupplyDiscovery import menu_art, recorded
from TestActivitySupplyRetry import TimedSupplyFlow
from TestActivitySupplySynapse import WIDTH, HEIGHT


DATA = json.loads((Path(__file__).parent / 'fixtures/activity_supply/heatdeath/captures.json')
                  .read_text(encoding='utf-8'))['captures']


def observed(name, *, native=False):
    record = DATA[name]
    width, height = (record['width'], record['height']) if native else (WIDTH, HEIGHT)
    boxes = [Box(item['x'] * width / record['width'], item['y'] * height / record['height'],
                 item['width'] * width / record['width'], item['height'] * height / record['height'],
                 name=item['name']) for item in record['full_boxes']]
    frame = menu_art(width, height) if name == 'menu' else np.zeros((height, width, 3), np.uint8)
    return SimpleNamespace(name=name, boxes=boxes, crops={}, frame=frame)


def synthetic_page(pair, name='synthetic_sweep'):
    boxes, frame = pair
    return SimpleNamespace(name=name, boxes=boxes, frame=frame, crops={})


def sweep_pages():
    # Entry evidence above is real. No screenshot of this event's actual stage
    # list/result is available; old stage graphics are a state-machine double.
    return [synthetic_page(stages()), synthetic_page(stages(selected=True)),
            synthetic_page(modal()), synthetic_page(modal('3', '-3', '3')),
            synthetic_page(modal('3', '-3', '3')), synthetic_page(reward()),
            synthetic_page(stages(balance='0')), synthetic_page(stages(balance='0'))]


def entry_pages():
    return [recorded('home'), observed('menu'), observed('menu')]


def overlay(*, backdrop=False, close=None, title='活动玩法介绍'):
    page = observed('event') if backdrop else SimpleNamespace(
        name='entry_overlay', boxes=[], crops={}, frame=np.zeros((HEIGHT, WIDTH, 3), np.uint8))
    page.name = 'entry_overlay'
    if title:
        page.boxes.append(label(title, .5, .25))
    if close:
        page.boxes.append(label(close, .7, .8))
    return page


class HeatDeathFlow(TimedSupplyFlow):
    _supply_open_event = EventSupplyTask._supply_open_event

    # This suite isolates entry navigation. Its legacy sweep frames are state
    # doubles, not Heat Death graphics; real stage recognition has its own suite.
    def _supply_cleared(self, frame, box):
        return True

    def _supply_selected(self, frame, box):
        return True


class EntryReader(ActivitySupplyMixin, PopupRecoveryMixin):
    def __init__(self, width, height):
        self.width, self.height = width, height
        self._supply_popup_attempts = 0


class TestHeatDeathRecognition(unittest.TestCase):
    def test_native_menu_pairs_open_and_expired_cards(self):
        page = observed('menu', native=True)
        task = EntryReader(DATA['menu']['width'], DATA['menu']['height'])
        self.assertEqual([(status, name) for status, name, _ in task._supply_menu_cards(page.boxes)],
                         [('开启中', HEATDEATH_NAME), ('已结束', '静默突触')])
        self.assertEqual(_supported_event_name('【热 寂 悖 论】'), HEATDEATH_NAME)

    def test_native_overview_identifies_direct_supplies_without_story_tab(self):
        page = observed('event', native=True)
        task = EntryReader(DATA['event']['width'], DATA['event']['height'])
        self.assertEqual(task._supply_known_page(page.boxes, HEATDEATH_NAME, None), 'event')
        target = task._supply_mode_entry(page.boxes)
        self.assertEqual(target.name, '物资模式')
        self.assertTrue(2440 < target.x < 2460)
        self.assertFalse(task._supply_entry_overlay(page.boxes))

    def test_wrong_title_or_missing_expiry_never_authorizes_overview(self):
        task = EntryReader(WIDTH, HEIGHT)
        for text in ('热寂悖论', '活动结束时间'):
            page = observed('event')
            page.boxes = [box for box in page.boxes if text not in box.name]
            self.assertIsNone(task._supply_known_page(page.boxes, HEATDEATH_NAME, None))

    def test_supported_new_banner_does_not_change_unknown_event_rejection(self):
        task = EntryReader(WIDTH, HEIGHT)
        self.assertEqual(task._supply_banner([label(HEATDEATH_NAME, .10, .16)])[0].name,
                         HEATDEATH_NAME)
        self.assertIsNone(_supported_event_name('未适配活动'))


class TestHeatDeathEntryFlow(unittest.TestCase):
    def test_no_popup_enters_direct_supplies_without_return_inputs(self):
        flow = HeatDeathFlow([*entry_pages(), observed('event'), *sweep_pages()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks[:3], ['限时开启', OPEN_EVENT_CARD, '物资模式'])
        self.assertEqual(flow.clicks.count('确认'), 1)
        self.assertNotIn((.995, .005), flow.clicks)
        flow.back.assert_not_called()

    def test_optional_help_overlay_closes_before_clicking_background_supply(self):
        flow = HeatDeathFlow([*entry_pages(), overlay(backdrop=True, close='我知道了'),
                              observed('event'), *sweep_pages()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks[:4], ['限时开启', OPEN_EVENT_CARD, '我知道了', '物资模式'])
        flow.back.assert_not_called()
        self.assertEqual(flow._supply_popup_attempts, 1)

    def test_optional_close_button_retries_on_new_frames(self):
        popup = overlay(backdrop=True, close='关闭')
        flow = HeatDeathFlow([*entry_pages(), popup, popup, popup, observed('event'), *sweep_pages()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks.count('关闭'), 3)
        self.assertEqual(flow.clicks.count('物资模式'), 1)

    def test_help_without_readable_close_uses_shared_blank_budget(self):
        flow = HeatDeathFlow([*entry_pages(), overlay(), observed('event'), *sweep_pages()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks.count((.995, .005)), flow.popup_blank_clicks)
        self.assertEqual(flow.clicks.count('确认'), 1)

    def test_confirmation_overlay_does_not_click_visible_background_supplies(self):
        popup = observed('event')
        popup.boxes.append(label('确定', .6, .7))
        flow = HeatDeathFlow([*entry_pages(), popup, observed('event'), *sweep_pages()])
        self.assertTrue(flow.run())
        self.assertEqual([i for i, name in flow.events if name == '物资模式'], [4])
        self.assertNotIn('确定', flow.clicks)

    def test_escape_to_menu_after_popup_reopens_the_same_event(self):
        popup = overlay()
        flow = HeatDeathFlow([*entry_pages(), *([popup] * 5), observed('menu'),
                              observed('menu'), observed('event'), *sweep_pages()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks.count(OPEN_EVENT_CARD), 2)
        self.assertEqual(flow.clicks.count('确认'), 1)
        flow.back.assert_called_once()

    def test_graphical_only_unknown_entry_waits_then_recovers_without_consuming(self):
        popup = overlay(title=None)
        flow = HeatDeathFlow([*entry_pages(), *([popup] * 8), observed('event'), *sweep_pages()])
        self.assertTrue(flow.run())
        self.assertIn((.995, .005), flow.clicks)
        flow.screenshot.assert_any_call('activity_supply_entry_blocked')
        self.assertEqual(flow.clicks.count('确认'), 1)

    def test_reentry_cannot_use_the_same_slot_with_different_art(self):
        popup = overlay()
        replacement = observed('menu')
        replacement.frame[:] = 255 - replacement.frame
        flow = HeatDeathFlow([*entry_pages(), *([popup] * 5), replacement, replacement])
        self.assertFalse(flow.run())
        self.assertEqual(flow.clicks.count(OPEN_EVENT_CARD), 1)
        self.assertNotIn('确认', flow.clicks)

    def test_short_loading_frame_does_not_trigger_unnecessary_close(self):
        flow = HeatDeathFlow([*entry_pages(), overlay(title=None), observed('event'), *sweep_pages()])
        self.assertTrue(flow.run())
        self.assertNotIn((.995, .005), flow.clicks)
        flow.back.assert_not_called()

    def test_graphical_overlay_with_readable_background_uses_blank_after_two_dropped_clicks(self):
        flow = HeatDeathFlow([*entry_pages(), *[observed('event') for _ in range(4)], *sweep_pages()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks.count('物资模式'), 3)
        self.assertEqual(flow.clicks.count((.995, .005)), flow.popup_blank_clicks)
        flow.back.assert_not_called()
        flow.screenshot.assert_any_call('activity_supply_entry_stalled')

    def test_readable_background_still_blocked_escalates_to_escape_and_reentry(self):
        flow = HeatDeathFlow([*entry_pages(), *[observed('event') for _ in range(8)],
                              observed('menu'), observed('menu'), observed('event'), *sweep_pages()])
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicks.count('物资模式'), 4)
        self.assertEqual(flow.clicks.count(OPEN_EVENT_CARD), 2)
        self.assertEqual(flow.clicks.count('确认'), 1)
        flow.back.assert_called_once()

    def test_stalled_readable_page_keeps_four_entry_clicks_and_shared_close_budget(self):
        flow = HeatDeathFlow([*entry_pages(), observed('event')])
        self.assertFalse(flow.run())
        self.assertEqual(flow.clicks.count('物资模式'), 4)
        self.assertEqual(flow._supply_popup_attempts, flow.popup_blank_rounds + 1)
        self.assertNotIn('确认', flow.clicks)

    def test_stuck_optional_popup_exhausts_budget_without_supply_or_sweep(self):
        flow = HeatDeathFlow([*entry_pages(), overlay(backdrop=True, close='关闭')])
        self.assertFalse(flow.run())
        self.assertEqual(flow.clicks.count('关闭'), flow.popup_recovery_limit)
        self.assertNotIn('物资模式', flow.clicks)
        self.assertNotIn('确认', flow.clicks)

    def test_expired_new_event_is_not_entered(self):
        frames = entry_pages()
        for page in frames[1:]:
            for box in page.boxes:
                if box.name == '开启中':
                    box.name = '已结束'
        flow = HeatDeathFlow(frames)
        self.assertFalse(flow.run())
        self.assertEqual(flow.clicks, ['限时开启'])

    def test_keyword_remains_optional_and_filters_when_configured(self):
        for keyword, success in (('', True), ('热寂', True), ('旧活动', False)):
            with self.subTest(keyword=keyword):
                flow = HeatDeathFlow([*entry_pages(), observed('event'), *sweep_pages()])
                flow.config['活动名称关键词'] = keyword
                self.assertEqual(flow.run(), success)
                self.assertEqual(OPEN_EVENT_CARD in flow.clicks, success)

    def test_cancel_before_closing_optional_popup_propagates(self):
        flow = HeatDeathFlow([*entry_pages(), overlay(close='关闭')])
        original = flow.sleep.side_effect
        def sleeping(seconds):
            if flow.current.name == 'entry_overlay' and seconds == .01:
                raise TaskDisabledException()
            original(seconds)
        flow.sleep.side_effect = sleeping
        with self.assertRaises(TaskDisabledException):
            flow.run()
        self.assertNotIn('关闭', flow.clicks)

    def test_popup_ocr_exceeding_deadline_does_not_send_a_close(self):
        flow = HeatDeathFlow([*entry_pages(), overlay(close='关闭')])
        original = flow.ocr.side_effect
        def reading(**kwargs):
            if flow.current.name == 'entry_overlay':
                flow.now += flow.supply_timeout
            return original(**kwargs)
        flow.ocr.side_effect = reading
        self.assertFalse(flow.run())
        self.assertNotIn('关闭', flow.clicks)


if __name__ == '__main__':
    unittest.main()
