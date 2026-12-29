"""Decorated fixed UI labels across reward chains; no live game input."""

from copy import deepcopy
import unittest
from unittest.mock import Mock

from src.tasks.ActivityCheckinScanMixin import detect_vertical_checkin_claim
from src.tasks.RewardMixin import CLAIM_RE, CLOSE_RE
from TestPassChoiceRewards import ChoiceFlow, choice, STANDARD, GUARDIAN
from TestPassRewards import Frames as PassFrames, ready, claimed, popup
from TestRewardFlows import RewardFrames, text_box
from TestShopFlow import ShopFrames, claim_screens, confirmation
from TestWeeklyRewardFlows import Frames as WeeklyFrames, peak, reward as weekly_reward, text


def decorated(boxes, names=None):
    boxes = deepcopy(boxes)
    for box in boxes:
        if names is None or box.name in names:
            box.name = '【' + box.name + '】'
    return boxes


class TestRewardFixedLabels(unittest.TestCase):
    def test_pass_daily_decorated_tabs_claim_and_close_keep_reward_order(self):
        names = {'远航巡录', '沿途行动', '每日行动', '一键领取', '获得道具', '点击空白处关闭'}
        frames = [decorated(ready(), names)] * 3 + [decorated(popup(), names), decorated(claimed(), names)]
        flow = PassFrames(frames)
        self.assertTrue(flow.run())
        self.assertEqual(flow.clicked, ['【每日行动】', '【一键领取】', '【点击空白处关闭】'])

    def test_pass_completed_claim_text_is_not_a_claim_control(self):
        for status in ('已一键领取', '未领取', '无可领取奖励', '一键领取失败'):
            with self.subTest(status=status):
                boxes = ready()
                next(box for box in boxes if box.name == '一键领取').name = '【' + status + '】'
                flow = PassFrames([boxes])
                flow.run()
                self.assertEqual(flow.clicked, ['每日行动'])

    def test_decorated_choice_title_keeps_correct_weapon_preference(self):
        for title, desired in ((STANDARD, '野兔'), (GUARDIAN, '绝密手稿')):
            with self.subTest(title=title):
                flow = ChoiceFlow([choice('【' + title + '】', ('野兔', '绝密手稿'))])
                flow.task.click = Mock()
                state = {}
                for _ in range(2):
                    self.assertEqual(flow.task._pass_choice_step(flow.boxes, state, float('inf')), 'handled')
                self.assertEqual(flow.task.click.call_args.args[0].name, desired)
                self.assertEqual(state['page'][0], title)

    def test_choice_title_and_action_decoration_cannot_renew_retry_budget(self):
        flow = ChoiceFlow([choice(STANDARD, ('野兔',), selected='野兔')])
        flow.task.click = Mock()
        state = {}
        result = None
        for index in range(12):
            boxes = deepcopy(flow.boxes)
            next(box for box in boxes if box.name == STANDARD).name = STANDARD + '.' * (index + 1)
            next(box for box in boxes if box.name == '开启').name = '开启' + '.' * (index + 1)
            result = flow.task._pass_choice_step(boxes, state, float('inf'))
            if result == 'failed':
                break
        self.assertEqual(result, 'failed')
        self.assertEqual(flow.task.click.call_count, 4)
        self.assertEqual(state['page'], (STANDARD, '', '开启'))
        self.assertEqual(state['pages'], 1)

    def test_decorated_shop_product_and_buttons_preserve_verified_zero_total(self):
        screens = claim_screens()
        names = {'品质甄选', '周期礼包', '每日补给箱', '取消', '购买', '获得道具', '点击空白处关闭'}
        for screen in screens:
            screen['boxes'] = decorated(screen['boxes'], names)
        flow = ShopFrames(screens)
        self.assertTrue(flow.claim())
        self.assertEqual(flow.actions, ['【周期礼包】', '【每日补给箱】', '【购买】', '【点击空白处关闭】'])

    def test_containment_does_not_extract_a_zero_price_or_partial_counter(self):
        flow = ShopFrames(claim_screens(confirmation(price='合计：0实际支付6元')))
        self.assertFalse(flow.claim())
        self.assertNotIn('购买', flow.actions)
        weekly = WeeklyFrames([])
        self.assertIsNone(weekly.task._weekly_permission([text('剩余0/1', .86, .84)]))
        passes = PassFrames([])
        self.assertEqual(passes.task._pass_find([text('第1/5页')], r'\d+/\d+'), [])

    def test_weekly_decorated_result_and_claim_complete_with_reward_evidence(self):
        flow = WeeklyFrames([decorated(peak()), decorated(weekly_reward()), decorated(peak(False))])
        self.assertTrue(flow.task.peak_estimate_tion())
        self.assertEqual(flow.clicked, ['【一键领取】', '【点击空白处关闭】'])

    def test_decorated_modal_blocks_weekly_background_claim(self):
        flow = WeeklyFrames([peak(True, text('【确认】'))])
        self.assertFalse(flow.task.peak_estimate_tion())
        self.assertEqual(flow.clicked, [])

    def test_activity_checkin_decorated_claim_and_completed_status_contract(self):
        claim_boxes = [
            text_box('01', .60, .28), text_box('【已领取】', .82, .28),
            text_box('02', .60, .38), text_box('【领取】', .82, .38),
            text_box('03', .60, .48), text_box('【未达成】', .82, .48),
        ]
        kind, day, target = detect_vertical_checkin_claim(claim_boxes, 1920, 1080)
        self.assertEqual((kind, day), ('claim', '02'))
        self.assertEqual(target.name, '【领取】')

        done_boxes = [
            text_box('01', .60, .28), text_box('【已领取】', .82, .28),
            text_box('02', .60, .38), text_box('【不可领取】', .82, .38),
            text_box('03', .60, .48), text_box('【明日可领】', .82, .48),
        ]
        self.assertEqual(detect_vertical_checkin_claim(done_boxes, 1920, 1080)[0], 'done')

    def test_reward_english_case_and_completed_state_contract_is_preserved(self):
        flow = RewardFrames([])
        for pattern, valid, invalid in ((CLAIM_RE, 'cLaIm', 'AlreadyClaimed'),
                                        (CLOSE_RE, 'tapANYWHEREtoCLOSE', 'NoTapAnywhereToClose')):
            with self.subTest(valid=valid):
                self.assertIsNotNone(flow.task._reward_find([text_box(valid)], pattern))
                self.assertIsNone(flow.task._reward_find([text_box(invalid)], pattern))


if __name__ == '__main__':
    unittest.main()
