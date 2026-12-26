"""Decorated supply navigation preserves event identity and spend evidence."""

import unittest
from unittest.mock import Mock

from ok import Box

from src.tasks.ActivitySupplyMixin import LEGACY_NAME, OPEN_EVENT_CARD, SYNAPSE_NAME
from TestActivitySupplyDiscovery import DiscoveryFlow, by_name, recorded
from TestActivitySupplySynapse import RecognitionHarness, SynapseFlow, capture, full_sequence


class TestFixedTextSupply(unittest.TestCase):
    def test_decorated_menu_title_and_open_badge_complete_the_supply_chain(self):
        home, menu = recorded('home'), recorded('menu')
        by_name(home, '限时开启').name = '＞限 时 开 启'
        by_name(menu, '限时开启').name = '【限时开启】'
        by_name(menu, '开启中').name = '：开 启 中！'
        by_name(menu, SYNAPSE_NAME).name = '【静 默 突 触】'
        frames = full_sequence()[1:]
        for frame in frames:
            for box in frame.boxes:
                if box.name in ('物资模式', '自律准备', '自律作战次数', '确认', '取消',
                                '自律', '挑战目标', '获得道具', '点击空白处关闭'):
                    box.name = '【' + box.name + '】'
        flow = DiscoveryFlow([home, menu, menu, *frames])
        self.assertIs(flow.run(), True)
        self.assertEqual(flow._supply_skin, 'synapse')
        self.assertIn(OPEN_EVENT_CARD, flow.clicks)
        self.assertEqual(flow.clicks.count('【确认】'), 1)
        self.assertEqual(flow.clicks.count((.65, .517)), 1)
        flow.info_set.assert_any_call('活动自律', '已使用现有活动票并确认余额0')

    def test_decorated_expired_card_cannot_authorize_entry(self):
        menu = recorded('menu')
        by_name(menu, '开启中').name = '【已结束】'
        by_name(menu, SYNAPSE_NAME).name = '【静默突触】'
        flow = DiscoveryFlow([recorded('home'), menu])
        self.assertIs(flow.discover(), False)
        self.assertEqual(flow.clicks, ['限时开启'])

    def test_decorations_do_not_change_resume_event_identity(self):
        menu = recorded('menu')
        by_name(menu, SYNAPSE_NAME).name = '【静默突触】'
        flow = DiscoveryFlow([recorded('home'), menu])
        flow._supply_resume_event = SYNAPSE_NAME
        self.assertEqual(flow.discover(), SYNAPSE_NAME)
        self.assertIn(OPEN_EVENT_CARD, flow.clicks)

    def test_complete_banner_name_does_not_join_adjacent_caption_twice(self):
        observation = capture('home')
        observation.boxes = [Box(70, 150, 160, 25, name='【静默突触】'),
                             Box(70, 180, 160, 25, name='限时活动')]
        flow = SynapseFlow([observation])
        flow.next_frame()
        self.assertEqual(flow._supply_open_event(float('inf')), SYNAPSE_NAME)
        self.assertEqual(flow.clicks, ['【静默突触】'])

    def test_selected_stage_identifier_is_not_a_prefix(self):
        harness = RecognitionHarness()
        harness._supply_skin = 'legacy'
        harness.frame = None
        harness._supply_selected = Mock(return_value=True)
        controls = [Box(860, 60, 140, 25, name='【物资模式】'),
                    Box(1470, 940, 100, 30, name='【自律】'),
                    Box(1470, 235, 180, 30, name='【挑战目标】')]
        other = Box(400, 300, 100, 25, name='AF-1-10')
        self.assertIsNone(harness._supply_known_page([*controls, other], LEGACY_NAME, 'AF-1-1'))
        intended = Box(600, 300, 100, 25, name='AF-1-1')
        self.assertEqual(harness._supply_known_page(
            [*controls, intended, other], LEGACY_NAME, 'AF-1-1'), 'detail')
        self.assertIs(harness._supply_selected.call_args.args[1], intended)

    def test_whole_stage_identifier_can_normalize_but_prose_cannot(self):
        harness = RecognitionHarness()
        boxes = [Box(400, 300, 100, 25, name='ＡＦ－１－５'),
                 Box(600, 300, 100, 25, name='前往AF-1-6'),
                 Box(800, 300, 100, 25, name='AF-1-7奖励')]
        self.assertEqual([b.name for b in harness._supply_stage_boxes(boxes)], ['AF-1-5'])

    def test_counts_and_costs_remain_whole_values(self):
        harness = RecognitionHarness()
        for text in ('剩余3', '3张票', '3/4', '3.0', '113'):
            with self.subTest(text=text):
                self.assertIsNone(harness._supply_number([Box(400, 300, 100, 25, name=text)], (0, 0, 1, 1)))
        self.assertEqual(harness._supply_number(
            [Box(400, 300, 100, 25, name='消耗：３')], (0, 0, 1, 1), cost=True), 3)

    def test_payment_confirmation_is_not_a_generic_supply_confirm(self):
        harness = RecognitionHarness()
        boxes = [Box(1100, 750, 120, 25, name='确认购买'),
                 Box(1200, 750, 120, 25, name='【确 认】')]
        self.assertEqual(harness._supply_find(boxes, '确认'), [boxes[1]])


if __name__ == '__main__':
    unittest.main()
