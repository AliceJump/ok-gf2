"""Open-event discovery from recorded menu OCR, without game interaction."""

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from ok import Box
from ok.task.exceptions import TaskDisabledException

from src.tasks.ActivitySupplyMixin import OPEN_EVENT_CARD, _MenuEvent
from src.tasks.daily.EventSupplyTask import EventSupplyTask
from src.tasks.daily.defaults import EVENT_SUPPLY_DEFAULTS
from TestActivitySupply import label, modal, reward, stages
from TestActivitySupplySynapse import SynapseFlow, WIDTH, HEIGHT, full_sequence


FIXTURE = Path(__file__).parent / 'images/activity_supply_menu_ocr.json'
LIVE_OCEAN_FIXTURE = FIXTURE.with_name('activity_supply_live_ocean_ocr.json')
LIVE_OCEAN_NAME = '直播重连世界海'


def menu_art(width, height):
    frame = np.zeros((height, width, 3), np.uint8)
    frame[round(.64 * height):round(.72 * height)] = 70
    frame[round(.72 * height):round(.80 * height)] = 170
    return frame


def recorded(name, fixture=FIXTURE):
    data = json.loads(fixture.read_text(encoding='utf-8'))
    return SimpleNamespace(
        name='menu_' + name, crops={},
        boxes=[Box(box['x'], box['y'], box['width'], box['height'], name=box['name'])
               for box in data[name]],
        frame=menu_art(WIDTH, HEIGHT) if name == 'menu' else np.zeros((HEIGHT, WIDTH, 3), np.uint8),
    )


def by_name(frame, name):
    return next(box for box in frame.boxes if box.name == name)


class DiscoveryFlow(SynapseFlow):
    _supply_open_event = EventSupplyTask._supply_open_event

    def __init__(self, frames):
        super().__init__(frames)
        # Either name can survive in a pre-existing local config file. The
        # new module must not consult them, even before the SDK prunes keys.
        self.config = {'活动名称': '金翅雀与橄榄枝', '当前物资关卡名称': '另一项旧活动'}
        self._supply_event_name = Mock(side_effect=AssertionError('No configured name read'))

    def discover(self):
        self.next_frame()
        return self._supply_open_event(float('inf'))


class TestActivitySupplyDiscovery(unittest.TestCase):
    def test_new_module_exposes_optional_keyword_without_reviving_legacy_name(self):
        executor = SimpleNamespace(scene=None, method=SimpleNamespace(width=WIDTH, height=HEIGHT), frame=None,
                                   device_manager=SimpleNamespace(supported_ratio=None))
        task = EventSupplyTask(executor, None)
        self.assertEqual(EVENT_SUPPLY_DEFAULTS, {'活动名称关键词': '', '未通关关卡自动挑战': False})
        self.assertEqual(task.default_config['活动名称关键词'], '')
        self.assertIn('活动名称关键词', task.config_description)
        self.assertNotIn('活动名称', task.default_config)
        self.assertNotIn('活动名称', task.config_description)

    def test_recorded_menu_ignores_expired_shop_countdown_and_permanent_cards(self):
        flow = DiscoveryFlow([recorded('home'), recorded('menu')])
        self.assertEqual(flow.discover().left, by_name(recorded('menu'), '开启中').x / WIDTH)
        self.assertEqual(flow.events, [(0, '限时开启'), (2, OPEN_EVENT_CARD)])
        flow._supply_event_name.assert_not_called()
        flow.info_set.assert_any_call('发现开放活动', '1张开启中卡片')

    def test_menu_discovery_then_chapter_flow_without_event_name(self):
        pages = full_sequence()[1:]
        pages[0].boxes = [box for box in pages[0].boxes if box.name not in ('静默突触', '突触网络')]
        flow = DiscoveryFlow([recorded('home'), recorded('menu'), recorded('menu'), *pages])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks, ['限时开启', OPEN_EVENT_CARD, '静默突触·初篇', '物资', 'AF-1-5',
                                       '自律', (.65, .517), '确认', '点击空白处关闭'])
        self.assertEqual(flow.clicks.count('确认'), 1)
        flow.info_set.assert_any_call('活动自律次数', 3)
        flow._supply_event_name.assert_not_called()

    def test_banner_uniqueness_does_not_restrict_menu_discovery(self):
        home = recorded('home')
        home.boxes += [Box(70, 150, 160, 25, name='金翅雀与橄榄枝'),
                       Box(70, 240, 160, 25, name='静默突触')]
        flow = DiscoveryFlow([home, recorded('menu')])
        self.assertIsInstance(flow.discover(), _MenuEvent)
        self.assertEqual(flow.clicks, ['限时开启', OPEN_EVENT_CARD])

    def test_home_must_be_confirmed_before_opening_menu(self):
        flow = DiscoveryFlow([recorded('home'), recorded('menu')])
        flow.is_main.return_value = False
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, [])

    def test_missing_or_duplicate_home_entry_never_clicks(self):
        for duplicate in (False, True):
            with self.subTest(duplicate=duplicate):
                home = recorded('home')
                home.boxes = home.boxes * 2 if duplicate else []
                flow = DiscoveryFlow([home, recorded('menu')])
                self.assertIs(flow.discover(), False)
                self.assertEqual(flow.clicks, [])

    def test_menu_heading_and_subtitle_are_required(self):
        for name in ('限时开启', '定期参与活动可获得丰厚报酬'):
            with self.subTest(name=name):
                menu = recorded('menu')
                menu.boxes = [box for box in menu.boxes if box.name != name]
                flow = DiscoveryFlow([recorded('home'), menu])
                self.assertIs(flow.discover(), False)
                self.assertEqual(flow.clicks, ['限时开启'])

    def test_expired_card_countdown_cannot_authorize_entry(self):
        menu = recorded('menu')
        by_name(menu, '开启中').name = '已结束'
        flow = DiscoveryFlow([recorded('home'), menu])
        self.assertIs(flow.discover(), False)
        self.assertEqual(flow.clicks, ['限时开启'])
        flow.log_error.assert_called_once_with('活动自律：限时开启菜单未发现开启中的物资活动')

    def test_auto_mode_can_enter_when_no_card_name_was_read(self):
        menu = recorded('menu')
        menu.boxes = [box for box in menu.boxes if box.name not in ('静默突触', '金翅雀与橄榄枝')]
        flow = DiscoveryFlow([recorded('home'), menu])
        flow._supply_menu_cards = Mock(side_effect=AssertionError('Automatic discovery cannot use title matching'))
        self.assertEqual(flow.discover().left, by_name(menu, '开启中').x / WIDTH)
        self.assertEqual(flow.clicks, ['限时开启', OPEN_EVENT_CARD])

    def test_multiple_open_cards_follow_menu_order(self):
        menu = recorded('menu')
        first = by_name(menu, '已结束')
        first.name = '开启中'
        by_name(menu, '金翅雀与橄榄枝').name = '任意名字'
        flow = DiscoveryFlow([recorded('home'), menu])
        self.assertEqual(flow.discover().left, first.x / WIDTH)
        flow.info_set.assert_any_call('发现开放活动', '2张开启中卡片')

    def test_open_card_can_appear_after_two_frames_of_only_expired_cards(self):
        partial = recorded('menu', LIVE_OCEAN_FIXTURE)
        partial.boxes = [box for box in partial.boxes if box.name not in ('开启中', LIVE_OCEAN_NAME)]
        complete = recorded('menu', LIVE_OCEAN_FIXTURE)
        flow = DiscoveryFlow([recorded('home'), partial, partial, complete, complete])
        self.assertEqual(flow.discover().left, by_name(complete, '开启中').x / WIDTH)
        self.assertEqual(flow.events, [(0, '限时开启'), (4, OPEN_EVENT_CARD)])

    def test_live_ocean_menu_and_overview_enter_the_open_supply_mode(self):
        menu = recorded('menu', LIVE_OCEAN_FIXTURE)
        overview = recorded('overview', LIVE_OCEAN_FIXTURE)
        overview.boxes.remove(by_name(overview, LIVE_OCEAN_NAME))
        boxes, frame = stages(balance='0')
        zero = SimpleNamespace(name='synthetic_zero', boxes=boxes, frame=frame, crops={})
        flow = DiscoveryFlow([recorded('home'), menu, menu, overview, zero, zero])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks, ['限时开启', OPEN_EVENT_CARD, '物资模式'])
        target = flow.click.call_args_list[1].args[0]
        self.assertTrue(320 < target.x < 540 and 610 < target.y < 870)
        flow.info_set.assert_any_call('活动自律', '当前活动票为0，无需自律')

    def test_real_live_ocean_sidebar_advances_without_stage_title_or_pointer(self):
        menu = recorded('menu', LIVE_OCEAN_FIXTURE)
        overview = recorded('overview', LIVE_OCEAN_FIXTURE)
        detail = recorded('detail', LIVE_OCEAN_FIXTURE)
        detail.boxes = [box for box in detail.boxes
                        if box.name not in ('打榜任务V', 'KF-1-5')]
        simulated = [(stages(prefix='KF'), 'list'), ((detail.boxes, detail.frame), 'recorded_detail'),
                     (modal(), 'modal'), (modal('3', '3'), 'max'), (modal('3', '3'), 'max'),
                     (reward(), 'reward'), (stages(prefix='KF', balance='0'), 'zero')]
        pages = [SimpleNamespace(name=name, boxes=boxes, frame=frame, crops={})
                 for ((boxes, frame), name) in simulated]
        flow = DiscoveryFlow([recorded('home'), menu, menu, overview, *pages])
        flow._supply_selected = Mock(side_effect=AssertionError('Sweep cannot require a selection icon'))
        self.assertIs(flow.run(), True)
        self.assertEqual(flow.clicks, ['限时开启', OPEN_EVENT_CARD, '物资模式', 'KF-1-5',
                                       '自律', (.65, .517), '确认', '点击空白处关闭'])

    def test_generic_entry_rejects_locked_supply(self):
        menu = recorded('menu', LIVE_OCEAN_FIXTURE)
        overview = recorded('overview', LIVE_OCEAN_FIXTURE)
        overview.boxes.append(label('未开启', .68, .916))
        flow = DiscoveryFlow([recorded('home'), menu, menu, overview])
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, ['限时开启', OPEN_EVENT_CARD])
        flow.log_error.assert_called_once_with('活动自律：当前活动未找到已开放的物资入口')

    def test_layouts_require_their_own_structure_and_reject_ambiguity(self):
        direct = recorded('overview', LIVE_OCEAN_FIXTURE).boxes
        chapter = full_sequence()[1].boxes
        flow = DiscoveryFlow([recorded('home')])
        self.assertEqual(flow._supply_overview_layout(direct), 'event')
        self.assertEqual(flow._supply_overview_layout(chapter), 'synapse_event')
        self.assertIsNone(flow._supply_overview_layout(direct + chapter))
        self.assertIsNone(flow._supply_overview_layout([label('物资模式', .68, .87)]))

    def test_generic_entry_does_not_accept_unowned_supply_list(self):
        menu = recorded('menu', LIVE_OCEAN_FIXTURE)
        boxes, frame = stages(balance='3')
        unknown_list = SimpleNamespace(name='unowned_list', boxes=boxes, frame=frame, crops={})
        flow = DiscoveryFlow([recorded('home'), menu, menu, unknown_list])
        flow.supply_max_frames = 1
        self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, ['限时开启', OPEN_EVENT_CARD])

    def test_keyword_selects_matching_event_among_multiple_open_cards(self):
        for keyword in ('静默突触', '静默', '  静 默\t突触  '):
            with self.subTest(keyword=keyword):
                menu = recorded('menu')
                by_name(menu, '已结束').name = '开启中'
                flow = DiscoveryFlow([recorded('home'), menu])
                flow.config['活动名称关键词'] = keyword
                self.assertEqual(flow.discover().left, 332 / WIDTH)
                self.assertEqual(flow.clicks, ['限时开启', OPEN_EVENT_CARD])

    def test_empty_keyword_retains_automatic_menu_order(self):
        menu = recorded('menu')
        by_name(menu, '已结束').name = '开启中'
        flow = DiscoveryFlow([recorded('home'), menu])
        flow.config['活动名称关键词'] = ' \t '
        self.assertEqual(flow.discover().left, 82 / WIDTH)

    def test_keyword_never_authorizes_closed_event_or_an_unmatched_fallback(self):
        for keyword in ('金翅雀', '不存在', '静默.*'):
            with self.subTest(keyword=keyword):
                flow = DiscoveryFlow([recorded('home'), recorded('menu')])
                flow.config['活动名称关键词'] = keyword
                self.assertIs(flow.discover(), False)
                self.assertEqual(flow.clicks, ['限时开启'])
                flow.log_error.assert_called_once_with('活动自律：未找到开启中且名称包含关键词的活动：' + keyword)

    def test_keyword_can_enter_a_matching_unknown_open_event(self):
        menu = recorded('menu')
        by_name(menu, '静默突触').name = '新的活动'
        flow = DiscoveryFlow([recorded('home'), menu])
        flow.config['活动名称关键词'] = '新的'
        self.assertEqual(flow.discover().left, 332 / WIDTH)
        self.assertEqual(flow.clicks, ['限时开启', OPEN_EVENT_CARD])

    def test_keyword_cannot_switch_original_event_during_recovery(self):
        menu = recorded('menu')
        by_name(menu, '已结束').name = '开启中'
        flow = DiscoveryFlow([recorded('home'), menu])
        flow._supply_resume_event = '金翅雀与橄榄枝'
        flow.config['活动名称关键词'] = '静默'
        self.assertIs(flow.discover(), False)
        self.assertEqual(flow.clicks, ['限时开启'])
        flow.log_error.assert_called_once_with('活动自律：恢复后未核实原活动卡片，不进入其他活动')

    def test_missing_or_conflicting_status_never_borrows_adjacent_card_state(self):
        for conflict in (False, True):
            with self.subTest(conflict=conflict):
                menu = recorded('menu')
                status = by_name(menu, '开启中')
                if conflict:
                    menu.boxes.append(Box(status.x, status.y, status.width, status.height, name='已结束'))
                else:
                    menu.boxes.remove(status)
                flow = DiscoveryFlow([recorded('home'), menu])
                self.assertIs(flow.discover(), False)
                self.assertEqual(flow.clicks, ['限时开启'])

    def test_card_title_in_different_column_is_not_an_open_match(self):
        menu = recorded('menu')
        by_name(menu, '静默突触').x += round(WIDTH * .14)
        flow = DiscoveryFlow([recorded('home'), menu])
        flow.config['活动名称关键词'] = '静默'
        self.assertIs(flow.discover(), False)
        self.assertEqual(flow.clicks, ['限时开启'])

    def test_menu_change_resets_two_frame_confirmation(self):
        closed = recorded('menu')
        by_name(closed, '开启中').name = '已结束'
        flow = DiscoveryFlow([recorded('home'), recorded('menu'), closed, recorded('menu')])
        self.assertEqual(flow.discover().left, 332 / WIDTH)
        self.assertEqual(flow.events, [(0, '限时开启'), (4, OPEN_EVENT_CARD)])

    def test_slow_menu_ocr_cannot_click_an_event_after_deadline(self):
        flow = DiscoveryFlow([recorded('home'), recorded('menu')])
        now = [0]

        def read(**kwargs):
            boxes = flow.read_ocr(**kwargs)
            if flow.index >= 2:
                now[0] = 151
            return boxes

        flow.ocr.side_effect = read
        with patch('src.tasks.ActivitySupplyMixin.time.monotonic', side_effect=lambda: now[0]):
            self.assertIs(flow.run(), False)
        self.assertEqual(flow.clicks, ['限时开启'])

    def test_cancellation_during_menu_observation_propagates_without_more_input(self):
        flow = DiscoveryFlow([recorded('home'), recorded('menu')])

        def advance():
            if flow.index >= 1:
                raise TaskDisabledException()
            return flow.advance()

        flow.next_frame.side_effect = advance
        with self.assertRaises(TaskDisabledException):
            flow.run()
        self.assertEqual(flow.clicks, ['限时开启'])
        flow.back.assert_not_called()

    def test_native_capture_resolution_preserves_card_pairing(self):
        flow = DiscoveryFlow([recorded('home')])
        menu = recorded('menu')
        native_width, native_height = 3838, 2133
        boxes = [Box(round(box.x * native_width / WIDTH), round(box.y * native_height / HEIGHT),
                     round(box.width * native_width / WIDTH), round(box.height * native_height / HEIGHT),
                     name=box.name) for box in menu.boxes]
        flow.width, flow.height = native_width, native_height
        cards = flow._supply_menu_cards(boxes)
        self.assertEqual([(status, name) for status, name, _ in cards],
                         [('已结束', '金翅雀与橄榄枝'), ('开启中', '静默突触')])


if __name__ == '__main__':
    unittest.main()
